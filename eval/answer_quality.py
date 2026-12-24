"""Capture development answers and score a completed evidence review."""

import argparse
import json
import os
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from benchmark import hardware, installed_model
from check_index import isolated_index, verify_evidence
from validate import require, validate_corpus


def span_matches(
    quote: str, page: int | None, passage: str, indexed: list[tuple[int | None, str]]
) -> bool:
    """Check exact text and location, without judging what the quote supports."""
    return bool(quote.strip()) and quote in passage and (page, passage) in indexed


def capture(options: argparse.Namespace) -> dict:
    files, cases = validate_corpus(development_only=True)
    ollama_url = options.ollama_url.rstrip("/")
    models = {
        "embedding": installed_model(ollama_url, options.embedding_model),
        "generation": installed_model(ollama_url, options.generation_model),
    }
    os.environ["OLLAMA_MODEL"] = options.generation_model
    with isolated_index(files, ollama_url, options.embedding_model) as (
        rag,
        files_by_id,
        chunks,
    ):
        from app.core.config import settings
        from app.core.database import db
        from app.core.security import create_tokens
        from app.main import app
        from app.models import User
        from app.services.rag import EVIDENCE_CHECK_UNAVAILABLE, NO_DOCUMENTS
        from sqlalchemy import select
        from torch import set_num_threads

        verify_evidence(cases, chunks)
        set_num_threads(1)
        settings.RAG_RERANKER_DEVICE = options.device
        require(
            rag.cross_encoder is not None, "Answer evaluation requires the reranker"
        )
        models["reranker"] = {
            "name": settings.RAG_RERANKER_MODEL,
            "revision": settings.RAG_RERANKER_REVISION,
        }
        # The isolated index creates a single user who owns the fixture documents.
        actor = db.session.scalars(select(User)).one()
        access_token, _ = create_tokens(actor.id, actor.role.value)
        headers = {"Authorization": f"Bearer {access_token}"}
        parameters = {"top_k": settings.RAG_TOP_K, "alpha": settings.RAG_HYBRID_ALPHA}
        client = app.test_client()

        rows = []
        for case in cases:
            response = client.post(
                "/api/ask",
                json={"question": case.question, **parameters},
                headers=headers,
            )
            require(
                response.status_code == 200,
                f"{case.id}: ask returned HTTP {response.status_code}",
            )
            result = response.get_json()
            require(
                result["answer"] not in (NO_DOCUMENTS, EVIDENCE_CHECK_UNAVAILABLE),
                f"{case.id}: evidence pipeline unavailable",
            )
            citations = []
            for citation in result["citations"]:
                digest = files_by_id[citation["document_id"]]
                page, passage, quote = (
                    citation["page_number"],
                    citation["passage"],
                    citation["quote"],
                )
                citations.append(
                    {
                        "source_id": citation["source_id"],
                        "filename": files[digest].name,
                        "file_sha256": digest,
                        "page": page,
                        "passage": passage,
                        "quote": quote,
                        "span_match": span_matches(
                            quote, page, passage, chunks[digest]
                        ),
                        "supports_claim": None,
                    }
                )
            rows.append(
                {
                    "id": case.id,
                    "question": case.question,
                    "should_abstain": case.should_abstain,
                    "expected_answer": case.expected_answer,
                    "expected_evidence": [
                        {"filename": files[key.file_sha256].name, **asdict(key)}
                        for key in case.evidence
                    ],
                    "answer": result["answer"],
                    "citations": citations,
                    "review": {
                        "correct": None,
                        "refused": None,
                        "claims": None,
                        "label_disagreement": None,
                        "notes": "",
                    },
                }
            )

        return {
            "split": "development",
            "entry_point": "POST /api/ask",
            "reviewer": None,
            "hardware": hardware(1, options.device),
            "models": models,
            "parameters": {
                **parameters,
                "minimum_logit": settings.RAG_RERANKER_MIN_LOGIT,
            },
            "cases": rows,
        }


def rate(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else "N/A",
    }


def score(sheet: dict) -> dict:
    """Aggregate complete case, claim and citation judgments with explicit denominators."""
    counts = dict.fromkeys(
        (
            "correct",
            "answerable",
            "refused_answerable",
            "absent",
            "refused_absent",
            "supported",
            "claims",
            "supporting_citations",
            "citations",
            "span_matches",
        ),
        0,
    )
    disagreements = []
    for row in sheet["cases"]:
        case_id, review = row["id"], row["review"]
        refused, correct = review["refused"], review["correct"]
        require(
            type(refused) is bool, f"{case_id}: review.refused must be true or false"
        )
        if row["should_abstain"]:
            require(
                correct is None,
                f"{case_id}: review.correct must be null for absent cases",
            )
            counts["absent"] += 1
            counts["refused_absent"] += refused
        else:
            require(
                type(correct) is bool,
                f"{case_id}: review.correct must be true or false",
            )
            require(
                not (refused and correct),
                f"{case_id}: refused answer cannot be correct",
            )
            counts["answerable"] += 1
            counts["correct"] += correct
            counts["refused_answerable"] += refused

        claims = review["claims"]
        require(isinstance(claims, list), f"{case_id}: review.claims must be a list")
        for claim in claims:
            require(
                isinstance(claim["text"], str)
                and bool(claim["text"].strip())
                and type(claim["supported"]) is bool,
                f"{case_id}: every claim needs text and a support judgment",
            )
            counts["claims"] += 1
            counts["supported"] += claim["supported"]
        for citation in row["citations"]:
            require(
                type(citation["supports_claim"]) is bool,
                f"{case_id}: every citation needs a support judgment",
            )
            counts["citations"] += 1
            counts["supporting_citations"] += citation["supports_claim"]
            counts["span_matches"] += citation["span_match"]
        if review["label_disagreement"]:
            disagreements.append({"id": case_id, "note": review["label_disagreement"]})

    return {
        "cases_reviewed": len(sheet["cases"]),
        "reviewer": sheet.get("reviewer"),
        "judgments": {
            "factual_correctness": rate(counts["correct"], counts["answerable"]),
            "claim_support": rate(counts["supported"], counts["claims"]),
            "citation_support": rate(
                counts["supporting_citations"], counts["citations"]
            ),
            "correct_refusals": rate(counts["refused_absent"], counts["absent"]),
            "false_refusals": rate(counts["refused_answerable"], counts["answerable"]),
        },
        "automatic_checks": {
            "citation_span_match": rate(counts["span_matches"], counts["citations"]),
        },
        "label_disagreements": disagreements,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Capture answers in an unscored review sheet")
    run.add_argument("--ollama-url", default="http://localhost:11434")
    run.add_argument("--embedding-model", default="nomic-embed-text")
    run.add_argument("--generation-model", default="llama3.2:1b")
    run.add_argument("--device", default="cpu", help="Cross-encoder device")
    run.add_argument("--output", required=True, type=Path)
    report = commands.add_parser("score", help="Summarize completed review judgments")
    report.add_argument("review", type=Path)
    report.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()

    try:
        if options.command == "run":
            result = capture(options)
        else:
            require(
                options.review.resolve() != options.output.resolve(),
                "Write the report to a different file than the review sheet",
            )
            raw = options.review.read_bytes()
            sheet = json.loads(raw)
            require(
                sheet["split"] == "development",
                "Only development reviews can be scored",
            )
            _, cases = validate_corpus(development_only=True)
            require(
                sorted((row["id"], row["should_abstain"]) for row in sheet["cases"])
                == sorted((case.id, case.should_abstain) for case in cases),
                "Review must cover every development case with its original abstention label",
            )
            require(
                isinstance(sheet.get("reviewer"), str)
                and bool(sheet["reviewer"].strip()),
                "Record the reviewer before scoring",
            )
            result = {
                "split": sheet["split"],
                "review_sha256": sha256(raw).hexdigest(),
                **score(sheet),
            }
        options.output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
