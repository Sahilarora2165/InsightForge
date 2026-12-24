"""Trace the unchanged authenticated ask route on isolated development data."""

import os
from argparse import Namespace
from contextlib import ExitStack
from pathlib import Path
from subprocess import check_output
from time import perf_counter
from unittest.mock import patch

from benchmark import hardware, installed_model
from check_index import CHUNK_OVERLAP, CHUNK_SIZE, isolated_index, verify_evidence
from rq02_dataset import STRESS, file_digest, index_cases, source_pages
from validate import ROOT, require


class AskTrace:
    """Observe real ranking and generation calls without replacing their behavior."""

    def __init__(self, rag_type, documents: dict[str, str]):
        self.rag_type = rag_type
        self.documents = documents
        self.ranked: list[dict] = []
        self.generation: list[dict] = []
        self.preparation_ms: float | None = None
        self.validation: list[bool] = []
        self.embedding_ms: list[float] = []
        self.timeout = False
        self.refusal: str | None = None

    def instrument(self, stack: ExitStack) -> None:
        import requests

        prepare = self.rag_type.prepare_answer
        rerank = self.rag_type.rerank
        verify = self.rag_type._verify_answer
        post = requests.post

        def observed_prepare(rag, *args, **kwargs):
            start = perf_counter()
            try:
                result = prepare(rag, *args, **kwargs)
                self.refusal = result.refusal
                return result
            finally:
                self.preparation_ms = (perf_counter() - start) * 1000

        def observed_rerank(rag, *args, **kwargs):
            result = rerank(rag, *args, **kwargs)
            self.ranked = [
                {
                    "file_sha256": self.documents[item.document_id],
                    "page": item.page_number,
                    "passage": item.text,
                    "rrf_score": item.score,
                    "reranker_score": item.reranker_score,
                }
                for item in result
            ]
            return result

        def observed_verify(output, sources):
            result = verify(output, sources)
            self.validation.append(result is not None)
            return result

        def observed_post(url, *args, **kwargs):
            if url.endswith("/api/embeddings"):
                start = perf_counter()
                try:
                    return post(url, *args, **kwargs)
                except requests.Timeout:
                    self.timeout = True
                    raise
                finally:
                    self.embedding_ms.append((perf_counter() - start) * 1000)
            if not url.endswith("/api/generate"):
                return post(url, *args, **kwargs)
            start = perf_counter()
            attempt: dict = {}
            try:
                response = post(url, *args, **kwargs)
                attempt["http_status"] = response.status_code
                if response.ok:
                    try:
                        payload = response.json()
                    except ValueError:
                        attempt["error"] = "malformed JSON"
                    else:
                        attempt.update(
                            {
                                key: payload.get(key)
                                for key in (
                                    "response",
                                    "done_reason",
                                    "prompt_eval_count",
                                    "eval_count",
                                    "total_duration",
                                )
                            }
                        )
                return response
            except requests.RequestException as error:
                attempt["error"] = (
                    "timeout"
                    if isinstance(error, requests.Timeout)
                    else type(error).__name__
                )
                raise
            finally:
                attempt["elapsed_ms"] = (perf_counter() - start) * 1000
                self.generation.append(attempt)

        stack.enter_context(
            patch.object(self.rag_type, "prepare_answer", observed_prepare)
        )
        stack.enter_context(patch.object(self.rag_type, "rerank", observed_rerank))
        stack.enter_context(
            patch.object(self.rag_type, "_verify_answer", staticmethod(observed_verify))
        )
        stack.enter_context(patch.object(requests, "post", observed_post))

    def classify(
        self, http: int, answer: str, expected_citations: list
    ) -> tuple[str, str | None]:
        from app.services.rag import (
            EVIDENCE_CHECK_UNAVAILABLE,
            MODEL_REFUSAL,
            NO_DOCUMENTS,
        )

        if http != 200:
            error = f"HTTP {http}"
            if self.timeout or any(
                attempt.get("error") == "timeout" for attempt in self.generation
            ):
                return "timeout", error
            if any(
                attempt.get("error") == "malformed JSON" for attempt in self.generation
            ):
                return "invalid_output", error
            return (
                "retrieval_error"
                if self.preparation_ms is not None and not self.generation
                else "http_error"
            ), error
        if answer == EVIDENCE_CHECK_UNAVAILABLE:
            return "pipeline_unavailable", None
        if answer == NO_DOCUMENTS:
            return "no_documents", None
        if self.refusal is not None:
            return "low_confidence", "No ranked candidates" if not self.ranked else None
        if answer == MODEL_REFUSAL and not expected_citations:
            if any(self.validation):
                return "model_refusal", None
            return ("verifier_rejected" if self.validation else "invalid_output"), None
        if not answer.strip():
            return "invalid_output", "Missing response answer"
        return "answered", None


def capture(files: dict[str, Path], cases: list[dict], options: Namespace) -> dict:
    os.environ["OLLAMA_MODEL"] = options.generation_model
    os.environ["RAG_RERANKER_DEVICE"] = options.device
    os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"
    url = options.ollama_url.rstrip("/")
    models = {
        "generation": installed_model(url, options.generation_model),
        "embedding": installed_model(url, options.embedding_model),
    }
    pdf_pages = {
        digest: source_pages(path)
        for digest, path in files.items()
        if path.suffix == ".pdf"
    }
    rows = []
    with isolated_index(files, url, options.embedding_model) as (
        rag,
        documents,
        chunks,
    ):
        from app.core.config import settings
        from app.core.database import db
        from app.core.security import create_tokens
        from app.main import app
        from app.models import Chunk, User
        from app.services.rag import ANSWER_SYSTEM_PROMPT, ModelAnswer
        from sqlalchemy import select
        from torch import set_num_threads

        set_num_threads(1)
        verify_evidence(index_cases(cases), chunks)
        require(rag.cross_encoder is not None, "Cross-encoder unavailable")
        models["reranker"] = {
            "name": settings.RAG_RERANKER_MODEL,
            "revision": settings.RAG_RERANKER_REVISION,
            "device": str(rag.cross_encoder.device),
        }
        actor = db.session.scalars(select(User)).one()
        access_token, _ = create_tokens(actor.id, actor.role.value)
        headers = {"Authorization": f"Bearer {access_token}"}
        params = {"top_k": settings.RAG_TOP_K, "alpha": settings.RAG_HYBRID_ALPHA}
        client = app.test_client()
        for case in cases:
            trace = AskTrace(type(rag), documents)
            start = perf_counter()
            with ExitStack() as stack:
                trace.instrument(stack)
                response = client.post(
                    "/api/ask",
                    json={"question": case["question"], **params},
                    headers=headers,
                )
            duration = (perf_counter() - start) * 1000
            result = response.get_json(silent=True)
            answer = result.get("answer") if isinstance(result, dict) else None
            raw_citations = (
                result.get("citations") if isinstance(result, dict) else None
            )
            citation_fields = {
                "chunk_id",
                "document_id",
                "page_number",
                "source_id",
                "quote",
                "passage",
            }
            shape_ok = (
                isinstance(answer, str)
                and isinstance(raw_citations, list)
                and all(
                    isinstance(item, dict)
                    and citation_fields <= item.keys()
                    and type(item["source_id"]) is int
                    and isinstance(item["quote"], str)
                    and isinstance(item["passage"], str)
                    for item in raw_citations
                )
            )
            if response.status_code == 200 and not shape_ok:
                status, error = "invalid_output", "Malformed response envelope"
            else:
                status, error = trace.classify(
                    response.status_code, answer or "", raw_citations or []
                )
            if not shape_ok:
                answer, raw_citations = "", []
            citations = []
            for item in raw_citations:
                chunk = db.session.get(Chunk, item["chunk_id"])
                digest = documents.get(item["document_id"])
                indexed = bool(
                    chunk
                    and digest
                    and chunk.document_id == item["document_id"]
                    and chunk.page_number == item["page_number"]
                    and chunk.text == item["passage"]
                )
                if indexed and digest in pdf_pages:
                    original_page = pdf_pages[digest].get(item["page_number"], "")
                    indexed = " ".join(item["quote"].split()) in " ".join(
                        original_page.split()
                    )
                citations.append(
                    {
                        "source_id": item["source_id"],
                        "file_sha256": digest,
                        "page": item["page_number"],
                        "passage": item["passage"],
                        "quote": item["quote"],
                        "indexed": indexed,
                    }
                )
            rows.append(
                {
                    "id": case["id"],
                    "status": status,
                    "error": error,
                    "answer": answer,
                    "http_status": response.status_code,
                    "citations": citations,
                    "ranked": trace.ranked,
                    "generation": trace.generation,
                    "refusal_reason": trace.refusal,
                    "latency_ms": duration,
                    "preparation_ms": trace.preparation_ms,
                    "embedding_ms": trace.embedding_ms,
                    "validation_results": trace.validation,
                }
            )
    from hashlib import sha256
    from importlib.metadata import version

    return {
        "version": 1,
        "corpus": options.corpus,
        "mode": "live",
        "manifest_sha256": file_digest(STRESS / "manifest.json"),
        "git_sha": check_output(
            ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT
        ).strip(),
        "hardware": hardware(1, options.device),
        "models": models,
        "parameters": params,
        "configuration": {
            "chunk_size": CHUNK_SIZE,
            "chunk_overlap": CHUNK_OVERLAP,
            "minimum_logit": settings.RAG_RERANKER_MIN_LOGIT,
            "cache": False,
            "concurrency": 1,
            "system_prompt_sha256": sha256(ANSWER_SYSTEM_PROMPT.encode()).hexdigest(),
            "format": ModelAnswer.model_json_schema(),
            "packages": {
                pkg: version(pkg)
                for pkg in ("Flask", "chromadb", "torch", "sentence-transformers")
            },
        },
        "cases": rows,
    }
