"""
Documents API Routes
"""

import os

from flask import Blueprint, Response, current_app, jsonify, request, send_file
from sqlalchemy import func, select
from werkzeug.utils import secure_filename

from app.core.config import settings
from app.core.database import db
from app.models import Collection, Document, DocumentStatus, User, UserRole
from app.services.ingest import DocumentProcessingError, IngestService
from app.services.permissions import (
    WRITE,
    document_scope,
    require_collection,
    require_document,
    require_document_user,
)

documents_bp = Blueprint("documents", __name__)
ingest_service = IngestService()


def allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in settings.allowed_extensions_list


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

    if not allowed_file(original_filename):
        return jsonify(
            {
                "error": "Validation Error",
                "message": f"File type not allowed. Allowed types: {', '.join(settings.allowed_extensions_list)}",
            }
        ), 400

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

    filename = secure_filename(original_filename)

    document: Document | None
    try:
        document, is_duplicate = ingest_service.save_uploaded_file(
            file=file, filename=filename, user_id=actor.id, collection_id=collection_id
        )

        if is_duplicate:
            return jsonify(
                {
                    "id": document.id,
                    "filename": document.original_filename,
                    "status": document.status.value,
                    "collection_id": document.collection_id,
                    "message": "Document already exists (duplicate detected)",
                }
            ), 200

        document_id = document.id
        try:
            document = ingest_service.process_document(document_id)
        except DocumentProcessingError:
            document = db.session.get(Document, document_id)

        if document is None:
            return jsonify({"error": "Not Found", "message": "Document not found"}), 404

        return jsonify(
            {
                "id": document.id,
                "filename": document.original_filename,
                "status": document.status.value,
                "collection_id": document.collection_id,
                "message": document.error_message or "Document uploaded",
            }
        ), 201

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
    return document_list_response(actor.id, collection_id)


def document_list_response(
    user_id: str, collection_id: str | None
) -> tuple[Response, int]:
    page = max(1, request.args.get("page", 1, type=int))
    per_page = max(1, min(request.args.get("per_page", 20, type=int), 100))
    query = select(Document).where(document_scope(user_id))
    if collection_id:
        query = query.where(Document.collection_id == collection_id)

    status = request.args.get("status")
    if status in DocumentStatus._value2member_map_:
        query = query.where(Document.status == DocumentStatus(status))

    total = db.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    documents = db.session.scalars(
        query.order_by(Document.created_at.desc(), Document.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all()

    return jsonify(
        {
            "documents": [doc.to_dict() for doc in documents],
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": (total + per_page - 1) // per_page,
        }
    ), 200


@documents_bp.route("/<document_id>", methods=["GET"])
@require_document_user
def get_document(actor: User, document_id: str) -> tuple[Response, int]:
    document = require_document(document_id, actor.id)

    return jsonify(document.to_dict()), 200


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
    if actor.role not in (UserRole.ADMIN, UserRole.EDITOR):
        return jsonify(
            {
                "error": "Forbidden",
                "message": "Only editors and admins can reprocess documents",
            }
        ), 403

    try:
        document = ingest_service.process_document(document_id, force=True)
        if document is None:
            return jsonify({"error": "Not Found", "message": "Document not found"}), 404

        return jsonify(
            {
                "id": document.id,
                "filename": document.original_filename,
                "status": document.status.value,
                "message": (
                    "Document reprocessed successfully"
                    if document.status == DocumentStatus.PROCESSED
                    else document.error_message or "Document processing is in progress"
                ),
            }
        ), 200
    except DocumentProcessingError as error:
        return jsonify(
            {"error": "Reprocess Failed", "message": str(error), "status": "failed"}
        ), 500
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Reprocess failed for %s", document_id)
        return jsonify(
            {"error": "Reprocess Failed", "message": "Could not reprocess document"}
        ), 500
