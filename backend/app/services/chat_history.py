"""Session binding and evidence checks for conversation data."""

from collections.abc import Generator, Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from typing import Any

from flask import abort
from sqlalchemy import ColumnElement, and_, or_, select

from app.core.database import db
from app.models import ChatSession, Chunk, Collection, Document, FeedbackType, QAHistory
from app.services.permissions import collection_scope, document_scope


@dataclass
class PromptHistory:
    turns: list[tuple[str, str]]
    chunk_ids: list[str]


def _session_access(user_id: str) -> ColumnElement[bool]:
    return and_(
        ChatSession.user_id == user_id,
        or_(
            ChatSession.collection_id.is_(None),
            ChatSession.collection_id.in_(
                select(Collection.id).where(collection_scope(user_id))
            ),
        ),
    )


def require_chat_session(user_id: str, session_id: str) -> ChatSession:
    session = db.session.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id, _session_access(user_id)
        )
    )
    if session is None:
        abort(404, "Chat session not found")
    return session


def _evidence(turn: QAHistory) -> tuple[list[str], set[str]] | None:
    chunks = turn.context_chunks
    citations = turn.citations
    if (
        not isinstance(chunks, list)
        or not chunks
        or not all(isinstance(chunk, str) and chunk for chunk in chunks)
    ):
        return None
    if not isinstance(citations, list) or not citations:
        return None
    document_ids = set()
    for citation in citations:
        if not isinstance(citation, dict) or not isinstance(
            citation.get("document_id"), str
        ):
            return None
        document_ids.add(citation["document_id"])
    return chunks, document_ids


def _visible_batch(rows: Sequence[QAHistory], user_id: str) -> Iterator[QAHistory]:
    evidence = [(row, refs) for row in rows if (refs := _evidence(row)) is not None]
    chunk_ids = {chunk_id for _, (sources, _) in evidence for chunk_id in sources}
    if not chunk_ids:
        return
    readable = {
        chunk_id: (document_id, collection_id)
        for chunk_id, document_id, collection_id in db.session.execute(
            select(Chunk.id, Document.id, Document.collection_id)
            .join(Document)
            .where(Chunk.id.in_(chunk_ids), document_scope(user_id))
        )
    }
    for turn, (sources, citations) in evidence:
        if not all(source in readable for source in sources):
            continue
        documents = [readable[source] for source in sources]
        if turn.collection_id is not None and any(
            collection_id != turn.collection_id for _, collection_id in documents
        ):
            continue
        if citations.issubset(document_id for document_id, _ in documents):
            yield turn


def visible_turns(
    user_id: str,
    *,
    session_id: str | None = None,
    qa_id: str | None = None,
    feedback: FeedbackType | None = None,
    only_feedback: bool = False,
) -> Generator[QAHistory, None, None]:
    query = (
        select(QAHistory)
        .join(
            ChatSession,
            and_(
                ChatSession.id == QAHistory.session_id,
                ChatSession.user_id == QAHistory.user_id,
                ChatSession.collection_id.is_not_distinct_from(QAHistory.collection_id),
            ),
        )
        .where(_session_access(user_id))
    )
    if session_id is not None:
        query = query.where(QAHistory.session_id == session_id)
    if qa_id is not None:
        query = query.where(QAHistory.id == qa_id)
    if only_feedback:
        query = query.where(QAHistory.feedback.is_not(None)).order_by(
            QAHistory.feedback_at.desc(), QAHistory.id.desc()
        )
        if feedback is not None:
            query = query.where(QAHistory.feedback == feedback)
    else:
        query = query.order_by(QAHistory.created_at.desc(), QAHistory.id.desc())

    rows = db.session.scalars(query.execution_options(yield_per=50))
    try:
        for batch in rows.partitions():
            yield from _visible_batch(batch, user_id)
    finally:
        rows.close()


def require_visible_answer(user_id: str, qa_id: str) -> QAHistory:
    rows = visible_turns(user_id, qa_id=qa_id)
    try:
        turn = next(rows, None)
    finally:
        rows.close()
    if turn is None:
        abort(404, "QA record not found")
    return turn


def list_history(
    user_id: str, session_id: str | None, limit: int
) -> list[dict[str, Any]]:
    rows = visible_turns(user_id, session_id=session_id)
    try:
        return [turn.to_dict() for turn in reversed(list(islice(rows, limit)))]
    finally:
        rows.close()


def fetch_prompt_history(session: ChatSession) -> PromptHistory:
    rows = visible_turns(session.user_id, session_id=session.id)
    try:
        turns = list(islice(rows, 5))
    finally:
        rows.close()
    turns.reverse()
    return PromptHistory(
        turns=[(turn.question, turn.answer) for turn in turns],
        chunk_ids=list(
            dict.fromkeys(
                chunk_id for turn in turns for chunk_id in (turn.context_chunks or [])
            )
        ),
    )


def list_sessions(user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    # Newest-first input determines session order. Each title comes from its earliest safe turn.
    for turn in visible_turns(user_id):
        if turn.session_id not in groups:
            if len(groups) >= limit:
                continue
            groups[turn.session_id] = {
                "session_id": turn.session_id,
                "collection_id": turn.collection_id,
                "last_activity": turn.created_at.isoformat(),
                "message_count": 0,
            }
        summary = groups[turn.session_id]
        summary["started_at"] = turn.created_at.isoformat()
        summary["title"] = turn.question[:50] + (
            "..." if len(turn.question) > 50 else ""
        )
        summary["message_count"] += 1
    return list(groups.values())
