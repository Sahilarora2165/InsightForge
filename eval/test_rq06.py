"""Guard the paired comparison against evidence or display drift."""

import json

import pytest
from rq06 import RESULTS, frozen
from rq06_review import check_links, score


def test_replay_has_only_original_development_inputs():
    header, cases, ranked = frozen()
    assert len(cases) == 30
    assert sum(c["should_abstain"] for c in cases) == 6
    assert list(ranked) == header["case_ids"]
    assert all(len(items) == 5 for items in ranked.values())


def test_check_links_requires_exact_inputs_and_matching_markers():
    source = {"file_sha256": "digest", "page": None, "passage": "Indexed text."}
    row = {
        "status": "answered",
        "answer": "Indexed text. [Source 1]",
        "generation": [
            {
                "response": json.dumps(
                    {"claims": [{"text": "Indexed text.", "evidence_ids": ["E1"]}]}
                )
            }
        ],
        "citations": [{**source, "source_id": 1, "quote": source["passage"]}],
    }
    assert check_links(row, [source], False) == [[1]]
    with pytest.raises(ValueError, match="outside retrieval"):
        check_links(row, [], False)
    with pytest.raises(ValueError, match="Broken claim links"):
        check_links(dict(row, answer="Indexed text. [Source 2]"), [source], False)


def test_archived_review_replays():
    assert score() == json.loads((RESULTS / "rq06-score.json").read_text())


def test_diagnostics_match_only_contiguous_spans_in_rank_order():
    from rq03_report import packed_matches

    trace = {"final": [{"chunk_id": "a"}, {"chunk_id": "b"}]}
    for mapping in ({"1": "a", "2": "b"}, {"E1": "a", "E3": "b", "E2": "a"}):
        assert packed_matches(dict(trace, context={"sources": mapping}))
    for mapping in ({"E1": "a", "E3": "b"}, {"E1": "a", "E2": "b", "E3": "a"}):
        assert not packed_matches(dict(trace, context={"sources": mapping}))
