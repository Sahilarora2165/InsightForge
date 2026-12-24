"""Isolated fixtures for the Flask API and service tests."""

from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import db
from app.core.security import hash_password
from app.main import create_app
from app.models import Chunk, Document, DocumentStatus, User, UserRole
from app.services import rag


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Flask]:
    monkeypatch.setattr(settings, "DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setattr(
        settings, "SECRET_KEY", "flask-test-fixture-key-for-local-tests"
    )
    monkeypatch.setattr(
        settings, "JWT_SECRET_KEY", "jwt-test-fixture-key-for-local-tests"
    )
    monkeypatch.setattr(settings, "UPLOAD_PATH", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "CHROMA_PATH", str(tmp_path / "chroma"))

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.create_all()
    yield app
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def db_session(app: Flask) -> Iterator[Session]:
    with app.app_context():
        yield db.session


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def create_user(db_session: Session, email: str, role: UserRole) -> User:
    user = User(
        email=email,
        hashed_password=hash_password("testpassword123"),
        name="Test User",
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    return user


@pytest.fixture
def test_user(db_session: Session) -> User:
    return create_user(db_session, "test@example.com", UserRole.VIEWER)


@pytest.fixture
def test_admin(db_session: Session) -> User:
    return create_user(db_session, "admin@example.com", UserRole.ADMIN)


def login_headers(client: FlaskClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "testpassword123"},
    )
    assert response.status_code == 200, response.get_json()
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


@pytest.fixture
def auth_headers(client: FlaskClient, test_user: User) -> dict[str, str]:
    return login_headers(client, test_user.email)


@pytest.fixture
def admin_auth_headers(client: FlaskClient, test_admin: User) -> dict[str, str]:
    return login_headers(client, test_admin.email)


@pytest.fixture
def test_document(db_session: Session, test_user: User, tmp_path: Path) -> Document:
    document = Document(
        filename="test_document.pdf",
        original_filename="test_document.pdf",
        file_path=str(tmp_path / "test_document.pdf"),
        file_size=1024,
        file_type="pdf",
        checksum="a" * 64,
        status=DocumentStatus.PROCESSED,
        uploaded_by=test_user.id,
        chunk_count=1,
    )
    db_session.add(document)
    db_session.commit()
    return document


@pytest.fixture
def test_chunk(db_session: Session, test_document: Document) -> Chunk:
    chunk = Chunk(
        document_id=test_document.id,
        text="Employees can carry over five vacation days.",
        page_number=2,
        chunk_index=0,
        token_count=9,
    )
    db_session.add(chunk)
    db_session.commit()
    return chunk


@pytest.fixture
def chroma_client(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    monkeypatch.setattr(rag.chromadb, "HttpClient", Mock(return_value=client))
    return client


@pytest.fixture
def dispatch(monkeypatch):
    send = Mock()
    monkeypatch.setattr("app.services.document_jobs.celery_app.send_task", send)
    return send
