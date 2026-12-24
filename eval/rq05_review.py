"""Build blind factual review packets and replay RQ-05 comparisons."""

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict
from gzip import open as gzip_open
from pathlib import Path

from benchmark import percentile
from rq02 import load_json, save
from rq02_dataset import STRESS, file_digest, load_corpora, source_pages
from rq05 import CONDITIONS, SMOKE, oracle_keys, sha
from validate import require

MARKERS = re.compile(r"\[Source [1-9]\d*\]")
REFUSALS = {"low_confidence", "model_refusal"}
USER_REFUSALS = REFUSALS | {"verifier_rejected"}
DECISIONS = {"correct", "incorrect", "refused", "unverified"}


def canonical_answer(answer: str) -> str:
    return " ".join(MARKERS.sub("", answer).replace("**", "").split())


def read_capture(path: Path) -> tuple[dict, list[dict]]:
    opener = gzip_open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream]
    require(records[0]["type"] == "metadata", f"Missing metadata in {path}")
    require(records[-1]["type"] == "complete", f"Missing completion in {path}")
    meta = records[0]
    rows = [record for record in records if record["type"] == "case"]
    expected = [
        (condition, case) for condition in CONDITIONS for case in meta["case_ids"]
    ]
    require(
        [(row["condition"], row["id"]) for row in rows] == expected,
        f"Missing, out-of-order or duplicated outcomes in {path}",
    )
    return meta, rows


def raw_answers(row: dict) -> list[str]:
    answers = []
    if row["status"] == "answered":
        answers.append(row["answer"])
    if row["status"] == "verifier_rejected":
        for attempt in row["generation"]:
            try:
                text = json.loads(attempt.get("response") or "")
            except ValueError:
                continue
            answer = text.get("answer") if isinstance(text, dict) else None
            if isinstance(answer, str) and answer.strip():
                answers.append(answer)
    return answers


def review_key(case_id: str, answer: str) -> str:
    return sha(f"{case_id}\n{canonical_answer(answer)}")


def packets(captures: list[tuple[dict, list[dict]]], cases: list[dict]) -> list[dict]:
    by_id = {case["id"]: {} for case in cases}
    for _, rows in captures:
        for row in rows:
            for answer in raw_answers(row):
                by_id[row["id"]][review_key(row["id"], answer)] = canonical_answer(
                    answer
                )
    return [
        {
            "id": case["id"],
            "question": case["question"],
            "absence_rule": case["rule"],
            "facts": [fact["expected"] for fact in case["facts"]],
            "passages": sorted(
                {
                    evidence["passage"]
                    for fact in case["facts"]
                    for evidence in fact["evidence"]
                }
            ),
            "responses": [
                {"key": key, "answer": answer}
                for key, answer in sorted(by_id[case["id"]].items())
            ],
        }
        for case in cases
        if by_id[case["id"]]
    ]


def review_results(packet_list: list[dict], reviews: dict) -> dict:
    responses = {
        response["key"] for item in packet_list for response in item["responses"]
    }
    require(reviews.keys() <= responses, "Review contains unknown response")
    require(
        all(
            item["decision"] in DECISIONS and item["reason"].strip()
            for item in reviews.values()
        ),
        "Invalid factual review",
    )
    return reviews


def exact_quotes(row: dict, sources: dict) -> bool:
    citations = row["citations"]
    ids = [citation["source_id"] for citation in citations]
    return (
        bool(citations)
        and len(ids) == len(set(ids))
        and all(
            citation["quote"].strip()
            and citation["quote"] in citation["passage"]
            and " ".join(citation["passage"].split())
            in " ".join(sources[citation["file_sha256"]][citation["page"]].split())
            for citation in citations
        )
    )


def complete_gold_quotes(case: dict, row: dict) -> bool:
    """A conservative, deterministic whole-gold-span quotation metric."""
    required = {
        (evidence["file_sha256"], evidence["page"], evidence["passage"])
        for fact in case["facts"]
        for evidence in fact["evidence"]
    }
    return bool(required) and all(
        any(
            citation["file_sha256"] == digest
            and citation["page"] == page
            and passage in citation["quote"]
            for citation in row["citations"]
        )
        for digest, page, passage in required
    )


def compare_inputs(captures: list[tuple[dict, list[dict]]], cases: list[dict]) -> None:
    """Check matched context, verified retrieval and model pinning for every overlap."""
    by_id = {case["id"]: case for case in cases}
    identities = {}
    comparisons = {}
    manifest_sha = file_digest(STRESS / "manifest.json")
    for meta, rows in captures:
        require(
            meta["manifest_sha256"] == manifest_sha, "Frozen dataset manifest drift"
        )
        expected = SMOKE if meta["phase"] == "smoke" else tuple(by_id)
        require(tuple(meta["case_ids"]) == expected, "Capture uses the wrong case set")
        expected_oracle = {
            key: [asdict(evidence) for evidence in oracle_keys(by_id[key], by_id)]
            for key in expected
        }
        require(
            meta["oracle"] == expected_oracle,
            "Oracle passages differ from the frozen inputs",
        )
        tag = meta["model"]["name"]
        digest = meta["model"]["digest"]
        require(
            identities.setdefault(tag, digest) == digest,
            f"Model digest drift for {tag}",
        )
        controls = [
            meta[key]
            for key in ("embedding", "manifest_sha256", "options", "think", "retrieval")
        ]
        require(
            comparisons.setdefault("options", controls) == controls,
            "Runtime settings drift",
        )
        per_case = {}
        for row in rows:
            key = row["id"]
            condition = row["condition"]
            current = per_case.setdefault(key, {})
            current[condition] = row
            if condition == "D" and current["A"]["context_sha256"] is not None:
                require(
                    row["context_sha256"] == current["A"]["context_sha256"],
                    f"A/D context mismatch for {key}",
                )
            if condition == "C":
                require(
                    row["context_sha256"] == current["B"]["context_sha256"],
                    f"B/C context mismatch for {key}",
                )
            ranking = [
                (item["file_sha256"], item["page"], sha(item["passage"]))
                for item in row.get("ranked", [])
            ]
            identity = (row.get("context_sha256"), row.get("inputs", []), ranking)
            compare_key = (condition, key)
            if row.get("inputs"):
                first = (identity[0], identity[1][0], ranking)
                require(
                    comparisons.setdefault(compare_key, first) == first,
                    f"Input drift for {condition}/{key}",
                )
            if condition == "A" and ranking:
                require(
                    comparisons.setdefault(("ranking", key), ranking) == ranking,
                    f"Ranking drift for {key}",
                )


def metric(row: dict, case: dict, reviews: dict, sources: dict) -> dict:
    decision = None
    if row["status"] == "answered":
        decision = reviews.get(review_key(case["id"], row["answer"]), {}).get(
            "decision", "unverified"
        )
    refused = row["status"] in REFUSALS or decision == "refused"
    quotes = exact_quotes(row, sources)
    substantive = row["status"] == "answered" and decision != "refused"
    rejected_decisions = (
        [
            reviews.get(review_key(case["id"], candidate), {}).get("decision")
            for candidate in raw_answers(row)
        ]
        if row["status"] == "verifier_rejected"
        else []
    )
    return {
        "id": case["id"],
        "status": row["status"],
        "absent": case["should_abstain"],
        "factual": decision,
        "correct": decision == "correct" and not case["should_abstain"],
        "rejected_first_parseable_factual": next(iter(rejected_decisions), None),
        "absent_rejected_assertion": case["should_abstain"]
        and "incorrect" in rejected_decisions,
        "true_refusal": case["should_abstain"] and refused,
        "false_refusal": not case["should_abstain"]
        and (row["status"] in USER_REFUSALS or refused),
        "absent_assertion": case["should_abstain"] and substantive,
        "exact_quotes": quotes,
        "complete_gold_quotes": quotes and complete_gold_quotes(case, row),
        "latency_ms": row.get("latency_ms"),
        "attempts": len(row["generation"]),
        "load_ms": row["generation"][0].get("load_duration", 0) / 1e6
        if row["generation"] and row["generation"][0].get("load_duration") is not None
        else None,
    }


def summarize(rows: list[dict]) -> dict:
    attempted = [
        row for row in rows if row["attempts"] and row["latency_ms"] is not None
    ]
    warm = [row["latency_ms"] for row in attempted[1:]]
    warm_answerable = [row["latency_ms"] for row in attempted[1:] if not row["absent"]]
    absent_refusals = [
        row["latency_ms"]
        for row in rows
        if row["true_refusal"] and row["latency_ms"] is not None
    ]
    overall = [row["latency_ms"] for row in rows if row["latency_ms"] is not None]
    return {
        "answerable": sum(not row["absent"] for row in rows),
        "absent": sum(row["absent"] for row in rows),
        "statuses": dict(Counter(row["status"] for row in rows)),
        "unverified_factual": sum(row["factual"] == "unverified" for row in rows),
        **{
            key: sum(row[key] for row in rows)
            for key in (
                "correct",
                "true_refusal",
                "false_refusal",
                "absent_assertion",
                "absent_rejected_assertion",
                "exact_quotes",
                "complete_gold_quotes",
            )
        },
        "correct_with_exact_quotes": sum(
            row["correct"] and row["exact_quotes"] for row in rows
        ),
        "correct_with_complete_gold_quotes": sum(
            row["correct"] and row["complete_gold_quotes"] for row in rows
        ),
        "correct_first_parseable_after_verifier_failure": sum(
            row["rejected_first_parseable_factual"] == "correct" for row in rows
        ),
        "cold_first_generation": {
            key: attempted[0][key] for key in ("id", "latency_ms", "load_ms")
        }
        if attempted
        else None,
        "warm_generation_n": len(warm),
        "warm_generation_p50_ms": percentile(warm, 0.5),
        "warm_generation_p95_ms": percentile(warm, 0.95),
        "warm_answerable_n": len(warm_answerable),
        "warm_answerable_p50_ms": percentile(warm_answerable, 0.5),
        "warm_answerable_p95_ms": percentile(warm_answerable, 0.95),
        "true_refusal_p50_ms": percentile(absent_refusals, 0.5),
        "true_refusal_p95_ms": percentile(absent_refusals, 0.95),
        "overall_p95_ms": percentile(overall, 0.95),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    files, cases, _ = load_corpora()
    by_id = {case["id"]: case for case in cases}
    captures = [read_capture(path) for path in args.captures]
    compare_inputs(captures, cases)
    packet_list = packets(captures, cases)
    if args.reviews is None:
        save(args.output, packet_list)
        return
    reviews = review_results(packet_list, load_json(args.reviews))
    sources = {
        digest: source_pages(path)
        for digest, path in files.items()
        if digest in captures[0][0]["source_files"]
    }
    results = []
    for meta, rows in captures:
        conditions = {}
        for condition in CONDITIONS:
            measured = [
                metric(row, by_id[row["id"]], reviews, sources)
                for row in rows
                if row["condition"] == condition
            ]
            conditions[condition] = {"summary": summarize(measured), "cases": measured}
        results.append(
            {"model": meta["model"], "phase": meta["phase"], "conditions": conditions}
        )
    save(
        args.output,
        {
            "capture_sha256": {path.name: file_digest(path) for path in args.captures},
            "reviews_sha256": file_digest(args.reviews),
            "results": results,
        },
    )


if __name__ == "__main__":
    main()
