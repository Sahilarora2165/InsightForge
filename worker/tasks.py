"""
Celery Tasks for Document Processing
"""

import logging

from app.core.task_queue import PROCESS_DOCUMENT, REPROCESS_DOCUMENT, celery_app
from celery import Task
from celery.exceptions import Reject

logger = logging.getLogger(__name__)


def _index_document(
    document_id: str,
    *,
    force: bool = False,
    job_id: str | None = None,
    can_retry: bool = False,
) -> dict[str, str | int]:
    from app.main import create_app
    from app.services.ingest import IngestService

    app = create_app()
    with app.app_context():
        document = IngestService().process_document(
            document_id, force=force, job_id=job_id, can_retry=can_retry
        )
        if document is None:
            return {"document_id": document_id, "status": "deleted", "chunk_count": 0}
        return {
            "document_id": document.id,
            "status": document.status.value,
            "chunk_count": document.chunk_count,
        }


def _run_document_job(
    task: Task, document_id: str, job_id: str | None, *, force: bool
) -> dict[str, str | int]:
    from app.services.ingest import (
        TransientDocumentProcessingError,
        is_transient_index_error,
    )
    from sqlalchemy.exc import SQLAlchemyError

    retries = task.request.retries
    can_retry = retries < task.max_retries
    try:
        return _index_document(
            document_id, force=force, job_id=job_id, can_retry=can_retry
        )
    except (TransientDocumentProcessingError, SQLAlchemyError) as error:
        if not can_retry or not (
            isinstance(error, TransientDocumentProcessingError)
            or is_transient_index_error(error)
        ):
            raise
        logger.warning("Retrying document task %s for %s", task.request.id, document_id)
        try:
            raise task.retry(
                exc=TransientDocumentProcessingError("Temporary indexing failure"),
                countdown=2**retries,
            )
        except Reject:
            if job_id is not None:
                from app.main import create_app
                from app.services.document_jobs import fail_pending_dispatch

                with create_app().app_context():
                    fail_pending_dispatch(document_id, job_id)
            raise


@celery_app.task(bind=True, name=PROCESS_DOCUMENT, max_retries=3)
def process_document(
    self: Task, document_id: str, job_id: str | None = None
) -> dict[str, str | int]:
    return _run_document_job(self, document_id, job_id, force=False)


@celery_app.task(bind=True, name=REPROCESS_DOCUMENT, max_retries=3)
def reprocess_document(
    self: Task, document_id: str, job_id: str | None = None
) -> dict[str, str | int]:
    return _run_document_job(self, document_id, job_id, force=True)


@celery_app.task(name="worker.tasks.cleanup_revoked_tokens")
def cleanup_revoked_tokens():
    """
    Cleanup expired revoked tokens from the database.
    Should be run periodically (e.g., daily).
    """
    from datetime import UTC, datetime

    from app.core.database import db
    from app.main import create_app
    from app.models import RevokedToken

    app = create_app()

    with app.app_context():
        try:
            # Delete tokens that have expired
            deleted = RevokedToken.query.filter(
                RevokedToken.expires_at < datetime.now(UTC).replace(tzinfo=None)
            ).delete()

            db.session.commit()

            logger.info(f"Cleaned up {deleted} expired revoked tokens")
            return {"deleted": deleted}

        except Exception as e:
            logger.error(f"Error cleaning up revoked tokens: {e}")
            raise


@celery_app.task(name="worker.tasks.generate_embeddings_batch")
def generate_embeddings_batch(chunk_ids: list[str]) -> dict[str, int]:
    """Finish affected document indexes without publishing individual chunks."""
    from app.core.database import db
    from app.main import create_app
    from app.models import Chunk, Document
    from app.services.ingest import IngestService
    from sqlalchemy import select

    app = create_app()
    with app.app_context():
        document_ids = list(
            db.session.scalars(
                select(Chunk.document_id).where(Chunk.id.in_(chunk_ids)).distinct()
            )
        )
        ingest = IngestService()
        for document_id in document_ids:
            ingest.process_document(document_id)
        indexed = list(
            db.session.scalars(
                select(Chunk.id)
                .join(Document)
                .where(
                    Chunk.id.in_(chunk_ids),
                    Document.ready_for_search(),
                    Chunk.embedding_id == Chunk.id,
                )
            )
        )
        return {"processed": len(indexed)}


# Celery Beat schedule for periodic tasks
celery_app.conf.beat_schedule = {
    "cleanup-revoked-tokens-daily": {
        "task": "worker.tasks.cleanup_revoked_tokens",
        "schedule": 86400.0,  # 24 hours
    },
}


if __name__ == "__main__":
    celery_app.start()
