"""Streaming delivery, cancellation and idempotency through the ask routes."""

import json
from uuid import uuid4

import requests

from app.models import QAHistory
from tests.test_ask import ANSWER, QUESTION
from tests.test_ask import ollama_generate as ollama_generate


def frames(response):
    return [
        (kind.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for frame in response.get_data(as_text=True).strip().split("\n\n")
        if frame.startswith("event: ")
        for kind, data in [frame.splitlines()]
    ]


def test_stream_retry_and_json_fallback_return_one_saved_answer(
    client, auth_headers, db_session, ollama_generate
):
    body = {"question": QUESTION, "request_id": str(uuid4())}
    stream = client.post("/api/ask/stream", headers=auth_headers, json=body)
    assert stream.cache_control.no_cache and stream.cache_control.no_store
    assert stream.headers["X-Accel-Buffering"] == "no"
    first = frames(stream)
    assert first[0][0] == "draft"
    kind, final = first[-1]
    assert kind == "final" and final["answer"] == ANSWER
    assert final["citations"]

    replay = client.post("/api/ask/stream", headers=auth_headers, json=body)
    fallback = client.post("/api/ask", headers=auth_headers, json=body)
    assert frames(replay) == [("final", final)]
    assert fallback.get_json() == final
    assert db_session.query(QAHistory).count() == 1
    ollama_generate.assert_called_once()

    conflict = client.post(
        "/api/ask", headers=auth_headers, json={**body, "question": "Another question"}
    )
    assert conflict.status_code == 409


def test_stream_disconnect_closes_upstream_without_saving(
    client, auth_headers, db_session, ollama_generate
):
    response = client.post(
        "/api/ask/stream", headers=auth_headers,
        json={"question": QUESTION, "request_id": str(uuid4())}, buffered=False,
    )
    received = iter(response.response)
    assert next(received).startswith(b":")
    assert next(frame for frame in received if frame.startswith(b"event: ")).startswith(
        b"event: draft\n"
    )
    assert db_session.query(QAHistory).count() == 0
    response.close()

    assert db_session.query(QAHistory).count() == 0
    ollama_generate.return_value.close.assert_called_once()


def test_timeout_after_draft_has_no_final_or_saved_answer(
    client, auth_headers, db_session, ollama_generate
):
    def interrupted(*args, **kwargs):
        text = json.dumps('Draft café: "quoted".', ensure_ascii=False)
        yield json.dumps({
            "response": '{"claims":[{"text":' + text, "done": False,
        }, ensure_ascii=False).encode()
        raise requests.Timeout("private message")

    ollama_generate.return_value.iter_lines.side_effect = interrupted
    response = client.post(
        "/api/ask/stream", headers=auth_headers, json={"question": QUESTION},
    )
    draft, error = frames(response)
    assert draft == ("draft", {"chunk": 'Draft café: "quoted".'})
    assert error[0] == "error" and error[1]["request_id"]
    assert "private message" not in str(error)
    assert db_session.query(QAHistory).count() == 0
    ollama_generate.return_value.close.assert_called_once()


def test_replay_refuses_to_send_a_saved_answer_after_its_source_changes(
    client, auth_headers, db_session, ollama_generate, test_chunk,
):
    body = {"question": QUESTION, "request_id": str(uuid4())}
    saved = client.post("/api/ask", headers=auth_headers, json=body).get_json()
    assert saved["qa_id"]

    test_chunk.text = "The vacation policy has changed."
    db_session.commit()
    response = client.post("/api/ask/stream", headers=auth_headers, json=body)
    [(kind, error)] = frames(response)
    assert kind == "error" and error["status"] == 409
    assert saved["answer"] not in response.get_data(as_text=True)
    assert db_session.query(QAHistory).count() == 1
    ollama_generate.assert_called_once()
