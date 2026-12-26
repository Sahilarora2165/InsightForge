"""Ask and conversation API routes."""

import json
import logging
from collections.abc import Iterator
from contextlib import closing
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from flask import Blueprint, Response, abort, jsonify, request, stream_with_context
from pydantic import ValidationError
from sqlalchemy import select
from werkzeug.exceptions import HTTPException

from app.core.database import db
from app.core.telemetry import request_id, timed
from app.models import ChatSession, Document, User
from app.schemas import AskRequest
from app.services.chat_history import (
    fetch_prompt_history,
    list_history,
    list_sessions,
    require_chat_session,
)
from app.services.permissions import (
    document_scope,
    require_collection,
    require_document_user,
)
from app.services.rag import AnswerStage, RAGService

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


@ask_bp.after_request
def _private_response(response: Response) -> Response:
    response.cache_control.no_store = True
    return response


def _resolve_session(actor_id: str, data: AskRequest) -> ChatSession:
    if data.session_id is None:
        return ChatSession(
            id=str(uuid4()), user_id=actor_id, collection_id=data.collection_id
        )

    session = require_chat_session(actor_id, data.session_id)
    if (
        "collection_id" in data.model_fields_set
        and data.collection_id != session.collection_id
    ):
        abort(409, "Start a new session to change the collection")
    return session


def _query_failure() -> dict[str, str]:
    correlation_id = request_id()
    logger.warning("Ask request %s failed", correlation_id)
    return {
        "error": "Query Failed",
        "message": "Could not answer the question",
        "request_id": correlation_id,
    }


def _answer_id(actor_id: str, data: AskRequest) -> str | None:
    if data.request_id is None:
        return None
    # Namespace the client key to its authenticated owner.
    return str(uuid5(NAMESPACE_URL, f"insightforge:ask:{actor_id}:{data.request_id}"))


@ask_bp.route("/ask", methods=["POST"])
@require_document_user
def ask_question(actor: User) -> tuple[Response, int]:
    """Answer a question with citations from the authorized scope."""
    data = AskRequest.model_validate(request.get_json(silent=True))
    session = _resolve_session(actor.id, data)
    document_ids = _authorized_documents(actor.id, session.collection_id)
    try:
        with timed("ask") as timing:
            result = RAGService().ask(
                question=data.question,
                session=session,
                top_k=data.top_k,
                alpha=data.alpha,
                document_ids=document_ids,
                history=fetch_prompt_history(session)
                if data.session_id is not None
                else None,
                qa_id=_answer_id(actor.id, data),
            )
            timing.outcome = "ok" if result["citations"] else "refused"
        return jsonify(result), 200
    except HTTPException:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        return jsonify(_query_failure()), 500


def _stream_event(kind: str, event: dict[str, Any]) -> str:
    return f"event: {kind}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _stream_answer(
    data: AskRequest, session: ChatSession, document_ids: tuple[str, ...],
) -> Iterator[str]:
    try:
        # Start the response before retrieval so proxies can propagate a disconnect.
        yield ": keepalive\n\n"
        history = fetch_prompt_history(session) if data.session_id is not None else None
        with (
            timed("ask_stream_answer") as timing,
            closing(RAGService().answer_events(
                data.question, session, document_ids=document_ids, top_k=data.top_k,
                alpha=data.alpha, history=history, qa_id=_answer_id(session.user_id, data),
                stream=True,
            )) as events,
        ):
            for event in events:
                if event is None:
                    yield ": keepalive\n\n"
                elif isinstance(event, AnswerStage):
                    yield _stream_event("progress", {"stage": event.value})
                else:
                    timing.outcome = "ok" if event["citations"] else "refused"
                    yield _stream_event("final", event)
                    return
    except GeneratorExit:
        db.session.rollback()
        raise
    except Exception as error:
        db.session.rollback()
        failure = _query_failure()
        yield _stream_event("error", {
            "error": failure["message"],
            "request_id": failure["request_id"],
            "status": error.code if isinstance(error, HTTPException) else 500,
        })


@ask_bp.route("/ask/stream", methods=["POST"])
@require_document_user
def ask_question_stream(actor: User) -> Response:
    """Stream progress and publish answer content only in the validated final event."""
    data = AskRequest.model_validate(request.get_json(silent=True))
    session = _resolve_session(actor.id, data)
    document_ids = _authorized_documents(actor.id, session.collection_id)
    return Response(
        stream_with_context(_stream_answer(data, session, document_ids)),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@ask_bp.route("/history", methods=["GET"])
@require_document_user
def get_chat_history(actor: User) -> tuple[Response, int]:
    session_id = request.args.get("session_id")
    limit = max(1, min(request.args.get("limit", 50, type=int), 100))
    session = (
        require_chat_session(actor.id, session_id) if session_id is not None else None
    )
    history = list_history(actor.id, session_id, limit)
    return jsonify(
        {
            "messages": history,
            "session_id": session_id,
            "collection_id": session.collection_id if session else None,
            "total": len(history),
        }
    ), 200


@ask_bp.route("/sessions", methods=["GET"])
@require_document_user
def get_sessions(actor: User) -> tuple[Response, int]:
    return jsonify({"sessions": list_sessions(actor.id)}), 200
