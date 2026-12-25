"""Capture one authenticated development suite with the native M1 profile."""

import argparse
import json
from pathlib import Path

from rq02 import loopback, save
from rq02_capture import capture
from rq02_dataset import STRESS, evidence_keys, file_digest, load_corpora
from rq09 import MODEL, URL
from validate import ROOT, require

QUESTIONS = ROOT / "results/rag-quality/rq-10-public.json"
PUBLIC_FILES = ("p463--2023.pdf", "p463--2024.pdf", "p15t--2024.pdf", "p17--2024.pdf")


def public_corpus(folder: Path) -> tuple[dict[str, Path], list[dict]]:
    """Only the four independently labeled IRS publications may enter this fixture."""
    cases = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    files = {file_digest(folder / name): folder / name for name in PUBLIC_FILES}
    required = {ref.file_sha256 for case in cases for ref in evidence_keys(case)}
    require(set(files) == required, "Public publication digest mismatch")
    return files, cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", choices=("original", "stress", "public"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--pdf-directory", type=Path)
    parser.add_argument("--ollama-url", type=loopback, default=URL)
    parser.set_defaults(
        generation_model=MODEL,
        embedding_model="nomic-embed-text:v1.5",
        device="mps",
        transport="http",
    )
    args = parser.parse_args()
    if args.corpus == "public":
        if not args.pdf_directory:
            parser.error("--pdf-directory is required for public")
        files, cases = public_corpus(args.pdf_directory)
    else:
        files, original, stress = load_corpora()
        is_stress = args.corpus == "stress"
        cases = stress if is_stress else original
        files = {
            k: v
            for k, v in files.items()
            if (v.parent == STRESS / "corpus") == is_stress
        }
    result = capture(files, cases, args)
    if args.corpus == "public":
        result["manifest_sha256"] = file_digest(QUESTIONS)
    save(args.output, result)
    require(len(result["cases"]) == len(cases), "Incomplete API capture")


if __name__ == "__main__":
    main()
