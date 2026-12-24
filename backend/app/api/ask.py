"""Ask and conversation API routes."""

import json
import logging
from collections.abc import Iterator
from contextlib import closing
from typing import Any
from uuid import uuid4

from flask import Blueprint, Response, abort, jsonify, request
from pydantic import ValidationError
from sqlalchemy import select

from app.core.database import db
from app.models import ChatSession, Document, User
from app.schemas import AskRequest
from app.services.chat_history import (
    PromptHistory,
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
    session = _resolve_session(actor.id, data)
    document_ids = _authorized_documents(actor.id, session.collection_id)
    try:
        result = RAGService().ask(
            question=data.question,
            session=session,
            top_k=data.top_k,
            alpha=data.alpha,
            document_ids=document_ids,
            history=fetch_prompt_history(session)
            if data.session_id is not None
            else None,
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
    rag: RAGService,
    question: str,
    prepared: PreparedAnswer,
    history: PromptHistory | None,
) -> Iterator[str]:
    if prepared.refusal is not None:
        yield _stream_event(
            {"chunk": prepared.refusal, "is_complete": True, "citations": []}
        )
        return
    has_content = False
    try:
        with closing(
            rag.generate_answer(
                question, prepared.context, history=history, stream=True
            )
        ) as lines:
            for line in lines:
                if not line:
                    continue
                event = json.loads(line)
                chunk = event.get("response", "")
                if event.get("error") or not isinstance(chunk, str):
                    raise ValueError("Invalid generation stream event")
                if chunk:
                    has_content = has_content or bool(chunk.strip())
                    yield _stream_event({"chunk": chunk, "is_complete": False})
                if event.get("done"):
                    if not has_content:
                        raise ValueError("Generation returned no answer")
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
    session = _resolve_session(actor.id, data)
    document_ids = _authorized_documents(actor.id, session.collection_id)
    try:
        rag = RAGService()
        prepared = rag.prepare_answer(
            data.question, document_ids=document_ids, top_k=data.top_k, alpha=data.alpha
        )
        history = (
            fetch_prompt_history(session)
            if data.session_id is not None and prepared.refusal is None
            else None
        )
        events = _stream_answer(rag, data.question, prepared, history)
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
