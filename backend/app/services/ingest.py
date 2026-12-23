"""
Document Ingestion Service
Handles document processing, chunking, and embedding generation.
"""
import os
import hashlib
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import logging

import fitz  # PyMuPDF
from docx import Document as DocxDocument
import markdown
import tiktoken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.datastructures import FileStorage

from app.core.config import settings
from app.core.database import db
from app.models import Chunk, Document, DocumentStatus, User

logger = logging.getLogger(__name__)


class IngestService:

    def __init__(self):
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
        file_path = Path(settings.UPLOAD_PATH) / unique_filename
        file_path.parent.mkdir(parents=True, exist_ok=True)

        # Legacy files are private to their uploader. Serialize their uploads on PostgreSQL.
        if collection_id is None:
            db.session.execute(select(User.id).where(User.id == user_id).with_for_update())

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

    def process_document(self, document_id: str) -> Document:
        """
        Process a document: extract text, chunk, and store chunks in DB.
        Embedding happens separately via RAGService.embed_chunks().
        """
        document = Document.query.get(document_id)
        if not document:
            raise ValueError(f"Document {document_id} not found")

        try:
            document.status = DocumentStatus.PROCESSING
            db.session.commit()

            text_content, page_count = self._extract_text(document)
            document.page_count = page_count

            chunks = self._chunk_text(text_content, document.original_filename)

            for i, chunk_data in enumerate(chunks):
                chunk = Chunk(
                    document_id=document.id,
                    text=chunk_data['text'],
                    page_number=chunk_data.get('page'),
                    paragraph_number=chunk_data.get('paragraph'),
                    chunk_index=i,
                    token_count=chunk_data['token_count'],
                    chunk_metadata={
                        'document_name': document.original_filename,
                        'file_type': document.file_type
                    }
                )
                db.session.add(chunk)

            document.chunk_count = len(chunks)
            document.status = DocumentStatus.PROCESSED
            document.processed_at = datetime.utcnow()
            db.session.commit()

            logger.info(f"Document {document_id} processed: {len(chunks)} chunks")
            return document

        except Exception as e:
            document.status = DocumentStatus.FAILED
            document.error_message = str(e)
            db.session.commit()
            logger.error(f"Error processing document {document_id}: {e}")
            raise

    def _extract_text(self, document: Document) -> Tuple[List[Dict], int]:
        """Extract text from document based on file type."""
        file_type = document.file_type.lower()

        if file_type == 'pdf':
            return self._extract_pdf(document.file_path)
        elif file_type == 'docx':
            return self._extract_docx(document.file_path)
        elif file_type == 'md':
            return self._extract_markdown(document.file_path)
        elif file_type == 'txt':
            return self._extract_text_file(document.file_path)
        else:
            raise ValueError(f"Unsupported file type: {file_type}")

    def _extract_pdf(self, file_path: str) -> Tuple[List[Dict], int]:
        """Extract text from PDF file."""
        doc = fitz.open(file_path)
        content = []
        page_count = len(doc)

        for page_num in range(page_count):
            page = doc.load_page(page_num)
            text = page.get_text("text")
            paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]

            for para_num, paragraph in enumerate(paragraphs):
                if paragraph:
                    content.append({
                        'text': paragraph,
                        'page': page_num + 1,
                        'paragraph': para_num + 1
                    })

        doc.close()
        return content, page_count

    def _extract_docx(self, file_path: str) -> Tuple[List[Dict], int]:
        """Extract text from DOCX file."""
        doc = DocxDocument(file_path)
        content = []

        for para_num, paragraph in enumerate(doc.paragraphs):
            text = paragraph.text.strip()
            if text:
                content.append({
                    'text': text,
                    'page': None,
                    'paragraph': para_num + 1
                })

        total_text = ' '.join([c['text'] for c in content])
        page_count = max(1, len(total_text) // 3000)

        return content, page_count

    def _extract_markdown(self, file_path: str) -> Tuple[List[Dict], int]:
        """Extract text from Markdown file."""
        with open(file_path, 'r', encoding='utf-8') as f:
            md_content = f.read()

        html = markdown.markdown(md_content)

        import re
        text = re.sub(r'<[^>]+>', '', html)
        paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]

        content = []
        for para_num, paragraph in enumerate(paragraphs):
            if paragraph:
                content.append({
                    'text': paragraph,
                    'page': None,
                    'paragraph': para_num + 1
                })

        return content, 1

    def _extract_text_file(self, file_path: str) -> Tuple[List[Dict], int]:
        """Extract text from plain text file."""
        with open(file_path, 'r', encoding='utf-8') as f:
            text = f.read()

        paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]

        content = []
        for para_num, paragraph in enumerate(paragraphs):
            if paragraph:
                content.append({
                    'text': paragraph,
                    'page': None,
                    'paragraph': para_num + 1
                })

        return content, 1

    def _chunk_text(self, content: List[Dict], document_name: str) -> List[Dict]:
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
            text = item['text']
            tokens = len(self.tokenizer.encode(text))

            if tokens > self.chunk_size:
                if current_chunk:
                    chunks.append({
                        'text': ' '.join(current_chunk),
                        'token_count': current_tokens,
                        'page': current_page,
                        'paragraph': current_paragraph
                    })
                    current_chunk = []
                    current_tokens = 0

                split_chunks = self._split_large_text(text, item['page'], item['paragraph'])
                chunks.extend(split_chunks)
                continue

            if current_tokens + tokens > self.chunk_size and current_chunk:
                chunks.append({
                    'text': ' '.join(current_chunk),
                    'token_count': current_tokens,
                    'page': current_page,
                    'paragraph': current_paragraph
                })

                overlap_text = current_chunk[-1] if current_chunk else ''
                overlap_tokens = len(self.tokenizer.encode(overlap_text))

                if overlap_tokens <= self.chunk_overlap:
                    current_chunk = [overlap_text] if overlap_text else []
                    current_tokens = overlap_tokens
                else:
                    current_chunk = []
                    current_tokens = 0

            current_chunk.append(text)
            current_tokens += tokens
            current_page = item['page']
            current_paragraph = item['paragraph']

        if current_chunk:
            chunks.append({
                'text': ' '.join(current_chunk),
                'token_count': current_tokens,
                'page': current_page,
                'paragraph': current_paragraph
            })

        return chunks

    def _split_large_text(
        self,
        text: str,
        page: Optional[int],
        paragraph: Optional[int]
    ) -> List[Dict]:
        """Split text that is larger than chunk size."""
        chunks = []
        sentences = text.replace('!', '.').replace('?', '.').split('.')

        current_chunk = []
        current_tokens = 0

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            tokens = len(self.tokenizer.encode(sentence))

            if current_tokens + tokens > self.chunk_size and current_chunk:
                chunks.append({
                    'text': '. '.join(current_chunk) + '.',
                    'token_count': current_tokens,
                    'page': page,
                    'paragraph': paragraph
                })
                current_chunk = []
                current_tokens = 0

            current_chunk.append(sentence)
            current_tokens += tokens

        if current_chunk:
            chunks.append({
                'text': '. '.join(current_chunk) + '.',
                'token_count': current_tokens,
                'page': page,
                'paragraph': paragraph
            })

        return chunks

    def _compute_file_hash(self, file_path: str | Path) -> str:
        """Compute SHA256 hash of a file."""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    def delete_document(self, document_id: str) -> None:
        """Delete a document and its chunks."""
        document = Document.query.get(document_id)
        if not document:
            raise ValueError(f"Document {document_id} not found")

        if os.path.exists(document.file_path):
            os.remove(document.file_path)

        db.session.delete(document)
        db.session.commit()

        logger.info(f"Document {document_id} deleted")
