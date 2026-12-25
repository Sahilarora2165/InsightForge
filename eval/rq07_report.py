"""Produce sanitized, deterministic retrieval evidence from captured RQ-07 runs."""

import json
import sys
from pathlib import Path
from statistics import mean

from rq02_dataset import STRESS, file_digest, index_cases, load_corpora
from validate import require

DEFAULT = "rank20/0.7"


def summarize(run: dict, cases: list) -> dict:
    rows = run["cases"]
    require(
        [r["id"] for r in rows] == [c.id for c in cases], "Missing or reordered cases"
    )
    for row, case in zip(rows, cases, strict=True):
        require(row["targets"] == len(case.evidence), "Evidence count mismatch")
    scored = [r for r in rows if r["targets"]]
    summary = {}
    for mode in rows[0]["results"]:
        metrics = [r["results"][mode] for r in scored]
        summary[mode] = [
            round(mean(m[k] for m in metrics), 5) for k in ("recall_at_5", "mrr_at_10")
        ] + [sum(m["recall_at_5"] == 1 for m in metrics)]
    require(summary == run["summary"], "Metric replay mismatch")
    return {
        "utc": run["date"],
        "chunks": run["chunks"],
        "index_seconds": round(sum(run["index_seconds"]), 5),
        "bytes": run["bytes"],
        "top5_mean_tokens": run["mean_tokens"],
        "metrics": summary,
        "cases": [
            [
                r["id"],
                r["targets"],
                r["results"][DEFAULT]["relevant_ranks"],
                r["results"][DEFAULT]["recall_at_5"],
                r["top5_tokens"],
                *r["ms"],
            ]
            for r in rows
        ],
    }


def main():
    files, original, stress = load_corpora()
    report = {"manifest": file_digest(STRESS / "manifest.json"), "runs": {}}
    for name in sys.argv[2:]:
        path = Path(name)
        run = json.loads(path.read_text())
        suite = run["suite"]
        expected = {
            k: p.name
            for k, p in files.items()
            if (p.parent == STRESS / "corpus") == (suite == "stress")
        }
        require(run["files"] == expected, "Corpus mismatch")
        require(
            run["model"] == report.setdefault("model", run["model"]), "Model mismatch"
        )
        require(path.stem not in report["runs"], "Duplicate experiment")
        report["runs"][path.stem] = summarize(
            run, index_cases(original if suite == "original" else stress)
        )
    Path(sys.argv[1]).write_text(json.dumps(report, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
