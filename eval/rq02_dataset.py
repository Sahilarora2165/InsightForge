"""Load only frozen development labels and verify source and label integrity."""

import json
from collections import Counter
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

from validate import ROOT, Case, Evidence, normalize_question, require, validate_corpus

STRESS = ROOT / "stress"


def file_digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def manifest() -> dict:
    original = [*sorted((ROOT / "corpus").glob("*.txt")), ROOT / "questions.jsonl"]
    stress = sorted(path for path in STRESS.rglob("*") if path.is_file())
    return {
        "version": 1,
        "original": {
            str(path.relative_to(ROOT)): file_digest(path) for path in original
        },
        "stress": {
            str(path.relative_to(ROOT)): file_digest(path)
            for path in stress
            if path.name != "manifest.json"
        },
    }


def load_corpora() -> tuple[dict[str, Path], list[dict], list[dict]]:
    require(
        manifest() == json.loads((STRESS / "manifest.json").read_text()),
        "Frozen manifest mismatch",
    )
    original, original_cases = validate_corpus(development_only=True)
    audit = json.loads((STRESS / "original-audit.json").read_text())
    require(
        set(audit) == {case.id for case in original_cases},
        "Original audit coverage mismatch",
    )
    legacy = [original_label(case, audit[case.id]) for case in original_cases]
    stress = {file_digest(path): path for path in sorted((STRESS / "corpus").iterdir())}
    cases = [
        json.loads(line) for line in (STRESS / "cases.jsonl").read_text().splitlines()
    ]
    validate_stress(stress, cases)
    security = json.loads((STRESS / "security/cases.json").read_text())
    require(
        [case["id"] for case in security]
        == [f"RQ2-S{number:02}" for number in range(1, 6)],
        "Missing or invalid security case IDs",
    )
    for case in security:
        require(
            bool(case["assertions"] and case["documents"])
            and all(
                name.startswith(("corpus/", "security/")) and (STRESS / name).is_file()
                for name in case["documents"]
            ),
            f"{case['id']}: missing security checks or source",
        )
    require(not (original.keys() & stress.keys()), "Duplicate source across corpora")
    return original | stress, legacy, cases


def original_label(case: Case, audit: list[str] | str) -> dict:
    facts = []
    rule = ""
    if case.should_abstain:
        require(
            isinstance(audit, str) and bool(audit),
            f"Missing absence rationale for {case.id}",
        )
        rule = audit
    else:
        require(isinstance(audit, list) and bool(audit), f"Missing facts for {case.id}")
        for index, fact in enumerate(audit):
            keys = case.evidence
            if case.id in {"IF-023", "IF-024"}:
                keys = (case.evidence[min(index, 1)],)
            facts.append(
                {
                    "id": f"F{index + 1}",
                    "expected": fact,
                    "variants": [],
                    "evidence": [asdict(key) for key in keys],
                }
            )
    return {
        "id": case.id,
        "question": case.question,
        "kind": case.kind,
        "historical_expected_answer": case.expected_answer,
        "should_abstain": case.should_abstain,
        "facts": facts,
        "rule": rule,
        "scope": "public-fixture",
        "required_evidence_coverage": len(case.evidence),
    }


def source_pages(path: Path) -> dict[int | None, str]:
    if path.suffix == ".pdf":
        import fitz

        with fitz.open(path) as document:
            return {page.number + 1: page.get_text() for page in document}
    if path.suffix == ".docx":
        from docx import Document

        return {None: "\n".join(p.text for p in Document(path).paragraphs)}
    require(path.suffix in {".txt", ".md"}, f"Unexpected source format: {path.name}")
    return {None: path.read_text(encoding="utf-8")}


def evidence_keys(case: dict) -> tuple[Evidence, ...]:
    return tuple(
        dict.fromkeys(
            Evidence(**key) for fact in case["facts"] for key in fact["evidence"]
        )
    )


def validate_stress(files: dict[str, Path], cases: list[dict]) -> None:
    require(len(files) >= 6, "Missing stress source")
    pages = {digest: source_pages(path) for digest, path in files.items()}
    require(
        Counter(case["should_abstain"] for case in cases) == {False: 60, True: 20},
        "Wrong stress split size",
    )
    require(
        [case["id"] for case in cases] == [f"RQ2-{i:03}" for i in range(1, 81)],
        "Invalid stress case IDs",
    )
    questions = [normalize_question(case["question"]) for case in cases]
    require(
        all(questions) and len(set(questions)) == len(questions),
        "Empty or duplicate stress question",
    )
    for case in cases:
        keys = evidence_keys(case)
        require(
            type(case["should_abstain"]) is bool,
            f"{case['id']}: invalid abstention flag",
        )
        require(
            case["should_abstain"] == (not case["facts"]),
            f"{case['id']}: inconsistent label",
        )
        require(
            len(keys) == case["required_evidence_coverage"],
            f"{case['id']}: wrong evidence coverage",
        )
        require(case["scope"] == "public-fixture", f"{case['id']}: unexpected scope")
        if case["should_abstain"]:
            require(bool(case["rule"]), f"{case['id']}: missing absence rationale")
        for index, fact in enumerate(case["facts"], 1):
            require(
                fact["id"] == f"F{index}"
                and bool(fact["expected"].strip())
                and bool(fact["evidence"]),
                f"{case['id']}: malformed fact",
            )
            require(
                all(
                    isinstance(text, str) and text.strip() for text in fact["variants"]
                ),
                f"{case['id']}: invalid variant",
            )
        for key in keys:
            text = pages.get(key.file_sha256, {}).get(key.page, "")
            require(
                bool(key.passage.strip()) and text.count(key.passage) == 1,
                f"{case['id']}: evidence does not resolve to exactly one source span",
            )


def index_cases(cases: list[dict]) -> list[Case]:
    prototype = Case("", "development", "", "", "", False, ())
    return [
        replace(
            prototype,
            id=case["id"],
            kind=case["kind"],
            question=case["question"],
            should_abstain=case["should_abstain"],
            evidence=evidence_keys(case),
        )
        for case in cases
    ]
