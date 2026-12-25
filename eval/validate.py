"""Validate the fixed InsightForge question and evidence corpus."""

import argparse
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPLITS = {
    ("development", False): 24,
    ("development", True): 6,
    ("held_out", False): 16,
    ("held_out", True): 4,
}
KINDS = {"exact", "paraphrase", "similar_policy", "multi_source", "absent"}


@dataclass(frozen=True)
class Evidence:
    file_sha256: str
    page: int | None
    passage: str


@dataclass(frozen=True)
class Case:
    id: str
    split: str
    kind: str
    question: str
    expected_answer: str
    should_abstain: bool
    evidence: tuple[Evidence, ...]


def normalize_question(question: str) -> str:
    normalized = unicodedata.normalize("NFKC", question).casefold()
    return re.sub(r"[\W_]+", " ", normalized).strip()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate_corpus(
    root: Path = ROOT, *, development_only: bool = False
) -> tuple[dict[str, Path], list[Case]]:
    files: dict[str, Path] = {}
    source_text: dict[str, str] = {}
    for path in sorted((root / "corpus").glob("*.txt")):
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        require(digest not in files, f"Duplicate source content: {path.name}")
        files[digest] = path
        source_text[digest] = raw.decode("utf-8")
    require(bool(files), "No source documents found")

    cases: list[Case] = []
    ids: set[str] = set()
    questions: dict[str, str] = {}
    sources_by_split: dict[str, str] = {}
    for line_number, line in enumerate(
        (root / "questions.jsonl").read_text(encoding="utf-8").splitlines(), 1
    ):
        try:
            record = json.loads(line)
            require(isinstance(record, dict), "Each case must be a JSON object")
            if development_only and record.get("split") != "development":
                continue
            raw_evidence = record.pop("evidence")
            require(isinstance(raw_evidence, list), "Evidence must be an array")
            evidence = tuple(Evidence(**item) for item in raw_evidence)
            case = Case(evidence=evidence, **record)
            require(
                isinstance(case.id, str)
                and bool(re.fullmatch(r"IF-[0-9]{3}", case.id)),
                "Invalid ID",
            )
            require(case.id not in ids, f"Duplicate ID {case.id}")
            require(
                type(case.should_abstain) is bool, "should_abstain must be a boolean"
            )
            require(
                (case.split, case.should_abstain) in SPLITS,
                f"Invalid split {case.split!r}",
            )
            require(case.kind in KINDS, f"Invalid category {case.kind!r}")
            require(
                isinstance(case.question, str)
                and isinstance(case.expected_answer, str),
                "Question and expected answer must be strings",
            )
            question = normalize_question(case.question)
            require(
                bool(question and case.expected_answer.strip()),
                "Empty question or answer",
            )
            require(
                question not in questions,
                f"Question duplicates {questions.get(question)}",
            )
            require(
                case.should_abstain == (case.kind == "absent") == (not case.evidence),
                "Refusals require empty evidence and answerable cases require evidence",
            )
            require(len(set(evidence)) == len(evidence), "Duplicate evidence key")

            for key in evidence:
                require(
                    key.file_sha256 in files, f"Unknown file digest {key.file_sha256!r}"
                )
                require(key.page is None, "Plain text evidence must have a null page")
                require(
                    isinstance(key.passage, str)
                    and bool(key.passage.strip())
                    and source_text[key.file_sha256].count(key.passage) == 1,
                    f"Passage must occur verbatim exactly once in {files[key.file_sha256].name}",
                )
                prior_split = sources_by_split.setdefault(key.file_sha256, case.split)
                require(prior_split == case.split, "Source evidence crosses splits")
            if case.kind == "multi_source":
                require(
                    len({key.file_sha256 for key in evidence}) > 1,
                    "Multi-source case needs evidence in two or more files",
                )
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValueError(f"questions.jsonl line {line_number}: {error}") from error

        ids.add(case.id)
        questions[question] = case.id
        cases.append(case)

    counts = Counter((case.split, case.should_abstain) for case in cases)
    expected = {
        key: count
        for key, count in SPLITS.items()
        if not development_only or key[0] == "development"
    }
    require(counts == expected, f"Unexpected split counts: {dict(counts)}")
    for split in {split for split, _ in expected}:
        require(
            {case.kind for case in cases if case.split == split} == KINDS,
            f"{split} must contain every question category",
        )
    if not development_only:
        require(
            sources_by_split.keys() == files.keys(),
            "Every document must support a label",
        )
    return files, cases


def print_review(files: dict[str, Path], cases: list[Case]) -> None:
    print("# InsightForge evaluation labels\n")
    print(
        "AI-audited labels. Keep the held-out section out of tuning and prompt design."
    )
    for split in ("development", "held_out"):
        print(f"\n## {split.replace('_', ' ').title()}")
        for case in cases:
            if case.split != split:
                continue
            print(f"\n### {case.id} ({case.kind.replace('_', ' ')})\n")
            print(f"{case.question}\n\nExpected: {case.expected_answer}")
            if case.should_abstain:
                print("\nAbstain. No supporting passage.")
            for key in case.evidence:
                print(f"\n{files[key.file_sha256].name}\n\n> {key.passage}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--review", action="store_true", help="Print Markdown labels for owner review"
    )
    options = parser.parse_args()
    try:
        files, cases = validate_corpus()
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    if options.review:
        print_review(files, cases)
    else:
        print(
            f"Validated {len(files)} documents and {len(cases)} questions: "
            "30 development (6 refusals), 20 held-out (4 refusals)."
        )


if __name__ == "__main__":
    main()
