"""Measure the production retrievers on the audited development split."""

import argparse
import json
import logging
import os
import platform
import subprocess
import time
from collections.abc import Sequence
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from statistics import mean
from typing import TYPE_CHECKING
from urllib.request import urlopen

from check_index import CHUNK_OVERLAP, CHUNK_SIZE, isolated_index, verify_evidence
from validate import ROOT, Case, Evidence, require, validate_corpus

if TYPE_CHECKING:
    from app.services.rag import RAGService, SearchResult

MODES = ("bm25", "dense", "hybrid_rrf", "hybrid_cross_encoder")
RERANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2"
RERANKER_REVISION = "c5ee24cb16019beea0893ab7796b1df96625c6b8"
RANK_DEPTH = 10
HYBRID_POOL = 20
ALPHA = 0.7
WARMUPS = 1
logger = logging.getLogger(__name__)


def scores(
    ranks: Sequence[set[Evidence]], gold: Sequence[Evidence]
) -> tuple[float, float]:
    """Score distinct relevant passages, irrespective of overlapping indexed chunks."""
    if not gold:
        raise ValueError("Abstention cases have no retrieval metric")
    targets = set(gold)
    hits = set().union(*ranks[:5]) & targets
    first = next(
        (1 / rank for rank, matches in enumerate(ranks[:10], 1) if targets & matches),
        0.0,
    )
    return len(hits) / len(targets), first


def percentile(samples: Sequence[float], fraction: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    position = (len(ordered) - 1) * fraction
    left = int(position)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (position - left)


def installed_model(url: str, model: str) -> dict:
    with urlopen(url.rstrip("/") + "/api/tags", timeout=10) as response:
        entries = json.load(response)["models"]
    tag = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
    match = next((entry for entry in entries if entry["name"] in (model, tag)), None)
    require(match is not None, f"Ollama model {model!r} is not installed")
    with urlopen(url.rstrip("/") + "/api/version", timeout=10) as response:
        ollama_version = json.load(response)["version"]
    return {
        "name": match["name"],
        "digest": match["digest"],
        "ollama_version": ollama_version,
    }


def hardware(threads: int, device: str) -> dict:
    cpu = platform.processor()
    if platform.system() == "Darwin":
        result = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            check=False,
            capture_output=True,
            text=True,
        )
        cpu = result.stdout.strip() or cpu
    return {
        "os": platform.platform(),
        "architecture": platform.machine(),
        "cpu": cpu,
        "logical_cores": os.cpu_count(),
        "reranker_device": device,
        "torch_threads": threads,
    }


def retrieve(
    rag: "RAGService",
    mode: str,
    question: str,
    document_ids: tuple[str, ...],
    reranker_failure: str | None,
) -> list["SearchResult"]:
    if mode == "bm25":
        return rag.sparse_search(question, RANK_DEPTH, document_ids=document_ids)
    if mode == "dense":
        return rag.dense_search(question, RANK_DEPTH, document_ids=document_ids)
    if mode == "hybrid_rrf":
        return rag.hybrid_search(
            question, HYBRID_POOL, ALPHA, document_ids=document_ids
        )[:RANK_DEPTH]
    if reranker_failure or rag.cross_encoder is None:
        raise RuntimeError(reranker_failure or "Cross-encoder unavailable")
    candidates = rag.hybrid_search(
        question, HYBRID_POOL, ALPHA, document_ids=document_ids
    )
    return rag.rerank(question, candidates, top_k=RANK_DEPTH)


def measure(
    rag: "RAGService",
    mode: str,
    case: Case,
    files_by_id: dict[str, str],
    reranker_failure: str | None,
) -> dict:
    start = time.perf_counter_ns()
    try:
        found = retrieve(rag, mode, case.question, tuple(files_by_id), reranker_failure)
    except Exception as error:
        latency = (time.perf_counter_ns() - start) / 1_000_000
        logger.exception("Retrieval failed for %s in %s", case.id, mode)
        return {
            "id": case.id,
            "should_abstain": case.should_abstain,
            "error": f"{type(error).__name__}: {error}",
            "latency_ms": latency,
        }
    latency = (time.perf_counter_ns() - start) / 1_000_000
    ranks = [
        {
            key
            for key in case.evidence
            if key.file_sha256 == files_by_id[result.document_id]
            and key.page == result.page_number
            and key.passage in result.text
        }
        for result in found
    ]
    recall, mrr = (None, None) if case.should_abstain else scores(ranks, case.evidence)
    return {
        "id": case.id,
        "should_abstain": case.should_abstain,
        "latency_ms": latency,
        "retrieved": len(found),
        "recall_at_5": recall,
        "mrr_at_10": mrr,
        "relevant_ranks": [rank for rank, matches in enumerate(ranks, 1) if matches],
    }


def summarize(records: list[dict]) -> dict:
    successful = [row for row in records if "error" not in row]
    answerable = [row for row in records if not row["should_abstain"]]
    latency = [row["latency_ms"] for row in successful]
    return {
        "samples": len(records),
        "answerable_samples": len(answerable),
        "abstention_samples": len(records) - len(answerable),
        "successful_samples": len(successful),
        "failures": len(records) - len(successful),
        "recall_at_5": mean(row.get("recall_at_5", 0) for row in answerable),
        "mrr_at_10": mean(row.get("mrr_at_10", 0) for row in answerable),
        "p50_ms": percentile(latency, 0.50),
        "p95_ms": percentile(latency, 0.95),
    }


def run(options: argparse.Namespace) -> dict:
    files, cases = validate_corpus()
    development = [case for case in cases if case.split == "development"]
    model = installed_model(options.ollama_url, options.embedding_model)
    with isolated_index(files, options.ollama_url, options.embedding_model) as (
        rag,
        files_by_id,
        chunks,
    ):
        from huggingface_hub import snapshot_download
        from sentence_transformers import CrossEncoder
        from torch import set_num_threads

        verify_evidence(development, chunks)
        set_num_threads(options.threads)
        try:
            # Use an explicitly pinned real encoder in the production reranking path.
            snapshot = snapshot_download(
                RERANKER, revision=RERANKER_REVISION, local_files_only=True
            )
            rag._cross_encoder = CrossEncoder(
                snapshot, device=options.device, local_files_only=True
            )
            rag._cross_encoder_loaded = True
            reranker_failure = None
        except (OSError, RuntimeError, ValueError) as error:
            reranker_failure = str(error)

        modes = {}
        for mode in MODES:
            warmup = [
                measure(rag, mode, case, files_by_id, reranker_failure)
                for case in development[:WARMUPS]
            ]
            timings = [
                measure(rag, mode, case, files_by_id, reranker_failure)
                for case in development
            ]
            modes[mode] = {
                "summary": summarize(timings),
                "warmups": warmup,
                "per_query": timings,
            }

    return {
        "split": "development",
        "finished_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus_sha256": sha256("\n".join(sorted(files)).encode()).hexdigest(),
        "questions_sha256": sha256((ROOT / "questions.jsonl").read_bytes()).hexdigest(),
        "documents": len(files),
        "chunks": sum(len(items) for items in chunks.values()),
        "models": {
            "embedding": model,
            "cross_encoder": {"name": RERANKER, "revision": RERANKER_REVISION},
        },
        "versions": {
            package: version(package)
            for package in (
                "chromadb",
                "rank-bm25",
                "sentence-transformers",
                "torch",
                "tiktoken",
            )
        },
        "python": platform.python_version(),
        "hardware": hardware(options.threads, options.device),
        "parameters": {
            "rank_depth": RANK_DEPTH,
            "reranker_candidate_depth": HYBRID_POOL,
            "hybrid_candidate_depth": HYBRID_POOL,
            "rrf_k": 60,
            "dense_weight": ALPHA,
            "warmup_queries_per_mode": WARMUPS,
            "chunk_size": CHUNK_SIZE,
            "chunk_overlap": CHUNK_OVERLAP,
            "answer_cache": False,
            "latency_scope": "successful queries including abstentions",
            "failed_answerable_scoring": "zero",
            "percentile_method": "linear interpolation",
        },
        "modes": modes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--embedding-model", default="nomic-embed-text")
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--device", default="cpu", help="Cross-encoder device")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.threads < 1:
        parser.error("--threads must be positive")
    try:
        report = run(options)
        options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")

    failed = False
    for mode, result in report["modes"].items():
        print(mode, json.dumps(result["summary"]))
        failed |= bool(
            result["summary"]["failures"]
            or any("error" in row for row in result["warmups"])
        )
    if failed:
        parser.exit(1, f"Retrieval failures recorded in {options.output}\n")


if __name__ == "__main__":
    main()
