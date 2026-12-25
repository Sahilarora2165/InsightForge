"""Judge contract checks that protect the live quality report."""

import pytest
from rq02_dataset import load_corpora
from rq02_replay import original_fixture
from rq03_judge import assess, packet
from rq03_report import batch_matches, close_ranking


@pytest.fixture
def answer_fixture():
    _, cases, _ = load_corpora()
    by_id = {case["id"]: case for case in cases}
    rows, _ = original_fixture(by_id)
    row = rows[0]
    return by_id[row["id"]], row


def test_detached_source_can_be_checked_for_each_numeric_answer_unit(answer_fixture):
    case, row = answer_fixture
    row = {
        **row,
        "answer": "A shared room costs USD 12.50. This rate applies to staff.\n\n[Source 1]",
    }
    units = packet(case, row)["units"]
    assert [unit["text"] for unit in units] == [
        "A shared room costs USD 12.50.",
        "This rate applies to staff.",
    ]
    assert [unit["links"] for unit in units] == [[1], [1]]


def test_no_credit_when_reviewer_is_uncertain(answer_fixture, monkeypatch):
    case, row = answer_fixture

    def uncertain(*args):
        raise ValueError("Uncertain judgment")

    monkeypatch.setattr("rq03_judge.entails", uncertain)
    assert assess("", "", case, row)["decision"] == "unresolved"


def test_judge_isolates_answer_reference_and_quote(answer_fixture, monkeypatch):
    case, row = answer_fixture
    row["citations"][0]["quote"] = "An unrelated quote."
    calls = []

    def check(url, model, question, premise, hypothesis, phase, task):
        calls.append((premise, hypothesis))
        return premise != "An unrelated quote."

    monkeypatch.setattr("rq03_judge.entails", check)
    verdict = assess("", "", case, row)
    assert verdict["decision"] == "verified"
    assert verdict["claims"][0]["supported"]
    assert verdict["claims"][0]["citations"] == []
    assert calls[0] == ("Reception holds unclaimed items for 21 days.", "21 days")
    assert calls[1][0] == case["facts"][0]["evidence"][0]["passage"]
    assert calls[2][0] == "An unrelated quote."


def test_unlinked_quote_fails_closed(answer_fixture, monkeypatch):
    case, row = answer_fixture
    row["answer"] = "21 days. [Source 2]"
    monkeypatch.setattr("rq03_judge.entails", lambda *args: True)
    assert assess("", "", case, row)["decision"] == "unresolved"


def test_matched_ranking_uses_stable_identity_and_score():
    item = {"file_sha256": "sample", "page": 1, "passage": "Text", "logit": 4.0}
    reference = {"final": [dict(item, chunk_id="original")]}
    other = {"final": [dict(item, chunk_id="new-index")]}
    assert close_ranking(reference, other, "final", "logit")
    other["final"][0]["logit"] = 3.0
    assert not close_ranking(reference, other, "final", "logit")


def test_detects_logits_assigned_to_wrong_pairs():
    from hashlib import sha256

    candidates = [{"chunk_id": key, "passage": key} for key in ("one", "two")]
    trace = {
        "candidates": candidates,
        "final": [{**candidates[0], "logit": 8.0}],
        "pair_batches": [
            {
                "logits": [3.0, 8.0],
                "text_sha256": [
                    sha256(row["passage"].encode()).hexdigest() for row in candidates
                ],
            }
        ],
    }
    assert not batch_matches(trace)


def test_claims_keep_abbreviations_and_split_independent_clauses(answer_fixture):
    case, row = answer_fixture
    row["answer"] = (
        "The office closes at 6 p.m. on weekdays, and its gate closes later. [Source 1]"
    )
    units = packet(case, row)["units"]
    assert [unit["text"] for unit in units] == [
        "The office closes at 6 p.m. on weekdays",
        "its gate closes later.",
    ]
    assert all(unit["links"] == [1] for unit in units)


def test_one_successful_pass_cannot_override_uncertainty(answer_fixture, monkeypatch):
    case, row = answer_fixture

    def check(url, model, question, premise, hypothesis, phase, task):
        if phase == 0:
            raise ValueError("Uncertain judgment")
        return phase == 1

    monkeypatch.setattr("rq03_judge.entails", check)
    assert assess("", "", case, row)["decision"] == "unresolved"


def test_duplicate_citation_does_not_hide_bad_quote():
    from rq03_report import rejected_attempts

    row = {
        "ranked": [{"passage": "Policy text"}],
        "trace": {
            "verification": [{"rejection": "duplicate source"}],
            "schema_validation": [[]],
        },
        "generation": [
            {
                "response": '{"citations":[{"source_id":1,"quote":"wrong"},{"source_id":1,"quote":"Policy"}]}'
            }
        ],
    }
    assert rejected_attempts(row) == [
        ["quote is not an exact source span", "duplicate source"]
    ]


def test_repeated_order_catches_changed_mapping():
    from rq03_report import repeats

    entry = {"file_sha256": "one", "page": 1, "passage": "policy"}
    other = {**entry, "file_sha256": "two"}
    trace = {"candidates": [entry, other], "final": [entry, other], "vectors": []}
    row = {
        "id": "test",
        "trace": trace,
        "answer": "response",
        "citations": [],
        "status": "answered",
    }
    meta = dict.fromkeys(
        ("manifest_sha256", "models", "parameters", "corpus", "settings_after_encoder"),
        "same",
    )
    baseline = {**meta, "cases": [row]}
    swapped = {**row, "trace": {**trace, "final": [other, entry]}}
    comparison = repeats(baseline, {**meta, "cases": [row, swapped, row]})
    assert [result["matches_baseline_final"] for result in comparison] == [
        True,
        False,
        True,
    ]


def test_question_fragment_alone_cannot_earn_support(answer_fixture, monkeypatch):
    case, row = answer_fixture
    row["answer"] = "unclaimed belongings [Source 1]"
    monkeypatch.setattr("rq03_judge.entails", lambda *args: True)
    review = assess("", "", case, row)
    assert not review["facts"]["F1"]
    assert not review["claims"][0]["supported"]
    assert not review["claims"][0]["citations"]
