"""
Documents API Routes
"""

import os

from flask import Blueprint, Response, abort, current_app, jsonify, request, send_file
from sqlalchemy import func, select
from werkzeug.utils import secure_filename

from app.core.database import db
from app.models import Collection, Document, DocumentStatus, User, UserRole
from app.services.document_jobs import queue_document
from app.services.ingest import IngestService
from app.services.permissions import (
    WRITE,
    document_scope,
    require_collection,
    require_document,
    require_document_user,
)
from app.services.upload_validation import validate_upload

documents_bp = Blueprint("documents", __name__)
ingest_service = IngestService()
REPROCESS_ROLES = (UserRole.ADMIN, UserRole.EDITOR)


def _document_payload(
    document: Document, actor: User, writable: bool
) -> dict[str, object]:
    return {
        **document.to_dict(),
        "can_reprocess": (
            current_app.config["ENVIRONMENT"] != "demo" and writable and actor.role in REPROCESS_ROLES
        ),
    }


def _job_response(
    document: Document | None,
    dispatch_failed: bool,
    *,
    actor: User,
    duplicate: bool = False,
) -> tuple[Response, int]:
    if document is None:
        return jsonify({"error": "Not Found", "message": "Document not found"}), 404
    status_code = (
        503
        if dispatch_failed
        else 200
        if duplicate and document.status == DocumentStatus.PROCESSED
        else 202
    )
    return jsonify(
        {
            "id": document.id,
            "filename": document.original_filename,
            "status": document.status.value,
            "collection_id": document.collection_id,
            "document": _document_payload(document, actor, writable=True),
            "message": document.error_message
            or (
                "Document already indexed"
                if document.status == DocumentStatus.PROCESSED
                else "Document accepted for processing"
            ),
        }
    ), status_code


@documents_bp.route("", methods=["POST"])
@require_document_user
def upload_document(actor: User) -> tuple[Response, int]:
    """
    Upload a document for processing.

    Accepts an optional collection_id form field.
    If provided, the document is assigned to that collection
    and the user must have editor/owner access to it.
    If not provided, the document goes to the user's default collection.
    """

    if "file" not in request.files:
        return jsonify(
            {"error": "Validation Error", "message": "No file provided"}
        ), 400

    file = request.files["file"]

    original_filename = file.filename
    if not original_filename:
        return jsonify(
            {"error": "Validation Error", "message": "No file selected"}
        ), 400

    filename = secure_filename(original_filename)
    validate_upload(file, filename)

    # Resolve collection_id
    # collection_id can come from form data (multipart upload)
    collection_id = request.form.get("collection_id", "").strip() or None

    if collection_id:
        require_collection(collection_id, actor.id, WRITE)
    else:
        collection_id = db.session.scalar(
            select(Collection.id)
            .where(Collection.created_by == actor.id, Collection.is_default.is_(True))
            .order_by(Collection.created_at, Collection.id)
            .limit(1)
        )

    try:
        document, duplicate = ingest_service.save_uploaded_file(
            file=file, filename=filename, user_id=actor.id, collection_id=collection_id
        )
        return _job_response(
            *queue_document(document.id), actor=actor, duplicate=duplicate
        )

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Upload failed for %s", actor.id)
        return jsonify(
            {"error": "Upload Failed", "message": "Could not upload document"}
        ), 500


@documents_bp.route("", methods=["GET"])
@require_document_user
def list_documents(actor: User) -> tuple[Response, int]:
    """List documents for the current user, optionally filtered by collection."""

    collection_id = request.args.get("collection_id") or None
    if collection_id:
        require_collection(collection_id, actor.id)
    return document_list_response(actor, collection_id)


def document_list_response(
    actor: User, collection_id: str | None
) -> tuple[Response, int]:
    page = max(1, request.args.get("page", 1, type=int))
    per_page = max(1, min(request.args.get("per_page", 20, type=int), 100))
    query = select(Document).where(document_scope(actor.id))
    if collection_id:
        query = query.where(Document.collection_id == collection_id)

    status = request.args.get("status")
    if status is not None and status in DocumentStatus._value2member_map_:
        query = query.where(Document.status.in_([DocumentStatus(status)]))

    total = db.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    documents = db.session.execute(
        query.add_columns(document_scope(actor.id, WRITE))
        .order_by(Document.created_at.desc(), Document.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()

    return jsonify(
        {
            "documents": [
                _document_payload(doc, actor, writable) for doc, writable in documents
            ],
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": (total + per_page - 1) // per_page,
        }
    ), 200


@documents_bp.route("/<document_id>", methods=["GET"])
@require_document_user
def get_document(actor: User, document_id: str) -> tuple[Response, int]:
    row = db.session.execute(
        select(Document, document_scope(actor.id, WRITE)).where(
            Document.id == document_id, document_scope(actor.id)
        )
    ).one_or_none()
    if row is None:
        abort(404, "Document not found")
    document, writable = row
    response = jsonify(_document_payload(document, actor, writable))
    response.cache_control.no_store = True
    return response, 200


@documents_bp.route("/<document_id>", methods=["DELETE"])
@require_document_user
def delete_document(actor: User, document_id: str) -> tuple[Response, int]:
    require_document(document_id, actor.id, WRITE)

    try:
        if not ingest_service.delete_document(document_id):
            return jsonify({"error": "Not Found", "message": "Document not found"}), 404
        return jsonify({"message": "Document deleted successfully"}), 200
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Delete failed for %s", document_id)
        return jsonify(
            {"error": "Delete Failed", "message": "Could not delete document"}
        ), 500


@documents_bp.route("/<document_id>/download", methods=["GET"])
@require_document_user
def download_document(actor: User, document_id: str) -> Response | tuple[Response, int]:
    document = require_document(document_id, actor.id)

    if not os.path.exists(document.file_path):
        return jsonify(
            {"error": "Not Found", "message": "Document file not found"}
        ), 404

    response = send_file(
        document.file_path, as_attachment=True, download_name=document.original_filename
    )
    response.cache_control.no_store = True
    return response


@documents_bp.route("/<document_id>/reprocess", methods=["POST"])
@require_document_user
def reprocess_document(actor: User, document_id: str) -> tuple[Response, int]:
    require_document(document_id, actor.id, WRITE)
    if actor.role not in REPROCESS_ROLES:
        return jsonify(
            {
                "error": "Forbidden",
                "message": "Only editors and admins can reprocess documents",
            }
        ), 403

    try:
        return _job_response(*queue_document(document_id, reprocess=True), actor=actor)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Reprocess failed for %s", document_id)
        return jsonify(
            {"error": "Reprocess Failed", "message": "Could not reprocess document"}
        ), 500
