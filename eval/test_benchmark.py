"""Hand-calculated ranking metrics and sample inclusion rules."""

import unittest
from types import SimpleNamespace

from benchmark import percentile, retrieve, scores, summarize
from validate import Evidence


class RankingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.first = Evidence("first", None, "One")
        self.second = Evidence("second", None, "Two")

    def test_multiple_evidence_and_duplicate_chunks(self) -> None:
        ranks = [set(), {self.first}, {self.first}, set(), set(), {self.second}]
        self.assertEqual(scores(ranks, [self.first, self.second]), (0.5, 0.5))

    def test_relevant_at_ten_and_beyond_ten(self) -> None:
        ranks = [set() for _ in range(9)] + [{self.first}, {self.second}]
        self.assertEqual(scores(ranks, [self.first, self.second]), (0.0, 0.1))
        self.assertEqual(scores(ranks, [self.second]), (0.0, 0.0))

    def test_complete_miss_and_both_passages_in_five(self) -> None:
        self.assertEqual(scores([], [self.first]), (0.0, 0.0))
        self.assertEqual(
            scores([{self.first}, {self.second}], [self.first, self.second]), (1.0, 1.0)
        )

    def test_summary_excludes_abstentions_from_accuracy_and_records_failures(
        self,
    ) -> None:
        rows = [
            {
                "should_abstain": False,
                "recall_at_5": 1,
                "mrr_at_10": 0.5,
                "latency_ms": 10,
            },
            {
                "should_abstain": True,
                "recall_at_5": None,
                "mrr_at_10": None,
                "latency_ms": 30,
            },
            {
                "should_abstain": False,
                "error": "embedding unavailable",
                "latency_ms": 50,
            },
        ]
        summary = summarize(rows)
        self.assertEqual(summary["recall_at_5"], 0.5)
        self.assertEqual(summary["mrr_at_10"], 0.25)
        self.assertEqual(summary["p50_ms"], 20)
        self.assertEqual(summary["p95_ms"], 29)
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["samples"], 3)

    def test_reranker_unavailability_is_explicit(self) -> None:
        unavailable = SimpleNamespace(cross_encoder=None)
        with self.assertRaisesRegex(RuntimeError, "Cross-encoder unavailable"):
            retrieve(unavailable, "hybrid_cross_encoder", "question", ("id",), None)

    def test_percentiles_for_one_or_no_successful_samples(self) -> None:
        self.assertEqual(percentile([15], 0.95), 15)
        self.assertIsNone(percentile([], 0.95))


if __name__ == "__main__":
    unittest.main()
