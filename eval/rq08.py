"""Compare packing on frozen development rankings and sample live generation."""

import json
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import requests
from benchmark import installed_model
from rq02_dataset import index_cases, load_corpora
from validate import require

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services import rag

MODEL = "qwen3:4b-instruct-2507-q4_K_M"
URL = "http://127.0.0.1:11434"
SAMPLE = {"original": [1, 6, 11, 16, 23, 26], "stress": [1, 11, 21, 31, 41, 53, 61, 71]}


def generate(service, question, prepared, path):
    calls = []
    post = requests.post

    def record(*args, **kwargs):
        response = post(*args, **kwargs)
        data = response.json()
        calls.append(
            {
                k: data.get(k)
                for k in (
                    "prompt_eval_count",
                    "eval_count",
                    "done_reason",
                    "load_duration",
                    "prompt_eval_duration",
                    "eval_duration",
                )
            }
        )
        return response

    start = perf_counter()
    with patch.object(requests, "post", record):
        result = service.generate_answer(question, prepared)
    path.write_text(
        json.dumps(
            {
                "ms": round(1000 * (perf_counter() - start), 2),
                "calls": calls,
                "answer": result.answer,
                "refs": [f"E{c.source_id}" for c in result.citations],
            }
        )
    )


def run(root):
    service = rag.RAGService()
    service.model = MODEL
    service.ollama_host = URL
    _, original, stress = load_corpora()
    (root / "models.json").write_text(
        json.dumps([installed_model(URL, m) for m in (MODEL, "nomic-embed-text:v1.5")])
    )
    for suite, cases in zip(SAMPLE, (original, stress), strict=True):
        capture = json.loads((root / f"{suite}.json").read_text())
        for i, case in enumerate(index_cases(cases), 1):
            if i not in SAMPLE[suite]:
                continue
            ranked = [rag.SearchResult(**r) for r in capture["rows"][case.id]["ranked"]]
            for mode in (
                ["5", "dynamic"]
                if SAMPLE[suite].index(i) % 2 == 0
                else ["dynamic", "5"]
            ):
                rows = (
                    ranked if mode == "5" else rag.select_context(case.question, ranked)
                )
                prepared = rag.PreparedAnswer(*service.build_context(rows))
                path = root / f"{case.id}-{mode}.json"
                require(not path.exists(), "Use a fresh directory")
                generate(service, case.question, prepared, path)
                print(path, flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
