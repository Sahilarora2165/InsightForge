"""API and worker checks for document queueing."""

import io
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import requests
from kombu.exceptions import OperationalError

from app.core.database import db
from app.models import Document, DocumentStatus
from app.services.ingest import IngestService, is_transient_index_error
from app.services.rag import RAGService


def upload(client, headers, data=b"Queued handbook fixture", name="queue.txt"):
    return client.post(
        "/api/documents", headers=headers, data={"file": (io.BytesIO(data), name)}
    )


def test_upload_dispatches_only_after_commit(
    client, auth_headers, db_session, app, dispatch, monkeypatch
):
    index = Mock(side_effect=AssertionError("Flask must not index uploads"))
    monkeypatch.setattr(IngestService, "process_document", index)

    def check(task, *, args, **options):
        with app.app_context():
            committed = db.session.get(Document, args[0])
            assert committed.status == DocumentStatus.PENDING
            assert committed.index_attempt == args[1] == options["task_id"]
            assert Path(committed.file_path).read_bytes() == b"Queued handbook fixture"

    dispatch.side_effect = check
    response = upload(client, auth_headers)
    assert response.status_code == 202
    document = db_session.get(Document, response.json["id"])
    assert document.status == DocumentStatus.PENDING
    assert upload(client, auth_headers).status_code == 202
    dispatch.assert_called_once()
    index.assert_not_called()


def test_broker_failure_is_reported_and_only_new_dispatch_can_run(
    client, auth_headers, db_session, dispatch
):
    dispatch.side_effect = OperationalError("Broker down")
    failed = upload(client, auth_headers)
    assert failed.status_code == 503
    document = db_session.get(Document, failed.json["id"])
    assert document.status == DocumentStatus.FAILED
    assert "Could not queue" in document.error_message
    obsolete = dispatch.call_args.kwargs["args"][1]
    assert document.index_attempt is None
    assert Path(document.file_path).is_file()

    dispatch.side_effect = None
    accepted = upload(client, auth_headers)
    assert accepted.status_code == 202
    assert accepted.json["id"] == document.id
    newest = dispatch.call_args.kwargs["args"][1]
    assert newest != obsolete
    assert (
        IngestService().process_document(document.id, job_id=obsolete).status
        == DocumentStatus.PENDING
    )
    assert document.index_attempt == newest


@pytest.mark.parametrize(
    "data,name",
    [
        (b"", "empty.txt"),
        (b"not a PDF", "broken.pdf"),
        (b"not a ZIP", "broken.docx"),
        (b"\x00\xff", "broken.md"),
        (b"text", "bad.exe"),
    ],
)
def test_malformed_input_never_dispatches(
    client, auth_headers, db_session, dispatch, data, name
):
    assert upload(client, auth_headers, data, name).status_code == 400
    assert db_session.query(Document).count() == 0
    dispatch.assert_not_called()


def test_oversized_file_never_dispatches(
    client, auth_headers, db_session, dispatch, monkeypatch
):
    monkeypatch.setattr("app.services.upload_validation.settings.MAX_UPLOAD_SIZE", 8)
    assert upload(client, auth_headers).status_code == 413
    assert db_session.query(Document).count() == 0
    dispatch.assert_not_called()


@pytest.mark.parametrize("status,expected_calls", [(503, 4), (400, 1)])
def test_worker_retries_only_transient_errors(
    client, app, db_session, auth_headers, dispatch, monkeypatch, status, expected_calls
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from worker import tasks

    monkeypatch.setattr("app.main.create_app", lambda: app)
    http = requests.Response()
    http.status_code = status
    embed = Mock(side_effect=requests.HTTPError(response=http))
    monkeypatch.setattr(RAGService, "embed_texts_batch", embed)

    queued = upload(client, auth_headers)
    doc_id, job_id = dispatch.call_args.kwargs["args"]
    result = tasks.process_document.apply(args=(doc_id, job_id))
    assert queued.status_code == 202
    assert result.failed()
    assert embed.call_count == expected_calls
    db_session.expire_all()
    doc = db_session.get(Document, doc_id)
    assert doc.status == DocumentStatus.FAILED
    assert doc.index_attempt is None


def test_wrapped_chroma_transport_error_is_retryable():
    try:
        try:
            raise httpx.ConnectError("Synthetic vector endpoint outage")
        except httpx.ConnectError:
            raise ValueError("Could not connect to vector storage")
    except ValueError as error:
        assert is_transient_index_error(error)


def test_retry_remains_queued_and_recovers_from_a_rejected_publish(
    client, app, db_session, auth_headers, dispatch, monkeypatch
):
    from celery.exceptions import Reject

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from worker import tasks

    monkeypatch.setattr("app.main.create_app", lambda: app)
    monkeypatch.setattr(
        RAGService,
        "embed_texts_batch",
        Mock(side_effect=requests.Timeout("Temporary outage")),
    )
    assert upload(client, auth_headers).status_code == 202
    doc_id, job_id = dispatch.call_args.kwargs["args"]

    def reject_retry(**kwargs):
        with app.app_context():
            queued = db.session.get(Document, doc_id)
            assert queued.status == DocumentStatus.PENDING
            assert queued.index_attempt == job_id
            assert queued.error_message is None
        raise Reject("Broker went offline")

    monkeypatch.setattr(tasks.process_document, "retry", reject_retry)
    with pytest.raises(Reject):
        tasks.process_document.run(doc_id, job_id)
    db_session.expire_all()
    doc = db_session.get(Document, doc_id)
    assert doc.status == DocumentStatus.FAILED
    assert doc.index_attempt is None
