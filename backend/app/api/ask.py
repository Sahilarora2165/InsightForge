"""Ask and conversation API routes."""

import json
import logging
from collections.abc import Iterator
from contextlib import closing
from typing import Any
from uuid import uuid4

from flask import Blueprint, Response, jsonify, request
from flask_jwt_extended import jwt_required
from pydantic import ValidationError
from sqlalchemy import select

from app.core.database import db
from app.core.security import get_current_user_info
from app.models import Document, User
from app.schemas import AskRequest
from app.services.permissions import (
    document_scope,
    require_collection,
    require_document_user,
)
from app.services.rag import PreparedAnswer, RAGService

ask_bp = Blueprint("ask", __name__)
logger = logging.getLogger(__name__)


@ask_bp.errorhandler(ValidationError)
def invalid_ask(error: ValidationError) -> tuple[Response, int]:
    return jsonify(
        {
            "error": "Validation Error",
            "message": "Invalid input data",
            "details": error.errors(
                include_input=False, include_context=False, include_url=False
            ),
        }
    ), 400


def _authorized_documents(actor_id: str, collection_id: str | None) -> tuple[str, ...]:
    query = select(Document.id).where(document_scope(actor_id))
    if collection_id is not None:
        require_collection(collection_id, actor_id)
        query = query.where(Document.collection_id == collection_id)
    return tuple(db.session.scalars(query))


def _query_failure() -> dict[str, str]:
    request_id = uuid4().hex
    logger.exception("Ask request %s failed", request_id)
    return {
        "error": "Query Failed",
        "message": "Could not answer the question",
        "request_id": request_id,
    }


@ask_bp.route("/ask", methods=["POST"])
@require_document_user
def ask_question(actor: User) -> tuple[Response, int]:
    """Answer a question with citations from the authorized scope."""
    data = AskRequest.model_validate(request.get_json(silent=True))
    document_ids = _authorized_documents(actor.id, data.collection_id)
    try:
        result = RAGService().ask(
            question=data.question,
            user_id=actor.id,
            session_id=data.session_id,
            top_k=data.top_k,
            alpha=data.alpha,
            collection_id=data.collection_id,
            document_ids=document_ids,
        )
        return jsonify(result), 200
    except Exception:
        db.session.rollback()
        return jsonify(_query_failure()), 500


def _stream_event(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _stream_failure() -> str:
    failure = _query_failure()
    return _stream_event(
        {
            "error": failure["message"],
            "request_id": failure["request_id"],
            "is_complete": True,
        }
    )


def _stream_answer(
    rag: RAGService, question: str, prepared: PreparedAnswer
) -> Iterator[str]:
    if prepared.refusal is not None:
        yield _stream_event(
            {"chunk": prepared.refusal, "is_complete": True, "citations": []}
        )
        return
    try:
        with closing(
            rag.generate_answer(question, prepared.context, stream=True)
        ) as lines:
            for line in lines:
                if not line:
                    continue
                event = json.loads(line)
                chunk = event.get("response", "")
                if event.get("error") or not isinstance(chunk, str):
                    raise ValueError("Invalid generation stream event")
                if chunk:
                    yield _stream_event({"chunk": chunk, "is_complete": False})
                if event.get("done"):
                    yield _stream_event(
                        {
                            "chunk": "",
                            "is_complete": True,
                            "citations": prepared.citation_data(),
                        }
                    )
                    return
        raise ValueError("Generation stream ended before completion")
    except Exception:
        yield _stream_failure()


@ask_bp.route("/ask/stream", methods=["POST"])
@require_document_user
def ask_question_stream(actor: User) -> Response:
    """Stream an answer prepared with the same retrieval scope as the JSON route."""
    data = AskRequest.model_validate(request.get_json(silent=True))
    document_ids = _authorized_documents(actor.id, data.collection_id)
    try:
        rag = RAGService()
        prepared = rag.prepare_answer(
            data.question, document_ids=document_ids, top_k=data.top_k, alpha=data.alpha
        )
        events = _stream_answer(rag, data.question, prepared)
    except Exception:
        db.session.rollback()
        events = iter((_stream_failure(),))
    return Response(
        events,
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@ask_bp.route("/history", methods=["GET"])
@jwt_required()
def get_chat_history() -> tuple[Response, int]:
    """Get chat history for the current user."""
    identity = get_current_user_info()
    user_id = identity["user_id"]

    session_id = request.args.get("session_id")
    limit = request.args.get("limit", 50, type=int)

    # Validate limit
    limit = min(limit, 100)

    try:
        rag_service = RAGService()
        history = rag_service.get_chat_history(
            user_id=user_id, session_id=session_id, limit=limit
        )

        return jsonify(
            {"messages": history, "session_id": session_id, "total": len(history)}
        ), 200

    except Exception as e:
        return jsonify({"error": "Failed to get history", "message": str(e)}), 500


@ask_bp.route("/sessions", methods=["GET"])
@jwt_required()
def get_sessions() -> tuple[Response, int]:
    """Get list of chat sessions for the current user."""
    identity = get_current_user_info()
    user_id = identity["user_id"]

    from sqlalchemy import func

    from app.core.database import db
    from app.models import QAHistory

    # Get distinct sessions with first question
    sessions = (
        db.session.query(
            QAHistory.session_id,
            func.min(QAHistory.created_at).label("started_at"),
            func.max(QAHistory.created_at).label("last_activity"),
            func.count(QAHistory.id).label("message_count"),
            func.min(QAHistory.question).label("first_question"),
        )
        .filter(QAHistory.user_id == user_id)
        .group_by(QAHistory.session_id)
        .order_by(func.max(QAHistory.created_at).desc())
        .limit(50)
        .all()
    )

    return jsonify(
        {
            "sessions": [
                {
                    "session_id": s.session_id,
                    "started_at": s.started_at.isoformat(),
                    "last_activity": s.last_activity.isoformat(),
                    "message_count": s.message_count,
                    "title": s.first_question[:50] + "..."
                    if len(s.first_question) > 50
                    else s.first_question,
                }
                for s in sessions
            ]
        }
    ), 200
