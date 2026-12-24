"""Measure Task 10 evidence decisions on the audited development split."""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path

from benchmark import hardware, installed_model
from check_index import isolated_index, verify_evidence
from validate import ROOT, validate_corpus


def counts(rows: list[dict], accepted: set[str]) -> dict:
    return {
        "accepted": len(accepted),
        "false_refusals": sum(
            not row["should_abstain"] and row["id"] not in accepted for row in rows
        ),
        "absent_cases_sent_to_generation": sum(
            row["should_abstain"] and row["id"] in accepted for row in rows
        ),
    }


def calibrate(options: argparse.Namespace) -> dict:
    files, cases = validate_corpus()
    development = [case for case in cases if case.split == "development"]
    embedding = installed_model(options.ollama_url, options.embedding_model)
    generator = (
        installed_model(options.ollama_url, options.generation_model)
        if options.generation_model
        else None
    )

    with isolated_index(files, options.ollama_url, options.embedding_model) as (
        rag,
        files_by_id,
        chunks,
    ):
        from app.core.config import settings
        from app.services.rag import (
            EVIDENCE_CHECK_UNAVAILABLE,
            LOW_CONFIDENCE,
            MODEL_REFUSAL,
            RRF_K,
            RAGService,
        )
        from torch import set_num_threads

        verify_evidence(development, chunks)
        set_num_threads(1)
        settings.RAG_RERANKER_DEVICE = options.device
        if rag.cross_encoder is None:
            raise ValueError("Calibration requires the configured cross-encoder")
        fallback = RAGService()
        fallback._cross_encoder = None
        fallback._cross_encoder_loaded = True
        if options.generation_model:
            rag.model = options.generation_model

        document_ids = tuple(files_by_id)
        parameters = {"document_ids": document_ids, "alpha": settings.RAG_HYBRID_ALPHA}
        rows = []
        for case in development:
            candidates = rag.hybrid_search(case.question, **parameters)
            ranked = rag.rerank(case.question, candidates, top_k=settings.RAG_TOP_K)
            answer = rag.prepare_answer(
                case.question, top_k=settings.RAG_TOP_K, **parameters
            )
            missing = fallback.prepare_answer(
                case.question, top_k=settings.RAG_TOP_K, **parameters
            )
            row = {
                "id": case.id,
                "should_abstain": case.should_abstain,
                "top_reranker_logit": ranked[0].reranker_score if ranked else None,
                "top_rrf_normalized": candidates[0].score * (RRF_K + 1)
                if candidates
                else None,
                "decision": "accept"
                if answer.refusal is None
                else "insufficient_evidence"
                if answer.refusal == LOW_CONFIDENCE
                else "unavailable",
                "without_reranker": "unavailable"
                if missing.refusal == EVIDENCE_CHECK_UNAVAILABLE
                else "insufficient_evidence",
                "covered_gold_passages": sum(
                    any(
                        key.passage in result.text
                        and result.page_number == key.page
                        and files_by_id[result.document_id] == key.file_sha256
                        and result.chunk_id in answer.chunk_ids
                        for result in ranked
                    )
                    for key in case.evidence
                ),
            }
            if answer.refusal is None and generator:
                generated = rag.generate_answer(case.question, answer.context)
                row["generated_answer"] = generated
                row["generated_abstention"] = (
                    generated.strip().strip('"').rstrip(".").casefold()
                    == MODEL_REFUSAL.rstrip(".").casefold()
                )
            rows.append(row)

    absent_scores = [
        row["top_reranker_logit"]
        for row in rows
        if row["should_abstain"] and row["top_reranker_logit"] is not None
    ]
    suggested = math.ceil((max(absent_scores) + 0.2) * 2) / 2
    tested = sorted({0.4, 2.0, suggested, settings.RAG_RERANKER_MIN_LOGIT, 4.0, 5.0})
    comparisons = [
        {
            "minimum_logit": cutoff,
            **counts(
                rows,
                {
                    row["id"]
                    for row in rows
                    if row["top_reranker_logit"] is not None
                    and row["top_reranker_logit"] >= cutoff
                },
            ),
        }
        for cutoff in tested
    ]
    accepted = {row["id"] for row in rows if row["decision"] == "accept"}
    observed_generation = [row for row in rows if "generated_answer" in row]
    return {
        "split": "development",
        "hardware": hardware(1, options.device),
        "questions_sha256": sha256((ROOT / "questions.jsonl").read_bytes()).hexdigest(),
        "models": {
            "embedding": embedding,
            "cross_encoder": {
                "name": settings.RAG_RERANKER_MODEL,
                "revision": settings.RAG_RERANKER_REVISION,
            },
            "generator": generator,
        },
        "parameters": {
            "rrf_k": RRF_K,
            "hybrid_alpha": settings.RAG_HYBRID_ALPHA,
            "retrieval_depth": 20,
            "context_chunks": settings.RAG_TOP_K,
        },
        "threshold_sweep": comparisons,
        "reranker": {
            "max_absent_logit": max(absent_scores),
            "suggested_minimum_logit": suggested,
            "minimum_logit": settings.RAG_RERANKER_MIN_LOGIT,
            **counts(rows, accepted),
        },
        "rrf_only": {
            "max_absent_normalized_score": max(
                row["top_rrf_normalized"]
                for row in rows
                if row["should_abstain"] and row["top_rrf_normalized"] is not None
            ),
            "minimum_normalized_score": None,
            **counts(
                rows, {row["id"] for row in rows if row["without_reranker"] == "accept"}
            ),
        },
        "generation": {
            "evaluated": len(observed_generation),
            "false_refusals_including_model_abstentions": (
                sum(
                    not row["should_abstain"]
                    and (
                        row["decision"] != "accept"
                        or row.get("generated_abstention", False)
                    )
                    for row in rows
                )
                if generator
                else None
            ),
            "unsupported_answers_on_absent_cases": (
                sum(
                    row["should_abstain"] and not row["generated_abstention"]
                    for row in observed_generation
                )
                if generator
                else None
            ),
        },
        "cases": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--embedding-model", default="nomic-embed-text")
    parser.add_argument("--device", default="cpu", help="Cross-encoder device")
    parser.add_argument(
        "--generation-model", help="Also run generation for admitted cases"
    )
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    report = calibrate(options)
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps({key: report[key] for key in ("reranker", "rrf_only", "generation")})
    )


if __name__ == "__main__":
    main()
