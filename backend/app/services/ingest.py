"""
Document Ingestion Service
Handles document processing, chunking, and embedding generation.
"""

import hashlib
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import httpx
import markdown
import requests
import tiktoken
from billiard.exceptions import SoftTimeLimitExceeded
from chromadb.errors import ChromaError
from docx import Document as DocxDocument
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from werkzeug.datastructures import FileStorage

from app.core.config import settings
from app.core.database import db
from app.models import Chunk, Document, DocumentStatus, User
from app.services.rag import RAGService

logger = logging.getLogger(__name__)


class DocumentProcessingError(Exception):
    """An indexing attempt failed and the document is not ready."""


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
                processed_at=None,
                page_count=None,
                chunk_count=0,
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
                    chunk_metadata={"document_name": filename, "file_type": file_type},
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
            db.session.flush()
            try:
                rag.prune_document_embeddings(document_id, keep_version=version)
            except Exception as error:
                logger.warning(
                    "Could not prune vectors for document %s (%s)",
                    document_id,
                    type(error).__name__,
                )
            db.session.commit()
            return document
        except Exception as error:
            db.session.rollback()
            document = self._lock_document(document_id, attempt=attempt)
            if document is None:
                db.session.rollback()
                return db.session.get(Document, document_id, populate_existing=True)

            if staged_version is not None:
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
                DocumentStatus.PENDING if retry_pending else DocumentStatus.FAILED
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
        return hashlib.sha256(payload.encode()).hexdigest()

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

    def _extract_pdf(self, file_path: str) -> tuple[list[dict], int]:
        """Extract text from PDF file."""
        doc = fitz.open(file_path)
        content = []
        page_count = len(doc)

        for page_num in range(page_count):
            page = doc.load_page(page_num)
            text = page.get_text("text")
            paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

            for para_num, paragraph in enumerate(paragraphs):
                if paragraph:
                    content.append(
                        {
                            "text": paragraph,
                            "page": page_num + 1,
                            "paragraph": para_num + 1,
                        }
                    )

        doc.close()
        return content, page_count

    def _extract_docx(self, file_path: str) -> tuple[list[dict], int]:
        """Extract text from DOCX file."""
        doc = DocxDocument(file_path)
        content = []

        for para_num, paragraph in enumerate(doc.paragraphs):
            text = paragraph.text.strip()
            if text:
                content.append({"text": text, "page": None, "paragraph": para_num + 1})

        total_text = " ".join([c["text"] for c in content])
        page_count = max(1, len(total_text) // 3000)

        return content, page_count

    def _extract_markdown(self, file_path: str) -> tuple[list[dict], int]:
        """Extract text from Markdown file."""
        with open(file_path, encoding="utf-8") as f:
            md_content = f.read()

        html = markdown.markdown(md_content)

        import re

        text = re.sub(r"<[^>]+>", "", html)
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

        content = []
        for para_num, paragraph in enumerate(paragraphs):
            if paragraph:
                content.append(
                    {"text": paragraph, "page": None, "paragraph": para_num + 1}
                )

        return content, 1

    def _extract_text_file(self, file_path: str) -> tuple[list[dict], int]:
        """Extract text from plain text file."""
        with open(file_path, encoding="utf-8") as f:
            text = f.read()

        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]

        content = []
        for para_num, paragraph in enumerate(paragraphs):
            if paragraph:
                content.append(
                    {"text": paragraph, "page": None, "paragraph": para_num + 1}
                )

        return content, 1

    def _chunk_text(self, content: list[dict], document_name: str) -> list[dict]:
        """
        Chunk text using recursive character splitting.
        Maintains page/paragraph references.
        """
        chunks = []
        current_chunk = []
        current_tokens = 0
        current_page = None
        current_paragraph = None

        for item in content:
            text = item["text"]
            tokens = len(self.tokenizer.encode(text))

            if tokens > self.chunk_size:
                if current_chunk:
                    chunks.append(
                        {
                            "text": " ".join(current_chunk),
                            "token_count": current_tokens,
                            "page": current_page,
                            "paragraph": current_paragraph,
                        }
                    )
                    current_chunk = []
                    current_tokens = 0

                split_chunks = self._split_large_text(
                    text, item["page"], item["paragraph"]
                )
                chunks.extend(split_chunks)
                continue

            if current_tokens + tokens > self.chunk_size and current_chunk:
                chunks.append(
                    {
                        "text": " ".join(current_chunk),
                        "token_count": current_tokens,
                        "page": current_page,
                        "paragraph": current_paragraph,
                    }
                )

                overlap_text = current_chunk[-1] if current_chunk else ""
                overlap_tokens = len(self.tokenizer.encode(overlap_text))

                if overlap_tokens <= self.chunk_overlap:
                    current_chunk = [overlap_text] if overlap_text else []
                    current_tokens = overlap_tokens
                else:
                    current_chunk = []
                    current_tokens = 0

            current_chunk.append(text)
            current_tokens += tokens
            current_page = item["page"]
            current_paragraph = item["paragraph"]

        if current_chunk:
            chunks.append(
                {
                    "text": " ".join(current_chunk),
                    "token_count": current_tokens,
                    "page": current_page,
                    "paragraph": current_paragraph,
                }
            )

        return chunks

    def _split_large_text(
        self, text: str, page: int | None, paragraph: int | None
    ) -> list[dict]:
        """Split text that is larger than chunk size."""
        chunks = []
        sentences = text.replace("!", ".").replace("?", ".").split(".")

        current_chunk = []
        current_tokens = 0

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            tokens = len(self.tokenizer.encode(sentence))

            if current_tokens + tokens > self.chunk_size and current_chunk:
                chunks.append(
                    {
                        "text": ". ".join(current_chunk) + ".",
                        "token_count": current_tokens,
                        "page": page,
                        "paragraph": paragraph,
                    }
                )
                current_chunk = []
                current_tokens = 0

            current_chunk.append(sentence)
            current_tokens += tokens

        if current_chunk:
            chunks.append(
                {
                    "text": ". ".join(current_chunk) + ".",
                    "token_count": current_tokens,
                    "page": page,
                    "paragraph": paragraph,
                }
            )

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
