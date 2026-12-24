"""Verify, capture, review and score the frozen InsightForge development suites."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from check_index import isolated_index, verify_evidence
from rq02_capture import capture
from rq02_dataset import STRESS, file_digest, index_cases, load_corpora
from rq02_review import review
from rq02_score import score
from rq02_security import score_security
from validate import require


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, value: dict) -> None:
    with path.open("w", encoding="utf-8") as stream:
        json.dump(
            value, stream, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        )
        stream.write("\n")


def loopback(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme != "http"
        or parts.hostname not in {"127.0.0.1", "::1"}
        or parts.path not in {"", "/"}
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise argparse.ArgumentTypeError(
            "Use a native loopback HTTP generation endpoint"
        )
    return value.rstrip("/")


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    security = commands.add_parser("security")
    security.add_argument("--observations", type=Path, required=True)
    security.add_argument("--output", type=Path, required=True)
    for command in ("index", "capture", "review", "score"):
        operation = commands.add_parser(command)
        operation.add_argument(
            "--corpus", required=True, choices=("original", "stress")
        )
        if command in {"index", "capture", "review"}:
            operation.add_argument(
                "--ollama-url", type=loopback, default="http://127.0.0.1:11434"
            )
        if command in {"index", "capture"}:
            operation.add_argument(
                "--embedding-model", default="nomic-embed-text:latest"
            )
        if command == "capture":
            operation.add_argument("--generation-model", default="llama3.2:1b")
            operation.add_argument("--device", default="mps")
        if command in {"score", "review"}:
            operation.add_argument("--capture", type=Path, required=True)
        if command == "review":
            operation.add_argument("--judge", required=True)
        if command == "score":
            operation.add_argument("--review", type=Path)
        if command in {"capture", "review", "score"}:
            operation.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    options = arguments()
    files, original, stress = load_corpora()
    manifest_sha = file_digest(STRESS / "manifest.json")
    if options.command == "validate":
        print(
            f"Validated original (24/6) and stress (60/20) development sets. Manifest {manifest_sha}."
        )
        return
    if options.command == "security":
        save(
            options.output,
            score_security(
                load_json(STRESS / "security/cases.json"),
                load_json(options.observations),
            ),
        )
        return
    cases = original if options.corpus == "original" else stress
    files = {
        digest: path
        for digest, path in files.items()
        if (path.parent == STRESS / "corpus") == (options.corpus == "stress")
    }
    if options.command == "index":
        with isolated_index(files, options.ollama_url, options.embedding_model) as (
            _,
            _,
            chunks,
        ):
            verify_evidence(index_cases(cases), chunks)
        return
    if options.command == "capture":
        save(options.output, capture(files, cases, options))
        return
    raw = load_json(options.capture)
    require(
        raw.get("version") == 1
        and raw.get("manifest_sha256") == manifest_sha
        and raw.get("corpus") == options.corpus,
        "Capture does not match the frozen corpus",
    )
    capture_sha = file_digest(options.capture)
    if options.command == "review":
        save(
            options.output,
            {
                "capture_sha256": capture_sha,
                "rubric_sha256": file_digest(STRESS / "rubric.md"),
                **review(cases, raw, options.ollama_url, options.judge),
            },
        )
        return
    judgments = load_json(options.review) if options.review else {"cases": {}}
    if options.review:
        require(
            judgments.get("capture_sha256") == capture_sha
            and judgments.get("rubric_sha256") == file_digest(STRESS / "rubric.md"),
            "Review does not match capture and rubric",
        )
    save(
        options.output,
        {
            "manifest_sha256": manifest_sha,
            "capture_sha256": capture_sha,
            "corpus": options.corpus,
            "mode": raw["mode"],
            **score(cases, raw, judgments["cases"], raw["parameters"]["top_k"]),
        },
    )


if __name__ == "__main__":
    main()
