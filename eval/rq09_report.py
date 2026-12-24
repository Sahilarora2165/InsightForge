"""Prepare blinded synthetic review packets and replay matched RQ-09 measurements."""

import argparse
import gzip
import json
import re
from collections import Counter
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import median

from answer_quality import rate
from rq02 import save
from rq02_dataset import load_corpora
from rq02_score import aggregate, evaluate
from validate import require

ARMS = ("before", "after")
SUITES = ("original", "stress")
MARKER = re.compile(r"\[Source (\d+)\]")
GROUP = re.compile(r"(.+?)\s+((?:\[Source \d+\]\s*)+)", re.DOTALL)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False).encode()


def identity(row: dict) -> list:
    ranks = row["trace"].get("final", [])

    def chunk(item: dict) -> tuple:
        return (
            item["file_sha256"],
            item["page"],
            sha256(item["passage"].encode()).hexdigest(),
        )

    by_id = {item["chunk_id"]: chunk(item) for item in ranks}
    context = row["trace"].get("context", {})
    return [
        [chunk(item) for item in ranks],
        context.get("characters"),
        [(key, by_id[value]) for key, value in context.get("sources", {}).items()],
    ]


def pack(root: Path, output: Path) -> None:
    captures = {}
    for arm in ARMS:
        captures[arm] = {}
        for suite in SUITES:
            capture = json.loads((root / f"api-{arm}-{suite}.json").read_text())
            for row in capture["cases"]:
                row["retrieval_key"] = sha256(canonical(identity(row))).hexdigest()
                row["verification_ms"] = sum(
                    item["ms"] for item in row["trace"].get("verification", [])
                )
                for field in (
                    "trace",
                    "direct",
                    "capture_request_id",
                    "error_request_id",
                ):
                    row.pop(field, None)
            captures[arm][suite] = capture
    output.write_bytes(gzip.compress(canonical(captures), mtime=0))


def packet(row: dict, case: dict) -> tuple[str, dict]:
    refs = {c["source_id"]: c for c in row["citations"]}
    groups = [
        (content.strip(), [int(i) for i in MARKER.findall(markers)])
        for content, markers in GROUP.findall(row["answer"])
    ]
    require(
        bool(groups) and set(refs) == {i for _, ids in groups for i in ids},
        "Missing or broken displayed citation markers",
    )
    view = {
        "id": case["id"],
        "question": case["question"],
        "required": {fact["id"]: fact["expected"] for fact in case["facts"]},
        "absence_reason": case["rule"] if case["should_abstain"] else None,
        "claims": groups,
        "quotes": {
            i: [c["file_sha256"][:9], c["page"], c["quote"]] for i, c in refs.items()
        },
    }
    return sha256(canonical(view)).hexdigest()[:16], view


def packets(captures: dict, cases: dict) -> dict:
    return dict(
        sorted(
            packet(row, cases[suite][row["id"]])
            for arm in ARMS
            for suite in SUITES
            if suite in captures.get(arm, {})
            for row in captures[arm][suite]["cases"]
            if row["status"] == "answered"
        )
    )


def timing(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "p50": round(median(values), 3),
        "p95": round(sorted(values)[ceil(0.95 * len(values)) - 1], 3),
    }


def score(captures: dict, cases: dict, reviews: dict) -> dict:
    require(
        reviews.keys() == packets(captures, cases).keys(), "Review coverage mismatch"
    )
    result = {}
    for suite in SUITES:
        before, after = (captures[arm][suite] for arm in ARMS)
        expected = list(cases[suite])
        require(
            all([r["id"] for r in run["cases"]] == expected for run in (before, after)),
            f"Incomplete or reordered {suite} run",
        )
        require(
            all(
                before[field] == after[field]
                for field in (
                    "models",
                    "manifest_sha256",
                    "configuration",
                    "parameters",
                )
            ),
            f"Configuration changed for {suite}",
        )
        result[suite] = {
            "matched_retrieval_and_packing": sum(
                a["retrieval_key"] == b["retrieval_key"]
                for a, b in zip(before["cases"], after["cases"], strict=True)
            )
        }
        for arm, capture in zip(ARMS, (before, after), strict=True):
            rows = []
            user_refusals = Counter()
            factually_complete = 0
            stats = {
                "all_api_ms": [],
                "generated_api_ms": [],
                "verification_ms": [],
                "prompt_tokens": [],
                "preparation_ms": [],
            }
            for raw in capture["cases"]:
                case = cases[suite][raw["id"]]
                judgment = None
                if raw["status"] == "answered":
                    key, view = packet(raw, case)
                    review = reviews[key]
                    claims = []
                    for (text, links), (support, ids) in zip(
                        view["claims"], review["claims"], strict=True
                    ):
                        require(
                            set(ids) <= set(links), "Review uses an unlinked reference"
                        )
                        claims.append(
                            {
                                "text": text,
                                "supported": support,
                                "citations": ids,
                                "reason": review["reason"],
                            }
                        )
                    judgment = {
                        "decision": "verified",
                        "refused": False,
                        "answers_question": review["answers_question"],
                        "material_error": review["material_error"],
                        "facts": dict(
                            zip(view["required"], review["facts"], strict=True)
                        ),
                        "claims": claims,
                    }
                if raw["status"] in {
                    "low_confidence",
                    "model_refusal",
                    "verifier_rejected",
                }:
                    user_refusals[
                        "absent" if case["should_abstain"] else "answerable"
                    ] += 1
                evaluated = evaluate(case, raw, judgment, 5)
                factually_complete += bool(
                    judgment
                    and not case["should_abstain"]
                    and judgment["answers_question"]
                    and not judgment["material_error"]
                    and all(
                        f["met"] and f["literal_present"]
                        for f in evaluated["facts"].values()
                    )
                )
                rows.append(evaluated)
                stats["all_api_ms"].append(raw["latency_ms"])
                if raw["preparation_ms"] is not None:
                    stats["preparation_ms"].append(raw["preparation_ms"])
                if raw["generation"]:
                    stats["generated_api_ms"].append(raw["latency_ms"])
                    stats["verification_ms"].append(raw["verification_ms"])
                    stats["prompt_tokens"].extend(
                        attempt["prompt_eval_count"]
                        for attempt in raw["generation"]
                        if attempt.get("prompt_eval_count") is not None
                    )
            result[suite][arm] = {
                **aggregate(rows),
                "complete_factual_answers": rate(
                    factually_complete,
                    sum(not case["should_abstain"] for case in cases[suite].values()),
                ),
                "user_visible_refusals": dict(user_refusals),
                "timing": {key: timing(value) for key, value in stats.items()},
                "cases": rows,
            }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("pack", "packets", "score"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    if args.mode == "pack":
        pack(args.source, args.output)
        return
    _, original, stress = load_corpora()
    cases = {
        name: {c["id"]: c for c in items}
        for name, items in zip(SUITES, (original, stress), strict=True)
    }
    captures = json.loads(gzip.decompress(args.source.read_bytes()))
    if args.mode == "packets":
        save(args.output, packets(captures, cases))
    else:
        require(args.reviews is not None, "Score requires blinded judgments")
        save(args.output, score(captures, cases, json.loads(args.reviews.read_text())))


if __name__ == "__main__":
    main()
