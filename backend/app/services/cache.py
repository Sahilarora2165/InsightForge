"""Opt-in, bounded exact answer cache; SQL remains the authorization authority."""

import hashlib
import hmac
import json
from collections.abc import Sequence
from typing import Any

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.core.database import db
from app.models import Collection, CollectionMember, Document, User
from app.services.permissions import collection_scope, document_scope

# Bump when retrieval, grounding or response semantics change.
CACHE_VERSION = "v1"
PREFIX = f"insightforge:answer:{CACHE_VERSION}:"


def _json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False
    ).encode()


def _digest(value: bytes) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), value, hashlib.sha256).hexdigest()


def scope_version(
    user_id: str, collection_id: str | None, document_ids: Sequence[str]
) -> str | None:
    """Read committed authorization and document generations, never Redis state.

    Include non-ready documents too so additions, failures and replacements
    invalidate even an All Documents answer. Reject a changed request scope.
    """
    user: Any = db.session.execute(
        select(User.role, User.is_active).where(User.id == user_id)
    ).one_or_none()
    if user is None or not user.is_active:
        return None
    member = aliased(CollectionMember)
    collections: Any = (
        select(
            Collection.id,
            Collection.updated_at,
            Collection.is_default,
            member.id,
            member.role,
        )
        .outerjoin(
            member,
            and_(
                member.collection_id == Collection.id,
                member.user_id == user_id,
            ),
        )
        .where(collection_scope(user_id))
        .order_by(Collection.id, member.id)
    )
    documents: Any = (
        select(
            Document.id,
            Document.collection_id,
            Document.index_version,
            Document.status,
            Document.updated_at,
            Document.checksum,
            Document.index_attempt,
            Document.processed_at,
        )
        .where(document_scope(user_id))
        .order_by(Document.id)
    )
    if collection_id is not None:
        collections = collections.where(Collection.id == collection_id)
        documents = documents.where(Document.collection_id == collection_id)
    collection_rows = [tuple(row) for row in db.session.execute(collections)]
    if collection_id is not None and not collection_rows:
        return None
    document_rows = [tuple(row) for row in db.session.execute(documents)]
    if {row[0] for row in document_rows} != set(document_ids):
        return None
    return _digest(_json([tuple(user), collection_rows, document_rows]))


class AnswerCache:
    """Store signed JSON, not Python objects. Transport errors are cache misses."""

    def __init__(self) -> None:
        self.redis = Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=0.2,
            socket_timeout=0.2,
            retry=Retry(NoBackoff(), 0),
        )

    @staticmethod
    def key(
        user_id: str,
        collection_id: str | None,
        version: str,
        question: str,
        recipe: dict[str, Any],
    ) -> str:
        # The database identity avoids collisions across deployments sharing Redis.
        return PREFIX + _digest(
            _json(
                [
                    settings.DATABASE_URL,
                    user_id,
                    collection_id,
                    version,
                    question,
                    recipe,
                ]
            )
        )

    def get(self, key: str) -> dict[str, Any] | None:
        try:
            raw = self.redis.getrange(key, 0, settings.ANSWER_CACHE_MAX_BYTES)
            if (
                not isinstance(raw, bytes)
                or not raw
                or len(raw) > settings.ANSWER_CACHE_MAX_BYTES
            ):
                return None
            signature, payload = raw.split(b".", 1)
            if not hmac.compare_digest(
                signature, _digest(key.encode() + payload).encode()
            ):
                return None
            result = json.loads(payload)
            return result if isinstance(result, dict) else None
        except (RedisError, ValueError, TypeError, UnicodeError):
            return None

    def put(self, key: str, value: dict[str, Any]) -> None:
        try:
            payload = _json(value)
            raw = _digest(key.encode() + payload).encode() + b"." + payload
            if len(raw) <= settings.ANSWER_CACHE_MAX_BYTES:
                self.redis.set(key, raw, ex=settings.ANSWER_CACHE_TTL_SECONDS)
        except (RedisError, ValueError, TypeError, UnicodeError):
            pass

    def close(self) -> None:
        self.redis.close()
