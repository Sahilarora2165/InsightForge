"""Replay the RQ-05 retrieved-context arm with either checkout's generator."""

import argparse
import gzip
import json
import os
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from rq02_dataset import file_digest, load_corpora
from rq05 import OPTIONS, memory, model_info, run_case, sha
from validate import ROOT, require

RESULTS = ROOT / "results/rag-quality"
URL = "http://127.0.0.1:11435"


def snapshot() -> dict:
    sample = memory(URL)
    require(len(sample["resident"]) <= 1, "Multiple models resident")
    stats = subprocess.check_output(["vm_stat"], text=True)
    sample["swapouts"] = int(stats.split("Swapouts:")[1].strip().split(".")[0])
    return sample


def frozen() -> tuple[dict, list[dict], dict]:
    _, cases, _ = load_corpora()
    with gzip.open(RESULTS / "rq05-qwen3-full.jsonl.gz") as stream:
        header, *rows = map(json.loads, stream)
    ranked = {
        r["id"]: r["ranked"]
        for r in rows
        if r["type"] == "case" and r["condition"] == "A"
    }
    hashes = {
        r["id"]: r["context_sha256"]
        for r in rows
        if r["type"] == "case" and r["condition"] == "D"
    }
    require(
        list(ranked) == [c["id"] for c in cases] == header["case_ids"], "Split mismatch"
    )
    for key, passages in ranked.items():
        text = "\n\n".join(
            f"[Source {i}] {header['source_files'][p['file_sha256']]}\n{p['passage']}"
            for i, p in enumerate(passages, 1)
        )
        require(len(passages) == 5 and sha(text) == hashes[key], "Changed evidence")
    return header, cases, ranked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("baseline", "ids", "fallback"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    header, cases, ranked = frozen()
    tag = "qwen25" if args.arm == "fallback" else "qwen3"
    with gzip.open(RESULTS / f"rq05-{tag}-full.jsonl.gz") as stream:
        expected = json.loads(next(stream))["model"]
    os.environ.update(OLLAMA_HOST=URL, OLLAMA_MODEL=expected["name"])
    from app.services import rag

    service = rag.RAGService()
    model = model_info(URL, service.model)
    require(model["digest"] == expected["digest"], "Changed model")
    require(
        getattr(rag, "GENERATION_OPTIONS", None)
        == (None if args.arm == "baseline" else OPTIONS),
        "Wrong checkout or options",
    )
    before = snapshot()
    require(not before["resident"], "Unload the previous experiment first")
    schema = rag.ModelAnswer.model_json_schema()
    metadata = {
        "arm": args.arm,
        "utc": datetime.now(UTC).isoformat(),
        "model": model,
        "service_sha256": file_digest(Path(rag.__file__)),
        "schema": schema,
        "schema_bytes": len(json.dumps(schema, separators=(",", ":")).encode()),
        "before": before,
        "packages": {
            k: version(k)
            for k in ("pydantic", "requests", "torch", "sentence-transformers")
        },
        "input_sha256": file_digest(RESULTS / "rq05-qwen3-full.jsonl.gz"),
        "cases": header["case_ids"],
        "retrieval": header["retrieval"],
    }
    with args.output.open("x") as out:
        print(json.dumps(metadata), file=out, flush=True)
        for case in cases:
            key = case["id"]
            results = [
                rag.SearchResult(
                    sha(p["passage"]),
                    p["file_sha256"],
                    header["source_files"][p["file_sha256"]],
                    p["passage"],
                    p["page"],
                    None,
                    p["rrf_score"],
                    p["reranker_score"],
                )
                for p in ranked[key]
            ]
            row = run_case(
                service,
                {p.document_id: p.document_id for p in results},
                None,
                {},
                {},
                case,
                "D",
                [],
                results,
            )
            print(
                json.dumps({"id": key, **row, "memory": snapshot()}),
                file=out,
                flush=True,
            )
            print(key, row["status"], flush=True)


if __name__ == "__main__":
    main()
