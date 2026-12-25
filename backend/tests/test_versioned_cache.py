"""Task 13 regression: a warm JSON ask must avoid retrieval and generation."""

import json
import logging
import os
import subprocess
import sys
import time
from uuid import uuid4

import pytest
import redis

from app.core.config import settings
from app.core.database import db
from app.main import create_app
from app.models import (
    ChatSession,
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    DocumentStatus,
    UserRole,
)
from app.services.cache import AnswerCache
from app.services.rag import RAGService
from tests import test_ask
from tests.conftest import create_user, login_headers
from tests.test_ask import ANSWER, QUESTION

generation = test_ask.ollama_generate


@pytest.fixture
def app(monkeypatch, tmp_path):
    """File-backed isolated SQL so the second interpreter can recheck access."""
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite:///{tmp_path / 'cache.db'}")
    monkeypatch.setattr(settings, "SECRET_KEY", uuid4().hex)
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", uuid4().hex)
    monkeypatch.setattr(settings, "UPLOAD_PATH", str(tmp_path / "uploads"))
    application = create_app()
    application.config["TESTING"] = True
    with application.app_context():
        db.create_all()
    yield application
    with application.app_context():
        db.engine.dispose()


@pytest.fixture
def cache_redis(monkeypatch):
    url = os.environ.get("REDIS_URL")
    if not url:
        pytest.skip("Set REDIS_URL to an isolated Redis service")
    client = redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3)
    client.ping()
    monkeypatch.setattr(settings, "ANSWER_CACHE_ENABLED", True)
    monkeypatch.setattr(settings, "REDIS_URL", url)
    yield client
    client.close()


def test_exact_hit_persists_new_history(client, auth_headers, generation, cache_redis, caplog):
    body = {"question": QUESTION, "top_k": 1}
    caplog.set_level(logging.INFO, logger="app.core.telemetry")
    cold_response = client.post("/api/ask", headers=auth_headers, json=body)
    warm_response = client.post("/api/ask", headers=auth_headers, json=body)
    cold = cold_response.json
    warm = warm_response.json
    assert cold["answer"] == warm["answer"] == ANSWER
    assert cold["citations"] == warm["citations"]
    assert cold["cached"] is False
    assert warm["cached"] is True
    assert cold["qa_id"] != warm["qa_id"]
    assert cold["session_id"] != warm["session_id"]
    assert generation.call_count == 1

    events = [
        json.loads(record.getMessage())
        for record in caplog.records if record.name == "app.core.telemetry"
    ]
    cold_id = cold_response.headers["X-Request-ID"]
    warm_id = warm_response.headers["X-Request-ID"]
    assert cold_id != warm_id
    assert {
        event["outcome"]
        for event in events
        if event["stage"] == "cache_lookup" and event["request_id"] == cold_id
    } == {"miss"}
    warm_stages = {
        event["stage"]: event["outcome"] for event in events if event["request_id"] == warm_id
    }
    assert warm_stages == {"cache_lookup": "hit", "ask": "ok"}


def ask(client, headers, **overrides):
    response = client.post(
        "/api/ask",
        headers=headers,
        json={
            "question": QUESTION,
            "top_k": 1,
            **overrides,
        },
    )
    assert response.status_code == 200, response.json
    return response.json


def key_for(user, document):
    session = ChatSession(user_id=user.id, collection_id=None)
    return RAGService()._answer_cache_key(QUESTION, session, [document.id], 1, 0.7)


def test_process_hit_and_latency(client, auth_headers, generation, cache_redis):
    # A fixed simulated inference cost isolates cache savings; not a live-model benchmark.
    original = generation.return_value

    def delayed(*args, **kwargs):
        time.sleep(0.08)
        return original

    generation.side_effect = delayed
    cold = ask(client, auth_headers)
    warm = ask(client, auth_headers)
    assert warm["cached"] and warm["latency_ms"] < cold["latency_ms"]
    print(
        f"cold={cold['latency_ms']} ms warm={warm['latency_ms']} ms (80 ms simulated inference)"
    )
    env = dict(
        os.environ,
        DATABASE_URL=settings.DATABASE_URL,
        SECRET_KEY=settings.SECRET_KEY,
        JWT_SECRET_KEY=settings.JWT_SECRET_KEY,
        ANSWER_CACHE_ENABLED="true",
        REDIS_URL=settings.REDIS_URL,
    )
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json, sys
from unittest.mock import Mock
from app.main import create_app
from app.services.rag import RAGService
RAGService.prepare_answer = Mock(side_effect=AssertionError("cache miss in second process"))
data = json.load(sys.stdin)
response = create_app().test_client().post("/api/ask", headers=data["headers"], json=data["body"])
print(json.dumps({"status": response.status_code, "data": response.json}))
""",
        ],
        input=json.dumps(
            {"headers": auth_headers, "body": {"question": QUESTION, "top_k": 1}}
        ),
        text=True,
        capture_output=True,
        env=env,
        timeout=90,
        check=True,
    )
    result = json.loads(process.stdout.strip().splitlines()[-1])
    assert result["status"] == 200, process.stderr
    assert result["data"]["cached"]
    assert result["data"]["citations"] == cold["citations"]
    assert result["data"]["qa_id"] != warm["qa_id"]
    assert generation.call_count == 1


def test_misses_for_settings_history_and_document_edit(
    client,
    auth_headers,
    generation,
    cache_redis,
    monkeypatch,
    test_document,
    db_session,
):
    first = ask(client, auth_headers)
    assert ask(client, auth_headers)["cached"]
    assert not ask(client, auth_headers, session_id=first["session_id"])["cached"]
    assert not ask(client, auth_headers, alpha=0.3)["cached"]
    assert not ask(client, auth_headers, question=QUESTION + " Please answer.")[
        "cached"
    ]
    monkeypatch.setattr(settings, "OLLAMA_MODEL", "different-test-model")
    assert not ask(client, auth_headers)["cached"]
    monkeypatch.setattr(settings, "RAG_RERANKER_MIN_LOGIT", 3.6)
    assert not ask(client, auth_headers)["cached"]
    assert ask(client, auth_headers)["cached"]
    test_document.checksum = "b" * 64
    db_session.commit()
    assert not ask(client, auth_headers)["cached"]
    assert ask(client, auth_headers)["cached"]
    # A replacement index generation must miss, even with unchanged source text.
    from dataclasses import replace

    test_document.index_version = "replacement-version"
    db_session.commit()
    RAGService.dense_search.return_value = [
        replace(row, index_version=test_document.index_version)
        for row in RAGService.dense_search.return_value
    ]
    assert not ask(client, auth_headers)["cached"]
    db_session.delete(test_document)
    db_session.commit()
    assert not ask(client, auth_headers)["cached"]


def test_membership_revocation_and_user_isolation(
    client,
    auth_headers,
    generation,
    cache_redis,
    test_user,
    test_document,
    db_session,
):
    collection = Collection(name="Shared cache fixture", created_by=test_user.id)
    db_session.add(collection)
    db_session.flush()
    owner = CollectionMember(
        collection_id=collection.id,
        user_id=test_user.id,
        role=CollectionMemberRole.OWNER,
    )
    viewer = create_user(db_session, "viewer@example.com", UserRole.VIEWER)
    membership = CollectionMember(
        collection_id=collection.id, user_id=viewer.id, role=CollectionMemberRole.VIEWER
    )
    test_document.collection_id = collection.id
    db_session.add_all([owner, membership])
    db_session.commit()
    viewer_headers = login_headers(client, viewer.email)
    assert not ask(client, auth_headers, collection_id=collection.id)["cached"]
    assert not ask(client, viewer_headers, collection_id=collection.id)["cached"]
    assert ask(client, viewer_headers, collection_id=collection.id)["cached"]
    assert not ask(client, viewer_headers)["cached"]  # All Documents scope is distinct.
    assert ask(client, viewer_headers)["cached"]
    path = f"/api/collections/{collection.id}/members"
    assert (
        client.delete(f"{path}/{membership.id}", headers=auth_headers).status_code
        == 200
    )
    revoked = client.post(
        "/api/ask",
        headers=viewer_headers,
        json={
            "question": QUESTION,
            "collection_id": collection.id,
        },
    )
    assert revoked.status_code == 404
    assert not ask(client, viewer_headers)["cached"]
    assert (
        client.post(
            path,
            headers=auth_headers,
            json={
                "user_id": viewer.id,
                "role": "viewer",
            },
        ).status_code
        == 201
    )
    assert not ask(client, viewer_headers, collection_id=collection.id)["cached"]
    assert not ask(client, viewer_headers)["cached"]
    assert not ask(client, auth_headers, collection_id=collection.id)["cached"]


def test_corrupt_and_unavailable_redis_fall_back(
    client,
    auth_headers,
    generation,
    cache_redis,
    test_user,
    test_document,
    monkeypatch,
):
    assert not ask(client, auth_headers)["cached"]
    key = key_for(test_user, test_document)
    assert key and cache_redis.exists(key)
    assert 0 < cache_redis.ttl(key) <= settings.ANSWER_CACHE_TTL_SECONDS
    cache_redis.set(key, b"not json", ex=60)
    assert not ask(client, auth_headers)["cached"]
    assert ask(client, auth_headers)["cached"]
    cache_redis.set(key, b"x" * (settings.ANSWER_CACHE_MAX_BYTES + 1), ex=60)
    assert not ask(client, auth_headers)["cached"]
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    assert not ask(client, auth_headers)["cached"]
    assert generation.call_count == 4


def test_disabled_and_refusal_not_cached(
    client, auth_headers, generation, cache_redis, monkeypatch
):
    monkeypatch.setattr(settings, "ANSWER_CACHE_ENABLED", False)
    assert not ask(client, auth_headers)["cached"]
    assert not ask(client, auth_headers)["cached"]
    monkeypatch.setattr(settings, "ANSWER_CACHE_ENABLED", True)
    generation.return_value.json.return_value = {
        "response": '{"status":"insufficient_evidence","claims":[]}'
    }
    assert not ask(client, auth_headers)["citations"]
    assert not ask(client, auth_headers)["cached"]


def test_payload_limit(cache_redis, monkeypatch):
    monkeypatch.setattr(settings, "ANSWER_CACHE_MAX_BYTES", 1024)
    cache = AnswerCache()
    key = cache.key("user", None, "version", "question", {})
    cache.put(key, {"answer": "x" * 2000})
    assert not cache_redis.exists(key)
    cache.close()


def test_ttl_expiry(cache_redis, monkeypatch):
    monkeypatch.setattr(settings, "ANSWER_CACHE_TTL_SECONDS", 1)
    cache = AnswerCache()
    key = cache.key("user", None, "version", "expiry", {})
    cache.put(key, {"answer": "answer"})
    assert cache.get(key) == {"answer": "answer"}
    time.sleep(1.1)
    assert cache.get(key) is None
    cache.close()


def test_new_document_invalidates_all_documents(
    client, auth_headers, generation, cache_redis, test_document, db_session
):
    assert not ask(client, auth_headers)["cached"]
    assert ask(client, auth_headers)["cached"]
    new = Document(
        filename="new.txt",
        original_filename="new.txt",
        file_path="new.txt",
        file_type="txt",
        file_size=4,
        checksum="c" * 64,
        status=DocumentStatus.PENDING,
        uploaded_by=test_document.uploaded_by,
    )
    db_session.add(new)
    db_session.commit()
    assert not ask(client, auth_headers)["cached"]
    assert ask(client, auth_headers)["cached"]
