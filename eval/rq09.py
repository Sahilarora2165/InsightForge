"""Capture matched RQ-09 development runs through the authenticated API."""

import json
from argparse import ArgumentParser, Namespace
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import requests
from rq02 import loopback, save
from rq02_capture import capture
from rq02_dataset import STRESS, load_corpora
from rq03_trace import DiagnosticTrace

MODEL = "qwen3:4b-instruct-2507-q4_K_M"
URL = "http://127.0.0.1:11434"


def probe(url: str, cases: list[dict], rankings: Path, output: Path) -> None:
    """Trace one diagnosed case with the exact dynamic RQ-08 pack and no admission gate."""
    from rq08 import rag

    item_id = "IF-006" if cases[0]["id"].startswith("IF-") else "RQ2-041"
    case = next(case for case in cases if case["id"] == item_id)
    inputs = json.loads(rankings.read_text())["rows"][item_id]["ranked"]
    ranked = [rag.SearchResult(**row) for row in inputs]
    service = rag.RAGService()
    service.model = MODEL
    service.ollama_host = url
    question = case["question"]
    prepared = rag.PreparedAnswer(
        *service.build_context(rag.select_context(question, ranked))
    )
    calls = []
    post = requests.post

    def record(*args, **kwargs):
        response = post(*args, **kwargs)
        payload = response.json()
        calls.append(
            {
                key: payload.get(key)
                for key in (
                    "response",
                    "done_reason",
                    "prompt_eval_count",
                    "eval_count",
                    "load_duration",
                )
            }
        )
        return response

    start = perf_counter()
    with patch.object(requests, "post", record):
        result = service.generate_answer(question, prepared)
    save(
        output,
        {
            "id": item_id,
            "logit": ranked[0].reranker_score,
            "context_sha256": sha256(prepared.context.encode()).hexdigest(),
            "prompt_sha256": sha256(rag.ANSWER_SYSTEM_PROMPT.encode()).hexdigest(),
            "elapsed_ms": (perf_counter() - start) * 1000,
            "generation": calls,
            "answer": result.answer,
            "quotes": {c.source_id: c.quote for c in result.citations},
        },
    )


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("original", "stress"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--ollama-url", type=loopback, default=URL)
    parser.add_argument(
        "--rankings", type=Path, help="Probe using a saved RQ-08 ranking"
    )
    args = parser.parse_args()
    files, original, stress = load_corpora()
    is_stress = args.suite == "stress"
    cases = stress if is_stress else original
    if args.rankings:
        probe(args.ollama_url, cases, args.rankings, args.output)
        return
    files = {
        k: v for k, v in files.items() if (v.parent == STRESS / "corpus") == is_stress
    }

    def checkpoint(row: dict) -> None:
        print(row["id"], row["status"], flush=True)

    options = Namespace(
        corpus=args.suite,
        ollama_url=args.ollama_url,
        generation_model=MODEL,
        embedding_model="nomic-embed-text:v1.5",
        device="mps",
        transport="http",
    )
    save(
        args.output,
        capture(
            files,
            cases,
            options,
            diagnostic=DiagnosticTrace,
            checkpoint=checkpoint,
        ),
    )


if __name__ == "__main__":
    main()
