"""Conversation authorization through the public routes."""

import json
from unittest.mock import Mock

import pytest
from flask_jwt_extended import create_access_token

from app.models import (
    Chunk,
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    DocumentStatus,
    QAHistory,
)
from app.services import rag
from tests.test_ask import streamed_generation


@pytest.fixture
def scoped_chats(db_session, test_user, test_admin, monkeypatch):
    shared = Collection(name="Shared scope", created_by=test_admin.id)
    personal = Collection(
        name="Personal scope", created_by=test_user.id, is_default=True
    )
    db_session.add_all([shared, personal])
    db_session.flush()
    membership = CollectionMember(
        collection_id=shared.id, user_id=test_user.id, role=CollectionMemberRole.VIEWER
    )
    db_session.add(membership)

    def source(name, scope, owner_id):
        document = Document(
            filename=f"{name}.txt",
            original_filename=f"{name}.txt",
            file_path=f"{name}.txt",
            file_type="txt",
            file_size=1,
            checksum=name,
            uploaded_by=owner_id,
            collection_id=scope.id,
            status=DocumentStatus.PROCESSED,
            index_version="v1",
        )
        db_session.add(document)
        db_session.flush()
        chunk = Chunk(
            document_id=document.id,
            text=f"{name} fixture evidence",
            chunk_index=0,
            token_count=3,
        )
        db_session.add(chunk)
        db_session.flush()
        return document, chunk

    sources = {
        "alpha": source("alpha", shared, test_admin.id),
        "beta": source("beta", personal, test_user.id),
    }
    db_session.commit()

    def dense_search(self, question, top_k=20, *, document_ids):
        name = "alpha" if question.startswith("alpha") else "beta"
        document, chunk = sources[name]
        if document.id not in document_ids:
            return []
        return [
            rag.SearchResult(
                chunk_id=chunk.id,
                index_version=document.index_version,
                document_id=document.id,
                document_name=document.original_filename,
                text=chunk.text,
                page_number=None,
                paragraph_number=None,
                score=1.0,
            )
        ]

    monkeypatch.setattr(rag.RAGService, "dense_search", dense_search)
    monkeypatch.setattr(rag.RAGService, "sparse_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(rag.RAGService, "_cross_encoder_loaded", True)
    model = Mock()
    model.predict.return_value = [4.95]
    monkeypatch.setattr(rag.RAGService, "_cross_encoder", model)

    def answer_model(url, **kwargs):
        response = Mock()
        response.json.return_value = {
            "response": json.dumps(
                {
                    "status": "answered",
                    "claims": [{"text": "Fixture answer", "evidence_ids": ["E1"]}],
                }
            )
        }
        response.iter_lines.side_effect = lambda **_: streamed_generation(response)
        return response

    post = Mock(side_effect=answer_model)
    monkeypatch.setattr(rag.requests, "post", post)
    other = {"Authorization": f"Bearer {create_access_token(test_admin.id)}"}
    return shared, personal, membership, sources, post, other


def ask(client, headers, question, **scope):
    answer = client.post(
        "/api/ask", headers=headers, json={"question": question, **scope}
    )
    assert answer.status_code == 200, answer.get_json()
    assert answer.json["qa_id"]
    return answer.json


def test_session_is_bound_to_owner_and_collection(client, auth_headers, scoped_chats):
    shared, personal, _, sources, post, other = scoped_chats
    original = ask(client, auth_headers, "alpha initial", collection_id=shared.id)
    session_id = original["session_id"]
    post.reset_mock()
    for path in ("/api/ask", "/api/ask/stream"):
        response = client.post(
            path,
            headers=auth_headers,
            json={
                "question": "beta wrong scope",
                "session_id": session_id,
                "collection_id": personal.id,
            },
        )
        assert response.status_code == 409
        response = client.post(
            path,
            headers=other,
            json={"question": "alpha foreign session", "session_id": session_id},
        )
        assert response.status_code == 404
    post.assert_not_called()
    follow_up = ask(client, auth_headers, "alpha follow-up", session_id=session_id)
    assert follow_up["collection_id"] == shared.id
    prompt = post.call_args.kwargs["json"]["prompt"]
    assert "alpha initial" in prompt
    assert "Fixture answer [Source 1]" in prompt
    assert "beta fixture evidence" not in prompt
    history = client.get(f"/api/history?session_id={session_id}", headers=auth_headers)
    assert history.json["collection_id"] == shared.id
    assert [message["id"] for message in history.json["messages"]] == [
        original["qa_id"],
        follow_up["qa_id"],
    ]
    assert (
        client.get(f"/api/history?session_id={session_id}", headers=other).status_code
        == 404
    )
    assert client.get("/api/sessions", headers=other).json["sessions"] == []
    assert (
        client.get("/api/sessions", headers=auth_headers).json["sessions"][0][
            "collection_id"
        ]
        == shared.id
    )
    stream = client.post(
        "/api/ask/stream",
        headers=auth_headers,
        json={"question": "alpha stream", "session_id": session_id},
    )
    assert stream.status_code == 200
    assert sources["alpha"][0].id in stream.get_data(as_text=True)
    assert "alpha initial" in post.call_args.kwargs["json"]["prompt"]


@pytest.mark.parametrize("remove_source", ["revoke", "delete"])
def test_revoked_evidence_disappears_even_from_later_answers(
    client, auth_headers, scoped_chats, db_session, remove_source
):
    _, _, membership, sources, post, other = scoped_chats
    initial = ask(client, auth_headers, "alpha initial")
    follow_up = ask(
        client, auth_headers, "beta follow-up", session_id=initial["session_id"]
    )
    assert "alpha initial" in post.call_args.kwargs["json"]["prompt"]
    assert [citation["document_id"] for citation in follow_up["citations"]] == [
        sources["beta"][0].id
    ]

    feedback_id = follow_up["qa_id"]
    feedback = {
        "qa_id": feedback_id,
        "thumb": "up",
        "comment": "Visible while both sources are allowed",
    }
    assert (
        client.post("/api/feedback", headers=auth_headers, json=feedback).status_code
        == 200
    )
    assert client.get(f"/api/feedback/{feedback_id}", headers=other).status_code == 404
    if remove_source == "revoke":
        db_session.delete(membership)
    else:
        db_session.delete(sources["alpha"][0])
    db_session.commit()

    session_id = initial["session_id"]
    export = client.get(
        f"/api/history?session_id={session_id}&limit=100", headers=auth_headers
    )
    assert export.json["messages"] == []
    assert client.get("/api/history", headers=auth_headers).json["messages"] == []
    assert client.get("/api/sessions", headers=auth_headers).json["sessions"] == []
    assert (
        client.post("/api/feedback", headers=auth_headers, json=feedback).status_code
        == 404
    )
    for method in ("GET", "DELETE"):
        assert (
            client.open(
                f"/api/feedback/{feedback_id}", method=method, headers=auth_headers
            ).status_code
            == 404
        )
    saved = db_session.get(QAHistory, feedback_id)
    assert saved.feedback_comment == feedback["comment"]

    after = ask(
        client, auth_headers, "beta after permission change", session_id=session_id
    )
    prompt = post.call_args.kwargs["json"]["prompt"]
    assert "alpha" not in prompt
    assert "beta follow-up" not in prompt
    assert [
        item["id"]
        for item in client.get(
            f"/api/history?session_id={session_id}", headers=auth_headers
        ).json["messages"]
    ] == [after["qa_id"]]


def test_legacy_answers_are_stored_but_hidden(
    client, auth_headers, scoped_chats, test_user, db_session
):
    shared, _, _, sources, _, _ = scoped_chats
    document, chunk = sources["alpha"]
    legacy = QAHistory(
        user_id=test_user.id,
        session_id="legacy-id",
        collection_id=shared.id,
        question="legacy question",
        answer="legacy answer",
        model_name="fixture",
        citations=[{"document_id": document.id}],
        context_chunks=[chunk.id],
    )
    db_session.add(legacy)
    db_session.commit()
    assert client.get("/api/history", headers=auth_headers).json["messages"] == []
    assert client.get("/api/sessions", headers=auth_headers).json["sessions"] == []
    assert (
        client.get(f"/api/feedback/{legacy.id}", headers=auth_headers).status_code
        == 404
    )
    assert (
        client.get(
            "/api/history?session_id=legacy-id", headers=auth_headers
        ).status_code
        == 404
    )
    assert db_session.get(QAHistory, legacy.id).answer == "legacy answer"


def test_deleted_collection_does_not_turn_into_all_documents(
    client, auth_headers, scoped_chats, db_session
):
    shared, _, _, _, post, _ = scoped_chats
    answer = ask(client, auth_headers, "alpha initial", collection_id=shared.id)
    session_id = answer["session_id"]
    post.reset_mock()
    db_session.delete(shared)
    db_session.commit()
    assert (
        client.get(
            f"/api/history?session_id={session_id}", headers=auth_headers
        ).status_code
        == 404
    )
    assert client.get("/api/sessions", headers=auth_headers).json["sessions"] == []
    assert (
        client.post(
            "/api/ask",
            headers=auth_headers,
            json={"question": "beta follow-up", "session_id": session_id},
        ).status_code
        == 404
    )
    post.assert_not_called()


def test_admin_feedback_cannot_show_another_users_answers(
    client, auth_headers, scoped_chats, db_session, test_admin
):
    shared, _, _, _, _, admin = scoped_chats
    db_session.add(
        CollectionMember(
            collection_id=shared.id,
            user_id=test_admin.id,
            role=CollectionMemberRole.OWNER,
        )
    )
    db_session.commit()
    owner_answer = ask(client, admin, "alpha admin question", collection_id=shared.id)
    viewer_answer = ask(
        client, auth_headers, "alpha viewer question", collection_id=shared.id
    )
    for response, headers in ((owner_answer, admin), (viewer_answer, auth_headers)):
        feedback = client.post(
            "/api/feedback",
            headers=headers,
            json={"qa_id": response["qa_id"], "thumb": "up"},
        )
        assert feedback.status_code == 200
    feedback = client.get("/api/admin/feedback", headers=admin)
    assert feedback.status_code == 200
    assert [entry["qa_id"] for entry in feedback.json["feedback"]] == [
        owner_answer["qa_id"]
    ]


@pytest.mark.parametrize("change", ["revoked", "reindexed", "edited"])
@pytest.mark.parametrize("path", ["/api/ask", "/api/ask/stream"])
def test_scope_and_span_are_rechecked_after_generation(
    client, auth_headers, scoped_chats, db_session, change, path
):
    shared, _, membership, sources, post, _ = scoped_chats
    document, chunk = sources["alpha"]
    answer_model = post.side_effect
    collection_id = shared.id

    def mutate(*args, **kwargs):
        if change == "revoked":
            db_session.delete(membership)
        elif change == "reindexed":
            document.index_version = "v2"
        else:
            chunk.text = "Updated evidence"
        db_session.commit()
        return answer_model(*args, **kwargs)

    post.side_effect = mutate
    response = client.post(
        path,
        headers=auth_headers,
        json={"question": "alpha initial", "collection_id": collection_id},
    )
    text = response.get_data(as_text=True)
    assert post.call_count == 1
    assert "Fixture answer" not in text
    assert "Source 1" not in text
