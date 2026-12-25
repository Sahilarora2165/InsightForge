"""Replay the RQ-06 paired development comparison with frozen factual judgments."""

import argparse
import gzip
import json
import re
from pathlib import Path

from rq02 import load_json, save
from rq02_dataset import file_digest, source_pages
from rq02_score import retrieval
from rq05 import OPTIONS, sha
from rq05_review import metric, review_key, summarize
from rq06 import RESULTS, frozen
from validate import ROOT, require

ARMS = ("baseline", "trial-ids", "trial-fallback", "ids", "fallback")


def read_arm(arm: str, case_ids: list[str]) -> tuple[dict, list[dict]]:
    path = RESULTS / f"rq06-{arm}.jsonl.gz"
    with gzip.open(path) as stream:
        meta, *rows = map(json.loads, stream)
    require(
        meta["arm"] == arm.removeprefix("trial-")
        and meta["cases"] == case_ids == [r["id"] for r in rows],
        "Incomplete or reordered journal",
    )
    require(
        meta["input_sha256"] == file_digest(RESULTS / "rq05-qwen3-full.jsonl.gz"),
        "Changed retrieval inputs",
    )
    tag = "qwen25" if arm.endswith("fallback") else "qwen3"
    with gzip.open(RESULTS / f"rq05-{tag}-full.jsonl.gz") as stream:
        expected = json.loads(next(stream))["model"]
    require(meta["model"]["digest"] == expected["digest"], "Generator drift")
    for row in rows:
        require(len(row["memory"]["resident"]) <= 1, "Multiple loaded models")
        require(
            all(
                a["options"] == OPTIONS and a["model"] == expected["name"]
                for a in row["generation"]
            ),
            "Generation settings drift",
        )
    return meta, rows


def check_links(row: dict, ranked: list[dict], baseline: bool) -> list[list[int]]:
    """Verify displayed markers and exact indexed provenance before scoring."""
    refs = row["citations"]
    if row["status"] != "answered":
        require(not refs, "Unexpected citations")
        return []
    for ref in refs:
        require(
            any(
                all(p[k] == ref[k] for k in ("file_sha256", "page", "passage"))
                for p in ranked
            ),
            "Passage outside retrieval",
        )
    ids = [c["source_id"] for c in refs]
    require(bool(ids) and len(ids) == len(set(ids)), "Missing or duplicated IDs")
    if baseline:
        require(
            set(map(int, re.findall(r"\[Source (\d+)\]", row["answer"]))) == set(ids),
            "Broken baseline markers",
        )
        return [ids]
    claims = json.loads(row["generation"][-1]["response"])["claims"]
    links = [[int(key[1:]) for key in claim["evidence_ids"]] for claim in claims]
    rendered = " ".join(
        claim["text"].strip() + " " + " ".join(f"[Source {i}]" for i in group)
        for claim, group in zip(claims, links, strict=True)
    )
    require(
        rendered == row["answer"] and ids == [i for group in links for i in group],
        "Broken claim links",
    )
    return links


def score() -> dict:
    header, cases, ranked = frozen()
    sources = {
        key: source_pages(ROOT / "corpus" / name)
        for key, name in header["source_files"].items()
    }
    reviews = load_json(RESULTS / "rq05-reviews.json")
    decisions = load_json(RESULTS / "rq06-reviews.json")
    result = {}
    contexts = {}
    for arm in ARMS:
        meta, rows = read_arm(arm, header["case_ids"])
        if arm.endswith("ids"):
            contexts = {r["id"]: r["context_sha256"] for r in rows}
        require(
            set(decisions[arm]) == {r["id"] for r in rows if r["status"] == "answered"},
            "Review coverage mismatch",
        )
        scored = []
        for row, case in zip(rows, cases, strict=True):
            key = case["id"]
            if arm.endswith("fallback"):
                require(row["context_sha256"] == contexts[key], "Unmatched context")
            if arm in ("ids", "fallback"):
                # The original dev index contains no internal paragraph breaks.
                # Rebuild the expected ID map independently of production code.
                expected = {
                    f"E{i}": {
                        "document": header["source_files"][p["file_sha256"]],
                        "text": p["passage"],
                    }
                    for i, p in enumerate(ranked[key], 1)
                }
                require(
                    sha(json.dumps(expected, ensure_ascii=False))
                    == row["context_sha256"],
                    "Wrong evidence mapping",
                )
                for ref in row["citations"]:
                    require(
                        expected[f"E{ref['source_id']}"]["text"]
                        == ref["quote"]
                        == ref["passage"],
                        "Wrong displayed evidence",
                    )
            links = check_links(row, ranked[key], arm == "baseline")
            decision = decisions[arm].get(key)
            require(bool(decision) == bool(links), "Missing or surplus review")
            if decision:
                digest = review_key(key, row["answer"])
                require(
                    decision["key"] == digest
                    and decision["decision"] in ("correct", "incorrect", "refused")
                    and decision["reason"].strip(),
                    "Invalid judgment",
                )
                require(
                    len(decision["support"]) == len(links)
                    and all(isinstance(x, bool) for x in decision["support"]),
                    "Missing claim review",
                )
                if digest in reviews:
                    require(
                        reviews[digest]["decision"] == decision["decision"],
                        "Conflicting judgments",
                    )
                reviews[digest] = decision
            record = metric(row, case, reviews, sources)
            attempts = row["generation"]
            record.update(
                retrieval=retrieval(case, ranked[key], 5),
                links=links,
                citation_count=len(row["citations"]),
                gold_span_citations=sum(
                    any(
                        citation["file_sha256"] == item["file_sha256"]
                        and citation["page"] == item["page"]
                        and item["passage"] in citation["quote"]
                        for fact in case["facts"]
                        for item in fact["evidence"]
                    )
                    for citation in row["citations"]
                ),
                support=decision["support"] if decision else [],
                prompt_tokens=sum(a.get("prompt_eval_count") or 0 for a in attempts),
                generated_tokens=sum(a.get("eval_count") or 0 for a in attempts),
                response_bytes=sum(
                    len((a.get("response") or "").encode()) for a in attempts
                ),
                retries=max(0, len(attempts) - 1),
            )
            scored.append(record)
        summary = summarize(scored)
        # The historical rejected-answer decoder only understands copied quotes.
        # Compare delivered responses, never give raw rejected claims credit.
        summary.pop("correct_first_parseable_after_verifier_failure")
        summary.pop("absent_rejected_assertion")
        for record in scored:
            record.pop("rejected_first_parseable_factual")
            record.pop("absent_rejected_assertion")
        samples = [meta["before"], *(r["memory"] for r in rows)]
        swap = [float(re.search(r"used = ([\d.]+)M", m["sysctl"])[1]) for m in samples]
        summary.update(
            journal_sha256=file_digest(RESULTS / f"rq06-{arm}.jsonl.gz"),
            schema_bytes=meta["schema_bytes"],
            swap_mib_start_peak_end=[swap[0], max(swap), swap[-1]],
            swapout_pages=samples[-1]["swapouts"] - samples[0]["swapouts"],
            fully_supported_correct=sum(
                r["correct"] and r["exact_quotes"] and all(r["support"]) for r in scored
            ),
            **{
                k: sum(r[k] for r in scored)
                for k in (
                    "citation_count",
                    "gold_span_citations",
                    "prompt_tokens",
                    "generated_tokens",
                    "response_bytes",
                    "retries",
                )
            },
        )
        result[arm] = {"summary": summary, "cases": scored}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    save(parser.parse_args().output, score())
