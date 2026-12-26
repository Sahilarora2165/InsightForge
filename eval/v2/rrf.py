"""Exercise production fusion on disjoint synthetic rankings, without inference."""

import csv
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / "backend"))

from app.services.rag import RRF_K, RAGService, SearchResult


def candidates(prefix: str) -> list[SearchResult]:
    return [SearchResult(f"{prefix}{i}", "doc", "demo", "", None, None, 0)
            for i in range(1, 21)]


def main() -> None:
    dense, sparse = candidates("D"), candidates("S")
    service = RAGService()
    with (
        patch.object(service, "dense_search", return_value=dense),
        patch.object(service, "sparse_search", return_value=sparse),
    ):
        fused = service.hybrid_search("demo", top_k=20, alpha=0.7, document_ids=["doc"])
    if [r.chunk_id for r in fused] != [r.chunk_id for r in dense]:
        raise ValueError("Candidate membership has changed since the frozen run")
    print(f"D20 {fused[-1].score:.5f}, S1 {0.3 / (RRF_K + 1):.5f}, sparse-only 0/20")
    with (ROOT / "results.csv").open(encoding="utf-8") as source:
        case = next(row for row in csv.DictReader(source) if row["id"] == "A39")
    print("A39 first gold ranks (0 means missed)", {
        mode: case[mode] for mode in ("bm25", "dense", "fused", "reranked")
    })


if __name__ == "__main__":
    main()
