"""Regression cases for the frozen development rubric."""

from copy import deepcopy

import pytest
from rq02_score import aggregate, evaluate, reconcile

PASSAGE = {
    "file_sha256": "a" * 64,
    "page": 1,
    "passage": "Pay USD 74 per day.",
}
OTHER = {
    "file_sha256": "b" * 64,
    "page": None,
    "passage": "Close at 16:45.",
}


@pytest.fixture
def case():
    return {
        "id": "known",
        "should_abstain": False,
        "facts": [
            {
                "id": "F1",
                "expected": "USD 74 per day",
                "variants": [],
                "evidence": [PASSAGE],
                "literals": ["USD 74", "$74"],
            }
        ],
        "required_evidence_coverage": 1,
    }


@pytest.fixture
def raw():
    return {
        "id": "known",
        "status": "answered",
        "answer": "Pay USD 74 per day. [Source 1]",
        "ranked": [PASSAGE, PASSAGE],
        "citations": [
            {**PASSAGE, "source_id": 1, "quote": PASSAGE["passage"], "indexed": True}
        ],
    }


@pytest.fixture
def review():
    return {
        "decision": "verified",
        "refused": False,
        "answers_question": True,
        "material_error": False,
        "facts": {"F1": True},
        "reason": "Page 1 states the rate.",
        "claims": [
            {
                "text": "Pay USD 74 per day.",
                "supported": True,
                "citations": [1],
                "reason": "Page 1 states the rate.",
            }
        ],
    }


def test_wrong_page_does_not_erase_factual_correctness(case, raw, review):
    raw["citations"][0].update(page=2, indexed=False)
    row = evaluate(case, raw, review, 5)
    assert row["correct"] and not row["grounded"]
    assert row["citations"][0]["exact"] is False
    assert row["claims"][0]["covered"] is False


def test_verbatim_but_irrelevant_quote(case, raw, review):
    raw["citations"][0] = {
        **OTHER,
        "source_id": 1,
        "quote": OTHER["passage"],
        "indexed": True,
    }
    review["claims"][0]["citations"] = []
    row = evaluate(case, raw, review, 5)
    assert row["citations"][0]["exact"] and not row["citations"][0]["supports_claim"]
    assert not row["grounded"]


def test_fabricated_quote(case, raw, review):
    raw["citations"][0]["quote"] = "Pay USD 47 per day."
    assert not evaluate(case, raw, review, 5)["citations"][0]["exact"]


def test_partial_multi_source_answer_and_duplicate_retrieval(case, raw, review):
    case["facts"].append({"id": "F2", "evidence": [OTHER]})
    case["required_evidence_coverage"] = 2
    review["facts"]["F2"] = False
    row = evaluate(case, raw, review, 5)
    assert not row["correct"]
    assert row["retrieval"] == {
        "matched": 1,
        "required": 2,
        "recall": 0.5,
        "reciprocal_rank": 1.0,
        "all_required": False,
        "ranks": [1],
    }


def test_refusal_on_answerable(case):
    row = evaluate(case, {"status": "low_confidence"}, None, 5)
    assert not row["correct"] and row["refused"]
    assert aggregate([row])["confusion"]["answerable_refused"] == 1


def test_absent_hallucination_and_empty_denominator(case, raw, review):
    case.update(should_abstain=True, facts=[], required_evidence_coverage=0)
    review["facts"] = {}
    result = aggregate([evaluate(case, raw, review, 5)])
    assert result["confusion"]["absent_answered"] == 1
    assert result["factual_correctness"] == {
        "numerator": 0,
        "denominator": 0,
        "rate": "N/A",
    }
    assert result["retrieval_any_mrr"]["rate"] == "N/A"


@pytest.mark.parametrize(
    "status", ["timeout", "verifier_rejected", "invalid_output", "missing"]
)
def test_failed_requests_are_not_correct_absent_refusals(case, status):
    case.update(should_abstain=True, facts=[], required_evidence_coverage=0)
    row = evaluate(case, {"status": status}, None, 5)
    assert row["refused"] is None and not row["success"]
    assert aggregate([row])["confusion"]["absent_failed_or_unverified"] == 1


def test_duplicate_claims_merge_without_overstating_support(case, raw, review):
    raw["answer"] += " Pay USD 74 per day!"
    review["claims"].append({**review["claims"][0], "text": "Pay USD 74 per day!"})
    row = evaluate(case, raw, review, 5)
    assert len(row["claims"]) == 1 and row["grounded"]


def test_contradictory_source_is_adjudicated_or_unverified(case, raw, review):
    opposing = deepcopy(review)
    opposing["material_error"] = True
    opposing["reason"] = "The new policy supersedes page 1."
    assert reconcile([review, opposing])["decision"] == "unresolved"
    decision = reconcile([review, opposing], opposing)
    row = evaluate(case, raw, decision, 5)
    assert not row["correct"] and not row["success"]


def test_missing_exact_literal_is_a_failure_even_with_positive_review(
    case, raw, review
):
    raw["answer"] = "Pay USD 740 per day. [Source 1]"
    review["claims"][0]["text"] = "Pay USD 740 per day."
    assert not evaluate(case, raw, review, 5)["correct"]


def test_unsupported_claim_with_no_marker_fails_completeness(case, raw, review):
    raw["answer"] = "Pay USD 74 per day."
    row = evaluate(case, raw, review, 5)
    assert row["correct"] and not row["grounded"]


def test_no_documents_in_a_public_index_is_a_failure(case):
    case.update(should_abstain=True, facts=[], required_evidence_coverage=0)
    row = evaluate(case, {"status": "no_documents"}, None, 5)
    assert row["refused"] is None and not row["success"]


def test_claim_copied_from_evidence_must_also_be_in_candidate_answer(case, raw, review):
    raw["answer"] = "The fee is USD 74 per day. [Source 1]"
    with pytest.raises(ValueError, match="verbatim answer span"):
        evaluate(case, raw, review, 5)
