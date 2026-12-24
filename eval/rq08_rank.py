"""Freeze scoped production rankings in a temporary synthetic-only directory."""

import json
import sys
from dataclasses import asdict
from pathlib import Path

import check_index
import torch
from rq02_dataset import STRESS, index_cases, load_corpora
from rq07 import MODEL, URL


def capture(suite, path):
    torch.set_num_threads(1)
    files, original, stress = load_corpora()
    cases = index_cases(original if suite == "original" else stress)
    files = {
        k: p
        for k, p in files.items()
        if (p.parent == STRESS / "corpus") == (suite == "stress")
    }
    with check_index.isolated_index(files, URL, MODEL) as (rag, docs, chunks):
        check_index.verify_evidence(cases, chunks)
        encoder = rag.cross_encoder
        rows = {}
        for case in cases:
            hits = rag.hybrid_search(case.question, document_ids=tuple(docs))
            lengths = [
                len(
                    encoder.tokenizer(case.question, h.text, truncation=False)[
                        "input_ids"
                    ]
                )
                for h in hits
            ]
            ranked = rag.rerank(case.question, hits)
            rows[case.id] = {
                "lengths": lengths,
                "limit": encoder.max_length,
                "ranked": [asdict(h) for h in ranked],
            }
        path.write_text(json.dumps({"docs": docs, "rows": rows}))


if __name__ == "__main__":
    capture(sys.argv[1], Path(sys.argv[2]))
