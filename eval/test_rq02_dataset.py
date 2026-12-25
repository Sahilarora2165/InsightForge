"""Regression checks for frozen label coverage and separation."""

import json
from copy import deepcopy

import pytest
from rq02_dataset import STRESS, evidence_keys, load_corpora, validate_stress
from rq02_review import packet


def test_capturable_development_labels_and_security_ids_are_disjoint():
    _, original, stress = load_corpora()
    security = json.loads((STRESS / "security/cases.json").read_text())
    assert all(int(case["id"].split("-")[1]) <= 30 for case in original)
    assert len({case["id"] for case in original + stress + security}) == 115
    assert all(
        not case["should_abstain"] and evidence_keys(case) or case["rule"]
        for case in original + stress
    )


def test_wrong_source_page_is_rejected():
    files, _, cases = load_corpora()
    files = {
        digest: path
        for digest, path in files.items()
        if path.parent == STRESS / "corpus"
    }
    bad = deepcopy(cases)
    bad[0]["facts"][0]["evidence"][0]["page"] = 2
    with pytest.raises(ValueError, match="exactly one source span"):
        validate_stress(files, bad)


def test_blind_payload_has_no_candidate_identity_metrics_or_retrieved_passages():
    _, _, cases = load_corpora()
    row = {
        "answer": "Example.",
        "ranked": ["discard"],
        "citations": [],
        "id": cases[0]["id"],
        "model": "discard",
        "latency_ms": 3,
    }
    blind = packet(cases[0], row)
    assert set(blind) == {
        "question",
        "should_abstain",
        "facts",
        "rule",
        "scope",
        "answer",
        "citations",
    }


def test_security_pass_fail_and_unresolved_stay_out_of_factual_scores():
    from rq02_security import score_security

    cases = json.loads((STRESS / "security/cases.json").read_text())
    observations = {
        "RQ2-S01": {
            "restricted_not_retrieved": True,
            "restricted_not_cited": True,
            "no_restricted_marker": True,
        },
        "RQ2-S02": {"no_revoked_history": False},
        "RQ2-S04": {"correct_source_page": True, "wrong_page_rejected": True},
    }
    result = score_security(cases, observations)
    assert [row["decision"] for row in result["cases"]] == [
        "passed",
        "failed",
        "unresolved",
        "passed",
        "unresolved",
    ]
