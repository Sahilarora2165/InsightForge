from unittest.mock import Mock

from app.services import rag


def test_refusal_does_not_start_a_recovery_request(monkeypatch):
    service = rag.RAGService()
    texts = ["Returns go to the Sales Office.", "Billing disputes go to Accounts."]
    hits = [
        rag.SearchResult(str(i), "d", "Guide", text, None, i, 1)
        for i, text in enumerate(texts)
    ]
    prepared = rag.PreparedAnswer(*service.build_context(hits))
    post = Mock()
    monkeypatch.setattr(rag.requests, "post", post)
    post.return_value.json.return_value = {
        "response": '{"status":"insufficient_evidence","claims":[]}'
    }
    result = service.generate_answer(
        "Where do returns go and where do billing disputes go?", prepared
    )
    assert result.answer == rag.MODEL_REFUSAL
    assert not result.citations
    post.assert_called_once()


def test_preserve_qualified_price_order():
    quote = "Normal lodging costs $90 before taxes. For members lodging costs $70 before taxes."
    q = "What is the pre-tax lodging price for normal bookings and members?"
    assert rag.supporting_passages(
        q, "Normal lodging is $90 pre-tax. For members it is $70 pre-tax.", [quote]
    )
    assert not rag.supporting_passages(
        q, "Normal lodging is $70 pre-tax. For members it is $90 pre-tax.", [quote]
    )


def test_qualifying_rule_preserves_restriction():
    assert (
        rag.qualifying_rule(
            "The supervisor meets guests at reception.",
            "Visitor entry. The supervisor must meet guests at reception before entry.",
        )
        == "The supervisor must meet guests at reception before entry."
    )


def test_code_support_excludes_related_text_and_neighboring_forms():
    question = "What ticket class requests an address correction?"
    claim = "Ticket class ADR-FIX requests an address correction."
    assert rag.supporting_passages(
        question,
        claim,
        [
            "Address corrections use ticket class ADR-FIX.",
            "The office requests address records for correction.",
        ],
    ) == [0]
    q = "Can electronic substitute A-7 use menus and what is the default for switches?"
    text = "Electronic substitute A-7 forbids menus. Switches default to off."
    assert rag.supporting_passages(
        q,
        text,
        [
            "Electronic A-7 forbids menus. Switches default to off.",
            "Electronic substitute A-7P forbids menus. Switches default to off.",
            "Electronic substitute A-7 accepts timely applications.",
        ],
    ) == [0]
    assert not rag.supporting_passages(
        q,
        text,
        [
            "Electronic substitute A-7P forbids menus. Switches default to off.",
        ],
    )
    assert rag.supporting_passages(
        q,
        text,
        [
            "Electronic A-7 forbids menus.",
            "Switches default to off.",
        ],
    ) == [0, 1]
