"""Run the RQ-03 diagnostic baseline using only frozen synthetic development cases."""

import argparse
import json
from datetime import UTC, datetime
from functools import partial
from os import O_CREAT, O_EXCL, O_WRONLY, fdopen
from os import open as open_fd
from pathlib import Path
from random import Random

from rq02 import loopback, save
from rq02_capture import capture
from rq02_dataset import STRESS, load_corpora
from rq03_trace import DiagnosticTrace
from validate import require

CONTROLS = ("IF-008", "IF-019", "IF-020", "IF-021", "IF-028", "IF-017", "IF-025")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama-url", type=loopback, default="http://127.0.0.1:11435")
    parser.add_argument("--corpus", choices=("original", "stress"), default="original")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget-seconds", type=int, default=1800)
    parser.add_argument(
        "--order",
        choices=("normal", "reverse", "shuffle", "controls"),
        default="normal",
    )
    parser.add_argument("--device", default="mps")
    parser.add_argument("--transport", choices=("http", "wsgi"), default="http")
    args = parser.parse_args()
    require(args.budget_seconds > 0, "Use a positive budget")
    args.generation_model = "llama3.2:1b"
    args.embedding_model = "nomic-embed-text:latest"
    files, original, stress = load_corpora()
    cases = original if args.corpus == "original" else stress
    files = {
        digest: path
        for digest, path in files.items()
        if (path.parent == STRESS / "corpus") == (args.corpus == "stress")
    }
    if args.order == "controls":
        require(args.corpus == "original", "Controls belong to the original suite")
        by_id = {case["id"]: case for case in cases}
        sequence = [*CONTROLS[:2], CONTROLS[0], *CONTROLS[2:], *reversed(CONTROLS)]
        cases = [by_id[key] for key in sequence]
    elif args.order == "reverse":
        cases.reverse()
    elif args.order == "shuffle":
        Random(318).shuffle(cases)
    started = datetime.now(UTC).isoformat()
    partial_path = args.output.with_suffix(".partial.jsonl")
    with fdopen(
        open_fd(partial_path, O_WRONLY | O_CREAT | O_EXCL, 0o600), "w"
    ) as stream:

        def checkpoint(row):
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()

        value = capture(
            files,
            cases,
            args,
            diagnostic=partial(DiagnosticTrace, probe=args.order == "controls"),
            checkpoint=checkpoint,
        )
    save(args.output, {**value, "started_at": started, "order": args.order})
    partial_path.unlink()


if __name__ == "__main__":
    main()
