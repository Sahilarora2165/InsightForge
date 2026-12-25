import json
from unittest.mock import Mock

from app.services import rag


def test_recover_two_rules_once(monkeypatch):
    service = rag.RAGService()
    texts = ["Returns go to the Sales Office.", "Billing disputes go to Accounts."]
    hits = [
        rag.SearchResult(str(i), "d", "Guide", text, None, i, 1)
        for i, text in enumerate(texts)
    ]
    prepared = rag.PreparedAnswer(*service.build_context(hits))
    post = Mock()
    monkeypatch.setattr(rag.requests, "post", post)
    post.return_value.json.side_effect = [
        {"response": '{"status":"insufficient_evidence","claims":[]}'},
        {"response": json.dumps({"choices": [1, 2]})},
    ]
    result = service.generate_answer(
        "Where do returns go and where do billing disputes go?", prepared
    )
    assert len(result.citations) == 2
    assert post.call_count == 2
    assert len(json.loads(post.call_args.kwargs["json"]["prompt"])["requirements"]) == 2


def test_preserve_qualified_price_order():
    quote = "Normal lodging costs $90 before taxes. For members lodging costs $70 before taxes."
    q = "What is the pre-tax lodging price for normal bookings and members?"
    assert rag.supporting_passages(
        q, "Normal lodging is $90 pre-tax. For members it is $70 pre-tax.", [quote]
    )
    assert not rag.supporting_passages(
        q, "Normal lodging is $70 pre-tax. For members it is $90 pre-tax.", [quote]
    )


def test_recovery_keeps_verified_part_and_rejects_out_of_range_choice(monkeypatch):
    service = rag.RAGService()
    texts = ["Returns go to Sales.", "Billing disputes go to Accounts."]
    hits = [
        rag.SearchResult(str(i), "d", "Guide", t, None, i, 1)
        for i, t in enumerate(texts)
    ]
    prepared = rag.PreparedAnswer(*service.build_context(hits))
    post = Mock()
    monkeypatch.setattr(rag.requests, "post", post)
    first = {
        "response": json.dumps(
            {
                "status": "answered",
                "claims": [{"text": texts[0], "evidence_ids": ["E1"]}],
            }
        )
    }
    q = "Where do returns go and who handles billing disputes?"
    for choice in (1, 0, 99):
        post.return_value.json.side_effect = [
            first,
            {"response": json.dumps({"choices": [choice]})},
        ]
        result = service.generate_answer(q, prepared)
        assert texts[0] in result.answer
        assert (texts[1] in result.answer) == (choice == 1)
        assert (
            len(json.loads(post.call_args.kwargs["json"]["prompt"])["requirements"])
            == 1
        )


def test_missing_period_or_identifier_cannot_be_selected():
    for q in (
        "What payroll adjustment applies to a nine-day schedule?",
        "What payroll adjustment applies to Form W-8?",
        "What payroll adjustment applies in 2029?",
    ):
        assert (
            rag.correction_prompt(
                q, {"E1": "For 2028 apply the payroll adjustment on Form W-7."}, [q]
            )
            is None
        )


def test_compare_cells_only_with_matching_location_and_version():
    service = rag.RAGService()
    q = "Compare weekly transport fees in Tables 4 and 5 of the 2026 guide."

    def hit(table, price, version="v", page=3, doc="d"):
        return rag.SearchResult(
            str(table),
            doc,
            "guide-2026.pdf",
            f"Transport fees\nTable {table}\nWeekly . . . . .\n{price}",
            page,
            1,
            1,
            index_version=version,
        )

    def compare(second):
        prepared = rag.PreparedAnswer(*service.build_context([hit(4, 10), second]))
        return service._compare_rows(q, prepared)

    answer = compare(hit(5, 12))
    assert (
        answer
        and "Table 4 — Weekly | 10" in answer.answer
        and "Table 5 — Weekly | 12" in answer.answer
    )
    assert not compare(hit(5, 12, version="old"))
    assert not compare(hit(5, 12, page=5))
    assert not compare(hit(5, 12, doc="different"))


def test_qualifying_rule_preserves_restriction():
    assert (
        rag.qualifying_rule(
            "The supervisor meets guests at reception.",
            "Visitor entry. The supervisor must meet guests at reception before entry.",
        )
        == "The supervisor must meet guests at reception before entry."
    )
