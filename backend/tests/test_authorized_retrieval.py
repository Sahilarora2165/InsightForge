"""Authorization regressions against real Chroma and SQL-backed BM25."""

import json
from unittest.mock import Mock

import chromadb
import pytest
from flask_jwt_extended import create_access_token

from app.core.database import db
from app.models import (
    ChatSession,
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    QAHistory,
)
from app.services import rag
from tests.test_ask import stream_data as events
from tests.test_ask import streamed_generation

QUESTION = "handbook"
SHARED_TEXT = "handbook contains shared guidance"
PRIVATE_TEXT = "handbook contains private marker"


@pytest.fixture
def indexed_scopes(monkeypatch, tmp_path, db_session, test_user, test_admin):
    local_chroma = chromadb.PersistentClient(path=str(tmp_path / "vector-test"))
    connect = Mock(return_value=local_chroma)
    monkeypatch.setattr(rag.chromadb, "HttpClient", connect)
    model = Mock()
    monkeypatch.setattr(rag.RAGService, "_cross_encoder_loaded", True)
    monkeypatch.setattr(rag.RAGService, "_cross_encoder", model)
    monkeypatch.setattr(rag.RAGService, "embed_text", lambda self, text: [1.0, 0.0])

    shared = Collection(name="Shared collection", created_by=test_admin.id)
    private = Collection(
        name="Personal collection", created_by=test_admin.id, is_default=True
    )
    empty = Collection(
        name="Empty collection", created_by=test_user.id, is_default=True
    )
    db_session.add_all([shared, private, empty])
    db_session.flush()
    membership = CollectionMember(
        collection_id=shared.id, user_id=test_user.id, role=CollectionMemberRole.VIEWER
    )
    db_session.add(membership)
    db_session.commit()

    service = rag.RAGService()

    def index_document(collection_id, owner_id, name, passages, vector):
        from app.models import Chunk, DocumentStatus

        document = Document(
            filename=name,
            original_filename=name,
            file_path=str(tmp_path / name),
            file_type="txt",
            file_size=1,
            status=DocumentStatus.PROCESSED,
            checksum=name,
            index_version=rag.index_fingerprint(service.embed_model) + name,
            collection_id=collection_id,
            uploaded_by=owner_id,
        )
        db_session.add(document)
        db_session.flush()
        chunks = [
            Chunk(
                document_id=document.id,
                text=text,
                chunk_index=index,
                page_number=index + 1,
                token_count=len(text.split()),
            )
            for index, text in enumerate(passages)
        ]
        db_session.add_all(chunks)
        db_session.commit()
        assert document.index_version is not None
        service.embed_chunks(document, chunks, vector, version=document.index_version)
        db_session.commit()
        return document, chunks

    shared_doc, shared_chunks = index_document(
        shared.id,
        test_admin.id,
        "shared.txt",
        [SHARED_TEXT, "orientation day", "conference schedule"],
        [[0.8, 0.6], [0.0, 1.0], [0.0, -1.0]],
    )
    private_doc, private_chunks = index_document(
        private.id,
        test_admin.id,
        "private.txt",
        [PRIVATE_TEXT, "personal meeting", "private calendar"],
        [[1.0, 0.0], [0.0, 1.0], [0.0, -1.0]],
    )
    connect.reset_mock()

    def answer_post(url, **kwargs):
        assert url.endswith("/api/generate")
        excerpts = json.loads(kwargs["json"]["prompt"])["evidence"]
        ids = [
            key
            for key, item in excerpts.items()
            if item["text"] in {SHARED_TEXT, "handbook legacy guidance"}
        ]
        response = Mock()
        response.json.return_value = {
            "response": json.dumps(
                {
                    "status": "answered",
                    "claims": [
                        {
                            "text": "Shared fixture answer."
                            if len(ids) == 1
                            else "Shared handbook guidance.",
                            "evidence_ids": ids,
                        }
                    ],
                }
            )
        }
        response.iter_lines.side_effect = lambda **_: streamed_generation(response)
        return response

    post = Mock(side_effect=answer_post)
    monkeypatch.setattr(rag.requests, "post", post)
    model.predict.side_effect = lambda pairs: [
        4.9 if "handbook" in passage else 0.1 for _, passage in pairs
    ]
    return (
        shared,
        private,
        empty,
        membership,
        shared_doc,
        shared_chunks,
        private_doc,
        private_chunks,
        service,
        post,
        connect,
        model,
        index_document,
    )


def test_retrieval_filters_candidates_before_ranking(indexed_scopes, monkeypatch):
    _, _, _, _, shared, shared_chunks, _, _, service, _, _, _, _ = indexed_scopes
    real_bm25 = rag.BM25Okapi
    corpus = Mock(wraps=real_bm25)
    monkeypatch.setattr(rag, "BM25Okapi", corpus)

    # The private vector is an exact match, so an unscoped top-1 would pick it.
    dense = service.dense_search(QUESTION, top_k=1, document_ids=(shared.id,))
    sparse = service.sparse_search(QUESTION, document_ids=(shared.id,))
    assert [result.chunk_id for result in dense] == [shared_chunks[0].id]
    assert [result.chunk_id for result in sparse] == [shared_chunks[0].id]
    assert sorted(corpus.call_args.args[0]) == sorted(
        chunk.text.lower().split() for chunk in shared_chunks
    )


def test_dense_hydration_preserves_chroma_order_and_score(indexed_scopes, monkeypatch):
    _, _, _, _, shared, shared_chunks, _, private_chunks, service, *_ = indexed_scopes
    first, second, third = shared_chunks
    # SQL hydration must discard obsolete IDs and any row outside the authorized
    # set, while retaining the distances of the rows that survive.
    vector_rows = {
        "ids": [[third.id, "deleted-chunk", private_chunks[0].id, first.id, second.id]],
        "distances": [[0.05, 0.1, 0.2, 0.35, 0.75]],
    }
    monkeypatch.setattr(
        type(service.collection), "query", Mock(return_value=vector_rows)
    )

    results = service.dense_search(QUESTION, document_ids=(shared.id,))

    assert [result.chunk_id for result in results] == [third.id, first.id, second.id]
    assert [result.text for result in results] == [third.text, first.text, second.text]
    assert [result.page_number for result in results] == [3, 1, 2]
    assert [result.score for result in results] == pytest.approx([0.95, 0.65, 0.25])


def test_repeated_question_does_not_reuse_previous_retrieval_scope(indexed_scopes):
    _, _, _, _, shared, _, private, _, service, *_ = indexed_scopes

    def ranked(document):
        candidates = service.hybrid_search(QUESTION, document_ids=(document.id,))
        assert candidates and {item.document_id for item in candidates} == {document.id}
        return service.rerank(QUESTION, candidates)

    first = ranked(shared)
    other = ranked(private)
    repeated = ranked(shared)
    assert first == repeated
    assert first[0].text == SHARED_TEXT
    assert other[0].text == PRIVATE_TEXT


@pytest.mark.parametrize("select_collection", [True, False])
def test_ask_routes_share_authorized_candidates_and_prompt(
    client, auth_headers, indexed_scopes, select_collection
):
    (
        shared,
        private,
        _,
        _,
        shared_doc,
        _,
        private_doc,
        private_chunks,
        _,
        post,
        _,
        model,
        _,
    ) = indexed_scopes
    session_id = "existing-session"
    db.session.add(
        ChatSession(
            id=session_id,
            user_id=shared.members.first().user_id,
            collection_id=shared.id if select_collection else None,
        )
    )
    db.session.add(
        QAHistory(
            user_id=shared.members.first().user_id,
            session_id=session_id,
            collection_id=private.id,
            question="Prior question",
            answer=PRIVATE_TEXT,
            citations=[{"document_id": private_doc.id}],
            context_chunks=[private_chunks[0].id],
            model_name="fixture",
        )
    )
    db.session.commit()
    payload = {"question": QUESTION, "top_k": 1, "session_id": session_id}
    if select_collection:
        payload["collection_id"] = shared.id

    result = client.post("/api/ask", headers=auth_headers, json=payload)
    stream = client.post("/api/ask/stream", headers=auth_headers, json=payload)
    assert result.status_code == stream.status_code == 200
    answer = result.get_json()
    assert answer["answer"] == "Shared fixture answer. [Source 1]"
    assert answer["cached"] is False
    assert [item["document_id"] for item in answer["citations"]] == [shared_doc.id]
    streamed = events(stream)
    assert "event: final" in stream.get_data(as_text=True)
    assert streamed[-1]["answer"] == answer["answer"]
    assert streamed[-1]["citations"] == answer["citations"]
    assert PRIVATE_TEXT not in stream.get_data(as_text=True)
    assert post.call_count == 2
    for call in post.call_args_list:
        prompt = call.kwargs["json"]["prompt"]
        assert SHARED_TEXT in prompt
        assert PRIVATE_TEXT not in prompt
        assert "private.txt" not in prompt
    for call in model.predict.call_args_list:
        assert all(PRIVATE_TEXT not in passage for _, passage in call.args[0])


def test_inaccessible_and_empty_scopes_do_not_contact_retrieval(
    client, auth_headers, indexed_scopes, db_session
):
    shared, private, empty, membership, _, _, _, _, _, post, connect, _, _ = (
        indexed_scopes
    )
    prior = client.post(
        "/api/ask",
        headers=auth_headers,
        json={"question": QUESTION, "collection_id": shared.id},
    )
    assert prior.status_code == 200
    session = prior.get_json()["session_id"]
    assert prior.get_json()["citations"]
    db_session.delete(membership)
    db_session.commit()
    connect.reset_mock()
    post.reset_mock()

    for path in ("/api/ask", "/api/ask/stream"):
        for collection_id in (shared.id, private.id, "missing-collection"):
            response = client.post(
                path,
                headers=auth_headers,
                json={
                    "question": QUESTION,
                    "collection_id": collection_id,
                    "session_id": session,
                },
            )
            assert response.status_code == 404
        for collection_id in (empty.id, None):
            response = client.post(
                path,
                headers=auth_headers,
                json={
                    "question": QUESTION,
                    "collection_id": collection_id,
                },
            )
            assert response.status_code == 200
            if path.endswith("/stream"):
                assert events(response)[-1]["citations"] == []
            else:
                assert response.get_json()["citations"] == []
    connect.assert_not_called()
    post.assert_not_called()


def test_all_documents_includes_only_own_unassigned_documents(
    client, auth_headers, test_user, test_admin, indexed_scopes
):
    _, _, _, _, shared_doc, _, _, _, _, _, _, _, index = indexed_scopes
    legacy, _ = index(
        None, test_user.id, "legacy.txt", ["handbook legacy guidance"], [[1.0, 0.0]]
    )
    index(
        None,
        test_admin.id,
        "other-legacy.txt",
        ["handbook foreign legacy"],
        [[1.0, 0.0]],
    )

    response = client.post(
        "/api/ask", headers=auth_headers, json={"question": QUESTION, "top_k": 5}
    )
    assert response.status_code == 200
    assert {citation["document_id"] for citation in response.json["citations"]} == {
        shared_doc.id,
        legacy.id,
    }


def test_admin_cannot_ask_in_another_users_personal_collection(
    client, indexed_scopes, test_admin
):
    _, _, empty, _, _, _, _, _, _, post, connect, _, _ = indexed_scopes
    token = create_access_token(test_admin.id)
    response = client.post(
        "/api/ask/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": QUESTION, "collection_id": empty.id},
    )
    assert response.status_code == 404
    connect.assert_not_called()
    post.assert_not_called()


@pytest.mark.parametrize("path", ["/api/ask", "/api/ask/stream"])
@pytest.mark.parametrize("change", ["revoke", "replace"])
def test_evidence_is_rechecked_before_delivery(
    client, auth_headers, indexed_scopes, db_session, path, change
):
    shared, _, _, member, document, _, _, _, _, post, *_ = indexed_scopes
    generate = post.side_effect

    def change_access(*args, **kwargs):
        response = generate(*args, **kwargs)
        if change == "revoke":
            db_session.delete(member)
        else:
            document.index_version = "new-version"
        db_session.commit()
        return response

    post.side_effect = change_access
    result = client.post(
        path,
        headers=auth_headers,
        json={"question": QUESTION, "collection_id": shared.id},
    )
    if path.endswith("stream"):
        frames = events(result)
        assert frames[:-1] == [{"stage": "searching"}, {"stage": "generating"}]
        assert frames[-1]["error"] and "event: error" in result.get_data(as_text=True)
    else:
        assert result.status_code == 500 and result.json["request_id"]
    assert "Shared fixture answer" not in result.get_data(as_text=True)
    assert db_session.query(QAHistory).count() == 0
    post.assert_called_once()
