"""Validate PERF Task 1 inputs. Full quote validation is reserved for Task 9."""

import argparse
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent
SPLITS = ("dev", "test")
ANSWERABILITY_COUNTS = {True: 22, False: 8}
LINE_BREAK_HYPHEN = re.compile(r"-[^\S\n]*\n\s*")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    return " ".join(LINE_BREAK_HYPHEN.sub("", text).split()).casefold()


def validate(inputs: Path, corpus: Path, include_test: bool) -> int:
    pdfs = {path.name: path for path in corpus.glob("*.pdf") if path.is_file()}
    errors: list[str] = []
    if not 20 <= len(pdfs) <= 40:
        errors.append(f"Expected 20–40 corpus PDFs, found {len(pdfs)}")

    counts: Counter[tuple[str, bool]] = Counter()
    ids: set[str] = set()
    pages: dict[tuple[str, int], str] = {}
    checked = matched = 0

    with inputs.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, start=1):
            if not line.strip():
                continue

            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                errors.append(f"Line {number}: {exc.msg}")
                continue
            if not isinstance(row, dict):
                errors.append(f"Line {number}: expected a JSON object")
                continue

            question_id = row.get("id")
            split = row.get("split")
            answerable = row.get("answerable")
            if not isinstance(question_id, str) or not question_id.strip():
                errors.append(f"Line {number}: missing or invalid ID")
            elif question_id in ids:
                errors.append(f"Line {number}: duplicate ID")
            else:
                ids.add(question_id)
            if split not in SPLITS or type(answerable) is not bool:
                errors.append(f"Line {number}: invalid split or answerable flag")
                continue
            counts[split, answerable] += 1
            if split == "test" and not include_test:
                continue

            question = row.get("question")
            answer = row.get("expected_answer")
            gold = row.get("gold")
            if not isinstance(question, str) or not question.strip():
                errors.append(f"{question_id}: missing question")
            if "expected_answer" not in row or (
                answerable and (not isinstance(answer, str) or not answer.strip())
            ):
                errors.append(f"{question_id}: missing expected answer")
            if not isinstance(gold, list) or bool(gold) != answerable:
                errors.append(f"{question_id}: answerable and gold disagree")
                continue

            for reference in gold:
                checked += 1
                if not isinstance(reference, dict):
                    errors.append(f"{question_id}: invalid gold reference")
                    continue
                filename = reference.get("file")
                page = reference.get("page")
                quote = reference.get("quote")
                if not isinstance(filename, str) or filename not in pdfs:
                    errors.append(f"{question_id}: missing corpus PDF {filename!r}")
                    continue
                if type(page) is not int or page < 1 or not isinstance(quote, str):
                    errors.append(f"{question_id}: invalid page or quote")
                    continue
                quote = normalize(quote)
                if not quote:
                    errors.append(f"{question_id}: empty gold quote")
                    continue

                key = (filename, page)
                if key not in pages:
                    try:
                        with fitz.open(pdfs[filename]) as document:
                            if page > len(document):
                                errors.append(f"{question_id}: {filename} has no page {page}")
                                continue
                            # PDF exports can place parts of visible glyph runs outside
                            # the media box. Keep the full text layer of the stated page.
                            flags = fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_MEDIABOX_CLIP
                            pages[key] = normalize(document[page - 1].get_text(flags=flags))
                    except (OSError, RuntimeError, ValueError) as exc:
                        errors.append(f"{question_id}: cannot read {filename}: {exc}")
                        continue

                if quote in pages[key]:
                    matched += 1
                else:
                    errors.append(f"{question_id}: quote not found in {filename}, page {page}")

    for split in SPLITS:
        for answerable, expected in ANSWERABILITY_COUNTS.items():
            observed = counts[split, answerable]
            label = "answerable" if answerable else "unanswerable"
            print(f"{split} {label}: {observed}/{expected}")
            if observed != expected:
                errors.append(f"{split} {label}: expected {expected}, found {observed}")

    print(f"Corpus PDFs: {len(pdfs)}")
    print(f"Unique IDs: {len(ids)}")
    print(f"Gold quotes matched ({'all splits' if include_test else 'dev'}): {matched}/{checked}")
    if not include_test:
        print("Held-out gold validation deferred to Task 9.")
    for error in errors:
        print(error)
    print(f"Validation errors: {len(errors)}")
    return int(bool(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "questions.jsonl")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--include-test", action="store_true", help="Use only in Task 9")
    args = parser.parse_args()
    try:
        return validate(args.questions, args.corpus, args.include_test)
    except OSError as exc:
        parser.exit(1, f"Could not open validation inputs: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
