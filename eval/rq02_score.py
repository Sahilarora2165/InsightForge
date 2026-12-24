"""Evaluate frozen development cases without changing the historical scorer."""

import re
from collections import Counter
from statistics import mean

from answer_quality import rate
from rq02_dataset import evidence_keys
from validate import normalize_question, require

REFUSALS = {"low_confidence", "model_refusal"}
FAILURES = {
    "timeout",
    "http_error",
    "retrieval_error",
    "invalid_output",
    "verifier_rejected",
    "pipeline_unavailable",
    "no_documents",
    "missing",
}


def retrieval(case: dict, ranked: list[dict], depth: int) -> dict | None:
    keys = evidence_keys(case)
    if not keys:
        return None
    covered = set()
    ranks = []
    for rank, item in enumerate(ranked[:depth], 1):
        matches = {
            key
            for key in keys
            if key.file_sha256 == item["file_sha256"]
            and key.page == item["page"]
            and key.passage in item["passage"]
        }
        if matches - covered:
            ranks.append(rank)
            covered.update(matches)
    return {
        "matched": len(covered),
        "required": len(keys),
        "recall": len(covered) / len(keys),
        "reciprocal_rank": 1 / ranks[0] if ranks else 0.0,
        "all_required": len(covered) == len(keys),
        "ranks": ranks,
    }


def signature(review: dict) -> tuple:
    return (
        review["refused"],
        review["answers_question"],
        review["material_error"],
        tuple(sorted(review["facts"].items())),
        tuple(
            sorted(
                (
                    normalize_question(claim["text"]),
                    claim["supported"],
                    tuple(sorted(claim["citations"])),
                )
                for claim in review["claims"]
            )
        ),
    )


def reconcile(passes: list[dict], adjudication: dict | None = None) -> dict:
    if (
        len(passes) == 2
        and all(row["decision"] == "verified" for row in passes)
        and signature(passes[0]) == signature(passes[1])
    ):
        return {**passes[0], "method": "two blinded passes agreed"}
    if adjudication is not None and adjudication["decision"] == "verified":
        return {**adjudication, "method": "separate adjudication pass"}
    return {
        "decision": "unresolved",
        "reason": "Independent judgments missing, uncertain, or disagree.",
    }


def literals_present(answer: str, values: list[str]) -> bool:
    return not values or any(
        re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", answer, re.IGNORECASE)
        for value in values
    )


def citations_checked(raw: dict) -> dict[int, dict]:
    citations = raw.get("citations", [])
    counts = Counter(item["source_id"] for item in citations)
    return {
        item["source_id"]: {
            "source_id": item["source_id"],
            "file_sha256": item["file_sha256"],
            "page": item["page"],
            "exact": bool(
                counts[item["source_id"]] == 1
                and item["indexed"]
                and item["quote"].strip()
                and item["quote"] in item["passage"]
            ),
            "supports_claim": False,
            "count": counts[item["source_id"]],
        }
        for item in citations
    }


def check_claims(review: dict, answer: str, citations: dict[int, dict]) -> list[dict]:
    claims: dict[str, dict] = {}
    markers = {int(source) for source in re.findall(r"\[Source ([1-9]\d*)\]", answer)}
    for claim in review["claims"]:
        text = claim["text"]
        normalized = normalize_question(text)
        require(
            bool(normalized) and text in answer, "Claim must be a verbatim answer span"
        )
        linked = set(claim["citations"])
        require(linked <= citations.keys(), "Review refers to an unknown citation")
        prior = claims.get(normalized)
        if prior:
            prior["supported"] &= claim["supported"]
            prior["links"].update(linked)
            prior["reasons"].append(claim["reason"])
        else:
            claims[normalized] = {
                "text": text,
                "supported": claim["supported"],
                "links": linked,
                "reasons": [claim["reason"]],
            }
    for claim in claims.values():
        links = sorted(claim.pop("links"))
        valid = [
            source
            for source in links
            if source in markers and citations[source]["exact"]
        ]
        claim["citations"] = links
        claim["covered"] = claim["supported"] and bool(valid)
        if claim["covered"]:
            for source in valid:
                citations[source]["supports_claim"] = True
    return list(claims.values())


def evaluate(case: dict, raw: dict, review: dict | None, depth: int) -> dict:
    status = raw["status"]
    require(
        status in REFUSALS | FAILURES | {"answered"},
        f"Unknown capture status: {status}",
    )
    absent = case["should_abstain"]
    answer = raw.get("answer") or ""
    rank = retrieval(case, raw.get("ranked", []), depth)
    citations = citations_checked(raw)
    claims = []
    verdict = {}
    refused = None
    verified = status in REFUSALS
    correct = False
    if verified:
        refused = True
    elif status == "answered" and review and review.get("decision") == "verified":
        facts = {fact["id"]: fact for fact in case["facts"]}
        require(
            facts.keys() == review["facts"].keys(), "Review fact IDs do not match label"
        )
        require(bool(answer.strip()), "Answered capture has no answer")
        claims = check_claims(review, answer, citations)
        refused = review["refused"]
        require(not refused or not claims, "A substantive answer cannot be a refusal")
        require(bool(claims) or refused, "Substantive answer has no reviewed claims")
        verified = True
        verdict = {
            key: {
                "met": passed,
                "literal_present": literals_present(
                    answer, facts[key].get("literals", [])
                ),
            }
            for key, passed in review["facts"].items()
        }
        correct = (
            not absent
            and not refused
            and review["answers_question"]
            and not review["material_error"]
            and all(claim["supported"] for claim in claims)
            and all(
                fact["met"] and fact["literal_present"] for fact in verdict.values()
            )
        )
    grounded = correct and bool(citations) and all(claim["covered"] for claim in claims)
    return {
        "id": case["id"],
        "should_abstain": absent,
        "status": status,
        "decision": "verified" if verified else "unresolved",
        "refused": refused,
        "refusal_reason": (raw.get("refusal_reason") or status) if refused else None,
        "correct": correct,
        "grounded": grounded,
        "success": absent and refused is True or grounded,
        "facts": verdict,
        "claims": claims,
        "citations": list(citations.values()),
        "retrieval": rank,
        "review": review,
        "error": raw.get("error"),
        "latency_ms": raw.get("latency_ms"),
        "generation_attempts": len(raw.get("generation", [])),
    }


def aggregate(rows: list[dict]) -> dict:
    answerable = [row for row in rows if not row["should_abstain"]]
    absent = [row for row in rows if row["should_abstain"]]
    claims = [claim for row in rows for claim in row["claims"]]
    citations = [item for row in rows for item in row["citations"]]
    cited = sum(item["count"] for item in citations)
    confusion = {}
    for key, group in (("answerable", answerable), ("absent", absent)):
        confusion.update(
            {
                f"{key}_answered": sum(row["refused"] is False for row in group),
                f"{key}_refused": sum(row["refused"] is True for row in group),
                f"{key}_failed_or_unverified": sum(
                    row["refused"] is None for row in group
                ),
            }
        )
    recalls = [row["retrieval"]["recall"] for row in answerable]
    rr = [row["retrieval"]["reciprocal_rank"] for row in answerable]
    matched = sum(row["retrieval"]["matched"] for row in answerable)
    required = sum(row["retrieval"]["required"] for row in answerable)
    return {
        "cases": len(rows),
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "decision_coverage": rate(
            sum(row["decision"] == "verified" for row in rows), len(rows)
        ),
        "success": rate(sum(row["success"] for row in rows), len(rows)),
        "factual_correctness": rate(
            sum(row["correct"] for row in answerable), len(answerable)
        ),
        "grounded_correctness": rate(
            sum(row["grounded"] for row in answerable), len(answerable)
        ),
        "correct_refusal": rate(confusion["absent_refused"], len(absent)),
        "false_refusal": rate(confusion["answerable_refused"], len(answerable)),
        "claim_support": rate(sum(claim["supported"] for claim in claims), len(claims)),
        "citation_completeness": rate(
            sum(claim["covered"] for claim in claims), len(claims)
        ),
        "citation_support": rate(
            sum(item["supports_claim"] for item in citations), cited
        ),
        "exact_span_validity": rate(sum(item["exact"] for item in citations), cited),
        "retrieval_recall": {
            "matched": matched,
            "required": required,
            "cases": len(recalls),
            "mean": mean(recalls) if recalls else "N/A",
        },
        "retrieval_any_mrr": {
            "sum": sum(rr),
            "denominator": len(rr),
            "rate": mean(rr) if rr else "N/A",
        },
        "retrieval_all_required": rate(
            sum(row["retrieval"]["all_required"] for row in answerable), len(answerable)
        ),
        "confusion": confusion,
    }


def score(cases: list[dict], capture: dict, reviews: dict, depth: int) -> dict:
    require(
        type(depth) is int and depth > 0, "Retrieval depth must be a positive integer"
    )
    expected = {case["id"] for case in cases}
    raw = {row["id"]: row for row in capture["cases"]}
    require(
        len(raw) == len(capture["cases"]) and raw.keys() <= expected,
        "Unknown or duplicate capture ID",
    )
    require(reviews.keys() <= expected, "Unknown review ID")
    rows = [
        evaluate(
            case,
            raw.get(case["id"], {"status": "missing"}),
            reviews.get(case["id"]),
            depth,
        )
        for case in cases
    ]
    return {"depth": depth, "summary": aggregate(rows), "cases": rows}
