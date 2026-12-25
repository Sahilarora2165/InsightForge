"""Collection and membership API routes."""

from datetime import datetime

from flask import Blueprint, Response, abort, jsonify, request
from pydantic import ValidationError
from sqlalchemy import select

from app.api.documents import document_list_response
from app.core.database import db
from app.models import (
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    User,
)
from app.schemas.schemas import (
    AddMemberRequest,
    CollectionCreateRequest,
    CollectionUpdateRequest,
)
from app.services.permissions import (
    MANAGE,
    collection_scope,
    require_collection,
    require_document_user,
)

collections_bp = Blueprint("collections", __name__)


def _get_user_membership(collection_id: str, user_id: str) -> CollectionMember | None:
    """Return the CollectionMember row for this user, or None."""
    return db.session.scalar(
        select(CollectionMember)
        .where(
            CollectionMember.collection_id == collection_id,
            CollectionMember.user_id == user_id,
        )
        .limit(1)
    )


@collections_bp.route("", methods=["POST"])
@require_document_user
def create_collection(actor: User) -> tuple[Response, int]:
    """
    Create a new collection.
    The creator is automatically added as owner.
    Every user also gets a default 'My Documents' collection on first login —
    this endpoint is for named collections beyond that.
    """
    try:
        data = CollectionCreateRequest.model_validate(request.get_json(silent=True))
    except ValidationError:
        abort(400, "Invalid collection name or description")
    name = data.name.strip()
    if not name:
        abort(400, "Collection name is required")

    collection = Collection(
        name=name,
        description=(data.description or "").strip() or None,
        created_by=actor.id,
        is_default=False,
    )
    db.session.add(collection)
    db.session.flush()  # Get collection.id before adding member

    # Creator is owner
    member = CollectionMember(
        collection_id=collection.id, user_id=actor.id, role=CollectionMemberRole.OWNER
    )
    db.session.add(member)
    db.session.commit()

    return jsonify(collection.to_dict(include_stats=True)), 201


@collections_bp.route("", methods=["GET"])
@require_document_user
def list_collections(actor: User) -> tuple[Response, int]:
    collections = db.session.scalars(
        select(Collection)
        .where(collection_scope(actor.id))
        .order_by(Collection.created_at.desc(), Collection.id)
    ).all()

    return jsonify(
        {
            "collections": [c.to_dict(include_stats=True) for c in collections],
            "total": len(collections),
        }
    ), 200


@collections_bp.route("/<collection_id>", methods=["GET"])
@require_document_user
def get_collection(actor: User, collection_id: str) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id)

    return jsonify(collection.to_dict(include_stats=True)), 200


@collections_bp.route("/<collection_id>", methods=["PATCH"])
@require_document_user
def update_collection(actor: User, collection_id: str) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id, MANAGE)

    try:
        data = CollectionUpdateRequest.model_validate(request.get_json(silent=True))
    except ValidationError:
        abort(400, "Invalid collection name or description")
    if data.name is not None:
        name = data.name.strip()
        if not name:
            abort(400, "Collection name cannot be empty")
        collection.name = name
    if "description" in data.model_fields_set:
        description = data.description.strip() if data.description else ""
        collection.description = description or None

    collection.updated_at = datetime.utcnow()
    db.session.commit()

    return jsonify(collection.to_dict(include_stats=True)), 200


@collections_bp.route("/<collection_id>", methods=["DELETE"])
@require_document_user
def delete_collection(actor: User, collection_id: str) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id, MANAGE)

    if collection.is_default:
        return jsonify(
            {"error": "Forbidden", "message": "Cannot delete your default collection"}
        ), 403

    # Detach documents — they go to uncategorized, not deleted
    Document.query.filter_by(collection_id=collection_id).update(
        {"collection_id": None}
    )

    db.session.delete(collection)
    db.session.commit()

    return jsonify(
        {"message": "Collection deleted. Documents have been moved to uncategorized."}
    ), 200


# ─── MEMBERS ───────────────────────────────────────────────────────────────────


@collections_bp.route("/<collection_id>/members", methods=["GET"])
@require_document_user
def list_members(actor: User, collection_id: str) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id)

    members = collection.members.all()

    result = []
    for m in members:
        user = User.query.get(m.user_id)
        result.append(
            {
                "membership_id": m.id,
                "user_id": m.user_id,
                "user_name": user.name if user else "Unknown",
                "user_email": user.email if user else "Unknown",
                "role": m.role.value,
                "added_at": m.added_at.isoformat(),
            }
        )

    return jsonify({"members": result, "total": len(result)}), 200


@collections_bp.route("/<collection_id>/members", methods=["POST"])
@require_document_user
def add_member(actor: User, collection_id: str) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id, MANAGE)

    if collection.is_default:
        return jsonify(
            {"error": "Forbidden", "message": "Personal collections cannot be shared"}
        ), 403

    try:
        data = AddMemberRequest.model_validate(request.get_json(silent=True))
    except ValidationError:
        abort(400, "A user ID and a valid member role are required")
    target_user_id = data.user_id.strip()
    if not target_user_id:
        abort(400, "User ID is required")

    target_user = User.query.get(target_user_id)
    if not target_user:
        return jsonify({"error": "Not Found", "message": "User not found"}), 404

    # Check if already a member
    existing = _get_user_membership(collection_id, target_user_id)
    if existing:
        return jsonify(
            {
                "error": "Conflict",
                "message": "User is already a member of this collection",
            }
        ), 409

    member = CollectionMember(
        collection_id=collection_id,
        user_id=target_user_id,
        role=CollectionMemberRole(data.role.value),
    )
    db.session.add(member)
    collection.updated_at = datetime.utcnow()
    db.session.commit()

    return jsonify(member.to_dict()), 201


@collections_bp.route("/<collection_id>/members/<membership_id>", methods=["DELETE"])
@require_document_user
def remove_member(
    actor: User, collection_id: str, membership_id: str
) -> tuple[Response, int]:
    collection = require_collection(collection_id, actor.id, MANAGE)

    member = CollectionMember.query.get(membership_id)
    if not member or member.collection_id != collection_id:
        return jsonify({"error": "Not Found", "message": "Membership not found"}), 404

    if member.role == CollectionMemberRole.OWNER:
        return jsonify(
            {"error": "Forbidden", "message": "Cannot remove the collection owner"}
        ), 403

    db.session.delete(member)
    collection.updated_at = datetime.utcnow()
    db.session.commit()

    return jsonify({"message": "Member removed from collection"}), 200


# ─── DOCUMENTS IN COLLECTION ───────────────────────────────────────────────────


@collections_bp.route("/<collection_id>/documents", methods=["GET"])
@require_document_user
def list_collection_documents(actor: User, collection_id: str) -> tuple[Response, int]:
    require_collection(collection_id, actor.id)
    return document_list_response(actor, collection_id)
