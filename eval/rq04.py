"""Verify retrieval through authenticated loopback HTTP and direct calls on frozen data."""

import argparse
import logging
import os
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import version
from math import isclose, isfinite
from pathlib import Path
from random import Random
from subprocess import check_output
from time import perf_counter
from unittest.mock import patch

from benchmark import (
    HYBRID_POOL,
    RANK_DEPTH,
    hardware,
    installed_model,
    percentile,
    scores,
)
from check_index import isolated_index, verify_evidence
from rq02 import loopback, save
from rq02_capture import ask_transport
from rq02_dataset import STRESS, file_digest, index_cases, load_corpora
from rq03 import CONTROLS
from rq03_trace import DiagnosticTrace
from validate import require

EMBEDDING = "nomic-embed-text:latest"
GENERATOR = "llama3.2:1b"
RETRIEVAL_ONLY = "RQ-04 retrieval capture"


def measured_ranks(rows, case):
    matches = [
        {
            key
            for key in case.evidence
            if key.file_sha256 == row["file_sha256"]
            and key.page == row["page"]
            and key.passage in row["passage"]
        }
        for row in rows
    ]
    recall, mrr = scores(matches, case.evidence) if case.evidence else (None, None)
    return {
        "recall_at_5": recall,
        "mrr_at_10": mrr,
        "relevant_ranks": [index for index, hits in enumerate(matches, 1) if hits],
    }


def check_trace(details, documents, depth):
    candidates = details["candidates"]
    final = details["final"]
    (batch,) = details["pair_batches"]
    ids = [row["chunk_id"] for row in candidates]
    allowed = set(documents)
    require(
        set(details["retrieval_settings"]["document_ids"]) == allowed, "Scope mismatch"
    )
    require(len(ids) == len(set(ids)), "Duplicate fused candidate")
    for stage in ("dense_search", "sparse_search", "candidates", "final"):
        require(
            all(
                row["document_id"] in allowed and isfinite(row["score"])
                for row in details[stage]
            ),
            f"{stage}: out-of-scope or invalid score",
        )
    dense = details["dense_search_rrf"]
    sparse = details["sparse_search_rrf"]
    expected = dict(dense)
    for key, score in sparse.items():
        expected[key] = expected.get(key, 0) + score
    require(
        ids == sorted(expected, key=expected.__getitem__, reverse=True)[:HYBRID_POOL]
        and all(isclose(row["score"], expected[row["chunk_id"]]) for row in candidates),
        "RRF score-to-passage mapping changed",
    )
    logits = batch["logits"]
    require(
        len(logits) == len(candidates)
        and all(score is not None for score in logits)
        and batch["text_sha256"]
        == [sha256(row["passage"].encode()).hexdigest() for row in candidates],
        "Invalid reranker pairs or logits",
    )
    rank = sorted(
        zip(logits, candidates, strict=True), key=lambda item: item[0], reverse=True
    )
    require(
        final == [{**row, "logit": score} for score, row in rank[:depth]],
        "Logits were not restored to the correct candidates",
    )
    (vector,) = details["vectors"]
    require(vector["finite"] and vector["shape"] == 768, "Invalid query embedding")
    if context := details.get("context"):
        require(
            list(context["sources"].values())
            == [row["chunk_id"] for row in final[: len(context["sources"])]],
            "Context sources were reordered",
        )
    return tuple(
        details[key] for key in ("candidates", "final", "vectors", "pair_batches")
    )


def pair_controls(rag, cases, candidate_texts):
    """Verify real sorting and preprocessing, including a pair beyond the token limit."""
    from types import SimpleNamespace

    encoder = rag.cross_encoder
    controls = {}
    for case in cases:
        if case.id in CONTROLS:
            controls[case.id] = DiagnosticTrace.reranker_probe(
                rag,
                case.question,
                [SimpleNamespace(text=text) for text in candidate_texts[case.id]],
            )
    for key, result in controls.items():
        require(
            result["finite"]
            and result["permutation_rank_equal"]
            and result["singleton_rank_equal"]
            and result["permutation_max_delta"] < 1e-4
            and result["singleton_max_delta"] < 1e-4,
            f"{key}: batching changed score association",
        )

    question = "Which handbook contains the policy?"
    long = "handbook " * (2 * encoder.max_length)
    pairs = [(question, long + tail) for tail in ("car rental", "sick leave")]
    untruncated = len(encoder.tokenizer(*pairs[0], truncation=False)["input_ids"])
    features = encoder.preprocess(pairs)["input_ids"]
    length = features.shape[-1]
    logits = [float(score) for score in encoder.predict(pairs, show_progress_bar=False)]
    require(
        untruncated > length == encoder.max_length
        and features[0].equal(features[1])
        and all(map(isfinite, logits))
        and isclose(*logits, abs_tol=1e-5),
        "Over-limit pairs did not truncate to matching inputs and finite logits",
    )
    return {
        "permutation_and_singleton": controls,
        "over_limit_tokens": untruncated,
        "retained_tokens": length,
        "truncated_pair_logit_delta": abs(logits[0] - logits[1]),
    }


def encoder_probe(rag, cases, candidate_texts):
    """Compare the same pinned FP32 weights with stock CPU and CPU without fused MHA."""
    import resource

    import torch
    from app.core.config import settings
    from sentence_transformers import CrossEncoder

    def measure(encoder):
        results = []
        for case in cases:
            pairs = [(case.question, text) for text in candidate_texts[case.id]]
            start = perf_counter()
            logits = [float(x) for x in encoder.predict(pairs, show_progress_bar=False)]
            elapsed = (perf_counter() - start) * 1000
            results.append((logits, elapsed))
        return results

    def order(logits):
        return sorted(range(len(logits)), key=logits.__getitem__, reverse=True)

    mps = measure(rag.cross_encoder)
    cpu = CrossEncoder(
        settings.RAG_RERANKER_MODEL,
        device="cpu",
        revision=settings.RAG_RERANKER_REVISION,
        default_activation_function=torch.nn.Identity(),
    )
    stock = measure(cpu)
    original = torch.backends.mha.get_fastpath_enabled()
    try:
        torch.backends.mha.set_fastpath_enabled(False)
        unfused = measure(cpu)
    finally:
        torch.backends.mha.set_fastpath_enabled(original)

    def compare(result):
        failures = 0
        differences, latencies = [], []
        ranks_equal = tops_equal = 0
        for (reference, _), (logits, latency) in zip(mps, result, strict=True):
            if len(logits) != len(reference) or not all(map(isfinite, logits)):
                failures += 1
                continue
            differences.extend(
                abs(a - b) for a, b in zip(reference, logits, strict=True)
            )
            ranks_equal += order(reference) == order(logits)
            tops_equal += order(reference)[:5] == order(logits)[:5]
            latencies.append(latency)
        return {
            "failures": failures,
            "full_rank_agreement_with_mps": ranks_equal,
            "top_five_order_agreement_with_mps": tops_equal,
            "max_absolute_logit_delta": max(differences, default=None),
            "p50_predict_ms": percentile(latencies, 0.5),
            "p95_predict_ms": percentile(latencies, 0.95),
        }

    require(
        all(all(map(isfinite, logits)) for logits, _ in mps), "Non-finite MPS reference"
    )
    return {
        "cases": len(cases),
        "stock_cpu_mha_fastpath": original,
        "mps": compare(mps),
        "stock_cpu": compare(stock),
        "cpu_without_mha_fastpath": compare(unfused),
        "process_peak_rss_bytes_macos": resource.getrusage(
            resource.RUSAGE_SELF
        ).ru_maxrss,
    }


def residency_probe(rag, url, cases, documents, alpha, depth):
    """Compare the same input with Llama absent and resident, checking /api/ps."""
    import requests

    def loaded():
        response = requests.get(url + "/api/ps", timeout=10)
        response.raise_for_status()
        return sorted(model["name"] for model in response.json()["models"])

    def set_residency(keep_alive):
        response = requests.post(
            url + "/api/generate",
            json={"model": GENERATOR, "keep_alive": keep_alive},
            timeout=60,
        )
        response.raise_for_status()

    def ranked(case):
        candidates = rag.hybrid_search(
            case.question, alpha=alpha, document_ids=tuple(documents)
        )
        return rag.rerank(case.question, candidates, top_k=depth)

    set_residency(0)
    idle = loaded()
    require(GENERATOR not in idle, "Generator failed to unload")
    baseline = {case.id: rag.embed_text(case.question) for case in cases}
    idle_ranks = {case.id: ranked(case) for case in cases}
    set_residency("5m")
    warm = loaded()
    require(GENERATOR in warm, "Generator failed to load")
    try:
        deltas = {}
        residency = []
        rank_matches = {}
        for case in cases:
            vector = rag.embed_text(case.question)
            require(
                len(vector) == 768 and all(map(isfinite, vector)),
                "Invalid warm embedding",
            )
            deltas[case.id] = max(
                abs(a - b) for a, b in zip(baseline[case.id], vector, strict=True)
            )
            rank_matches[case.id] = ranked(case) == idle_ranks[case.id]
            residency.append(loaded())
    finally:
        set_residency(0)
    return {
        "idle_models": idle,
        "before_warm_queries": warm,
        "after_warm_queries": residency,
        "embedding_max_absolute_delta": deltas,
        "ranks_and_scores_equal": rank_matches,
    }


def verify(cases, documents, rag):
    from app.core.config import settings
    from app.core.database import db
    from app.core.security import create_tokens
    from app.main import app
    from app.models import User
    from app.services.rag import VerifiedAnswer
    from sqlalchemy import select

    actor = db.session.scalars(select(User)).one()
    token, _ = create_tokens(actor.id, actor.role.value)
    headers = {"Authorization": f"Bearer {token}"}
    db.session.remove()
    depth, alpha = settings.RAG_TOP_K, settings.RAG_HYBRID_ALPHA
    references, candidate_texts, results = {}, {}, {}
    shuffle = list(cases)
    Random(318).shuffle(shuffle)
    if cases[0].id.startswith("IF-"):
        by_id = {case.id: case for case in cases}
        controls = [*CONTROLS[:2], CONTROLS[0], *CONTROLS[2:], *reversed(CONTROLS)]
        sequences = (cases, shuffle, [by_id[key] for key in controls])
    else:
        sequences = (cases, shuffle, list(reversed(cases)))

    checks = Counter()
    failures = []
    for run, sequence in enumerate(sequences):
        # The real route runs through prepare_answer. Only its subsequent generation
        # boundary returns a marker, so this diagnostic never runs a synthesis workload.
        with ask_transport(app, "http") as ask:
            for case in sequence:
                trace = DiagnosticTrace(type(rag), documents)
                with ExitStack() as stack:
                    trace.instrument(stack)
                    stack.enter_context(
                        patch.object(
                            type(rag),
                            "generate_answer",
                            return_value=VerifiedAnswer(RETRIEVAL_ONLY, []),
                        )
                    )
                    start = perf_counter()
                    http, response = ask(
                        {"question": case.question, "top_k": depth, "alpha": alpha},
                        headers,
                    )
                    http_ms = (perf_counter() - start) * 1000
                try:
                    require(
                        http == 200 and response["answer"] == RETRIEVAL_ONLY,
                        f"Retrieval-only request failed (HTTP {http})",
                    )
                    signature = check_trace(trace.details, documents, depth)
                    checks["http_retrieval"] += 1
                    if run:
                        require(
                            signature == references.get(case.id),
                            "Repeat ranking or scores changed",
                        )
                        checks["repeat_exact"] += 1
                        continue
                    direct = DiagnosticTrace(type(rag), documents)
                    with ExitStack() as stack:
                        direct.instrument(stack)
                        candidates = rag.hybrid_search(
                            case.question, alpha=alpha, document_ids=tuple(documents)
                        )
                        rag.rerank(case.question, candidates, top_k=RANK_DEPTH)
                    candidate, final, vector, batch = check_trace(
                        direct.details, documents, RANK_DEPTH
                    )
                    require(
                        signature == (candidate, final[:depth], vector, batch),
                        "Direct/API mismatch",
                    )
                    checks["direct_api_exact"] += 1
                    references[case.id] = signature
                    candidate_texts[case.id] = [item.text for item in candidates]
                    results[case.id] = {
                        "id": case.id,
                        "should_abstain": case.should_abstain,
                        **measured_ranks(final, case),
                        "top_five_files": [
                            documents[row["document_id"]] for row in final[:depth]
                        ],
                        "http_retrieval_ms": http_ms,
                        "rerank_ms": trace.details["stages"]["rerank"],
                    }
                except (ValueError, RuntimeError, KeyError, TypeError) as error:
                    failures.append({"id": case.id, "run": run, "issue": str(error)})
                    if http is None:
                        return results, candidate_texts, checks, failures
    fingerprints = {reference[2][0]["sha256"] for reference in references.values()}
    require(
        len(fingerprints) == len(references),
        "Distinct queries produced duplicate embeddings",
    )
    return results, candidate_texts, checks, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", choices=("original", "stress"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ollama-url", type=loopback, default="http://127.0.0.1:11435")
    args = parser.parse_args()
    os.environ.update(
        RAG_RERANKER_DEVICE="mps",
        OLLAMA_MODEL=GENERATOR,
        REDIS_URL="redis://127.0.0.1:1/0",
    )
    logging.basicConfig(level=logging.WARNING)
    files, original, stress = load_corpora()
    cases = index_cases(original if args.corpus == "original" else stress)
    files = {
        digest: path
        for digest, path in files.items()
        if (path.parent == STRESS / "corpus") == (args.corpus == "stress")
    }
    with isolated_index(files, args.ollama_url, EMBEDDING) as (rag, documents, chunks):
        from app.core.config import settings
        from torch import set_num_threads

        set_num_threads(1)
        verify_evidence(cases, chunks)
        require(rag.cross_encoder is not None, "Pinned MPS encoder unavailable")
        results, candidate_texts, checks, failures = verify(cases, documents, rag)
        report = {
            "corpus": args.corpus,
            "captured_at_utc": datetime.now(UTC).isoformat(),
            "base_commit": check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "manifest_sha256": file_digest(STRESS / "manifest.json"),
            "hardware": hardware(1, "mps"),
            "packages": {
                pkg: version(pkg)
                for pkg in (
                    "torch",
                    "transformers",
                    "sentence-transformers",
                    "chromadb",
                )
            },
            "models": {
                "embedding": installed_model(args.ollama_url, EMBEDDING),
                "generation": installed_model(args.ollama_url, GENERATOR),
                "reranker": settings.RAG_RERANKER_MODEL,
                "reranker_revision": settings.RAG_RERANKER_REVISION,
                "reranker_max_length": rag.cross_encoder.max_length,
            },
            "configuration": {
                "alpha": settings.RAG_HYBRID_ALPHA,
                "api_depth": settings.RAG_TOP_K,
            },
            "files": {digest: path.name for digest, path in files.items()},
            "expected": len(cases),
            "checks": dict(checks),
            "failures": failures,
            "cases": list(results.values()),
        }
        save(args.output, report)
        require(
            not failures and len(results) == len(cases),
            "See recorded retrieval failures",
        )
        if args.corpus == "original":
            controls = [case for case in cases if case.id in CONTROLS]
            report["residency"] = residency_probe(
                rag,
                args.ollama_url,
                controls,
                documents,
                settings.RAG_HYBRID_ALPHA,
                settings.RAG_TOP_K,
            )
            save(args.output, report)
            residency = report["residency"]
            require(
                all(GENERATOR in loaded for loaded in residency["after_warm_queries"])
                and all(residency["ranks_and_scores_equal"].values())
                and not any(residency["embedding_max_absolute_delta"].values()),
                "Generator residency changed retrieval or the generator was evicted",
            )
            report["encoder_controls"] = pair_controls(rag, cases, candidate_texts)
            save(args.output, report)
            report["encoder_comparison"] = encoder_probe(rag, cases, candidate_texts)
            save(args.output, report)


if __name__ == "__main__":
    main()
