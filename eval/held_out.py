"""Preflight the selected profile or capture one final holdout into a new file."""

import argparse
import inspect
import json
import os
import platform
import subprocess
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import wraps
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from answer_quality import span_matches
from benchmark import (
    ALPHA,
    HYBRID_POOL,
    MODES,
    RANK_DEPTH,
    hardware,
    installed_model,
    retrieve,
)
from check_index import CHUNK_OVERLAP, CHUNK_SIZE, isolated_index, verify_evidence
from rq02_capture import AskTrace, ask_transport
from validate import ROOT, Case, require, validate_corpus

GENERATOR = "qwen3:4b-instruct-2507-q4_K_M"
EMBEDDING = "nomic-embed-text:v1.5"
URL = "http://127.0.0.1:11434"
DEVICE = "mps"


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def ranking(rag, mode: str, case: Case, documents: dict[str, str]) -> dict:
    start = perf_counter()
    try:
        found = retrieve(rag, mode, case.question, tuple(documents), None)
    except (OSError, RuntimeError, ValueError) as error:
        return {"error": type(error).__name__}
    elapsed = (perf_counter() - start) * 1000
    return {
        "ms": elapsed,
        "ranks": [
            [
                number
                for number, key in enumerate(case.evidence, 1)
                if (key.file_sha256, key.page)
                == (documents[result.document_id], result.page_number)
                and key.passage in result.text
            ]
            for result in found
        ],
    }


def answer(
    rag, ask, headers: dict, case: Case, files: dict, documents: dict, chunks: dict
) -> dict:
    trace = AskTrace(type(rag), documents)
    retrieval_ms = 0.0

    def measure(operation):
        @wraps(operation)
        def observed(*args, **kwargs):
            nonlocal retrieval_ms
            start = perf_counter()
            try:
                return operation(*args, **kwargs)
            finally:
                retrieval_ms += (perf_counter() - start) * 1000

        return observed

    with ExitStack() as stack:
        trace.instrument(stack)
        for name in ("hybrid_search", "rerank"):
            stack.enter_context(
                patch.object(type(rag), name, measure(getattr(type(rag), name)))
            )
        start = perf_counter()
        http_status, result = ask({"question": case.question}, headers)
        elapsed = (perf_counter() - start) * 1000
    result = result or {}
    text = result.get("answer", "")
    citations = result.get("citations", [])
    status, _ = trace.classify(http_status, text, citations)
    if http_status == 200:
        require(result.get("cached") is False, "Unexpected cache status")
    return {
        "status": status,
        "http_status": http_status,
        "cached": result.get("cached"),
        "retrieval_ms": retrieval_ms,
        "retrieval_preparation_ms": trace.preparation_ms,
        "total_ms": elapsed,
        "generation_attempts": len(trace.generation),
        "generation_stops": [item.get("done_reason") for item in trace.generation],
        "verification": trace.validation,
        "top_logit": trace.ranked[0]["reranker_score"] if trace.ranked else None,
        "answer": text,
        "citations": [
            {
                "source_id": item["source_id"],
                "file": files[documents[item["document_id"]]].name,
                "page": item["page_number"],
                "quote": item["quote"],
                "span_match": span_matches(
                    item["quote"],
                    item["page_number"],
                    item["passage"],
                    chunks[documents[item["document_id"]]],
                ),
            }
            for item in citations
        ],
    }


def capture(output: Path | None) -> None:
    preflight = output is None
    os.environ.update(
        ANSWER_CACHE_ENABLED="false",
        LANGFUSE_ENABLED="false",
        OLLAMA_MODEL=GENERATOR,
        OLLAMA_BASE_URL=URL,
        LLM_MODEL=GENERATOR,
        EMBEDDING_MODEL=EMBEDDING,
        RAG_RERANKER_DEVICE=DEVICE,
        HF_HUB_OFFLINE="1",
        ENVIRONMENT="testing",
    )
    files, development = validate_corpus(development_only=True)
    models = {
        key: installed_model(URL, name)
        for key, name in (("generator", GENERATOR), ("embedding", EMBEDDING))
    }
    with isolated_index(files, URL, EMBEDDING) as (rag, documents, chunks):
        from app.core.config import settings
        from app.core.database import db
        from app.core.security import create_tokens
        from app.main import app
        from app.models import User
        from app.services import answer_recovery
        from app.services import rag as pipeline
        from sqlalchemy import select
        from torch import set_num_threads

        set_num_threads(1)
        require(
            not settings.ANSWER_CACHE_ENABLED
            and (
                settings.RAG_TOP_K,
                settings.RAG_HYBRID_ALPHA,
                settings.RAG_RERANKER_MIN_LOGIT,
            )
            == (5, ALPHA, 3.5)
            and settings.RAG_RERANKER_MODEL == "cross-encoder/ms-marco-MiniLM-L-6-v2"
            and settings.RAG_RERANKER_REVISION
            == "c5ee24cb16019beea0893ab7796b1df96625c6b8"
            and settings.RAG_CHUNK_SIZE == CHUNK_SIZE
            and settings.RAG_CHUNK_OVERLAP == CHUNK_OVERLAP
            and pipeline.RRF_K == 60
            and inspect.signature(type(rag).hybrid_search).parameters["top_k"].default
            == HYBRID_POOL,
            "The selected settings differ from the frozen benchmark profile",
        )
        encoder = rag.cross_encoder
        require(
            encoder is not None and encoder.device.type == DEVICE,
            "Pinned MPS reranker unavailable",
        )
        models["reranker"] = {
            "name": settings.RAG_RERANKER_MODEL,
            "revision": settings.RAG_RERANKER_REVISION,
        }
        actor = db.session.scalars(select(User)).one()
        token, _ = create_tokens(actor.id, actor.role.value)
        headers = {"Authorization": f"Bearer {token}"}
        db.session.remove()

        with ask_transport(app, "http") as ask:
            warmup = next(case for case in development if case.id == "IF-017")
            for mode in MODES:
                require(
                    "error" not in ranking(rag, mode, warmup, documents),
                    f"{mode} warmup failed",
                )
            warmup_answer = answer(rag, ask, headers, warmup, files, documents, chunks)
            require(
                warmup_answer["status"] == "answered"
                and warmup_answer["generation_attempts"] > 0,
                f"Development warmup did not exercise generation successfully: {warmup_answer['status']}",
            )
            if preflight:
                print("Development preflight passed.", flush=True)
                return

            displays = json.loads(
                subprocess.check_output(
                    ["system_profiler", "SPDisplaysDataType", "-json"]
                )
            )["SPDisplaysDataType"]
            metadata = {
                "split": "held_out",
                "started_at_utc": datetime.now(UTC).isoformat(),
                "base_commit": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], text=True
                ).strip(),
                "runner_sha256": digest(Path(__file__).read_bytes()),
                "question_file_sha256": digest((ROOT / "questions.jsonl").read_bytes()),
                "corpus_sha256": digest("\n".join(sorted(files)).encode()),
                "documents": len(documents),
                "chunks": sum(map(len, chunks.values())),
                "models": models,
                "hardware": {
                    **hardware(1, DEVICE),
                    "gpu": [
                        {"name": item["_name"], "cores": item.get("sppci_cores")}
                        for item in displays
                    ],
                    "memory_bytes": int(
                        subprocess.check_output(["sysctl", "-n", "hw.memsize"])
                    ),
                },
                "python": platform.python_version(),
                "packages": {
                    name: version(name)
                    for name in (
                        "chromadb",
                        "flask",
                        "rank-bm25",
                        "sentence-transformers",
                        "sqlalchemy",
                        "tiktoken",
                        "torch",
                        "transformers",
                    )
                },
                "parameters": {
                    "chunk_size": CHUNK_SIZE,
                    "chunk_overlap": CHUNK_OVERLAP,
                    "retrieval_depth": RANK_DEPTH,
                    "hybrid_pool": HYBRID_POOL,
                    "dense_weight": ALPHA,
                    "rrf_k": pipeline.RRF_K,
                    "answer_top_k": settings.RAG_TOP_K,
                    "minimum_logit": settings.RAG_RERANKER_MIN_LOGIT,
                    "answer_cache": settings.ANSWER_CACHE_ENABLED,
                    "warmup_case": warmup.id,
                    "generation_options": pipeline.GENERATION_OPTIONS,
                    "retry_tokens": pipeline.RETRY_TOKENS,
                    "system_prompt_sha256": digest(
                        pipeline.ANSWER_SYSTEM_PROMPT.encode()
                    ),
                    "retry_prompt_sha256": digest(pipeline.RETRY_SYSTEM.encode()),
                    "pipeline_sha256": digest(Path(pipeline.__file__).read_bytes()),
                    "answer_recovery_sha256": digest(
                        Path(answer_recovery.__file__).read_bytes()
                    ),
                },
            }
            _, cases = validate_corpus()
            held_out = [case for case in cases if case.split == "held_out"]
            verify_evidence(held_out, chunks)
            with output.open("x", encoding="utf-8") as stream:
                print(json.dumps(metadata, sort_keys=True), file=stream, flush=True)
                for case in held_out:
                    row = {
                        "id": case.id,
                        "absent": case.should_abstain,
                        "gold_passages": len(case.evidence),
                        "retrieval": {
                            mode: ranking(rag, mode, case, documents) for mode in MODES
                        },
                        "pipeline": answer(
                            rag, ask, headers, case, files, documents, chunks
                        ),
                    }
                    print(json.dumps(row, sort_keys=True), file=stream, flush=True)
                    print(case.id, row["pipeline"]["status"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--preflight", action="store_true")
    action.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    capture(arguments.output)
