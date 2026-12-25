"""Regression tests for refusal and fallback score decisions."""

from unittest.mock import Mock

import pytest

from app.services import rag


def candidate(score: float) -> rag.SearchResult:
    return rag.SearchResult(
        "chunk", "document", "Policy", "Policy text", 1, None, score
    )


def test_unavailable_reranker_with_weak_fused_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = rag.RAGService()
    monkeypatch.setattr(service, "_cross_encoder_loaded", True)
    monkeypatch.setattr(service, "_cross_encoder", None)
    monkeypatch.setattr(service, "hybrid_search", Mock(return_value=[candidate(0.01)]))
    result = service.prepare_answer(
        "A question", document_ids=("document",), top_k=5, alpha=0.7
    )
    assert result.refusal is not None and "unavailable" in result.refusal
    assert not result.sources


def test_reranking_preserves_fused_score(monkeypatch: pytest.MonkeyPatch) -> None:
    service = rag.RAGService()
    encoder = Mock()
    encoder.predict.return_value = [0.94]
    monkeypatch.setattr(rag.RAGService, "_cross_encoder_loaded", True)
    monkeypatch.setattr(rag.RAGService, "_cross_encoder", encoder)
    original = candidate(0.015)
    ranked = service.rerank("A question", [original])
    assert ranked[0].score == original.score == 0.015
    assert ranked[0].reranker_score == 0.94


@pytest.mark.parametrize("fused", [0.01, 1 / rag.RRF_K, 1 / (rag.RRF_K + 1)])
def test_rrf_rank_cannot_authorize_generation(
    monkeypatch: pytest.MonkeyPatch, fused: float
) -> None:
    service = rag.RAGService()
    monkeypatch.setattr(service, "_cross_encoder_loaded", True)
    monkeypatch.setattr(service, "_cross_encoder", None)
    monkeypatch.setattr(service, "hybrid_search", Mock(return_value=[candidate(fused)]))
    prepared = service.prepare_answer(
        "A question", document_ids=("document",), top_k=5, alpha=0.7
    )
    assert prepared.refusal == rag.EVIDENCE_CHECK_UNAVAILABLE
    assert prepared.context == ""


@pytest.mark.parametrize(
    ("logit", "answerable"), [(3.4999, False), (3.5, True), (3.5001, True)]
)
def test_calibrated_logit_boundary(
    monkeypatch: pytest.MonkeyPatch, logit: float, answerable: bool
) -> None:
    service = rag.RAGService()
    monkeypatch.setattr(rag.settings, "RAG_RERANKER_MIN_LOGIT", 3.5)
    encoder = Mock()
    encoder.predict.return_value = [logit]
    monkeypatch.setattr(service, "_cross_encoder_loaded", True)
    monkeypatch.setattr(service, "_cross_encoder", encoder)
    monkeypatch.setattr(
        service, "hybrid_search", Mock(return_value=[candidate(1 / 61)])
    )
    prepared = service.prepare_answer(
        "A question", document_ids=("document",), top_k=5, alpha=0.7
    )
    assert prepared.refusal == (None if answerable else rag.LOW_CONFIDENCE)
    assert bool(prepared.sources) is answerable


def test_empty_scope_and_empty_candidates_are_distinct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = rag.RAGService()
    search = Mock(return_value=[])
    monkeypatch.setattr(service, "hybrid_search", search)
    assert (
        service.prepare_answer(
            "A question", document_ids=(), top_k=5, alpha=0.7
        ).refusal
        == rag.NO_DOCUMENTS
    )
    search.assert_not_called()
    assert (
        service.prepare_answer(
            "A question", document_ids=("document",), top_k=5, alpha=0.7
        ).refusal
        == rag.LOW_CONFIDENCE
    )


@pytest.mark.parametrize("scores", [[], [float("nan")], [float("inf")]])
def test_malformed_reranking_is_a_model_error(
    monkeypatch: pytest.MonkeyPatch, scores: list[float]
) -> None:
    service = rag.RAGService()
    encoder = Mock()
    encoder.predict.return_value = scores
    monkeypatch.setattr(service, "_cross_encoder_loaded", True)
    monkeypatch.setattr(service, "_cross_encoder", encoder)
    with pytest.raises(ValueError, match="invalid relevance scores"):
        service.rerank("A question", [candidate(1 / 61)])


def test_low_logit_with_specific_evidence_reaches_verification(monkeypatch):
    service = rag.RAGService()
    row = candidate(0.01)
    row.text = "Borrowed instruments require renewal every seven days."
    row.reranker_score = -2.0
    monkeypatch.setattr(service, "hybrid_search", Mock(return_value=[row]))
    monkeypatch.setattr(service, "rerank", Mock(return_value=[row]))
    prepared = service.prepare_answer(
        "When do borrowed instruments need renewal?",
        document_ids=["document"],
        top_k=5,
        alpha=0.7,
    )
    assert prepared.refusal is None
    assert prepared.chunk_ids == ["chunk"]
