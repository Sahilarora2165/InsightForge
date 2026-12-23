"""Authorization for document and collection routes."""

from collections.abc import Callable
from functools import wraps
from typing import Concatenate, ParamSpec, TypeVar

from flask import abort
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request
from sqlalchemy import ColumnElement, and_, or_, select

from app.core.database import db
from app.models import (
    Collection,
    CollectionMember,
    CollectionMemberRole,
    Document,
    User,
)
from app.services.auth import AuthService

READ = (
    CollectionMemberRole.OWNER,
    CollectionMemberRole.EDITOR,
    CollectionMemberRole.VIEWER,
)
WRITE = (CollectionMemberRole.OWNER, CollectionMemberRole.EDITOR)
MANAGE = (CollectionMemberRole.OWNER,)

Parameters = ParamSpec("Parameters")
Result = TypeVar("Result")


def require_document_user(
    view: Callable[Concatenate[User, Parameters], Result],
) -> Callable[Parameters, Result]:
    @wraps(view)
    def authenticated(*args: Parameters.args, **kwargs: Parameters.kwargs) -> Result:
        verify_jwt_in_request()
        user = db.session.get(User, get_jwt_identity())
        if (
            user is None
            or not user.is_active
            or AuthService.is_token_revoked(get_jwt()["jti"])
        ):
            abort(401)
        return view(user, *args, **kwargs)

    return authenticated


def collection_scope(
    user_id: str, roles: tuple[CollectionMemberRole, ...] = READ
) -> ColumnElement[bool]:
    """Scope personal collections to their creator and shared collections to members."""
    membership = (
        select(CollectionMember.id)
        .where(
            CollectionMember.collection_id == Collection.id,
            CollectionMember.user_id == user_id,
            CollectionMember.role.in_(roles),
        )
        .exists()
    )
    return or_(
        and_(Collection.is_default.is_(True), Collection.created_by == user_id),
        and_(Collection.is_default.is_(False), membership),
    )


def document_scope(
    user_id: str, roles: tuple[CollectionMemberRole, ...] = READ
) -> ColumnElement[bool]:
    return or_(
        Document.collection_id.in_(
            select(Collection.id).where(collection_scope(user_id, roles))
        ),
        and_(Document.collection_id.is_(None), Document.uploaded_by == user_id),
    )


def require_collection(
    collection_id: str, user_id: str, roles: tuple[CollectionMemberRole, ...] = READ
) -> Collection:
    collection = db.session.scalar(
        select(Collection).where(
            Collection.id == collection_id, collection_scope(user_id, roles)
        )
    )
    if collection is None:
        abort(404, "Collection not found")
    return collection


def require_document(
    document_id: str, user_id: str, roles: tuple[CollectionMemberRole, ...] = READ
) -> Document:
    document = db.session.scalar(
        select(Document).where(
            Document.id == document_id, document_scope(user_id, roles)
        )
    )
    if document is None:
        abort(404, "Document not found")
    return document
