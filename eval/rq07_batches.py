"""Local Nomic transport probe with synthetic inputs, never real uploads."""

import os
import sys
from pathlib import Path
from subprocess import check_output
from time import perf_counter

import numpy as np
import requests
from validate import require


def main():
    url = "http://127.0.0.1:11434"
    os.environ.update(OLLAMA_HOST=url, OLLAMA_EMBED_MODEL="nomic-embed-text:v1.5")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.services.rag import RAGService

    rag = RAGService()
    inputs = [
        f"Document {n}. " + (f"Workshop receipt {n} and checkout record. " * 35)
        for n in range(8)
    ]
    reference = np.array(rag.embed_texts_batch(inputs, 1))
    for batch in [1, 2, 4, 8, 8, 4, 2, 1]:
        start = perf_counter()
        actual = np.array(rag.embed_texts_batch(inputs, batch))
        duration = perf_counter() - start
        similarity = np.sum(actual * reference, axis=1) / (
            np.linalg.norm(actual, axis=1) * np.linalg.norm(reference, axis=1)
        )
        require(similarity.min() > 0.999, "Order or embedding drift")
        processes = check_output(["ps", "-axo", "rss=,comm="], text=True)
        rss = sum(
            int(line.split()[0]) * 1024
            for line in processes.splitlines()
            if line.split()[-1].split("/")[-1] == "ollama"
        )
        require(rss > 0, "Missing native Ollama process")
        print(
            batch,
            round(duration, 4),
            round(float(similarity.min()), 6),
            rss,
            flush=True,
        )
    try:
        rag.embed_texts_batch(["long " * 12000])
    except requests.HTTPError as error:
        require(
            error.response.status_code == 400
            and "length" in error.response.text.lower(),
            "Unexpected rejection",
        )
        print("Overlength HTTP 400")
    else:
        raise ValueError("Long input was accepted")


if __name__ == "__main__":
    main()
