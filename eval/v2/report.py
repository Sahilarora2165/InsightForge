"""Recompute published aggregates from the complete, text-free case records."""

import csv
from collections import Counter
from pathlib import Path
from statistics import mean, median, quantiles

ROOT = Path(__file__).resolve().parent


def percentile95(values: list[float]) -> float:
    return quantiles(values, n=100, method="inclusive")[94]


def summarize(rows: list[dict[str, str]], paired: bool) -> None:
    ids = {row["id"] for row in rows}
    if len(ids) != 30 or len(rows) != 30 or sum(i.startswith("A") for i in ids) != 22:
        raise ValueError("Expected 22 answerable and 8 absent cases")
    grades = Counter(r["grade"] for r in rows)
    passed, refused = grades["pass"], grades["correct refusal"]
    print(f"Correct {passed + refused}/30, answers {passed}/22, refusals {refused}/8, "
          f"false refusals {grades['false refusal']}/22")
    support, claims, exact = (sum(int(r[k]) for r in rows)
                              for k in ("supported", "claims", "exact"))
    print(f"Supported {support}/{claims}, exact spans {exact}")
    if paired:
        waits = [float(r["wait_ms"]) for r in rows]
        times = [float(r["wall_ms"]) - delay for r, delay in zip(rows, waits, strict=True)]
        print(f"Excluded pacing {sum(waits) / 1000:.2f} s")
    else:
        times = [float(r["total_ms"]) for r in rows]
        drafts = [r for r in rows if r["draft"] == "1"]
        print(f"Drafts {len(drafts)}, then refused {sum(not int(r['claims']) for r in drafts)}")
        for mode in ("bm25", "dense", "fused", "reranked"):
            ranks = [list(map(int, r[mode].split())) for r in rows if r["id"].startswith("A")]
            recall = [mean(mean(0 < i <= k for i in group) for group in ranks) for k in (5, 20)]
            mrr = mean(max(1 / i if 0 < i <= 10 else 0 for i in group) for group in ranks)
            print(f"{mode} recall@5 {recall[0]:.4f}, @20 {recall[1]:.4f}, MRR@10 {mrr:.4f}")
        if rows[0]["split"] == "dev":
            before, after, cached = (percentile95([float(r[k]) for r in rows])
                                     for k in ("bm25_ms", "cache_bm25_ms", "cache_total_ms"))
            print(f"BM25 p95 {before:.1f} -> {after:.1f} ms, total p95 reduction "
                  f"{1 - cached / percentile95(times):.2%}")
    print(f"Total p50 / p95 {median(times) / 1000:.3f} / {percentile95(times) / 1000:.3f} s")


if __name__ == "__main__":
    for filename, key, groups in [
        ("results.csv", "split", ("dev", "test")),
        ("providers.csv", "provider", ("ollama", "groq")),
    ]:
        with (ROOT / filename).open(encoding="utf-8") as source:
            records = list(csv.DictReader(source))
        if len(records) != 60:
            raise ValueError(f"Incomplete or extra records in {filename}")
        for group in groups:
            print(f"\n{filename} / {group}")
            summarize([r for r in records if r[key] == group], key == "provider")
