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

## Development retrieval benchmark

With the backend environment active, Ollama running and the pinned cross-encoder snapshot cached, run:

```sh
python3 eval/benchmark.py --output eval/results/development.json
```

The snapshot is `cross-encoder/ms-marco-MiniLM-L-6-v2` at revision `c5ee24cb16019beea0893ab7796b1df96625c6b8`. The CLI runs production BM25, dense search, hybrid RRF and hybrid RRF with the cross-encoder on the same 30 development cases. Both hybrid variants use a candidate depth of 20. The CLI ranks up to 10 results per query and excludes the warmup from all metrics. It calls retrieval functions directly with answer caching disabled.

Recall@5 counts unique gold evidence passages covered by the first five results. MRR@10 measures the reciprocal rank of the first result containing relevant evidence. Both ranking averages use only the 24 answerable cases, with a zero for a miss or failed answerable query. Latency includes successful retrieval of all development cases, including the six abstentions. The report records failures separately and the command exits nonzero when a mode fails, including a missing reranker.

The [checked-in run](results/development.json) records environment metadata, warmups, summary metrics and per-query latency. Treat its timing as a single local measurement.

## Development refusal calibration

```sh
HF_HUB_OFFLINE=1 python3 eval/calibrate_refusals.py --device mps --generation-model llama3.2:1b --output eval/results/refusal-calibration.json
```

Choose the cross-encoder device explicitly for the host. The captured run used MPS after CPU inference failed on the local Apple Silicon toolchain. Set `RAG_RERANKER_DEVICE=mps` to select that device for a native backend process. Omit it to use Sentence Transformers' device selection. The service rejects non-finite outputs as model failures. The refreshed [retrieval benchmark](results/development.json) also records the device actually used by the pinned encoder.

[Refusal calibration results](results/refusal-calibration.json) use the 30 development questions. The operating point favors zero admitted absent cases among the six labeled negatives. The selection rule adds a 0.2-logit margin to the largest absent-case logit, then rounds up to the next half-logit. The default cutoff is inclusive at 3.5 raw logits for the pinned reranker. The per-case results distinguish a refusal before generation from a generated abstention. Re-evaluate the cutoff for a different reranker, corpus, or retrieval configuration.

Raw RRF is bounded by `1 / (60 + 1)` with the weighted dense and BM25 contributions. The diagnostic value multiplies the raw rank score by 61. Absent cases reached 1.0, so no RRF-only cutoff can admit answers while excluding every observed absent case. The application retains RRF for candidate ranking and reports answering as unavailable when it has rank-only evidence.

### Review of the captured generation run

At 3.5, the gate declined 11 of 24 answerable cases and sent none of the six absent cases to generation. The automatic abstention counter matches the model's exact refusal phrase. A manual review against the development labels and source documents also counted four explanations that declined to answer, bringing the total to 16 false refusals out of 24.

| Outcome among the 13 generated responses | Cases |
| --- | --- |
| Refused to answer | IF-001, IF-007, IF-012, IF-021, IF-022 |
| Asserted an unsupported policy detail | IF-004, IF-010, IF-020 |
| Gave an incomplete answer | IF-013, IF-019 |
| Gave the expected answer and appended an abstention | IF-008, IF-015 |
| Gave the expected answer | IF-017 |

The unsupported claims were a 30-day domestic expense deadline, a mandatory 10% deposit and a P2 deadline measured from a status-console update. These results cover one local run with `llama3.2:1b`.
