"""Validate saved public-fixture rows and render the held-out benchmark tables."""

import json
from collections import Counter
from statistics import mean

from answer_quality import score
from benchmark import MODES, percentile, scores
from held_out import digest
from validate import ROOT, require, validate_corpus

RESULTS = ROOT / "results"
MODE_NAMES = ("BM25", "Dense", "Hybrid RRF", "Hybrid RRF + cross-encoder")


def rate_text(metric: dict) -> str:
    numerator, denominator = metric["numerator"], metric["denominator"]
    return (
        f"{numerator}/{denominator} ({metric['rate']:.2%})"
        if denominator
        else "N/A (0/0)"
    )


def validate_rows() -> tuple[dict, list[dict], dict]:
    capture_path = RESULTS / "held-out.jsonl"
    raw = capture_path.read_bytes()
    metadata, *rows = map(json.loads, raw.splitlines())
    review = json.loads((RESULTS / "held-out-review.json").read_text())
    files, cases = validate_corpus()
    held_out = [case for case in cases if case.split == "held_out"]
    require(
        metadata["split"] == "held_out"
        and not metadata["parameters"]["answer_cache"]
        and metadata["question_file_sha256"]
        == digest((ROOT / "questions.jsonl").read_bytes())
        and metadata["corpus_sha256"] == digest("\n".join(sorted(files)).encode())
        and metadata["runner_sha256"] == digest((ROOT / "held_out.py").read_bytes())
        and review["capture_sha256"] == digest(raw),
        "Capture, runner, fixture or review hash mismatch",
    )
    require(
        [row["id"] for row in rows] == [case.id for case in held_out]
        and set(review["cases"]) == {case.id for case in held_out},
        "Incomplete or duplicate held-out capture or review",
    )
    sources = {path.name: path.read_text() for path in files.values()}
    for row, case in zip(rows, held_out, strict=True):
        case_id = row["id"]
        require(
            row["absent"] == case.should_abstain
            and row["gold_passages"] == len(case.evidence)
            and set(row["retrieval"]) == set(MODES),
            f"{case_id}: capture does not match fixture",
        )
        for ranking in row["retrieval"].values():
            if "error" not in ranking:
                require(
                    ranking["ms"] > 0
                    and len(ranking["ranks"])
                    <= metadata["parameters"]["retrieval_depth"]
                    and all(
                        1 <= hit <= len(case.evidence)
                        for rank in ranking["ranks"]
                        for hit in rank
                    ),
                    f"{case_id}: invalid retrieval record",
                )
        captured = row["pipeline"]
        require(
            captured["http_status"] == 200
            and captured["cached"] is False
            and 0
            < captured["retrieval_ms"]
            <= captured["retrieval_preparation_ms"]
            <= captured["total_ms"],
            f"{case_id}: invalid answer timing or cache status",
        )
        require(
            set(review["cases"][case_id]["citations"])
            == {str(citation["source_id"]) for citation in captured["citations"]},
            f"{case_id}: review does not cover emitted citations",
        )
        for citation in captured["citations"]:
            require(
                citation["span_match"]
                and citation["page"] is None
                and citation["quote"].strip()
                and citation["quote"] in sources[citation["file"]],
                f"{case_id}: citation does not resolve to its public source",
            )
    return metadata, rows, review


def render() -> str:
    metadata, rows, review = validate_rows()
    answerable = [row for row in rows if not row["absent"]]
    gold_total = sum(row["gold_passages"] for row in answerable)
    lines = [
        "<!-- BEGIN GENERATED BENCHMARK TABLES -->",
        (
            f"**Sample.** {len(rows)} held-out questions, {len(answerable)} answerable and "
            f"{len(rows) - len(answerable)} absent, across {metadata['documents']} indexed "
            f"documents and {metadata['chunks']} chunks. The answerable cases contain "
            f"{gold_total} labeled evidence references."
        ),
        "",
        "| Retrieval mode | Completed | Any evidence @5 | Gold references @5 | Recall@5 | MRR@10 | Retrieval p95 | Total p95 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, name in zip(MODES, MODE_NAMES, strict=True):
        rankings = [row["retrieval"][mode] for row in rows]
        times = [ranking["ms"] for ranking in rankings if "error" not in ranking]
        hits = []
        metrics = []
        for row in answerable:
            ranks = [set(rank) for rank in row["retrieval"][mode].get("ranks", [])]
            gold = list(range(1, row["gold_passages"] + 1))
            hits.append(len(set().union(*ranks[:5])))
            metrics.append(scores(ranks, gold))
        p95 = percentile(times, 0.95)
        timing = "N/A" if p95 is None else f"{p95:.1f} ms"
        lines.append(
            f"| {name} | {len(times)}/{len(rows)} | {sum(hit > 0 for hit in hits)}/{len(hits)} "
            f"| {sum(hits)}/{gold_total} | {mean(item[0] for item in metrics):.3f} "
            f"| {mean(item[1] for item in metrics):.3f} | {timing} | — |"
        )

    reviewed = []
    for row in rows:
        judgments = review["cases"][row["id"]]
        reviewed.append(
            {
                "id": row["id"],
                "should_abstain": row["absent"],
                "review": judgments,
                "citations": [
                    {
                        **citation,
                        "supports_claim": judgments["citations"][
                            str(citation["source_id"])
                        ],
                    }
                    for citation in row["pipeline"]["citations"]
                ],
            }
        )
    metrics = score({"cases": reviewed, "reviewer": review["reviewer"]})
    uncached = [row["pipeline"] for row in rows]
    retrieval_p95 = percentile([item["retrieval_ms"] for item in uncached], 0.95)
    prep_p95 = percentile([item["retrieval_preparation_ms"] for item in uncached], 0.95)
    total_p95 = percentile([item["total_ms"] for item in uncached], 0.95)
    lines.extend(
        [
            "",
            "| Selected answer pipeline | Requests | Retrieval p95 | Retrieval + preparation p95 | Total p95 |",
            "| --- | ---: | ---: | ---: | ---: |",
            f"| Uncached | {len(uncached)} | {retrieval_p95:.1f} ms | {prep_p95:.1f} ms | {total_p95:.1f} ms |",
            "| Cache hit | 0 | — | — | — |",
            "",
            "| Answer metric | Count and rate |",
            "| --- | ---: |",
        ]
    )
    labels = {
        "factual_correctness": "Factually correct answers",
        "claim_support": "Claims supported by citations",
        "citation_support": "Citations supporting a claim",
        "correct_refusals": "Correct refusals",
        "false_refusals": "False refusals",
        "citation_span_match": "Exact indexed citation spans",
    }
    for key, metric in (metrics["judgments"] | metrics["automatic_checks"]).items():
        lines.append(f"| {labels[key]} | {rate_text(metric)} |")
    statuses = Counter(item["status"] for item in uncached)
    lines.extend(
        [
            "",
            "**Pipeline outcomes.** "
            + ", ".join(
                f"`{status}` {count}" for status, count in sorted(statuses.items())
            )
            + ".",
            "<!-- END GENERATED BENCHMARK TABLES -->",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    print(render())
