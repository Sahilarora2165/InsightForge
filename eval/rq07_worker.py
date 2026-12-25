"""Exercise a real solo Celery consumer on a private memory transport."""

import io
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import fitz
from celery.contrib.testing.worker import start_worker
from check_index import chroma_server
from validate import ROOT, require
from werkzeug.datastructures import FileStorage


def exercise():
    from app.core.database import db
    from app.main import app
    from app.models import Document, DocumentStatus, User, UserRole
    from app.services.document_jobs import queue_document
    from app.services.ingest import IngestService
    from app.services.rag import RAGService

    from worker.tasks import celery_app

    def dispatch(doc_id, replace=False):
        _, failed = queue_document(doc_id, reprocess=replace)
        require(not failed, "Dispatch failed")
        until = monotonic() + 60
        while monotonic() < until:
            db.session.remove()
            doc = db.session.get(Document, doc_id)
            if doc.index_attempt is None:
                return doc
            sleep(0.1)
        raise TimeoutError("Worker did not finish")

    with (
        app.app_context(),
        start_worker(celery_app, pool="solo", concurrency=1, perform_ping_check=False),
    ):
        db.create_all()
        actor = User(
            email="worker@example.invalid",
            name="Fixture",
            hashed_password="unused",
            role=UserRole.EDITOR,
        )
        db.session.add(actor)
        db.session.commit()
        owner = actor.id
        ingest = IngestService()
        rag = RAGService()
        with fitz.open() as blank:
            with fitz.open() as source:
                page = source.new_page()
                page.insert_text((50, 50), "Synthetic scan")
                image = page.get_pixmap()
            scanned = blank.new_page()
            scanned.insert_image(scanned.rect, pixmap=image)
            scan = blank.tobytes()

        def upload(data):
            doc, _ = ingest.save_uploaded_file(
                FileStorage(io.BytesIO(data), filename="fixture.pdf"),
                "fixture.pdf",
                owner,
            )
            return dispatch(doc.id)

        rejected = upload(scan)
        require(
            rejected.status == DocumentStatus.FAILED
            and not rejected.index_version
            and not rag.collection.count(),
            "Empty PDF published",
        )
        corpus = ROOT / "stress" / "corpus"
        original = (corpus / "archive-guide.pdf").read_bytes()
        doc = upload(original)
        ident, version, path = doc.id, doc.index_version, Path(doc.file_path)

        def verify(current):
            require(
                current.status == DocumentStatus.PROCESSED
                and bool(current.index_version),
                "No active generation",
            )
            ids = {c.id for c in current.chunks.all()}
            require(
                ids and ids == set(rag.collection.get()["ids"]),
                "Stale or missing vectors",
            )
            hits = rag.dense_search("checkout", document_ids=[ident])
            require(
                hits and all(h.index_version == current.index_version for h in hits),
                "Wrong version",
            )
            return ids

        first = verify(doc)
        path.write_bytes(scan)
        fallback = dispatch(ident, True)
        require(
            fallback.error_message and verify(fallback) == first,
            "Failed rebuild lost active data",
        )
        path.write_bytes((corpus / "field-handbook.pdf").read_bytes())
        replacement = dispatch(ident, True)
        require(verify(replacement).isdisjoint(first), "Replacement mixed generations")
        path.write_bytes(original)
        restored = dispatch(ident, True)
        require(
            verify(restored) == first and restored.index_version == version,
            "Rollback failed",
        )
        require(
            ingest.delete_document(ident) and not rag.collection.count(),
            "Delete failed",
        )
        print(
            "PASS scan rejection, publish, failed replacement, clean switch, rollback, delete"
        )
        db.session.remove()
        db.engine.dispose()


def main():
    sys.path[:0] = [str(ROOT.parent / "backend"), str(ROOT.parent)]
    with TemporaryDirectory(prefix="rq07-") as directory:
        root = Path(directory)
        with chroma_server(root) as port:
            os.environ.update(
                DATABASE_URL=f"sqlite:///{root / 'worker.db'}",
                UPLOAD_PATH=str(root / "files"),
                CHROMA_HOST="127.0.0.1",
                CHROMA_PATH=str(root / "app-chroma"),
                CHROMA_PORT=str(port),
                CELERY_BROKER_URL="memory://",
                CELERY_RESULT_BACKEND="cache+memory://",
                REDIS_URL="redis://127.0.0.1:1/0",
                OLLAMA_HOST="http://127.0.0.1:11434",
                OLLAMA_EMBED_MODEL="nomic-embed-text:v1.5",
                ANONYMIZED_TELEMETRY="false",
            )
            exercise()


if __name__ == "__main__":
    main()
