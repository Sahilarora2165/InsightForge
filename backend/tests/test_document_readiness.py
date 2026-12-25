"""Verify publication through Flask, the worker and real Chroma storage."""

import io
from pathlib import Path
from unittest.mock import Mock

import chromadb
import pytest

from app.core.config import settings
from app.core.database import db
from app.models import Document, DocumentStatus, UserRole
from app.services.ingest import DocumentProcessingError, IngestService
from app.services.rag import RAGService


@pytest.fixture
def index_store(monkeypatch, tmp_path: Path):
    instance = chromadb.PersistentClient(path=str(tmp_path / "readiness-vector-test"))
    monkeypatch.setattr(
        "app.services.rag.chromadb.HttpClient", Mock(return_value=instance)
    )
    monkeypatch.setattr(RAGService, "embed_text", lambda self, text: [1.0, 0.0])
    monkeypatch.setattr(
        RAGService, "embed_texts_batch", lambda self, texts: [[1.0, 0.0]] * len(texts)
    )
    return RAGService().collection


def test_upload_never_reports_ready_when_vector_write_fails(
    client, auth_headers, index_store, monkeypatch, dispatch
):
    def unavailable(*args, **kwargs):
        raise RuntimeError("Synthetic vector failure")

    monkeypatch.setattr(type(index_store), "add", unavailable)
    monkeypatch.setattr(type(index_store), "upsert", unavailable)
    response = client.post(
        "/api/documents",
        headers=auth_headers,
        data={"file": (io.BytesIO(b"Synthetic readiness evidence."), "readiness.txt")},
    )
    assert response.status_code == 202
    with pytest.raises(DocumentProcessingError):
        IngestService().process_document(
            *dispatch.call_args.kwargs["args"][:1],
            job_id=dispatch.call_args.kwargs["args"][1],
        )
    assert index_store.count() == 0


def test_partial_index_retry_and_changed_content_use_only_the_committed_version(
    app, client, auth_headers, db_session, test_user, index_store, monkeypatch, dispatch
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from worker import tasks

    monkeypatch.setattr("app.main.create_app", lambda: app)
    monkeypatch.setattr("app.services.rag.VECTOR_BATCH_SIZE", 1)
    # Keep extraction real and force multiple deterministic chunks.
    monkeypatch.setattr(settings, "RAG_CHUNK_SIZE", 10)
    monkeypatch.setattr(settings, "RAG_CHUNK_OVERLAP", 0)
    original_upsert = type(index_store).upsert
    attempted_ids: list[str] = []

    def partial_failure(collection, *, ids, **kwargs):
        if not attempted_ids:
            original_upsert(collection, ids=ids, **kwargs)
            attempted_ids.extend(ids)
            document_id = kwargs["metadatas"][0]["document_id"]
            service = RAGService()
            assert collection.count() == 1
            assert not service.dense_search("harbor", document_ids=(document_id,))
            assert not service.sparse_search("harbor", document_ids=(document_id,))
            return
        raise RuntimeError("Synthetic failure after the first vector batch")

    source = (
        b"harbor beacon guide. travel details.\n\n" + b"routine office notes. " * 45
    )
    with monkeypatch.context() as fault:
        fault.setattr(type(index_store), "upsert", partial_failure)
        queued = client.post(
            "/api/documents",
            headers=auth_headers,
            data={"file": (io.BytesIO(source), "readiness.txt")},
        )
        assert queued.status_code == 202
        document_id = queued.json["id"]
        with pytest.raises(DocumentProcessingError):
            IngestService().process_document(
                document_id, job_id=dispatch.call_args.kwargs["args"][1]
            )
    document = db_session.get(Document, document_id)
    assert document.status == DocumentStatus.FAILED
    assert "Retry reprocessing" in document.error_message
    assert document.index_version is None
    assert document.chunks.count() == 0
    assert index_store.count() == 0

    first = tasks.process_document.apply(args=(document_id,)).get()
    assert first["status"] == "processed"
    db_session.expire_all()
    old_version = document.index_version
    old_ids = {row.id for row in document.chunks.all()}
    assert old_version and old_ids.issuperset(attempted_ids)
    assert set(index_store.get()["ids"]) == old_ids

    # Two forced Celery deliveries of the same source must not append chunks or vectors.
    for _ in range(2):
        result = tasks.reprocess_document.apply(args=(document_id,)).get()
        assert result["status"] == "processed"
        db_session.expire_all()
        assert document.index_version == old_version
        assert {row.id for row in document.chunks.all()} == old_ids
        assert set(index_store.get()["ids"]) == old_ids

    test_user.role = UserRole.EDITOR
    db_session.commit()
    Path(document.file_path).write_text(
        "orchard guide.\n\n" + "new routine office notes. " * 55, encoding="utf-8"
    )
    replaced = client.post(
        f"/api/documents/{document_id}/reprocess", headers=auth_headers
    )
    assert replaced.json["status"] == "pending"
    assert (
        tasks.reprocess_document.apply(
            args=tuple(dispatch.call_args.kwargs["args"])
        ).get()["status"]
        == "processed"
    )
    db_session.expire_all()
    current_ids = {row.id for row in document.chunks.all()}
    assert document.index_version != old_version
    assert old_ids.isdisjoint(current_ids)
    assert set(index_store.get()["ids"]) == current_ids

    # A leftover vector from an inactive version must be excluded before top-k ranking.
    index_store.upsert(
        ids=[next(iter(old_ids))],
        embeddings=[[1.0, 0.0]],
        metadatas=[{"document_id": document_id, "index_version": old_version}],
    )
    service = RAGService()
    dense = service.dense_search("orchard", top_k=1, document_ids=(document_id,))
    assert len(dense) == 1 and dense[0].chunk_id in current_ids
    sparse = service.sparse_search("orchard", document_ids=(document_id,))
    assert sparse and {hit.chunk_id for hit in sparse}.issubset(current_ids)
    assert not service.sparse_search("harbor", document_ids=(document_id,))


def test_delete_while_embeddings_are_prepared_prevents_a_late_publish(
    app, db_session, test_document, index_store, monkeypatch
):
    document_id = test_document.id
    source = Path(test_document.file_path)
    source.write_text("Synthetic file removed during processing.", encoding="utf-8")
    test_document.file_type = "txt"
    db_session.commit()

    def delete_before_publish(service, texts):
        with app.app_context():
            assert (
                db.session.get(Document, document_id).status
                == DocumentStatus.PROCESSING
            )
            assert IngestService().delete_document(document_id)
        return [[1.0, 0.0]] * len(texts)

    monkeypatch.setattr(RAGService, "embed_texts_batch", delete_before_publish)
    ingest = IngestService()
    assert ingest.process_document(document_id, force=True) is None
    assert ingest.process_document(document_id) is None
    assert index_store.count() == 0
    assert not source.exists()
    assert not RAGService().dense_search("removed", document_ids=(document_id,))
    assert not RAGService().sparse_search("removed", document_ids=(document_id,))


def test_replacement_commit_failure_preserves_searchable_version(
    db_session, test_document, index_store, monkeypatch, dispatch
):
    from app.services.document_jobs import fail_pending_dispatch, queue_document

    service = IngestService()
    test_document.file_type = "txt"
    path = Path(test_document.file_path)
    path.write_text("Original searchable generation.")
    db_session.commit()
    doc_id = test_document.id
    doc = service.process_document(doc_id, force=True)
    version = doc.index_version
    ids = index_store.get()["ids"]
    queued, failed = queue_document(doc_id, reprocess=True)
    assert not failed and queued.chunk_count == 1
    assert RAGService().dense_search("original", document_ids=[doc_id])
    assert fail_pending_dispatch(doc_id, queued.index_attempt)
    db_session.expire_all()
    assert doc.status == DocumentStatus.PROCESSED
    path.write_text("Different text for a replacement.")
    original_commit = db.session.commit
    calls = 0

    def fail_commit():
        nonlocal calls
        calls += 1
        if calls == 2:
            assert index_store.count() == 2
            raise RuntimeError("SQL commit fault")
        original_commit()

    monkeypatch.setattr(db.session, "commit", fail_commit)
    with pytest.raises(DocumentProcessingError):
        service.process_document(doc_id, force=True)
    db_session.expire_all()
    assert calls == 3
    assert doc.status == DocumentStatus.PROCESSED and doc.index_version == version
    assert index_store.get()["ids"] == ids
    assert (
        RAGService().dense_search("original", document_ids=[doc_id])[0].text
        == "Original searchable generation."
    )
    monkeypatch.setattr(settings, "RAG_CHUNK_SIZE", settings.RAG_CHUNK_SIZE + 1)
    assert not RAGService().dense_search("original", document_ids=[doc_id])
    assert not RAGService().sparse_search("original", document_ids=[doc_id])


def test_silent_short_write_is_not_published(
    db_session, test_document, index_store, monkeypatch
):
    test_document.file_type = "txt"
    Path(test_document.file_path).write_text("Synthetic unpublished text.")
    db_session.commit()
    monkeypatch.setattr(type(index_store), "upsert", lambda *args, **kwargs: None)
    with pytest.raises(DocumentProcessingError):
        IngestService().process_document(test_document.id, force=True)
    assert test_document.status == DocumentStatus.FAILED
    assert test_document.index_version is None
    assert test_document.chunks.count() == index_store.count() == 0
