"""
Document Ingestion Service
Handles document processing, chunking, and embedding generation.
"""

import hashlib
import json
import logging
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import httpx
import requests
import tiktoken
from billiard.exceptions import SoftTimeLimitExceeded
from chromadb.errors import ChromaError
from docx import Document as DocxDocument
from docx.table import Table
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from werkzeug.datastructures import FileStorage

from app.core.config import settings
from app.core.database import db
from app.core.telemetry import timed_stage
from app.models import Chunk, Document, DocumentStatus, User
from app.services.rag import RAGService, index_fingerprint

logger = logging.getLogger(__name__)


class DocumentProcessingError(Exception):
    """An indexing attempt failed to publish its new generation."""


class TransientDocumentProcessingError(DocumentProcessingError):
    """An indexing failure eligible for a bounded worker retry."""


def is_transient_index_error(error: BaseException) -> bool:
    if isinstance(error, requests.exceptions.SSLError):
        return False
    if isinstance(
        error,
        (
            requests.ConnectionError,
            requests.Timeout,
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
            DatabaseTimeout,
            SoftTimeLimitExceeded,
        ),
    ):
        return True
    if isinstance(error, (requests.HTTPError, httpx.HTTPStatusError)):
        response = error.response
        return response is not None and (
            response.status_code in (408, 429) or 500 <= response.status_code < 600
        )
    if isinstance(error, ChromaError):
        return error.code() in (408, 429) or 500 <= error.code() < 600
    if isinstance(error, OperationalError):
        code = (
            getattr(error.orig, "pgcode", "")
            or getattr(error.orig, "sqlstate", "")
            or ""
        )
        sqlite_code = getattr(error.orig, "sqlite_errorcode", 0) or 0
        return bool(
            error.connection_invalidated
            or code.startswith("08")
            or code in ("40001", "40P01", "55P03", "57P01", "57P02", "57P03")
            or sqlite_code & 0xFF in (5, 6)
        )
    # Some external clients wrap transport errors with their own exception.
    underlying = error.__cause__
    if underlying is None and not error.__suppress_context__:
        underlying = error.__context__
    return underlying is not None and is_transient_index_error(underlying)


class IngestService:
    def __init__(self) -> None:
        self.chunk_size = settings.RAG_CHUNK_SIZE
        self.chunk_overlap = settings.RAG_CHUNK_OVERLAP
        self.tokenizer = tiktoken.get_encoding("cl100k_base")

    def save_uploaded_file(
        self,
        file: FileStorage,
        filename: str,
        user_id: str,
        collection_id: str | None = None,
    ) -> tuple[Document, bool]:
        """Save an upload and deduplicate only within its destination."""
        ext = os.path.splitext(filename)[1].lower()
        unique_filename = f"{uuid.uuid4()}{ext}"
        file_path = Path(settings.UPLOAD_PATH).resolve() / unique_filename
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Legacy files are private to their uploader. Serialize their uploads on PostgreSQL.
        if collection_id is None:
            db.session.execute(
                select(User.id).where(User.id == user_id).with_for_update()
            )

        keep_file = False
        try:
            file.save(file_path)
            checksum = self._compute_file_hash(file_path)
            duplicates = select(Document).where(
                Document.checksum == checksum, Document.collection_id == collection_id
            )
            if collection_id is None:
                duplicates = duplicates.where(Document.uploaded_by == user_id)
            duplicates = duplicates.order_by(Document.created_at, Document.id).limit(1)

            existing = db.session.scalar(duplicates)
            if existing is not None:
                return existing, True

            document = Document(
                filename=unique_filename,
                original_filename=filename,
                file_path=str(file_path),
                file_type=ext.lstrip("."),
                file_size=file_path.stat().st_size,
                checksum=checksum,
                status=DocumentStatus.PENDING,
                uploaded_by=user_id,
                collection_id=collection_id,
            )
            db.session.add(document)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                # A concurrent upload may have inserted the same collection copy.
                existing = db.session.scalar(duplicates)
                if existing is not None:
                    return existing, True
                raise
            keep_file = True
            return document, False
        except Exception:
            db.session.rollback()
            raise
        finally:
            if not keep_file:
                file_path.unlink(missing_ok=True)

    @timed_stage("ingestion")
    def process_document(
        self,
        document_id: str,
        *,
        force: bool = False,
        job_id: str | None = None,
        can_retry: bool = False,
    ) -> Document | None:
        """Prepare outside the write transaction, then publish a complete index version."""
        attempt = uuid.uuid4().hex
        claim = update(Document).where(Document.id == document_id)
        if job_id is not None:
            claim = claim.where(
                Document.index_attempt == job_id,
                Document.status.in_((DocumentStatus.PENDING, DocumentStatus.FAILED)),
            )
        else:
            if not force:
                claim = claim.where(~Document.ready_for_search())
            # Old direct jobs may handle unreserved or legacy records only.
            claim = claim.where(
                Document.index_attempt.is_(None)
                | Document.index_attempt.like("legacy-%")
            )
        document = db.session.scalar(
            claim.values(
                index_attempt=attempt,
                status=DocumentStatus.PROCESSING,
                error_message=None,
            )
            .returning(Document)
            .execution_options(populate_existing=True)
        )
        if document is None:
            db.session.rollback()
            return db.session.get(Document, document_id, populate_existing=True)

        filename, file_path, file_type = (
            document.original_filename,
            document.file_path,
            document.file_type,
        )
        db.session.commit()
        rag = RAGService()
        staged_version = None

        try:
            pages, page_count = self._extract_text(file_path, file_type)
            passages = self._chunk_text(pages, filename)
            passages = [passage for passage in passages if passage["text"].strip()]
            if not passages:
                raise DocumentProcessingError("No extractable text was found.")
            version = self._index_version(document_id, rag.embed_model, passages)
            chunks = [
                Chunk(
                    id=str(uuid.uuid5(uuid.NAMESPACE_OID, f"{version}:{index}")),
                    document_id=document_id,
                    text=passage["text"],
                    page_number=passage["page"],
                    paragraph_number=passage["paragraph"],
                    chunk_index=index,
                    token_count=passage["token_count"],
                    chunk_metadata={
                        "document_name": filename,
                        "file_type": file_type,
                        **{
                            key: passage[key]
                            for key in ("start", "end", "section", "table_header")
                        },
                    },
                )
                for index, passage in enumerate(passages)
            ]
            embeddings = rag.embed_texts_batch([chunk.text for chunk in chunks])

            # A newer attempt or a delete can win while extraction and embedding run.
            # Keep this write lock through vector publication and the SQL commit.
            document = self._lock_document(document_id, attempt=attempt)
            if document is None:
                db.session.rollback()
                return db.session.get(Document, document_id, populate_existing=True)

            staged_version = version
            rag.embed_chunks(document, chunks, embeddings, version=version)
            db.session.execute(delete(Chunk).where(Chunk.document_id == document_id))
            db.session.add_all(chunks)
            document.index_version = version
            document.index_attempt = None
            document.chunk_count = len(chunks)
            document.page_count = page_count
            document.processed_at = datetime.now(UTC).replace(tzinfo=None)
            document.status = DocumentStatus.PROCESSED
            db.session.commit()
            try:
                # Reacquire the publication lock so a later winner cannot be pruned.
                current = self._lock_document(document_id)
                if current is not None and current.index_version == version:
                    rag.prune_document_embeddings(document_id, keep_version=version)
                db.session.commit()
            except Exception as error:
                db.session.rollback()
                logger.warning(
                    "Could not prune vectors for document %s (%s)",
                    document_id,
                    type(error).__name__,
                )
            return document
        except Exception as error:
            db.session.rollback()
            document = self._lock_document(document_id, attempt=attempt)
            if document is None:
                db.session.rollback()
                return db.session.get(Document, document_id, populate_existing=True)

            if staged_version is not None and staged_version != document.index_version:
                try:
                    rag.discard_index_version(staged_version)
                except Exception as cleanup_error:
                    logger.warning(
                        "Could not discard index version for document %s (%s)",
                        document_id,
                        type(cleanup_error).__name__,
                    )

            message = (
                str(error)
                if isinstance(error, DocumentProcessingError)
                else "Could not index this document. Retry reprocessing."
            )
            transient = is_transient_index_error(error)
            retry_pending = job_id is not None and transient and can_retry
            document.index_attempt = job_id if retry_pending else None
            document.status = (
                DocumentStatus.PENDING
                if retry_pending
                else DocumentStatus.PROCESSED
                if document.index_version and document.processed_at
                else DocumentStatus.FAILED
            )
            document.error_message = None if retry_pending else message
            db.session.commit()
            logger.warning(
                "Index attempt %s failed for document %s (%s)",
                attempt,
                document_id,
                type(error).__name__,
            )
            failure = (
                TransientDocumentProcessingError
                if transient
                else DocumentProcessingError
            )
            raise failure(message) from None

    @staticmethod
    def _index_version(
        document_id: str, embedding_model: str, passages: list[dict[str, Any]]
    ) -> str:
        payload = json.dumps([document_id, embedding_model, passages], sort_keys=True)
        return (
            index_fingerprint(embedding_model)
            + hashlib.sha256(payload.encode()).hexdigest()[:40]
        )

    @staticmethod
    def _lock_document(
        document_id: str, *, attempt: str | None = None
    ) -> Document | None:
        query = update(Document).where(Document.id == document_id)
        if attempt is not None:
            query = query.where(Document.index_attempt == attempt)
        # An UPDATE also serializes publication/deletion on SQLite, which has no row locks.
        return db.session.scalar(
            query.values(index_attempt=Document.index_attempt)
            .returning(Document)
            .execution_options(populate_existing=True)
        )

    def _extract_text(
        self, file_path: str, file_type: str
    ) -> tuple[list[dict[str, Any]], int]:
        match file_type.lower():
            case "pdf":
                return self._extract_pdf(file_path)
            case "docx":
                return self._extract_docx(file_path)
            case "md":
                return self._extract_markdown(file_path)
            case "txt":
                return self._extract_text_file(file_path)
            case _:
                raise DocumentProcessingError("Unsupported file type.")

    @staticmethod
    def _usable(text: str) -> bool:
        return (
            any(c.isalnum() for c in text)
            and "\x00" not in text
            and "\ufffd" not in text
        )

    def _extract_pdf(self, file_path: str) -> tuple[list[dict], int]:
        pages = []
        with fitz.open(file_path) as doc:
            for page in doc:
                text = page.get_text("text")
                if self._usable(text):
                    pages.append(
                        {"text": text, "page": page.number + 1, "paragraph": 1}
                    )
                elif text.strip() or page.get_images():
                    raise DocumentProcessingError(
                        "Unreadable PDF page. OCR may be required."
                    )
            if not pages:
                raise DocumentProcessingError(
                    "No extractable PDF text. OCR may be required."
                )
            return pages, len(doc)

    def _extract_docx(self, file_path: str) -> tuple[list[dict], int]:
        # DOCX has no stable pagination. Define the source in document order,
        # with LF between blocks/rows and tabs between cells.
        blocks: list[tuple[str, str | None, str | None]] = []
        section = None
        for item in DocxDocument(file_path).iter_inner_content():
            if isinstance(item, Table):
                rows = ["\t".join(cell.text for cell in row.cells) for row in item.rows]
                if rows:
                    blocks.append(("\n".join(rows), section, rows[0]))
            else:
                if item.style and item.style.name.startswith(("Title", "Heading")):
                    section = item.text
                blocks.append((item.text, section, None))
        return self._sections(blocks), 1

    @staticmethod
    def _sections(blocks: list[tuple[str, str | None, str | None]]) -> list[dict]:
        groups: list[dict] = []
        offset = 0
        fragments: list[str] = []
        for number, (text, section, header) in enumerate(blocks, 1):
            if number < len(blocks):
                text += "\n"
            if (
                groups
                and header == groups[-1]["table_header"]
                and section == groups[-1]["section"]
            ):
                fragments.append(text)
            else:
                if groups:
                    groups[-1]["text"] = "".join(fragments)
                fragments = [text]
                groups.append(
                    {
                        "text": text,
                        "start": offset,
                        "section": section,
                        "table_header": header,
                        "page": None,
                        "paragraph": number,
                    }
                )
            offset += len(text)
        if groups:
            groups[-1]["text"] = "".join(fragments)
        return groups

    def _with_table_context(self, blocks: list[dict]) -> list[dict]:
        """Keep a short table with its immediately preceding section when it fits."""
        result: list[dict] = []
        for block in blocks:
            if (
                result
                and block.get("table_header")
                and not result[-1].get("table_header")
                and block.get("section") == result[-1].get("section")
                and block.get("page") == result[-1].get("page")
                and result[-1]["start"] + len(result[-1]["text"]) == block["start"]
            ):
                text = result[-1]["text"] + block["text"]
                if len(self.tokenizer.encode_ordinary(text)) <= self.chunk_size:
                    result[-1] = {
                        **result[-1],
                        "text": text,
                        "table_header": block["table_header"],
                    }
                    continue
            result.append(block)
        return result

    def _extract_markdown(self, file_path: str) -> tuple[list[dict], int]:
        # Keep markup, CRLF, punctuation and literal HTML in the source.
        lines = Path(file_path).read_bytes().decode("utf-8").split("\n")
        blocks: list[tuple[str, str | None, str | None]] = []
        section = header = None
        for i, line in enumerate(lines):
            if re.match(r"^ {0,3}#{1,6}\s", line):
                section = line.strip()
            if "|" not in line:
                header = None
            elif (
                i + 1 < len(lines)
                and re.fullmatch(r"[| :\t\r-]+", lines[i + 1])
                and "---" in lines[i + 1]
            ):
                header = line.strip()
            blocks.append((line, section, header))
        return self._sections(blocks), 1

    def _extract_text_file(self, file_path: str) -> tuple[list[dict], int]:
        text = Path(file_path).read_bytes().decode("utf-8")
        return [{"text": text, "page": None, "paragraph": 1}], 1

    def _chunk_text(self, content: list[dict], document_name: str) -> list[dict]:
        """Half-open Unicode ranges in one extracted PDF page or logical document."""
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise DocumentProcessingError("Invalid chunk overlap.")
        chunks = []
        encode = self.tokenizer.encode_ordinary
        for item in self._with_table_context(content):
            text = item["text"]
            if not text.strip():
                continue
            if not self._usable(text):
                raise DocumentProcessingError("Unreadable document text.")
            start = 0
            previous = 0
            paragraph = item["paragraph"]
            while start < len(text):
                # Limit work on very large unbroken spans. Decode only complete
                # Unicode characters and re-encode the final slice for its count.
                window = text[start : start + 16 * self.chunk_size]
                ids = encode(window)
                end = start + len(
                    self.tokenizer.decode(ids[: self.chunk_size], errors="ignore")
                )
                if end < len(text):
                    floor = max(previous + 1, start + (end - start) * 3 // 4)
                    for separator in ("\n", " "):
                        boundary = text.rfind(separator, floor, end)
                        if boundary >= 0:
                            end = boundary + 1
                            break
                while end > previous and len(encode(text[start:end])) > self.chunk_size:
                    end -= 1
                if end <= previous:
                    if start < previous:
                        paragraph += text.count("\n", start, previous)
                        start = previous
                        continue
                    raise DocumentProcessingError(
                        "Chunk budget cannot fit one character."
                    )
                passage = text[start:end]
                tokens = encode(passage)
                base = item.get("start", 0)
                if passage.strip():
                    chunks.append(
                        {
                            "text": passage,
                            "page": item["page"],
                            "paragraph": paragraph,
                            "start": base + start,
                            "end": base + end,
                            "token_count": len(tokens),
                            "section": item.get("section"),
                            "table_header": item.get("table_header"),
                        }
                    )
                if end == len(text):
                    break
                overlap = (
                    self.tokenizer.decode(
                        tokens[-self.chunk_overlap :], errors="ignore"
                    )
                    if self.chunk_overlap
                    else ""
                )
                next_start = max(start + 1, end - len(overlap))
                paragraph += text.count("\n", start, next_start)
                start = next_start
                previous = end
        return chunks

    def _compute_file_hash(self, file_path: str | Path) -> str:
        """Compute SHA256 hash of a file."""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    def delete_document(self, document_id: str) -> bool:
        """Remove SQL visibility first, then clean up the file and all vector versions."""
        document = self._lock_document(document_id)
        if document is None:
            db.session.rollback()
            return False
        path = Path(document.file_path)
        db.session.delete(document)
        db.session.commit()

        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning(
                "Could not remove file for document %s (%s)",
                document_id,
                type(error).__name__,
            )
        try:
            RAGService().delete_document_embeddings(document_id)
        except Exception as error:
            logger.warning(
                "Could not remove vectors for document %s (%s)",
                document_id,
                type(error).__name__,
            )
        return True
