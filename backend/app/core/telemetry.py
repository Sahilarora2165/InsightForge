"""Metadata-only timings for API requests and background ingestion."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache, wraps
from time import perf_counter
from typing import TYPE_CHECKING, Literal, ParamSpec, TypeVar
from uuid import uuid4

from flask import has_request_context, request
from requests.exceptions import Timeout

from app.core.config import settings

if TYPE_CHECKING:
    from langfuse import Langfuse, LangfuseSpan

logger = logging.getLogger(__name__)
_job_id: ContextVar[str | None] = ContextVar("telemetry_job_id", default=None)
_parent: ContextVar[LangfuseSpan | None] = ContextVar("telemetry_parent", default=None)
P = ParamSpec("P")
T = TypeVar("T")


def request_id() -> str:
    if has_request_context():
        correlation_id = request.environ.get("insightforge.request_id")
        if correlation_id is None:
            correlation_id = uuid4().hex
            request.environ["insightforge.request_id"] = correlation_id
        return str(correlation_id)
    return _job_id.get() or uuid4().hex


@dataclass
class Timing:
    outcome: Literal["ok", "refused", "hit", "miss", "skipped", "timeout", "error"] = "ok"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    def record_usage(self, prompt: object, completion: object) -> None:
        if type(prompt) is int and prompt >= 0:
            self.prompt_tokens = prompt
        if type(completion) is int and completion >= 0:
            self.completion_tokens = completion


@lru_cache(maxsize=1)
def _langfuse() -> Langfuse:
    from langfuse import Langfuse
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    # Keep SDK export separate from spans created by libraries in this process.
    provider = TracerProvider(
        resource=Resource({"service.name": "insightforge"}),
        shutdown_on_exit=False,
    )
    return Langfuse(
        public_key=settings.LANGFUSE_PUBLIC_KEY,
        secret_key=settings.LANGFUSE_SECRET_KEY.get_secret_value(),
        base_url=settings.LANGFUSE_BASE_URL,
        timeout=1,
        debug=False,
        tracing_enabled=True,
        tracer_provider=provider,
    )


@contextmanager
def timed(stage: str) -> Iterator[Timing]:
    correlation_id = request_id()
    observation = None
    parent_token = None
    if (
        settings.LANGFUSE_ENABLED
        and settings.LANGFUSE_PUBLIC_KEY
        and settings.LANGFUSE_SECRET_KEY.get_secret_value()
    ):
        try:
            parent = _parent.get()
            if parent is not None:
                observation = parent.start_observation(name=stage, as_type="span")
            else:
                observation = _langfuse().start_observation(
                    name=stage, as_type="span", trace_context={"trace_id": correlation_id}
                )
            parent_token = _parent.set(observation)
        except Exception:
            logger.warning("Could not start Langfuse observation")

    timing = Timing()
    start = perf_counter()
    try:
        yield timing
    except Timeout:
        timing.outcome = "timeout"
        raise
    except Exception:
        timing.outcome = "error"
        raise
    finally:
        metadata: dict[str, str | int | float] = {
            "request_id": correlation_id,
            "stage": stage,
            "duration_ms": round((perf_counter() - start) * 1000, 3),
            "outcome": timing.outcome,
        }
        if timing.prompt_tokens is not None:
            metadata["prompt_tokens"] = timing.prompt_tokens
        if timing.completion_tokens is not None:
            metadata["completion_tokens"] = timing.completion_tokens
        logger.info("%s", json.dumps(metadata))
        if parent_token is not None:
            _parent.reset(parent_token)
        if observation is not None:
            try:
                try:
                    observation.update(metadata=metadata)
                finally:
                    observation.end()
            except Exception:
                logger.warning("Could not finish Langfuse observation")


def timed_stage(stage: str) -> Callable[[Callable[P, T]], Callable[P, T]]:
    def decorate(operation: Callable[P, T]) -> Callable[P, T]:
        @wraps(operation)
        def traced(*args: P.args, **kwargs: P.kwargs) -> T:
            token = None
            if not has_request_context() and _job_id.get() is None:
                token = _job_id.set(uuid4().hex)
            try:
                with timed(stage):
                    return operation(*args, **kwargs)
            finally:
                if token is not None:
                    _job_id.reset(token)

        return traced

    return decorate
