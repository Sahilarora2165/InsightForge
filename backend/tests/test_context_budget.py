"""Whole-source packing and scoped follow-up regressions."""

import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from app.services import rag
from app.services.chat_history import PromptHistory

ROW = rag.SearchResult("c", "d", "Guide", "Limit | Days\nA | 10", 1, None, 0.1, 6, "v1")


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(rag.requests, "post", Mock())
    return rag.RAGService()


def test_overlap_preserves_versions_pages_and_other_sources(service):
    rows = [
        ROW,
        replace(ROW, chunk_id="other", text=ROW.text),
        replace(ROW, chunk_id="new", index_version="v2"),
        replace(ROW, chunk_id="next", page_number=2),
        replace(ROW, chunk_id="second", document_id="d2"),
    ]
    prepared = rag.PreparedAnswer(*service.build_context(rows))
    assert prepared.chunk_ids == ["c", "new", "next", "second"]
    assert all(e.citation.quote == ROW.text for e in prepared.sources.values())


@pytest.mark.parametrize(
    "question,text", [("字" * 2000, ROW.text), ("Compare both", "x 1 " * 3000)]
)
def test_no_partial_pack(service, question, text):
    prepared = rag.PreparedAnswer(
        *service.build_context([ROW, replace(ROW, text=text, chunk_id="c2")])
    )
    assert not service.generate_answer(question, prepared).citations
    rag.requests.post.assert_not_called()


def test_followup_keeps_recent_whole_turns(service):
    history = PromptHistory(
        [("Old", "x 1 " * 2000), ("Which guide?", "Guide A")], ["old", "new"]
    )
    prepared = rag.PreparedAnswer(*service.build_context([ROW]))
    rag.requests.post.return_value.json.return_value = {
        "response": '{"status":"insufficient_evidence","claims":[]}'
    }
    service.generate_answer("What is its limit?", prepared, history=history)
    data = json.loads(rag.requests.post.call_args.kwargs["json"]["prompt"])
    assert data["history"] == [["Which guide?", "Guide A"]]
    assert data["question"] == "What is its limit?"
    assert history.chunk_ids == ["old", "new"]


def test_model_reported_overrun(service):
    prepared = rag.PreparedAnswer(*service.build_context([ROW]))
    rag.requests.post.return_value.json.return_value = {
        "prompt_eval_count": rag.INPUT_LIMIT + 1,
        "response": '{"status":"answered","claims":[{"text":"10 Days","evidence_ids":["E1"]}]}',
    }
    with pytest.raises(ValueError, match="budget"):
        service.generate_answer("Which limit?", prepared)


def test_ambiguous_or_lost_referent(service):
    prepared = rag.PreparedAnswer(*service.build_context([ROW]))
    for history in (None, PromptHistory([("Guide A", "x 1 " * 3000)], ["c"])):
        assert rag.pack_prompt("What is its limit?", prepared, history) is None
    conflict = rag.PreparedAnswer(
        *service.build_context(
            [
                replace(ROW, text="Limit: 5 days"),
                replace(ROW, document_id="d2", text="Limit: 10 days"),
            ]
        )
    )
    assert rag.pack_prompt("What is the limit?", conflict, None) is None


def test_comparison_retains_lower_ranked_policy_and_exact_table(service):
    rows = [
        replace(
            ROW,
            chunk_id=str(i),
            document_id=str(i),
            reranker_score=6 - i * 2,
            text=f"Year | Limit\n{2020 + i} | {i}",
        )
        for i in range(6)
    ]
    assert rag.select_context("Which limit?", rows) == rows[:2]
    assert (
        rag.select_context(
            "Which limit?", [rows[0], rows[1], replace(rows[2], reranker_score=4)]
        )[-1].chunk_id
        == "2"
    )
    selected = rag.select_context("Compare 2020 and 2024", rows)
    assert selected == rows[:5]
    prepared = rag.PreparedAnswer(*service.build_context(selected))
    prompt = rag.pack_prompt("Compare 2020 and 2024", prepared, None)
    assert json.loads(prompt)["evidence"]["E5"]["text"] == rows[4].text
    assert rag.prompt_cost(prompt) + rag.GENERATION_OPTIONS["num_predict"] <= 4096


def test_duplicate_does_not_displace_second_document(service, monkeypatch):
    second = replace(ROW, chunk_id="c3", document_id="d2", reranker_score=-2)
    hits = [ROW, replace(ROW, chunk_id="c2"), second]
    search = Mock(return_value=hits)
    monkeypatch.setattr(service, "hybrid_search", search)
    monkeypatch.setattr(service, "rerank", lambda q, rows, **kw: rows)
    prepared = service.prepare_answer(
        "What is its limit?", document_ids=["d", "d2"], top_k=5, alpha=0.7
    )
    search.assert_called_once_with(
        "What is its limit?", alpha=0.7, document_ids=["d", "d2"]
    )
    assert prepared.chunk_ids == ["c", "c3"]
