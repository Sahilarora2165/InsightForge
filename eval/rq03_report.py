"""Summarize synthetic traces without copying prompts, answers, vectors or runtime IDs."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

from benchmark import percentile
from rq02 import load_json, save
from rq02_dataset import STRESS, file_digest, load_corpora
from rq02_score import retrieval
from validate import require


def rank_identity(rows):
    return [(row["file_sha256"], row["page"], row["passage"]) for row in rows]


def stable_order(trace, stage):
    return rank_identity(trace.get(stage, []))


def compact_ranking(trace, stage, files):
    return [files[row["file_sha256"]].name for row in trace.get(stage, [])]


def close_ranking(trace, direct, stage, field):
    if (
        not trace.get(stage)
        or not direct
        or stable_order(trace, stage) != stable_order(direct, stage)
    ):
        return False
    return all(
        abs(a[field] - b[field]) <= 1e-4
        for a, b in zip(trace.get(stage, []), direct.get(stage, []), strict=True)
    )


def timing(values):
    return {
        "n": len(values),
        "p50_ms": percentile(values, 0.5),
        "p95_ms": percentile(values, 0.95),
    }


def packed_matches(trace):
    context = trace.get("context")
    if context is None:
        return None
    expected = {str(i): row["chunk_id"] for i, row in enumerate(trace["final"], 1)}
    sources = context["sources"]
    if "E1" in sources:
        keys = [f"E{i}" for i in range(1, len(sources) + 1)]
        return set(keys) == sources.keys() and [
            chunk for chunk, _ in groupby(sources[key] for key in keys)
        ] == list(expected.values())
    return sources == expected


def fusion_matches(trace):
    return all(
        abs(
            row["score"]
            - sum(
                trace[name].get(row["chunk_id"], 0)
                for name in ("dense_search_rrf", "sparse_search_rrf")
            )
        )
        <= 1e-12
        for row in trace.get("candidates", [])
    )


def batch_matches(trace):
    batches = trace.get("pair_batches")
    if not batches:
        return None
    from hashlib import sha256

    candidates = trace["candidates"]
    batch = batches[0]
    if batch["text_sha256"] != [
        sha256(row["passage"].encode()).hexdigest() for row in candidates
    ]:
        return False
    logits = dict(
        zip((row["chunk_id"] for row in candidates), batch["logits"], strict=True)
    )
    return all(logits[row["chunk_id"]] == row["logit"] for row in trace["final"])


def rejected_attempts(row: dict) -> list[list[str]]:
    """Check all citation defects in each schema-valid rejected attempt."""
    reasons = []
    sources = {number: item["passage"] for number, item in enumerate(row["ranked"], 1)}
    checks = iter(row["trace"].get("verification", []))
    for attempt, errors in zip(
        row["generation"], row["trace"]["schema_validation"], strict=True
    ):
        if errors:
            reasons.append(["invalid schema"])
            continue
        result = next(checks, None)
        if not result or not result["rejection"]:
            continue
        output = json.loads(attempt["response"])
        if "claims" in output:
            reasons.append([result["rejection"]])
            continue
        citations = output["citations"]
        defects = []
        seen = set()
        for citation in citations:
            source = citation["source_id"]
            quote = citation["quote"]
            if source not in sources:
                defects.append("unknown source")
            elif not quote.strip() or quote not in sources[source]:
                defects.append("quote is not an exact source span")
            if source in seen:
                defects.append("duplicate source")
            seen.add(source)
        reasons.append(list(dict.fromkeys(defects)) or [result["rejection"]])
    return reasons


def summarize(raw, cases, files, score=None):
    scored = {row["id"]: row for row in score["cases"]} if score else {}
    by_id = {case["id"]: case for case in cases}
    durations = defaultdict(list)
    details = []
    for row in raw["cases"]:
        key = row["id"]
        trace, direct = row["trace"], row["direct"]
        gold = by_id[key]
        judged = scored.get(key, {})
        stage = row["status"]
        for name, elapsed in trace["stages"].items():
            durations[name].append(elapsed)
        stages = trace["stages"]
        if all(
            key in stages for key in ("hybrid_search", "dense_search", "sparse_search")
        ):
            durations["rrf_overhead"].append(
                stages["hybrid_search"]
                - stages["dense_search"]
                - stages["sparse_search"]
            )
        case_class = (
            "generated" if row["generation"] and row["http_status"] == 200 else stage
        )
        durations["api_" + case_class].append(row["latency_ms"])
        if stage == "answered":
            durations["api_answered"].append(row["latency_ms"])
        for attempts in (row["generation"], trace.get("warm_generation_replay", [])):
            for attempt in attempts:
                if attempt.get("http_status") == 200 and isinstance(
                    attempt.get("load_duration"), int
                ):
                    state = "warm" if attempt["load_duration"] < 100_000_000 else "cold"
                    durations["generator_" + state].append(attempt["elapsed_ms"])
                    for metric in (
                        "load_duration",
                        "prompt_eval_duration",
                        "eval_duration",
                    ):
                        if isinstance(attempt.get(metric), int):
                            durations[metric + "_" + state].append(
                                attempt[metric] / 1_000_000
                            )
        final = trace.get("final", [])
        candidates = trace.get("candidates", [])
        depth = raw["parameters"]["top_k"]
        evidence = retrieval(gold, final, depth)
        all_candidates = retrieval(gold, candidates, len(candidates))
        context_coverage = evidence if trace.get("context") else None
        primary = stage
        rejections = rejected_attempts(row)
        secondary = sorted({defect for attempt in rejections for defect in attempt})
        for check in trace.get("verification", []):
            durations["verification"].append(check["ms"])
        for retry in row["generation"][1:]:
            durations["retry"].append(retry["elapsed_ms"])
        if judged.get("claims"):
            if any(not claim["covered"] for claim in judged["claims"]):
                secondary.append("incomplete citation coverage")
            if any(not claim["supported"] for claim in judged["claims"]):
                secondary.append("unsupported claim")
            if any(not fact["met"] for fact in judged["facts"].values()):
                secondary.append("missing required fact")
        if stage == "answered":
            if judged.get("decision") != "verified":
                primary = "answer_unverified"
            elif not judged["success"]:
                primary = (
                    "absent_answer"
                    if gold["should_abstain"]
                    else (
                        "unsupported_citation"
                        if judged["correct"]
                        else "wrong_or_incomplete_answer"
                    )
                )
            else:
                primary = "grounded_answer"
        if evidence is not None and not evidence["all_required"]:
            secondary.append(
                "candidate evidence missing"
                if not all_candidates["all_required"]
                else "evidence dropped after reranking"
            )
        if stage == "low_confidence" and gold["should_abstain"]:
            primary = "correct_gate_refusal"
        if stage == "model_refusal" and gold["should_abstain"]:
            primary = "correct_model_refusal"
        details.append(
            {
                "id": key,
                "http_status": row["http_status"],
                "route_outcome": stage,
                "primary": primary,
                "rejected_attempts": rejections,
                "decision": judged.get("decision"),
                "facts": judged.get("facts"),
                "claims": [
                    {key: claim[key] for key in ("supported", "covered", "citations")}
                    for claim in judged.get("claims", [])
                ],
                "review_method": (judged.get("review") or {}).get("method"),
                "secondary": secondary,
                "top_logit": final[0]["logit"] if final else None,
                "should_abstain": gold["should_abstain"],
                "gold_candidates": all_candidates,
                "gold_final": evidence,
                "gold_context": context_coverage,
                "context_characters": (trace.get("context") or {}).get("characters"),
                "final_documents": compact_ranking(trace, "final", files),
                "returned_citation_documents": [
                    files[item["file_sha256"]].name
                    for item in row["citations"]
                    if item["file_sha256"] in files
                ],
                "direct_error": row.get("direct_error"),
                "matched_direct_final": close_ranking(trace, direct, "final", "logit"),
                "matched_direct_candidates": close_ranking(
                    trace, direct, "candidates", "score"
                ),
                "matched_direct_embeddings": trace["vectors"]
                == (direct or {}).get("vectors")
                if trace["vectors"]
                else None,
                "embedding_finite": all(
                    item["finite"] and item["shape"] == 768 for item in trace["vectors"]
                ),
                "distinct_query_embedding": trace["vectors"][0]["sha256"]
                if trace["vectors"]
                else None,
                "scope_count": len(
                    trace.get("retrieval_settings", {}).get("document_ids", [])
                ),
                "fusion_matches": fusion_matches(trace),
                "batch_pair_matches": batch_matches(trace),
                "source_map_matches": packed_matches(trace),
                "generation_attempts": len(row["generation"]),
                "schema_rejections": trace["schema_validation"],
                "generation_done_reasons": [
                    attempt.get("done_reason") for attempt in row["generation"]
                ],
                "generator_prompt_tokens": [
                    attempt.get("prompt_eval_count") for attempt in row["generation"]
                ],
                "generator_output_tokens": [
                    attempt.get("eval_count") for attempt in row["generation"]
                ],
                "reranker_probe": (direct or {}).get("reranker_probe"),
                "document_embedding_probe": (direct or {}).get(
                    "document_embedding_probe"
                ),
            }
        )
    fingerprints = {row.pop("distinct_query_embedding") for row in details} - {None}
    return {
        "configuration": {
            "models": raw["models"],
            "parameters": raw["parameters"],
            "hardware": raw["hardware"],
            "settings_before_encoder": raw["settings_before_encoder"],
            "settings_after_encoder": raw["settings_after_encoder"],
            **raw["configuration"],
        },
        "started_at": raw["started_at"],
        "requested": raw["requested_cases"],
        "captured": len(raw["cases"]),
        "distinct_query_embeddings": len(fingerprints),
        "stage_counts": dict(Counter(row["route_outcome"] for row in details)),
        "primary_counts": dict(Counter(row["primary"] for row in details)),
        "latency": {key: timing(items) for key, items in durations.items()},
        "metrics": score["summary"] if score else None,
        "cases": details,
    }


def repeats(reference, controls):
    for field in (
        "manifest_sha256",
        "models",
        "parameters",
        "corpus",
        "settings_after_encoder",
    ):
        require(reference[field] == controls[field], f"Comparison mismatch in {field}")
    baseline = {row["id"]: row for row in reference["cases"]}
    require(len(baseline) == len(reference["cases"]), "Duplicate baseline cases")
    return [
        {
            "id": row["id"],
            "matches_baseline_candidates": stable_order(row["trace"], "candidates")
            == stable_order(baseline[row["id"]]["trace"], "candidates"),
            "matches_baseline_final": stable_order(row["trace"], "final")
            == stable_order(baseline[row["id"]]["trace"], "final"),
            "matches_baseline_embeddings": row["trace"]["vectors"]
            == baseline[row["id"]]["trace"]["vectors"],
            "matches_baseline_citations": row["citations"]
            == baseline[row["id"]]["citations"],
            "matches_baseline_answer": row["answer"] == baseline[row["id"]]["answer"],
            "matches_baseline_status": row["status"] == baseline[row["id"]]["status"],
        }
        for row in controls["cases"]
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--controls", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = load_json(args.capture)
    files, original, stress = load_corpora()
    require(
        raw["manifest_sha256"] == file_digest(STRESS / "manifest.json"),
        "Unexpected manifest",
    )
    score = load_json(args.score) if args.score else None
    require(
        not score or score["capture_sha256"] == file_digest(args.capture),
        "Score belongs to a different capture",
    )
    result = summarize(
        raw, original if raw["corpus"] == "original" else stress, files, score
    )
    result["capture_sha256"] = file_digest(args.capture)
    result["manifest_sha256"] = raw["manifest_sha256"]
    if args.review:
        review = load_json(args.review)
        require(
            score is not None
            and review["capture_sha256"] == result["capture_sha256"]
            and review["rubric_sha256"] == file_digest(STRESS / "rubric.md")
            and review["cases"]
            == {row["id"]: row["review"] for row in score["cases"] if row["review"]},
            "Judge review does not match the score, rubric and capture",
        )
        result["review"] = {
            key: review[key]
            for key in (
                "judge",
                "method",
                "protocol_sha256",
                "calibration_sha256",
                "rubric_sha256",
            )
        }
        result["review"]["review_sha256"] = file_digest(args.review)
    if args.controls:
        controls = load_json(args.controls)
        require(controls["order"] == "controls", "Expected the repeated control run")
        result["repeat_comparison"] = repeats(raw, controls)
        result["controls"] = summarize(controls, original, files)
    if args.compare:
        comparison = load_json(args.compare)
        result["order_comparison"] = {
            "started_at": comparison["started_at"],
            "order": comparison["order"],
            "transport": comparison["configuration"].get("transport", "wsgi"),
            "cases": repeats(raw, comparison),
        }
    save(args.output, result)


if __name__ == "__main__":
    main()
