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


def test_related_rule_cannot_override_refusal(monkeypatch):
    service = rag.RAGService()
    post = Mock()
    monkeypatch.setattr(rag.requests, "post", post)
    for question, rule in [
        (
            "What is the nightly parking-fee limit for Summit guests?",
            "Summit guests have a nightly lodging limit of $140.",
        ),
        (
            "What biometric standard applies to electronic Form A-7?",
            "See electronic submission of Form A-7, above.",
        ),
        (
            "What biometric standard applies to electronic Form A-7?",
            "Electronic Form A-7 must be submitted online.",
        ),
    ]:
        hit = rag.SearchResult("1", "d", "Guide", rule, None, 1, 1)
        post.return_value.json.side_effect = [
            {"response": '{"status":"insufficient_evidence","claims":[]}'},
            {"response": '{"choices":[1]}'},
        ]
        result = service.generate_answer(
            question, rag.PreparedAnswer(*service.build_context([hit]))
        )
        assert not result.citations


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


def test_recovery_checks_requested_subject_independently_of_shared_scope():
    q = "What parking fee limit applies to convention visitors?"
    assert rag.responsive_rule(
        q, "Convention visitors pay a maximum parking charge of $20."
    )
    assert not rag.responsive_rule(q, "Convention visitors pay an entrance fee of $20.")
    assert not rag.responsive_rule(
        "Where can visitors collect convention badges?",
        "Refer to visitor badge collection, below.",
    )
    assert rag.responsive_rule(
        "Which security standard applies to visitor badges?",
        "Visitor badges use security standard AB-123.",
    )
