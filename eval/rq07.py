"""One fresh process per development-only retrieval experiment."""

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from time import perf_counter
from unittest.mock import patch

import check_index
from benchmark import installed_model
from rq02_dataset import STRESS, index_cases, load_corpora, source_pages
from rq04 import measured_ranks
from validate import require

URL = "http://127.0.0.1:11434"
MODEL = "nomic-embed-text:v1.5"


def evaluate(rag, documents, case, tokenizer):
    def rank(rows):
        return measured_ranks(
            [
                {
                    "file_sha256": documents[r.document_id],
                    "page": r.page_number,
                    "passage": r.text,
                }
                for r in rows[:10]
            ],
            case,
        )

    scope = tuple(documents)
    query = case.question
    start = perf_counter()
    dense = rag.dense_search(query, 30, document_ids=scope)
    middle = perf_counter()
    sparse = rag.sparse_search(query, 30, document_ids=scope)
    end = perf_counter()
    results = {"dense": rank(dense), "bm25": rank(sparse)}
    pools = {}
    # Replay exactly the same scoped lists through production RRF.
    with (
        patch.object(rag, "dense_search", side_effect=lambda q, k, **kw: dense[:k]),
        patch.object(rag, "sparse_search", side_effect=lambda q, k, **kw: sparse[:k]),
    ):
        for depth, weight in [(10, 0.7), (20, 0.7), (30, 0.7), (20, 0.5)]:
            key = f"{depth}/{weight}"
            pools[key] = rag.hybrid_search(query, depth, weight, document_ids=scope)
            results["rrf" + key] = rank(pools[key])
    union = {r.chunk_id: r for rows in pools.values() for r in rows}
    before = perf_counter()
    ordered = rag.rerank(query, list(union.values()), top_k=len(union))
    elapsed = perf_counter() - before
    logits = {r.chunk_id: r.reranker_score for r in ordered}
    for key, rows in pools.items():
        ranked = sorted(rows, key=lambda r: logits[r.chunk_id], reverse=True)
        results["rank" + key] = rank(ranked)
        if key == "20/0.7":
            tokens = sum(len(tokenizer.encode_ordinary(r.text)) for r in ranked[:5])
    return {
        "id": case.id,
        "targets": len(case.evidence),
        "top5_tokens": tokens,
        "ms": [round(1000 * x, 2) for x in (middle - start, end - middle, elapsed)],
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", choices=["original", "stress"])
    parser.add_argument("output", type=Path)
    parser.add_argument("size", type=int)
    parser.add_argument("overlap", type=int)
    parser.add_argument("--prefix", action="store_true")
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="Run from the unmodified RQ-06 eval directory",
    )
    parser.add_argument("--split-tables", action="store_true")
    args = parser.parse_args()
    check_index.CHUNK_SIZE = args.size
    check_index.CHUNK_OVERLAP = args.overlap
    os.environ.update(RAG_RERANKER_DEVICE="mps", REDIS_URL="redis://127.0.0.1:1/0")
    files, original, stress = load_corpora()
    cases = index_cases(original if args.suite == "original" else stress)
    files = {
        k: p
        for k, p in files.items()
        if (p.parent == STRESS / "corpus") == (args.suite == "stress")
    }
    model = installed_model(URL, MODEL)
    import tiktoken
    import torch

    torch.set_num_threads(1)
    tokenizer = tiktoken.get_encoding("cl100k_base")

    sys.path.insert(0, str(check_index.ROOT.parent / "backend"))
    # Import services only once the isolated environment has been installed.

    build = check_index.build_index
    timings = []

    @contextmanager
    def timed(inputs):
        from app.services import rag as service
        from app.services.ingest import IngestService

        require(
            args.legacy == (not hasattr(service, "index_fingerprint")),
            "Wrong baseline checkout",
        )
        if args.legacy:
            require(not args.prefix and not args.split_tables, "Invalid legacy options")
        elif args.prefix:
            require(
                service.DOCUMENT_PREFIX == "search_document: "
                and service.QUERY_PREFIX == "search_query: ",
                "Wrong prefix settings",
            )
        else:
            service.DOCUMENT_PREFIX = service.QUERY_PREFIX = ""
        if args.split_tables:
            IngestService._with_table_context = lambda self, blocks: blocks
        process = IngestService.process_document

        def record(self, *a, **kw):
            start = perf_counter()
            doc = process(self, *a, **kw)
            timings.append(round(perf_counter() - start, 5))
            return doc

        with (
            patch.object(IngestService, "process_document", record),
            build(inputs) as index,
        ):
            yield index

    with (
        patch.object(check_index, "build_index", timed),
        check_index.isolated_index(files, URL, MODEL) as (rag, docs, chunks),
    ):
        check_index.verify_evidence(cases, chunks)
        from app.core.database import db
        from app.models import Chunk

        for doc, digest in docs.items():
            pages = source_pages(files[digest])
            cursors = dict.fromkeys(pages, 0)
            for row in db.session.scalars(
                db.select(Chunk)
                .where(Chunk.document_id == doc)
                .order_by(Chunk.chunk_index)
            ):
                meta = row.chunk_metadata
                if args.legacy:
                    continue
                page = row.page_number
                a, b = meta["start"], meta["end"]
                require(
                    pages[page][a:b] == row.text and a <= cursors[page] < b,
                    "Invalid source range",
                )
                require(
                    len(tokenizer.encode_ordinary(row.text))
                    == row.token_count
                    <= args.size,
                    "Invalid token count",
                )
                cursors[page] = b
            if not args.legacy:
                require(
                    all(not pages[k][v:].strip() for k, v in cursors.items()),
                    "Missing source tail",
                )
        require(rag.cross_encoder is not None, "Missing reranker")
        rows = [evaluate(rag, docs, c, tokenizer) for c in cases]
        relevant = [r for r in rows if r["targets"]]
        summary = {}
        for mode in rows[0]["results"]:
            metrics = [r["results"][mode] for r in relevant]
            summary[mode] = [
                round(mean(r[k] for r in metrics), 5)
                for k in ("recall_at_5", "mrr_at_10")
            ] + [sum(r["recall_at_5"] == 1 for r in metrics)]
        root = Path(os.environ["UPLOAD_PATH"]).parent
        report = {
            "prefix": args.prefix,
            "split_tables": args.split_tables,
            "suite": args.suite,
            "date": datetime.now(UTC).isoformat(),
            "model": model,
            "size": args.size,
            "overlap": args.overlap,
            "files": {k: p.name for k, p in files.items()},
            "chunks": sum(map(len, chunks.values())),
            "bytes": sum(
                p.stat().st_size
                for p in root.rglob("*")
                if p.is_file() and ("vectors" in p.parts or "sqlite" in p.name)
            ),
            "index_seconds": timings,
            "mean_tokens": round(mean(r["top5_tokens"] for r in rows), 1),
            "summary": summary,
        }
        print(report, flush=True)
        args.output.write_text(json.dumps(dict(report, cases=rows)) + "\n")


if __name__ == "__main__":
    main()
