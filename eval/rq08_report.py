"""Score exact span coverage in the serialized evidence, independently of generation."""

import json
import re
import sys
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from rq02_dataset import index_cases, load_corpora, manifest
from rq08 import SAMPLE, rag
from validate import require


def extract(question, evidence):
    """Diagnostic only. Try an unambiguous standalone field lookup."""
    match = re.fullmatch(r"What is (?:the )?([^?]+)\?", question, re.IGNORECASE)
    if not match:
        return None
    matches = [
        item["text"]
        for item in evidence.values()
        if re.fullmatch(re.escape(match[1]) + r": [^\n:]+", item["text"], re.IGNORECASE)
    ]
    return matches[0] if len(matches) == 1 else None


def coverage(case, spans, keys):
    return sum(
        any(
            doc == target.file_sha256 and page == target.page and target.passage in text
            for doc, page, text in (spans[key] for key in keys)
        )
        for target in case.evidence
    )


def score(root):
    service = rag.RAGService()
    _, original, stress = load_corpora()
    report = {
        "models": json.loads((root / "models.json").read_text()),
        "manifest": manifest(),
        "suites": {},
    }
    for suite, labels in zip(SAMPLE, (original, stress), strict=True):
        capture = json.loads((root / f"{suite}.json").read_text())
        rows = []
        for i, case in enumerate(index_cases(labels), 1):
            item = capture["rows"][case.id]
            ranked = [rag.SearchResult(**r) for r in item["ranked"]]
            record = {
                "id": case.id,
                "targets": len(case.evidence),
                "max_pair": max(item["lengths"]),
                "pairs": len(item["lengths"]),
                "limit": item["limit"],
                "truncated": sum(t > item["limit"] for t in item["lengths"]),
                "arms": {},
            }
            for mode in ["1", "2", "3", "5", "dynamic"]:
                start = perf_counter()
                hits = (
                    rag.select_context(case.question, ranked)
                    if mode == "dynamic"
                    else ranked[: int(mode)]
                )
                prepared = rag.PreparedAnswer(*service.build_context(hits))
                prompt = rag.pack_prompt(case.question, prepared, None)
                ms = round(1000 * (perf_counter() - start), 3)
                require(prompt is not None, f"Overflow {case.id} {mode}")
                evidence = json.loads(prompt)["evidence"]
                spans = {
                    k: (
                        capture["docs"][v.citation.document_id],
                        v.citation.page_number,
                        evidence[k]["text"],
                    )
                    for k, v in prepared.sources.items()
                }
                arm = {
                    "chunks": len(hits),
                    "covered": coverage(case, spans, evidence),
                    "budget": rag.prompt_cost(prompt),
                    "ms": ms,
                }
                if mode == "dynamic":
                    arm["extractable"] = bool(extract(case.question, evidence))
                if i in SAMPLE[suite] and mode in ("5", "dynamic"):
                    result = json.loads((root / f"{case.id}-{mode}.json").read_text())
                    arm["live"] = result
                    arm["cited"] = coverage(case, spans, result["refs"])
                record["arms"][mode] = arm
            rows.append(record)
        report["suites"][suite] = rows
    return report


def summarize(report):
    _, original, stress = load_corpora()
    require(report["manifest"] == manifest(), "Corpus changed")
    require(report["suites"].keys() == SAMPLE.keys(), "Missing suite")
    for suite, labels in zip(SAMPLE, (original, stress), strict=True):
        rows = report["suites"][suite]
        for i, (row, case) in enumerate(zip(rows, index_cases(labels), strict=True), 1):
            require(
                row["id"] == case.id and row["targets"] == len(case.evidence),
                "Case mismatch",
            )
            require(
                set(row["arms"]) == {"1", "2", "3", "5", "dynamic"}, "Missing strategy"
            )
            for mode, arm in row["arms"].items():
                expected = i in SAMPLE[suite] and mode in ("5", "dynamic")
                require(
                    ("live" in arm) == expected, "Missing or unexpected live result"
                )
                require(
                    0 <= arm["covered"] <= row["targets"]
                    and arm["budget"] <= rag.INPUT_LIMIT,
                    "Invalid packing metrics",
                )
                if expected:
                    calls = arm["live"]["calls"]
                    require(
                        bool(calls)
                        and all(
                            0 < c["prompt_eval_count"] <= arm["budget"]
                            and c["done_reason"] == "stop"
                            for c in calls
                        ),
                        "Invalid native counts",
                    )
        print(
            suite,
            sum(r["pairs"] for r in rows),
            max(r["max_pair"] for r in rows),
            rows[0]["limit"],
            sum(r["truncated"] for r in rows),
        )
        for mode in rows[0]["arms"]:
            arms = [r["arms"][mode] for r in rows]
            print(
                mode,
                sum(
                    a["covered"] == r["targets"] and r["targets"] > 0
                    for r, a in zip(rows, arms, strict=True)
                ),
                sum(a["covered"] for a in arms),
                round(mean(a["budget"] for a in arms)),
                max(a["budget"] for a in arms),
                median(a["ms"] for a in arms),
                sum(a.get("extractable", False) for a in arms),
            )
            live = [a["live"] for a in arms if "live" in a]
            if live:
                print(
                    "live",
                    mean(l["calls"][0]["prompt_eval_count"] for l in live),
                    "warm cited median ms",
                    median(
                        a["live"]["ms"]
                        for i, a in enumerate(arms, 1)
                        if "live" in a
                        and a["live"]["refs"]
                        and not (suite == "original" and i == SAMPLE[suite][0])
                    ),
                )
        print(
            "missing",
            [r["id"] for r in rows if r["targets"] > r["arms"]["dynamic"]["covered"]],
        )


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if path.is_dir():
        report = score(path)
        Path(sys.argv[2]).write_text(json.dumps(report, sort_keys=True) + "\n")
    else:
        report = json.loads(path.read_text())
    summarize(report)
