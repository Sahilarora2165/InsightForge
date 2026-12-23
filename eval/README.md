# InsightForge evaluation corpus

The 16 source files in `corpus/` are original, fictional Northwind Civic Lab policies authored for InsightForge and distributed under the repository's [MIT license](../LICENSE). They contain no private company material. The historical `evals/` directory is separate from this corpus.

| Split | Answerable | Absent | Total |
| --- | ---: | ---: | ---: |
| Development | 24 | 6 | 30 |
| Held-out | 16 | 4 | 20 |
| Total | 40 | 10 | 50 |

Both splits use the same index of all 16 documents. The development and held-out labels cite disjoint source files. Use development questions for tuning and keep held-out questions for final reporting. Each split covers exact terms, paraphrases, similar policies, questions that need multiple documents and questions whose answers are absent. Similar policies provide plausible alternatives, such as different approval thresholds or turnaround times.

Each line in [questions.jsonl](questions.jsonl) contains the case ID, split, category, question, expected answer, abstention flag and supporting evidence. An evidence key combines the SHA-256 of the original file bytes, the page and a verbatim passage. Plain text has no stable page, so the page field is `null`. Evidence refers to source content independently of database IDs. Refusal cases have an empty evidence list and an expected abstention in plain language. Preserve the case IDs and split assignments when correcting labels.

## Label audit

The [AI audit report](AUDIT.md) records the validation, independent judge pass, and case-level outcomes. To inspect the question, expected answer and readable source passage for each case, run:

```sh
python3 eval/validate.py --review > /tmp/insightforge-label-review.md
```

Use case IDs when reporting corrections. Keep held-out labels out of model prompts and evaluation tuning.

## Validation

Run from the repository root with the backend environment active. The source validator and its regression tests use only the Python standard library.

```sh
python3 eval/validate.py
python3 -m unittest discover -s eval
```

With the project's Chroma dependencies installed and Ollama serving `nomic-embed-text`, run:

```sh
python3 eval/check_index.py
python3 eval/check_index.py
```

Each run creates a fresh temporary SQLite database, upload directory and HTTP Chroma instance. It calls the production ingestion service with the application's default chunk size and overlap and uses the configured Ollama embedding model. It matches the validated evidence against published SQL chunks and their Chroma records. Use `--ollama-url` or `--embedding-model` if the installation differs. This step verifies evidence resolution and does not report retrieval quality.

Both local clean-index runs published 16 chunks and resolved all 44 evidence references using `nomic-embed-text`. These results verify indexing and evidence resolution. Label approval is tracked separately.
