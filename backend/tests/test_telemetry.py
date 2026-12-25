"""Ask traces correlate outcomes and never include the content being answered."""

import json
import logging
from unittest.mock import Mock

import pytest
import requests

from tests.test_ask import ANSWER, QUESTION, generated
from tests.test_ask import ollama_generate as ollama_generate


@pytest.mark.parametrize(
    ("outcome", "expected_status"), [("ok", 200), ("refused", 200), ("timeout", 500)]
)
def test_correlated_metadata(client, auth_headers, ollama_generate, caplog, outcome, expected_status):
    caplog.set_level(logging.INFO, logger="app.core.telemetry")
    if outcome == "timeout":
        ollama_generate.side_effect = requests.Timeout(f"Error containing {QUESTION}")
    else:
        claims = [("Employees can carry over five days.", ["E1"])] if outcome == "ok" else []
        ollama_generate.return_value.json.return_value = {
            **generated(*claims),
            "prompt_eval_count": 56,
            "eval_count": 18,
        }
    response = client.post(
        "/api/ask", headers=auth_headers, json={"question": QUESTION, "top_k": 1}
    )

    assert response.status_code == expected_status
    correlation_id = response.headers["X-Request-ID"]
    events = {
        event["stage"]: event
        for record in caplog.records if record.name == "app.core.telemetry"
        for event in [json.loads(record.getMessage())]
    }
    assert events["ask"]["outcome"] == outcome
    assert events["cache_lookup"]["outcome"] == "skipped"
    for event in events.values():
        assert event["request_id"] == correlation_id
        assert event["duration_ms"] >= 0
    if outcome == "timeout":
        assert response.json["request_id"] == correlation_id
        assert events["llm"]["outcome"] == "timeout"
    else:
        assert events["llm"]["prompt_tokens"] == 56
        assert events["llm"]["completion_tokens"] == 18
    for sensitive in (QUESTION, ANSWER, auth_headers["Authorization"].split()[1]):
        assert sensitive not in caplog.text


def test_optional_export_failure_keeps_local_timing(client, auth_headers, monkeypatch, caplog):
    from pydantic import SecretStr

    from app.core import telemetry

    caplog.set_level(logging.INFO, logger="app.core.telemetry")
    initialize = Mock(side_effect=OSError("export detail should stay private"))
    monkeypatch.setattr(telemetry, "_langfuse", initialize)
    monkeypatch.setattr(telemetry.settings, "LANGFUSE_PUBLIC_KEY", "public-test-key")
    monkeypatch.setattr(telemetry.settings, "LANGFUSE_SECRET_KEY", SecretStr("secret-test-key"))
    monkeypatch.setattr(telemetry.settings, "LANGFUSE_ENABLED", False)

    assert client.post("/api/ask", headers=auth_headers, json={"question": QUESTION}).status_code == 200
    initialize.assert_not_called()
    monkeypatch.setattr(telemetry.settings, "LANGFUSE_ENABLED", True)

    response = client.post("/api/ask", headers=auth_headers, json={"question": QUESTION})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] in caplog.text
    initialize.assert_called()
    for sensitive in ("secret-test-key", "public-test-key", "export detail"):
        assert sensitive not in caplog.text


def test_stream_error_reuses_request_id(client, auth_headers, ollama_generate, caplog):
    caplog.set_level(logging.INFO, logger="app.core.telemetry")
    ollama_generate.side_effect = requests.Timeout("private upstream failure")

    response = client.post(
        "/api/ask/stream", headers=auth_headers, json={"question": QUESTION}
    )
    error_event = json.loads(response.get_data(as_text=True).removeprefix("data: "))

    assert error_event["request_id"] == response.headers["X-Request-ID"]
    assert error_event["is_complete"] is True
    assert "private upstream failure" not in caplog.text
