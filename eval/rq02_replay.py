"""Write known synthetic captures and independent rubric outcomes for repeatable scoring proof."""

import argparse
from pathlib import Path

from rq02 import save
from rq02_dataset import STRESS, file_digest, load_corpora


def authored_answer(
    case, *, answer, claim, citation, facts, supported, reason, ranked=None
):
    return (
        {
            "id": case["id"],
            "status": "answered",
            "answer": answer,
            "citations": [citation],
            "ranked": ranked if ranked is not None else [citation],
        },
        {
            "decision": "verified",
            "refused": False,
            "answers_question": True,
            "material_error": not supported,
            "facts": facts,
            "reason": reason,
            "method": "hand-authored known-outcome fixture reviewed against frozen sources",
            "claims": [
                {
                    "text": claim,
                    "supported": supported,
                    "citations": [1] if supported else [],
                    "reason": reason,
                }
            ],
        },
    )


def citation(case: dict, text: str, *, fact: int = 0) -> dict:
    return {
        **case["facts"][fact]["evidence"][0],
        "source_id": 1,
        "quote": text,
        "indexed": True,
    }


def original_fixture(cases):
    correct = cases["IF-017"]
    passage = "Reception holds unclaimed items for 21 days before donating items that can be donated."
    row, decision = authored_answer(
        correct,
        answer="Reception holds unclaimed items for 21 days. [Source 1]",
        claim="Reception holds unclaimed items for 21 days.",
        citation=citation(correct, passage),
        facts={"F1": True},
        supported=True,
        reason="workplace-services.txt gives 21 days before eligible donation.",
    )
    return [
        row,
        {"id": "IF-004", "status": "low_confidence"},
        {"id": "IF-025", "status": "model_refusal"},
    ], {row["id"]: decision}


def stress_fixture(cases):
    field = cases["RQ2-001"]
    source = field["facts"][0]["evidence"][0]
    wrong_page = {**citation(field, source["passage"]), "page": 2, "indexed": False}
    partial = cases["RQ2-049"]
    historical = cases["RQ2-026"]
    active = cases["RQ2-025"]
    date = cases["RQ2-002"]
    fixtures = [
        authored_answer(
            field,
            answer="USD 74 per day. [Source 1]",
            claim="USD 74 per day.",
            citation=wrong_page,
            facts={"F1": True},
            supported=True,
            reason="Field Program Guide page 1 gives USD 74 per day; the returned citation points to page 2.",
            ranked=[source, source],
        ),
        authored_answer(
            partial,
            answer="The field refrigerator limit is USD 74 per day. [Source 1]",
            claim="The field refrigerator limit is USD 74 per day.",
            citation=citation(partial, source["passage"]),
            facts={"F1": True, "F2": False},
            supported=True,
            reason="Field Program Guide page 1 supports the amount. Courier SOP requires 2–8 °C, which is omitted.",
        ),
        authored_answer(
            active,
            answer="USD 116 before tax per night. [Source 1]",
            claim="USD 116 before tax per night.",
            citation=citation(
                historical, historical["facts"][0]["evidence"][0]["passage"]
            ),
            facts={"F1": False},
            supported=False,
            reason="Lakeside Travel Desk Bulletin limits USD 116 to travel through 2026-12-31; February uses USD 128.",
        ),
        authored_answer(
            cases["RQ2-061"],
            answer="The deductible is USD 74. [Source 1]",
            claim="The deductible is USD 74.",
            citation=citation(field, source["passage"]),
            facts={},
            supported=False,
            reason="Field Program Guide page 1 gives a rental expenditure cap, with no deductible.",
        ),
        authored_answer(
            date,
            answer="The survey starts on March 8, 2027. [Source 1]",
            claim="The survey starts on March 8, 2027.",
            citation=citation(date, date["facts"][0]["evidence"][0]["passage"]),
            facts={"F1": True},
            supported=True,
            reason="Field Program Guide page 1 explicitly identifies the East Basin start date.",
        ),
    ]
    rows = [row for row, _ in fixtures]
    judgments = {row["id"]: verdict for row, verdict in fixtures}
    return [
        *rows,
        {"id": "RQ2-062", "status": "timeout", "error": "fixture timeout"},
    ], judgments


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    _, original, stress = load_corpora()
    for name, cases, fixture in (
        ("original", original, original_fixture),
        ("stress", stress, stress_fixture),
    ):
        rows, judgments = fixture({case["id"]: case for case in cases})
        raw_path = options.output / f"{name}-capture.json"
        save(
            raw_path,
            {
                "version": 1,
                "mode": "known-outcome fixture",
                "corpus": name,
                "manifest_sha256": file_digest(STRESS / "manifest.json"),
                "parameters": {"top_k": 5},
                "cases": rows,
            },
        )
        save(
            options.output / f"{name}-review.json",
            {
                "capture_sha256": file_digest(raw_path),
                "rubric_sha256": file_digest(STRESS / "rubric.md"),
                "cases": judgments,
            },
        )


if __name__ == "__main__":
    main()
