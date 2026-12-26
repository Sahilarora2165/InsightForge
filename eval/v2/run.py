"""Capture development cases over the authenticated SSE route."""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from difflib import SequenceMatcher
from functools import wraps
from hashlib import sha256
from pathlib import Path
from statistics import mean
from subprocess import check_output
from threading import Thread
from time import perf_counter
from typing import Any
from unittest.mock import patch

import fitz
import requests

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from benchmark import hardware, installed_model, percentile
from check_index import isolated_index
from v2.validate import normalize

URL = os.environ.get("PERF_OLLAMA_URL", "http://127.0.0.1:11434")
GENERATOR = "qwen3:4b-instruct-2507-q4_K_M"
EMBEDDING = "nomic-embed-text:v1.5"
MODES = ("BM25", "Dense", "Hybrid", "Hybrid + rerank")
BUCKETS = (
    "NOT_IN_TOP20",
    "IN_TOP20_NOT_TOP5",
    "BLOCKED_BY_THRESHOLD",
    "MODEL_REFUSED",
    "WRONG_ANSWER",
    "BAD_CITATION",
)
STAGES = (
    "Query embedding",
    "Dense excluding embedding",
    "BM25",
    "Rerank",
    "First draft event",
    "Total",
)
OLLAMA_STATS = (
    "load_duration",
    "prompt_eval_count",
    "prompt_eval_duration",
    "eval_count",
    "eval_duration",
    "done_reason",
)


def load_cases(split: str) -> list[dict]:
    # Decode only the selected split from the shared JSONL file.
    split_pattern = re.compile(rf'"split"\s*:\s*"{re.escape(split)}"')
    with (ROOT / "questions.jsonl").open(encoding="utf-8") as source:
        cases = [json.loads(line) for line in source if split_pattern.search(line)]
    if (
        any(case["split"] != split for case in cases)
        or len(cases) != 30
        or len({case["id"] for case in cases}) != 30
        or Counter(case["answerable"] for case in cases) != {True: 22, False: 8}
    ):
        raise ValueError(
            f"Expected 30 unique {split} questions (22 answerable, 8 unanswerable)"
        )
    return cases


def dev_cases() -> list[dict]:
    return load_cases("dev")


def evidence_hits(
    cases: list[dict], files: dict[str, Path], documents: dict[str, str]
) -> tuple[dict[str, dict[str, set[int]]], list[str]]:
    """Match normalized quote positions against production page/chunk offsets."""
    from app.core.database import db
    from app.models import Chunk
    from sqlalchemy import select

    refs = defaultdict(list)
    for case in cases:
        for number, gold in enumerate(case["gold"], 1):
            refs[gold["file"], gold["page"]].append(
                (case["id"], number, normalize(gold["quote"]))
            )

    chunks = defaultdict(list)
    for chunk in db.session.scalars(select(Chunk)):
        key = (files[documents[chunk.document_id]].name, chunk.page_number)
        if key in refs:
            chunks[key].append(chunk)

    hits: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    unresolved = []
    paths = {path.name: path for path in files.values()}
    for (filename, page_number), entries in refs.items():
        with fitz.open(paths[filename]) as pdf:
            page = pdf[page_number - 1]
            raw = page.get_text("text")
            indexed_page = normalize(raw)
            full_page = normalize(
                page.get_text(flags=fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_MEDIABOX_CLIP)
            )
        # Validation sees off-page glyphs. Project any matching text back onto
        # the production extractor's clipped page before checking overlap.
        alignment = SequenceMatcher(None, full_page, indexed_page, autojunk=False)
        aligned = alignment.get_matching_blocks()
        spans = []
        for chunk in chunks[filename, page_number]:
            start, end = (chunk.chunk_metadata[key] for key in ("start", "end"))
            if raw[start:end] != chunk.text:
                raise ValueError(
                    f"Chunk offset mismatch on {filename}, page {page_number}"
                )
            spans.append(
                (chunk.id, len(normalize(raw[:start])), len(normalize(raw[:end])))
            )
        for case_id, number, quote in entries:
            matches = []
            for occurrence in re.finditer(re.escape(quote), full_page):
                for full_start, indexed_start, length in aligned:
                    left = max(occurrence.start(), full_start)
                    right = min(occurrence.end(), full_start + length)
                    if left < right:
                        matches.append(
                            (
                                indexed_start + left - full_start,
                                indexed_start + right - full_start,
                            )
                        )
            for chunk_id, start, end in spans:
                if any(
                    any(
                        char.isalnum()
                        for char in indexed_page[max(start, left) : min(end, right)]
                    )
                    for left, right in matches
                ):
                    hits[case_id][chunk_id].add(number)
            if not any(number in numbers for numbers in hits[case_id].values()):
                unresolved.append(
                    f"{case_id} gold {number} ({filename}, page {page_number})"
                )
    return hits, unresolved


def ranks(results: list, hits: dict[str, set[int]]) -> list[list[int]]:
    return [sorted(hits.get(item.chunk_id, ())) for item in results]


def retrieval(rag: Any, question: str, scope: tuple[str, ...], hits: dict) -> dict:
    hybrid = rag.hybrid_search(question, 20, document_ids=scope)
    return dict(
        zip(
            MODES,
            (
                ranks(rag.sparse_search(question, 20, document_ids=scope), hits),
                ranks(rag.dense_search(question, 20, document_ids=scope), hits),
                ranks(hybrid, hits),
                ranks(rag.rerank(question, hybrid, top_k=20), hits),
            ),
            strict=True,
        )
    )


class StreamTrace:
    """Observe method boundaries and consumed Ollama packets in the HTTP server."""

    def __init__(self) -> None:
        self.elapsed: dict[str, float] = {}
        self.attempts: list[dict] = []
        self.verification: list[dict] = []
        self.hybrid: list = []
        self.ranked: list = []
        self.refusal: str | None = None

    def instrument(self, stack: ExitStack, rag_type: type) -> None:
        def observe(method: str, timer: str | None = None):
            original = getattr(rag_type, method)

            @wraps(original)
            def wrapped(*args, **kwargs):
                start = perf_counter()
                try:
                    result = original(*args, **kwargs)
                finally:
                    if timer:
                        self.elapsed[timer] = (perf_counter() - start) * 1000
                if method == "hybrid_search":
                    self.hybrid = result
                elif method == "rerank":
                    self.ranked = result
                elif method == "prepare_answer":
                    self.refusal = result.refusal
                return result

            stack.enter_context(patch.object(rag_type, method, wrapped))

        for method, timer in (
            ("embed_text", "Query embedding"),
            ("dense_search", "Dense excluding embedding"),
            ("sparse_search", "BM25"),
            ("rerank", "Rerank"),
            ("hybrid_search", None),
            ("prepare_answer", None),
        ):
            observe(method, timer)

        verify = rag_type._verify_answer
        read_generation = rag_type._read_generation
        post = requests.post

        def record(packet: dict) -> None:
            self.attempts[-1].update({key: packet.get(key) for key in OLLAMA_STATS})
            self.attempts[-1]["response"] = packet.get("response")

        def observed_verify(output, sources, question):
            result = verify(output, sources, question)
            invalid_citation = any(
                len(set(claim.evidence_ids)) != len(claim.evidence_ids)
                or any(
                    key not in sources
                    or not sources[key].citation.quote.strip()
                    or sources[key].citation.quote not in sources[key].citation.passage
                    for key in claim.evidence_ids
                )
                for claim in output.claims
            )
            self.verification.append(
                {
                    "status": output.status,
                    "accepted": result is not None,
                    "invalid_citation": invalid_citation,
                }
            )
            return result

        def observed_read(response):
            packet = yield from read_generation(response)
            record(packet)
            return packet

        def observed_post(url, *args, **kwargs):
            if not url.endswith("/api/generate"):
                return post(url, *args, **kwargs)
            attempt: dict[str, Any] = {"stream": kwargs.get("stream", False)}
            self.attempts.append(attempt)
            response = post(url, *args, **kwargs)
            attempt["http_status"] = response.status_code
            if not attempt["stream"]:
                decode = response.json

                def observed_decode(*args, **kwargs):
                    packet = decode(*args, **kwargs)
                    record(packet)
                    return packet

                response.json = observed_decode
            return response

        stack.enter_context(
            patch.object(rag_type, "_read_generation", staticmethod(observed_read))
        )
        stack.enter_context(
            patch.object(rag_type, "_verify_answer", staticmethod(observed_verify))
        )
        stack.enter_context(patch.object(requests, "post", observed_post))


@contextmanager
def stream_client(app: Any) -> Iterator[tuple[requests.Session, str]]:
    from werkzeug.serving import make_server

    with (
        make_server("127.0.0.1", 0, app, threaded=True) as server,
        requests.Session() as client,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield client, f"http://127.0.0.1:{server.server_port}/api/ask/stream"
        finally:
            server.shutdown()
            thread.join()


def ask_stream(
    client: requests.Session,
    url: str,
    token: str,
    rag_type: type,
    case: dict,
    hits: dict,
) -> dict:
    trace = StreamTrace()
    first_draft = None
    drafts = []
    with ExitStack() as stack:
        trace.instrument(stack, rag_type)
        start = perf_counter()
        response = stack.enter_context(
            client.post(
                url,
                json={"question": case["question"]},
                headers={"Authorization": f"Bearer {token}"},
                stream=True,
                allow_redirects=False,
                timeout=(10, 280),
            )
        )
        if (
            response.status_code != 200
            or response.headers.get("Content-Type", "").split(";")[0]
            != "text/event-stream"
        ):
            raise RuntimeError(
                f"{case['id']}: HTTP {response.status_code}: {response.text}"
            )
        event = None
        for line in response.iter_lines(chunk_size=1, decode_unicode=True):
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                arrival = (perf_counter() - start) * 1000
                packet = json.loads(line[6:])
                if event == "draft":
                    if first_draft is None:
                        first_draft = arrival
                    drafts.append(packet["chunk"])
                elif event == "error":
                    raise RuntimeError(f"{case['id']}: SSE error {packet}")
                elif event == "final":
                    final = packet
                    total = arrival
                    break
        else:
            raise RuntimeError(f"{case['id']}: missing SSE final event")
    if final.get("cached") is not False:
        raise RuntimeError(f"{case['id']}: expected a live uncached response")
    if any("done_reason" not in attempt for attempt in trace.attempts):
        raise RuntimeError(f"{case['id']}: missing final Ollama statistics")
    elapsed = trace.elapsed
    elapsed["Dense excluding embedding"] -= elapsed["Query embedding"]
    return {
        "answer": final["answer"],
        "citations": final["citations"],
        "drafts": drafts,
        "stages_ms": {**elapsed, "First draft event": first_draft, "Total": total},
        "ollama": trace.attempts,
        "second_attempt": len(trace.attempts) > 1,
        "verification": trace.verification,
        "preparation_refusal": trace.refusal,
        "hybrid_ranks": ranks(trace.hybrid, hits),
        "reranked_ranks": ranks(trace.ranked, hits),
        "top_logit": trace.ranked[0].reranker_score if trace.ranked else None,
    }


def found(ranking: list[list[int]], depth: int) -> set[int]:
    return {hit for entry in ranking[:depth] for hit in entry}


def failure_cause(case: dict, answer: dict, *, review: str | None = None) -> str | None:
    """Classify observed refusals and apply the same precedence to human grades."""
    if not case["answerable"]:
        return "WRONG_ANSWER" if answer["citations"] else None
    if answer["citations"] and review not in {"wrong_answer", "bad_citation"}:
        return None
    targets = len(case["gold"])
    if len(found(answer["hybrid_ranks"], 20)) < targets:
        return "NOT_IN_TOP20"
    if len(found(answer["reranked_ranks"], 5)) < targets:
        return "IN_TOP20_NOT_TOP5"
    if answer["preparation_refusal"]:
        return "BLOCKED_BY_THRESHOLD"
    if review == "bad_citation" or any(
        item["invalid_citation"] for item in answer["verification"]
    ):
        return "BAD_CITATION"
    return "WRONG_ANSWER" if answer["citations"] else "MODEL_REFUSED"


def capture(raw_path: Path, *, split: str = "dev") -> None:
    import torch

    os.environ.update(
        ENVIRONMENT="testing",
        ANSWER_CACHE_ENABLED="false",
        LANGFUSE_ENABLED="false",
        OLLAMA_MODEL=GENERATOR,
        LLM_MODEL=GENERATOR,
        OLLAMA_BASE_URL=URL,
        EMBEDDING_MODEL=EMBEDDING,
        RAG_RERANKER_DEVICE="mps",
        HF_HUB_OFFLINE="1",
    )
    cases = load_cases(split)
    files = {
        sha256(path.read_bytes()).hexdigest(): path
        for path in sorted((ROOT / "corpus").glob("*.pdf"))
    }
    if not 20 <= len(files) <= 40:
        raise ValueError("Expected 20–40 unique corpus PDFs")
    models = {name: installed_model(URL, name) for name in (GENERATOR, EMBEDDING)}
    torch.set_num_threads(1)
    print(
        f"Indexing {len(files)} corpus PDFs using the existing ingestion harness.",
        flush=True,
    )
    with isolated_index(files, URL, EMBEDDING) as (rag, documents, chunks):
        from app.core.config import settings
        from app.core.database import db
        from app.core.security import create_tokens
        from app.main import app
        from app.models import User
        from sqlalchemy import select

        encoder = rag.cross_encoder
        if (
            encoder is None
            or encoder.device.type != "mps"
            or settings.ANSWER_CACHE_ENABLED
        ):
            raise RuntimeError(
                "Expected the installed MPS reranker and disabled answer cache"
            )
        models["reranker"] = {
            "name": settings.RAG_RERANKER_MODEL,
            "revision": settings.RAG_RERANKER_REVISION,
        }
        count = sum(map(len, chunks.values()))
        if count < 300:
            raise RuntimeError(f"Expected at least 300 published chunks, found {count}")
        if split == "test" and (len(documents), count) != (20, 781):
            raise RuntimeError(
                f"Expected 20 PDFs and 781 chunks, got {len(documents)} and {count}"
            )
        hits, unresolved = evidence_hits(cases, files, documents)
        actor = db.session.scalars(select(User)).one()
        token, _ = create_tokens(actor.id, actor.role.value)
        db.session.remove()
        metadata = {
            "split": split,
            "commit": check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
            "started_at": datetime.now(UTC).isoformat(),
            f"{split}_sha256": sha256(
                json.dumps(cases, sort_keys=True).encode()
            ).hexdigest(),
            "models": models,
            "hardware": hardware(1, "mps"),
            "memory_bytes": int(check_output(["sysctl", "-n", "hw.memsize"])),
            "power": check_output(["pmset", "-g", "batt"], text=True).splitlines()[0],
            "documents": len(documents),
            "chunks": count,
            "unresolved": unresolved,
            "parameters": {
                "chunk_size": settings.RAG_CHUNK_SIZE,
                "chunk_overlap": settings.RAG_CHUNK_OVERLAP,
                "answer_top_k": settings.RAG_TOP_K,
                "minimum_logit": settings.RAG_RERANKER_MIN_LOGIT,
                "hybrid_alpha": settings.RAG_HYBRID_ALPHA,
                "ollama_keep_alive": settings.OLLAMA_KEEP_ALIVE,
                "answer_cache_enabled": settings.ANSWER_CACHE_ENABLED,
            },
        }
        with (
            stream_client(app) as (client, url),
            raw_path.open("x", encoding="utf-8") as output,
        ):
            print(json.dumps(metadata), file=output, flush=True)
            # Record SSE before standalone ranking so diagnostics cannot prewarm a
            # particular query or evict the generator between measured requests.
            responses = []
            for case in cases:
                answer = ask_stream(
                    client, url, token, type(rag), case, hits.get(case["id"], {})
                )
                responses.append(answer)
                print(
                    json.dumps({"case": case, "stream": answer}),
                    file=output,
                    flush=True,
                )
                print(
                    f"{case['id']} final {answer['stages_ms']['Total']:.1f} ms "
                    f"({len(answer['ollama'])} generation attempts)",
                    flush=True,
                )
            for case in cases:
                by_mode = retrieval(
                    rag, case["question"], tuple(documents), hits.get(case["id"], {})
                )
                print(
                    json.dumps({"id": case["id"], "retrieval": by_mode}),
                    file=output,
                    flush=True,
                )
            print(
                f"Captured {len(responses)} {split} streams and {len(cases)} retrieval comparisons.",
                flush=True,
            )


def retrieval_metrics(rows: list[dict], ranking_rows: dict) -> dict[str, tuple]:
    scores = {}
    answerable = [row["case"] for row in rows if row["case"]["answerable"]]
    for mode in MODES:
        samples = []
        for case in answerable:
            ranking = ranking_rows[case["id"]][mode]
            targets = len(case["gold"])
            samples.append(
                (
                    len(found(ranking, 5)) / targets,
                    len(found(ranking, 20)) / targets,
                    next(
                        (
                            1 / rank
                            for rank, entry in enumerate(ranking[:10], 1)
                            if entry
                        ),
                        0.0,
                    ),
                )
            )
        scores[mode] = tuple(map(mean, zip(*samples, strict=True)))
    return scores


def report(raw_path: Path, target: Path) -> None:
    with raw_path.open(encoding="utf-8") as raw:
        metadata = json.loads(next(raw))
        records = [json.loads(line) for line in raw]
    rows = [row for row in records if "stream" in row]
    retrieval_rows = {
        row["id"]: row["retrieval"] for row in records if "retrieval" in row
    }
    expected = dev_cases()
    if (
        [row["case"] for row in rows] != expected
        or set(retrieval_rows) != {case["id"] for case in expected}
        or metadata["split"] != "dev"
    ):
        raise ValueError(
            "Expected a complete capture for the unchanged 30 dev questions"
        )

    labels = {
        row["case"]["id"]: failure_cause(row["case"], row["stream"]) for row in rows
    }
    counts = Counter(labels.values())
    review_count = sum(
        row["case"]["answerable"] and bool(row["stream"]["citations"]) for row in rows
    )
    false_refusals = sum(
        row["case"]["answerable"] and not row["stream"]["citations"] for row in rows
    )
    correct_refusals = sum(
        not row["case"]["answerable"] and not row["stream"]["citations"] for row in rows
    )
    generators = [attempt for row in rows for attempt in row["stream"]["ollama"]]
    second_attempts = sum(row["stream"]["second_attempt"] for row in rows)
    lines = [
        "# Development capture",
        "",
        f"Captured {metadata['started_at']} at commit `{metadata['commit']}`.",
        (
            f"Native {metadata['hardware']['cpu']} with {metadata['memory_bytes'] / 2**30:g} GiB "
            f"RAM and the app running over loopback HTTP. {metadata['power']}."
        ),
        (
            f"{metadata['documents']} PDFs, {metadata['chunks']} published chunks. "
            "Isolated SQLite and HTTP Chroma via the existing corpus harness."
        ),
        (
            "Authenticated `POST /api/ask/stream` with answer cache disabled and a new "
            "conversation for every question. No generation warmup."
        ),
        "",
        f"Models and versions: `{json.dumps(metadata['models'], sort_keys=True)}`",
        "",
        f"Settings: `{json.dumps(metadata['parameters'], sort_keys=True)}`",
        "",
        "## Retrieval",
        "",
        (
            "Macro recall measures the fraction of distinct gold quotes hit per question, "
            "averaged over the 22 answerable dev questions. MRR uses the first hit through rank 10. "
            "A hit requires overlapping alphanumeric text at the gold file and page offsets. "
            "Hybrid + rerank scores all 20 fused candidates; the answer route takes its configured top five."
        ),
        "",
        "| Mode | Recall@5 | Recall@20 | MRR@10 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for mode, (r5, r20, mrr) in retrieval_metrics(rows, retrieval_rows).items():
        lines.append(f"| {mode} | {r5:.4f} | {r20:.4f} | {mrr:.4f} |")
    if metadata["unresolved"]:
        lines.extend(
            [
                "",
                "Gold quotes without an indexed overlap: "
                + ", ".join(metadata["unresolved"]),
            ]
        )
    lines.extend(
        [
            "",
            "## Streaming latency",
            "",
            (
                "The total is measured from request start to receipt of the final SSE data line. "
                "First draft excludes keepalives and has a sample only when a draft event arrives. "
                "Dense time subtracts query embedding time. Percentiles use linear interpolation."
            ),
            "",
            "| Stage | Samples | p50 (ms) | p95 (ms) |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for stage in STAGES:
        samples = [
            value
            for row in rows
            if (value := row["stream"]["stages_ms"].get(stage)) is not None
        ]
        p50 = percentile(samples, 0.50)
        p95 = percentile(samples, 0.95)
        lines.append(f"| {stage} | {len(samples)} | {number(p50)} | {number(p95)} |")
    lines.extend(
        [
            "",
            "## Ollama generation",
            "",
            (
                f"{len(generators)} generation requests. Second attempt on {second_attempts}/30 questions. "
                "Missing Ollama fields are recorded as absent."
            ),
            "",
            "| Ollama field | Samples | p50 | p95 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for key in OLLAMA_STATS[:-1]:
        duration = key.endswith("_duration")
        samples = [
            attempt[key] / (1_000_000 if duration else 1)
            for attempt in generators
            if attempt.get(key) is not None
        ]
        label = f"{key} (ms)" if duration else key
        lines.append(
            f"| {label} | {len(samples)} | {number(percentile(samples, 0.50))} | "
            f"{number(percentile(samples, 0.95))} |"
        )
    lines.extend(
        [
            "",
            "## Observed outcomes and failure buckets",
            "",
            (
                f"False refusals: {false_refusals}/22. Expected refusals: {correct_refusals}/8. "
                f"{review_count} cited answers to answerable questions need human correctness and claim-support grades."
            ),
            (
                "An unanswerable question returning a cited answer counts as a wrong acceptance against "
                "the supplied answerability label. For false refusals, use the first missing-evidence "
                "boundary, followed by admission refusal, explicit citation rejection, and model refusal."
            ),
            (
                "Human grades can add failures to these counts. Apply the same evidence and admission "
                "precedence before assigning WRONG_ANSWER or BAD_CITATION."
            ),
            "",
            "| Bucket | Observed count | Dev IDs |",
            "| --- | ---: | --- |",
        ]
    )
    for bucket in BUCKETS:
        ids = ", ".join(case_id for case_id, cause in labels.items() if cause == bucket)
        lines.append(f"| {bucket} | {counts[bucket]} | {ids or '—'} |")

    lines.extend(
        [
            "",
            "## Reproduce",
            "",
            "```sh",
            "python eval/v2/run.py scratch/dev.jsonl",
            "# For a saved capture without a sibling review file, add --report-only.",
            "```",
            "",
            (
                "Run with the backend Python environment and local Ollama on Apple Silicon. "
                "The JSONL records each live route response and its timings plus all four rankings. "
                "Use a fresh capture path for a new run."
            ),
            "",
            "## Human review",
            "",
            (
                "Mark each answer correct or incorrect. For cited answers, mark each final claim's "
                "support using its source markers and the matching quotes below. "
                "Historical captures may contain provisional drafts. Use the final answer for grading."
            ),
            "",
        ]
    )
    for row in rows:
        case, answer = row["case"], row["stream"]
        case_id = case["id"]
        lines.extend(
            [
                f"### {case_id}",
                "",
                case["question"],
                "",
                f"**Expected:** {case['expected_answer'] or 'Refusal (unanswerable)'}",
                "",
                f"**Final:** {answer['answer']}",
                "",
                (
                    f"**Correct:** Pending  |  **Claim support:** "
                    f"{'Pending per final claim' if answer['citations'] else 'No cited claims'}  |  "
                    f"**Observed bucket:** {labels[case_id] or '—'}"
                ),
                "",
            ]
        )
        for item in answer["citations"]:
            lines.extend(
                [
                    f"**Source {item['source_id']}** · {item['document_name']}, page {item['page_number']}",
                    "",
                    *[f"> {line}" for line in item["quote"].splitlines()],
                    "",
                ]
            )
        first = answer["stages_ms"]["First draft event"]
        lines.append(
            f"First draft {number(first)} ms · Final {number(answer['stages_ms']['Total'])} ms · "
            f"Second attempt {'yes' if answer['second_attempt'] else 'no'}"
        )
        for index, attempt in enumerate(answer["ollama"], 1):
            packet = {key: attempt.get(key) for key in OLLAMA_STATS}
            lines.append(
                f"Ollama attempt {index} (durations in ns): `{json.dumps(packet)}`"
            )
        lines.append("")
    with target.open("x", encoding="utf-8") as output:
        output.write("\n".join(lines))
    print("\n".join(lines[: lines.index("## Reproduce")]), flush=True)


def number(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path, help="Path to a private development capture (JSONL)")
    parser.add_argument(
        "--report-only", action="store_true", help="Render an existing complete capture"
    )
    args = parser.parse_args()
    if args.raw.with_suffix(".local.md").exists():
        parser.error("review file already exists")
    if not args.report_only:
        if args.raw.exists():
            parser.error("capture path already exists")
        capture(args.raw)
    report(args.raw, args.raw.with_suffix(".local.md"))


if __name__ == "__main__":
    main()
