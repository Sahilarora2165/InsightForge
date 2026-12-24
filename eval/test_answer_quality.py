"""Known examples for the development answer-quality rubric."""

import unittest

from answer_quality import score, span_matches


class AnswerQualityTest(unittest.TestCase):
    def test_counts_are_micro_averaged_and_separate_from_spans(self):
        rows = [
            {
                "id": "answer",
                "should_abstain": False,
                "review": {
                    "correct": True,
                    "refused": False,
                    "claims": [
                        {"text": "A true detail", "supported": True},
                        {"text": "A second true detail", "supported": True},
                    ],
                    "label_disagreement": None,
                },
                "citations": [{"supports_claim": True, "span_match": True}],
            },
            {
                "id": "wrong",
                "should_abstain": False,
                "review": {
                    "correct": False,
                    "refused": False,
                    "claims": [{"text": "A made-up detail", "supported": False}],
                    "label_disagreement": "The expected answer omits a qualifier.",
                },
                "citations": [{"supports_claim": False, "span_match": True}],
            },
            refusal("false-refusal", False),
            refusal("correct-refusal", True),
            {
                "id": "answered-absent",
                "should_abstain": True,
                "review": {
                    "correct": None,
                    "refused": False,
                    "claims": [{"text": "An ungrounded guess", "supported": False}],
                    "label_disagreement": None,
                },
                "citations": [],
            },
        ]

        report = score({"cases": rows})
        self.assertEqual(
            report["judgments"],
            {
                "factual_correctness": rate(1, 3, 1 / 3),
                "claim_support": rate(2, 4, 0.5),
                "citation_support": rate(1, 2, 0.5),
                "correct_refusals": rate(1, 2, 0.5),
                "false_refusals": rate(1, 3, 1 / 3),
            },
        )
        self.assertEqual(
            report["automatic_checks"]["citation_span_match"], rate(2, 2, 1.0)
        )
        self.assertEqual(report["label_disagreements"][0]["id"], "wrong")

    def test_empty_denominators_are_na(self):
        report = score({"cases": [refusal("correct-refusal", True)]})
        for metric in (
            "factual_correctness",
            "claim_support",
            "citation_support",
            "false_refusals",
        ):
            self.assertEqual(report["judgments"][metric], rate(0, 0, "N/A"))
        self.assertEqual(
            report["automatic_checks"]["citation_span_match"], rate(0, 0, "N/A")
        )

    def test_incomplete_review_cannot_be_scored(self):
        row = refusal("pending", False)
        row["review"]["refused"] = None
        with self.assertRaisesRegex(ValueError, "pending.*refused"):
            score({"cases": [row]})

    def test_span_is_an_exact_match_in_the_indexed_passage_and_page(self):
        indexed = [(2, "Staff meet on Fridays.")]
        self.assertTrue(span_matches("meet on Fridays.", 2, indexed[0][1], indexed))
        self.assertFalse(span_matches("meet on Fridays.", 3, indexed[0][1], indexed))
        self.assertFalse(
            span_matches("meet on Fridays.", 2, "meet on Fridays.", indexed)
        )
        self.assertFalse(span_matches("meet on Friday.", 2, indexed[0][1], indexed))
        self.assertFalse(span_matches(" ", 2, indexed[0][1], indexed))


def rate(numerator, denominator, value):
    return {"numerator": numerator, "denominator": denominator, "rate": value}


def refusal(case_id, absent):
    return {
        "id": case_id,
        "should_abstain": absent,
        "review": {
            "correct": None if absent else False,
            "refused": True,
            "claims": [],
            "label_disagreement": None,
        },
        "citations": [],
    }
