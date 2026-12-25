"""Regression checks for RQ-05's evidence and comparison boundaries."""

import json

import pytest
from rq02_dataset import evidence_keys, load_corpora
from rq05 import DISTRACTORS, oracle_keys
from rq05_review import metric, read_capture, review_key


def test_oracle_uses_source_spans_and_deterministic_distractors():
    _, cases, _ = load_corpora()
    by_id = {case["id"]: case for case in cases}
    for case in cases:
        keys = oracle_keys(case, by_id)
        if case["should_abstain"]:
            assert keys == evidence_keys(by_id[DISTRACTORS[case["id"]]])
        else:
            assert keys == evidence_keys(case)
        assert keys


def test_only_an_actual_refusal_gets_absence_credit():
    row = {
        "status": "verifier_rejected",
        "answer": "I don't have enough information.",
        "citations": [],
        "generation": [{"response": '{"answer":"Three days."}'}],
    }
    case = {"id": "IF-028", "should_abstain": True}
    measured = metric(
        row,
        case,
        {review_key(case["id"], "Three days."): {"decision": "incorrect"}},
        {},
    )
    assert not measured["true_refusal"]
    assert not measured["absent_assertion"]
    assert measured["absent_rejected_assertion"]
    assert measured["rejected_first_parseable_factual"] == "incorrect"


def test_answer_without_factual_review_earns_no_credit():
    row = {
        "status": "answered",
        "answer": "14 days.",
        "citations": [],
        "generation": [],
    }
    case = {"id": "IF-004", "should_abstain": False}
    measured = metric(row, case, {}, {})
    assert not measured["correct"]
    assert measured["factual"] == "unverified"


def test_incomplete_runs_cannot_shrink_denominators(tmp_path):
    path = tmp_path / "partial.jsonl"
    records = [{"type": "metadata", "case_ids": ["IF-004"]}, {"type": "complete"}]
    path.write_text("\n".join(json.dumps(item) for item in records))
    with pytest.raises(
        ValueError, match="Missing, out-of-order or duplicated outcomes"
    ):
        read_capture(path)


def test_exact_quote_checks_index_text_and_source_provenance():
    from rq05_review import exact_quotes

    source = {"digest": {None: "First paragraph.\n\nSecond paragraph."}}
    citation = {
        "source_id": 1,
        "file_sha256": "digest",
        "page": None,
        "passage": "First paragraph. Second paragraph.",
        "quote": "Second paragraph.",
    }
    assert exact_quotes({"citations": [citation]}, source)
    assert not exact_quotes(
        {"citations": [dict(citation, quote="Second sentence.")]}, source
    )
