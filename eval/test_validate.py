"""Regression checks for the corpus validator."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from validate import ROOT, validate_corpus


class ValidateCorpusTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(ROOT / "corpus", self.root / "corpus")
        self.questions = self.root / "questions.jsonl"
        self.records = [
            json.loads(line)
            for line in (ROOT / "questions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]

    def write_questions(self) -> None:
        self.questions.write_text(
            "".join(json.dumps(record) + "\n" for record in self.records),
            encoding="utf-8",
        )

    def test_valid_reference_corpus(self) -> None:
        self.write_questions()
        files, cases = validate_corpus(self.root)
        self.assertEqual(len(files), 16)
        self.assertEqual(len(cases), 50)

    def test_development_validation_skips_held_out_labels(self) -> None:
        self.records = [
            record if record["split"] == "development" else {"split": "held_out"}
            for record in self.records
        ]
        self.write_questions()
        files, cases = validate_corpus(self.root, development_only=True)
        self.assertEqual(len(files), 16)
        self.assertEqual(len(cases), 30)
        self.assertEqual({case.split for case in cases}, {"development"})

    def test_duplicate_id(self) -> None:
        self.records[1]["id"] = self.records[0]["id"]
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Duplicate ID"):
            validate_corpus(self.root)

    def test_normalized_duplicate_across_splits(self) -> None:
        self.records[30]["question"] = " " + self.records[0]["question"].upper() + "!"
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Question duplicates"):
            validate_corpus(self.root)

    def test_reference_to_changed_document(self) -> None:
        source = self.root / "corpus" / "travel-booking.txt"
        source.write_text(
            source.read_text(encoding="utf-8") + "\nChanged.", encoding="utf-8"
        )
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Unknown file digest"):
            validate_corpus(self.root)

    def test_unresolvable_passage(self) -> None:
        self.records[0]["evidence"][0]["passage"] = "Invented quotation."
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Passage must occur verbatim"):
            validate_corpus(self.root)

    def test_refusal_with_evidence(self) -> None:
        self.records[24]["evidence"] = self.records[0]["evidence"]
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Refusals require empty evidence"):
            validate_corpus(self.root)

    def test_refusal_with_non_array_evidence(self) -> None:
        self.records[24]["evidence"] = {}
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Evidence must be an array"):
            validate_corpus(self.root)

    def test_wrong_split_counts(self) -> None:
        self.records.pop()
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Unexpected split counts"):
            validate_corpus(self.root)

    def test_multisource_case_without_distinct_documents(self) -> None:
        case = next(
            record for record in self.records if record["kind"] == "multi_source"
        )
        case["evidence"] = case["evidence"][:1]
        self.write_questions()
        with self.assertRaisesRegex(ValueError, "Multi-source case needs evidence"):
            validate_corpus(self.root)


if __name__ == "__main__":
    unittest.main()
