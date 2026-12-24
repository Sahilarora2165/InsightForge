"""Celery configuration shared by the HTTP producer and the worker."""

from celery import Celery

from app.core.config import settings

PROCESS_DOCUMENT = "worker.tasks.process_document"
REPROCESS_DOCUMENT = "worker.tasks.reprocess_document"

celery_app = Celery(
    "worker", broker=settings.CELERY_BROKER_URL, backend=settings.CELERY_RESULT_BACKEND
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_soft_time_limit=570,
    task_time_limit=600,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    broker_connection_timeout=settings.CELERY_BROKER_TIMEOUT,
    broker_transport_options={
        "socket_connect_timeout": settings.CELERY_BROKER_TIMEOUT,
        "socket_timeout": settings.CELERY_BROKER_TIMEOUT,
    },
)
