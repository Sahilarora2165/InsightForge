"""
Tests for document API endpoints.
"""

import io
from pathlib import Path
from unittest.mock import Mock

import fitz
import pytest
from flask.testing import FlaskClient

from app.models import UserRole
from app.services.rag import RAGService


@pytest.fixture
def document_embeddings(monkeypatch: pytest.MonkeyPatch, chroma_client: Mock) -> Mock:
    embed = Mock()
    monkeypatch.setattr(RAGService, "embed_chunks", embed)
    monkeypatch.setattr(
        RAGService, "embed_texts_batch", lambda self, texts: [[1.0, 0.0]] * len(texts)
    )
    monkeypatch.setattr(RAGService, "prune_document_embeddings", Mock())
    return embed


class TestDocumentUpload:
    """Tests for document upload endpoint."""

    def test_upload_pdf(self, client: FlaskClient, auth_headers, document_embeddings):
        """Test uploading a PDF document."""
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Synthetic PDF test passage.")
            data = {"file": (io.BytesIO(pdf.tobytes()), "test.pdf")}
        response = client.post(
            "/api/documents",
            headers=auth_headers,
            data=data,
            content_type="multipart/form-data",
        )
        assert response.status_code == 201
        assert response.json["id"]
        assert response.json["status"] == "processed"
        document_embeddings.assert_called_once()

    def test_upload_txt(self, client: FlaskClient, auth_headers, document_embeddings):
        """Test uploading a text document."""
        data = {
            "file": (io.BytesIO(b"This is test content for the document."), "test.txt")
        }
        response = client.post(
            "/api/documents",
            headers=auth_headers,
            data=data,
            content_type="multipart/form-data",
        )
        assert response.status_code == 201
        assert response.json["status"] == "processed"
        document_embeddings.assert_called_once()

    def test_upload_no_auth(self, client: FlaskClient):
        """Test upload without authentication."""
        data = {"file": (io.BytesIO(b"test content"), "test.txt")}
        response = client.post(
            "/api/documents", data=data, content_type="multipart/form-data"
        )
        assert response.status_code == 401

    def test_upload_unsupported_type(self, client: FlaskClient, auth_headers):
        """Test uploading unsupported file type."""
        data = {"file": (io.BytesIO(b"test content"), "test.exe")}
        response = client.post(
            "/api/documents",
            headers=auth_headers,
            data=data,
            content_type="multipart/form-data",
        )
        assert response.status_code == 400


class TestDocumentList:
    """Tests for document listing endpoint."""

    def test_list_documents(self, client: FlaskClient, auth_headers, test_document):
        """Test listing documents."""
        response = client.get("/api/documents", headers=auth_headers)
        assert response.status_code == 200
        data = response.json
        assert "documents" in data
        assert len(data["documents"]) >= 1

    def test_list_documents_pagination(self, client: FlaskClient, auth_headers):
        """Test document listing pagination."""
        response = client.get("/api/documents?page=1&per_page=10", headers=auth_headers)
        assert response.status_code == 200
        assert "total" in response.json
        assert response.json["page"] == 1
        assert response.json["per_page"] == 10

    def test_list_documents_no_auth(self, client: FlaskClient):
        """Test listing documents without authentication."""
        response = client.get("/api/documents")
        assert response.status_code == 401


class TestDocumentDetail:
    """Tests for document detail endpoint."""

    def test_get_document(self, client: FlaskClient, auth_headers, test_document):
        """Test getting document details."""
        response = client.get(
            f"/api/documents/{test_document.id}", headers=auth_headers
        )
        assert response.status_code == 200
        data = response.json
        assert data["id"] == test_document.id
        assert data["filename"] == test_document.filename
        assert data["status"] == "processed"

    def test_get_nonexistent_document(self, client: FlaskClient, auth_headers):
        """Test getting non-existent document."""
        response = client.get("/api/documents/99999", headers=auth_headers)
        assert response.status_code == 404


class TestDocumentDelete:
    """Tests for document deletion endpoint."""

    def test_delete_document(
        self, client: FlaskClient, auth_headers, test_document, document_embeddings
    ):
        """Test deleting a document."""
        response = client.delete(
            f"/api/documents/{test_document.id}", headers=auth_headers
        )
        assert response.status_code == 200

    def test_delete_nonexistent_document(self, client: FlaskClient, auth_headers):
        """Test deleting non-existent document."""
        response = client.delete("/api/documents/99999", headers=auth_headers)
        assert response.status_code == 404

    def test_delete_document_no_auth(self, client: FlaskClient, test_document):
        """Test deleting document without authentication."""
        response = client.delete(f"/api/documents/{test_document.id}")
        assert response.status_code == 401


class TestDocumentReprocessing:
    def test_reprocess_own_legacy_document(
        self,
        client: FlaskClient,
        auth_headers,
        db_session,
        test_user,
        test_document,
        document_embeddings,
    ):
        test_user.role = UserRole.EDITOR
        db_session.commit()
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Synthetic PDF for reprocessing.")
            Path(test_document.file_path).write_bytes(pdf.tobytes())
        response = client.post(
            f"/api/documents/{test_document.id}/reprocess",
            headers=auth_headers,
        )
        assert response.status_code == 200
        assert response.json["status"] == "processed"
        document_embeddings.assert_called_once()
