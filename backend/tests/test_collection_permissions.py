"""Verify collection permissions through the Flask routes."""

import io
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask_jwt_extended import create_access_token

from app.core.config import settings
from app.models import (
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    QAHistory,
    User,
    UserRole,
)

FILE_BODY = b"Shared fixture document."


@pytest.fixture
def access_data(db_session, test_document, test_user):
    users = {"owner": test_user}
    for name in ("editor", "viewer", "outsider", "revoked", "admin", "invitee"):
        users[name] = User(
            name=name,
            email=f"{name}@example.com",
            role=UserRole.ADMIN if name == "admin" else UserRole.EDITOR,
            hashed_password=test_user.hashed_password,
        )
    db_session.add_all(users.values())
    test_user.role = UserRole.EDITOR
    collection = Collection(name="Shared", created_by=test_user.id)
    private = Collection(name="Personal", created_by=test_user.id, is_default=True)
    db_session.add_all([collection, private])
    db_session.flush()
    members = {}
    for name, role in (
        ("owner", CollectionMemberRole.OWNER),
        ("editor", CollectionMemberRole.EDITOR),
        ("viewer", CollectionMemberRole.VIEWER),
        ("revoked", CollectionMemberRole.EDITOR),
    ):
        members[name] = CollectionMember(
            collection_id=collection.id, user_id=users[name].id, role=role
        )
        db_session.add(members[name])
    # An old grant must not make a personal collection public.
    db_session.add(
        CollectionMember(
            collection_id=private.id,
            user_id=users["editor"].id,
            role=CollectionMemberRole.EDITOR,
        )
    )
    test_document.collection_id = collection.id
    test_document.uploaded_by = users["revoked"].id
    test_document.file_type = "txt"
    Path(test_document.file_path).write_bytes(FILE_BODY)
    db_session.commit()
    headers = {
        name: {"Authorization": f"Bearer {create_access_token(user.id)}"}
        for name, user in users.items()
    }
    return users, collection, private, members, headers


@pytest.fixture
def vector_writes(monkeypatch):
    rag = Mock()
    rag.embed_model = "fixture"
    rag.embed_texts_batch.side_effect = lambda texts: [[1.0, 0.0]] * len(texts)
    monkeypatch.setattr("app.services.ingest.RAGService", lambda: rag)
    return rag


@pytest.mark.parametrize(
    "role,can_read,can_write,can_manage",
    [
        ("owner", True, True, True),
        ("editor", True, True, False),
        ("viewer", True, False, False),
        ("outsider", False, False, False),
        ("revoked", False, False, False),
        ("admin", False, False, False),
    ],
)
def test_collection_permission_matrix(
    client,
    db_session,
    access_data,
    test_document,
    vector_writes,
    dispatch,
    role,
    can_read,
    can_write,
    can_manage,
):
    users, collection, _, members, headers = access_data
    base = f"/api/collections/{collection.id}"
    doc = f"/api/documents/{test_document.id}"
    actor = headers[role]
    file_path = Path(test_document.file_path)
    if role == "revoked":
        before = client.get(f"{doc}/download", headers=actor)
        assert before.status_code == 200
        revoke = client.delete(
            f"{base}/members/{members['revoked'].id}", headers=headers["owner"]
        )
        assert revoke.status_code == 200

    listing = client.get("/api/documents", headers=actor).get_json()
    rows = {row["id"]: row for row in listing["documents"]}
    assert (test_document.id in rows) is can_read
    if can_read:
        assert rows[test_document.id]["can_reprocess"] is can_write
    collections = client.get("/api/collections", headers=actor).get_json()
    assert (
        collection.id in {row["id"] for row in collections["collections"]}
    ) is can_read
    for path in (
        doc,
        f"{doc}/download",
        base,
        f"{base}/members",
        f"{base}/documents",
        f"/api/documents?collection_id={collection.id}",
    ):
        response = client.get(path, headers=actor)
        assert response.status_code == (200 if can_read else 404), path
        if path == doc and can_read:
            assert response.get_json()["can_reprocess"] is can_write
            assert response.cache_control.no_store
        if path.endswith("/download") and can_read:
            assert response.data == FILE_BODY

    upload_dir = Path(settings.UPLOAD_PATH)
    files_before = set(upload_dir.iterdir())
    docs_before = db_session.query(Document).count()
    response = client.post(
        "/api/documents",
        headers=actor,
        data={
            "collection_id": collection.id,
            "file": (io.BytesIO(b"New file"), "new.txt"),
        },
    )
    assert response.status_code == (202 if can_write else 404)
    if can_write:
        receipt = response.get_json()
        assert receipt["document"]["id"] == receipt["id"]
        assert receipt["document"]["status"] == receipt["status"]
        assert receipt["document"]["can_reprocess"] is True
    else:
        assert set(upload_dir.iterdir()) == files_before
        assert db_session.query(Document).count() == docs_before

    response = client.post(f"{doc}/reprocess", headers=actor)
    assert response.status_code == (202 if can_write else 404)
    response = client.delete(doc, headers=actor)
    assert response.status_code == (200 if can_write else 404)
    assert file_path.exists() is not can_write
    if not can_write:
        assert db_session.get(Document, test_document.id) is not None
        assert not vector_writes.mock_calls
        dispatch.assert_not_called()

    response = client.post(
        f"{base}/members",
        headers=actor,
        json={"user_id": users["invitee"].id, "role": "viewer"},
    )
    assert response.status_code == (201 if can_manage else 404)
    member = (
        db_session.query(CollectionMember)
        .filter_by(collection_id=collection.id, user_id=users["invitee"].id)
        .first()
    )
    assert (member is not None) is can_manage
    response = client.delete(f"{base}/members/{members['viewer'].id}", headers=actor)
    assert response.status_code == (200 if can_manage else 404)
    assert (
        db_session.get(CollectionMember, members["viewer"].id) is None
    ) is can_manage

    response = client.patch(base, headers=actor, json={"name": "Renamed"})
    assert response.status_code == (200 if can_manage else 404)
    assert collection.name == ("Renamed" if can_manage else "Shared")
    response = client.delete(base, headers=actor)
    assert response.status_code == (200 if can_manage else 404)
    assert (db_session.get(Collection, collection.id) is None) is can_manage


def test_personal_collection_rejects_sharing_and_ignores_old_grant(client, access_data):
    users, _, private, _, headers = access_data
    base = f"/api/collections/{private.id}"
    assert client.get(base, headers=headers["owner"]).status_code == 200
    assert client.get(base, headers=headers["editor"]).status_code == 404
    assert (
        client.post(
            f"{base}/members",
            headers=headers["owner"],
            json={"user_id": users["viewer"].id, "role": "viewer"},
        ).status_code
        == 403
    )


def test_legacy_documents_are_uploader_only(
    client, db_session, access_data, test_document
):
    _, _, _, _, headers = access_data
    test_document.collection_id = None
    db_session.commit()
    path = f"/api/documents/{test_document.id}/download"
    assert client.get(path, headers=headers["revoked"]).data == FILE_BODY
    for name in ("owner", "editor", "admin"):
        assert client.get(path, headers=headers[name]).status_code == 404


def test_same_content_in_distinct_scopes_has_distinct_records(
    client, access_data, dispatch
):
    _, shared, private, _, headers = access_data

    def upload(scope, name):
        return client.post(
            "/api/documents",
            headers=headers["owner"],
            data={"collection_id": scope, "file": (io.BytesIO(b"Same file"), name)},
        )

    first = upload(private.id, "private.txt")
    second = upload(shared.id, "shared.txt")
    duplicate = upload(shared.id, "renamed.txt")
    assert first.status_code == second.status_code == duplicate.status_code == 202
    assert dispatch.call_count == 2
    assert first.json["id"] != second.json["id"]
    assert second.json["filename"] == "shared.txt"
    assert duplicate.json["id"] == second.json["id"]


def test_global_reprocess_restriction_uses_current_role(
    client, db_session, access_data, test_document, vector_writes
):
    users, _, _, _, headers = access_data
    users["editor"].role = UserRole.VIEWER
    db_session.commit()
    path = f"/api/documents/{test_document.id}"
    assert client.get(path, headers=headers["editor"]).json["can_reprocess"] is False
    assert (
        client.post(f"{path}/reprocess", headers=headers["editor"]).status_code == 403
    )
    assert not vector_writes.mock_calls


def test_deactivated_user_loses_access(client, db_session, access_data, test_document):
    users, _, _, _, headers = access_data
    path = f"/api/documents/{test_document.id}/download"
    assert client.get(path, headers=headers["editor"]).status_code == 200
    users["editor"].is_active = False
    db_session.commit()
    assert client.get(path, headers=headers["editor"]).status_code == 401


def test_logged_out_token_loses_access(client, access_data, test_document):
    _, _, _, _, headers = access_data
    assert client.post("/api/auth/logout", headers=headers["editor"]).status_code == 200
    path = f"/api/documents/{test_document.id}/download"
    assert client.get(path, headers=headers["editor"]).status_code == 401


def test_admin_stats_omit_collection_names_outside_membership(
    client, db_session, access_data
):
    users, collection, private, _, headers = access_data
    for scope in (collection, private):
        db_session.add(
            QAHistory(
                user_id=users["owner"].id,
                collection_id=scope.id,
                session_id=scope.id,
                question="Synthetic question",
                answer="Synthetic answer",
                model_name="fixture",
            )
        )
    db_session.add(
        CollectionMember(
            collection_id=collection.id,
            user_id=users["admin"].id,
            role=CollectionMemberRole.VIEWER,
        )
    )
    db_session.commit()
    response = client.get("/api/admin/stats", headers=headers["admin"])
    assert response.status_code == 200
    assert response.json["top_collections"] == [
        {"name": collection.name, "query_count": 1}
    ]
