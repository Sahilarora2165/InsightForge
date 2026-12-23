"""Build an isolated corpus index with the app and validate every evidence key."""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from urllib.error import URLError
from urllib.request import urlopen

from validate import ROOT, Case, require, validate_corpus

if TYPE_CHECKING:
    from app.services.rag import RAGService

ChunkText = dict[str, list[tuple[int | None, str]]]
CHUNK_SIZE = 512
CHUNK_OVERLAP = 128


@contextmanager
def chroma_server(root: Path) -> Iterator[int]:
    """Run a new HTTP Chroma instance backed only by this run's temporary directory."""
    executable = Path(sys.executable).with_name("chroma")
    chroma = str(executable) if executable.is_file() else shutil.which("chroma")
    if not chroma:
        raise ValueError("Install the backend dependencies in this Python environment.")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

    log_path = root / "chroma.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                chroma,
                "run",
                "--path",
                str(root / "vectors"),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with urlopen(
                        f"http://127.0.0.1:{port}/api/v2/heartbeat", timeout=1
                    ):
                        break
                except (OSError, URLError):
                    time.sleep(0.15)
            else:
                diagnostic = log_path.read_text(encoding="utf-8", errors="replace")[
                    -1500:
                ]
                raise ValueError(f"Isolated Chroma did not start. {diagnostic}")
            if process.poll() is not None:
                raise ValueError("Isolated Chroma exited during startup.")
            yield port
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


@contextmanager
def isolated_index(
    files: dict[str, Path], ollama: str, model: str
) -> Iterator[tuple["RAGService", dict[str, str], ChunkText]]:
    """Open a fresh app context with a live index of the supplied files."""
    with TemporaryDirectory(prefix="insightforge-eval-") as directory:
        root = Path(directory)
        with chroma_server(root) as port:
            os.environ.update(
                DATABASE_URL=f"sqlite:///{root / 'corpus.sqlite3'}",
                UPLOAD_PATH=str(root / "uploads"),
                CHROMA_PATH=str(root / "app-chroma"),
                CHROMA_HOST="127.0.0.1",
                CHROMA_PORT=str(port),
                OLLAMA_HOST=ollama,
                OLLAMA_EMBED_MODEL=model,
                RAG_CHUNK_SIZE=str(CHUNK_SIZE),
                RAG_CHUNK_OVERLAP=str(CHUNK_OVERLAP),
                ANONYMIZED_TELEMETRY="false",
            )
            with build_index(files) as index:
                yield index


@contextmanager
def build_index(
    files: dict[str, Path],
) -> Iterator[tuple["RAGService", dict[str, str], ChunkText]]:
    sys.path.insert(0, str(ROOT.parent / "backend"))
    from app.core.database import db
    from app.main import app
    from app.models import Chunk, DocumentStatus, User, UserRole
    from app.services.ingest import IngestService
    from app.services.rag import RAGService
    from sqlalchemy import select
    from werkzeug.datastructures import FileStorage

    chunk_count = 0
    chunks_by_file: ChunkText = defaultdict(list)
    documents: dict[str, str] = {}
    with app.app_context():
        try:
            db.create_all()
            actor = User(
                email="evaluation@example.invalid",
                name="Evaluation fixture",
                hashed_password="unused-by-index-check",
                role=UserRole.EDITOR,
            )
            db.session.add(actor)
            db.session.commit()

            ingest = IngestService()
            rag = RAGService()
            vectors = rag.collection
            for digest, path in files.items():
                with path.open("rb") as source:
                    document, duplicate = ingest.save_uploaded_file(
                        FileStorage(source, filename=path.name), path.name, actor.id
                    )
                require(
                    not duplicate and document.checksum == digest,
                    f"{path.name} did not ingest as a fresh document",
                )
                indexed = ingest.process_document(document.id)
                require(
                    indexed is not None
                    and indexed.status == DocumentStatus.PROCESSED
                    and indexed.index_version is not None,
                    f"{path.name} is not ready after indexing",
                )
                documents[document.id] = digest
                chunks = db.session.scalars(
                    select(Chunk).where(Chunk.document_id == document.id)
                ).all()
                require(bool(chunks), f"{path.name} has no SQL passages")
                stored = vectors.get(
                    ids=[chunk.id for chunk in chunks], include=["documents"]
                )
                indexed_text = dict(
                    zip(stored["ids"], stored["documents"] or [], strict=True)
                )
                for chunk in chunks:
                    require(
                        chunk.embedding_id == chunk.id
                        and indexed_text.get(chunk.id) == chunk.text,
                        f"{path.name} has a SQL passage missing from Chroma",
                    )
                    chunks_by_file[digest].append((chunk.page_number, chunk.text))
                chunk_count += len(chunks)

            require(
                vectors.count() == chunk_count, "Chroma has unexpected extra vectors"
            )
            yield rag, documents, chunks_by_file
        finally:
            db.session.remove()
            db.engine.dispose()


def verify_evidence(cases: list[Case], chunks_by_file: ChunkText) -> None:
    for case in cases:
        for key in case.evidence:
            require(
                any(
                    page == key.page and key.passage in text
                    for page, text in chunks_by_file[key.file_sha256]
                ),
                f"{case.id}: evidence does not resolve to an indexed passage",
            )
    evidence_count = sum(len(case.evidence) for case in cases)
    chunk_count = sum(len(chunks) for chunks in chunks_by_file.values())
    print(
        f"Verified {len(chunks_by_file)} documents, {chunk_count} published chunks and "
        f"{evidence_count} evidence references against a fresh SQL and Chroma index."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--embedding-model", default="nomic-embed-text")
    options = parser.parse_args()
    try:
        files, cases = validate_corpus()
        with isolated_index(files, options.ollama_url, options.embedding_model) as (
            _,
            _,
            chunks,
        ):
            verify_evidence(cases, chunks)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
