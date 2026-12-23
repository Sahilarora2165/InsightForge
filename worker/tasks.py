"""
Celery Tasks for Document Processing
"""

import logging
import os

from celery import Celery, Task

# Initialize Celery
celery_app = Celery(
    "worker",
    broker=os.getenv("CELERY_BROKER_URL", "redis://redis:6379/0"),
    backend=os.getenv("CELERY_RESULT_BACKEND", "redis://redis:6379/0"),
)

# Celery configuration
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=600,  # 10 minutes
    worker_prefetch_multiplier=1,
    task_acks_late=True,
)

logger = logging.getLogger(__name__)


def _index_document(document_id: str, *, force: bool = False) -> dict[str, str | int]:
    from app.main import create_app
    from app.services.ingest import IngestService

    app = create_app()
    with app.app_context():
        document = IngestService().process_document(document_id, force=force)
        if document is None:
            return {"document_id": document_id, "status": "deleted", "chunk_count": 0}
        return {
            "document_id": document.id,
            "status": document.status.value,
            "chunk_count": document.chunk_count,
        }


@celery_app.task(bind=True, max_retries=3)
def process_document(self: Task, document_id: str) -> dict[str, str | int]:
    """Index a document and retry failed attempts using the same publishing path."""
    from app.services.ingest import DocumentProcessingError
    from sqlalchemy.exc import SQLAlchemyError

    try:
        return _index_document(document_id)
    except (DocumentProcessingError, SQLAlchemyError) as error:
        logger.warning(
            "Document task %s failed for %s (%s)",
            self.request.id,
            document_id,
            type(error).__name__,
        )
        raise self.retry(exc=error, countdown=2**self.request.retries)


@celery_app.task(bind=True)
def reprocess_document(self: Task, document_id: str) -> dict[str, str | int]:
    """Replace the index version from the current source file."""
    return _index_document(document_id, force=True)


@celery_app.task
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


@celery_app.task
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
