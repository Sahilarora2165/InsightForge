"""Publish document work after the SQL transaction commits."""

import logging
from uuid import uuid4

from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from sqlalchemy import case, cast, or_, update

from app.core.database import db
from app.core.task_queue import PROCESS_DOCUMENT, REPROCESS_DOCUMENT, celery_app
from app.models import Document, DocumentStatus

logger = logging.getLogger(__name__)
DISPATCH_FAILURE = (
    "Could not queue document processing. Retry when the broker is available."
)


def fail_pending_dispatch(document_id: str, job_id: str) -> bool:
    """Cancel only a matching job that the worker has yet to claim."""
    failed = db.session.scalar(
        update(Document)
        .where(
            Document.id == document_id,
            Document.status == DocumentStatus.PENDING,
            Document.index_attempt == job_id,
        )
        .values(
            status=cast(
                case(
                    (Document.ready_for_search(), DocumentStatus.PROCESSED.name),
                    else_=DocumentStatus.FAILED.name,
                ),
                Document.status.type,
            ),
            index_attempt=None,
            error_message=DISPATCH_FAILURE,
        )
        .returning(Document.id)
    )
    db.session.commit()
    return failed is not None


def queue_document(
    document_id: str, *, reprocess: bool = False
) -> tuple[Document | None, bool]:
    """Return the current document and whether this dispatch failed."""
    job_id = uuid4().hex
    claim = update(Document).where(
        Document.id == document_id, Document.status != DocumentStatus.PROCESSING
    )
    if not reprocess:
        claim = claim.where(
            or_(
                Document.status == DocumentStatus.FAILED,
                (Document.status == DocumentStatus.PENDING)
                & Document.index_attempt.is_(None),
            )
        )

    claimed = db.session.scalar(
        claim.values(
            status=DocumentStatus.PENDING,
            index_attempt=job_id,
            error_message=None,
        ).returning(Document.id)
    )
    db.session.commit()
    if claimed is None:
        return db.session.get(Document, document_id, populate_existing=True), False

    dispatch_failed = False
    try:
        celery_app.send_task(
            REPROCESS_DOCUMENT if reprocess else PROCESS_DOCUMENT,
            args=[document_id, job_id],
            task_id=job_id,
            retry=False,
            ignore_result=True,
        )
    except (OperationalError, RedisError, OSError) as error:
        # A timeout can occur after delivery. Cancel only a job the worker hasn't claimed.
        dispatch_failed = fail_pending_dispatch(document_id, job_id)
        logger.warning(
            "Dispatch failed for document %s job %s (%s)",
            document_id,
            job_id,
            type(error).__name__,
        )

    return db.session.get(
        Document, document_id, populate_existing=True
    ), dispatch_failed
