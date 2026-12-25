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

## Development answer quality

From the repo root with the backend Python environment active, start native Ollama
with `llama3.2:1b` and `nomic-embed-text` available. Use the cross-encoder device
appropriate for the host. This example uses MPS on macOS and the cached reranker.

```sh
HF_HUB_OFFLINE=1 python3 eval/answer_quality.py run --device mps \
  --output /tmp/insightforge-answer-review.json
python3 eval/answer_quality.py score /tmp/insightforge-answer-review.json \
  --output /tmp/insightforge-answer-quality.json
```

Complete the review sheet between the two commands. The runner uses a fresh
SQLite database and local Chroma instance, ingests the same 16 fictional policy
documents through the app, and submits independent development questions to the
authenticated JSON ask route. Expected answers and passages appear in the review
sheet for the reviewer. The model receives the question and the production
retrieval context. The runner fails on HTTP errors or an unavailable evidence
pipeline. The held-out questions are reserved for Task 17.

Record the reviewer in the sheet's top-level `reviewer` field. For each case:

- Set `refused` if the response declines to give any substantive answer. A partial
  answer counts as an attempt. Set `correct` if an answerable response covers the
  expected facts without material factual errors. Refusals and incomplete answers
  count as incorrect. Leave `correct` null for absent cases.
- List every distinct factual claim under `claims` with `text` and `supported`.
  Mark support when the response's cited passages substantiate the claim in
  context. Use an empty list for a plain refusal.
- Set `supports_claim` for every returned citation. Judge whether its quoted span
  supports at least one factual claim it is offered for, in the context of the
  displayed passage. `span_match` is an automatic exact-text and indexed-location
  check.
- Record any disagreement with the expected answer or abstention label under
  `label_disagreement` and explain it with source evidence. Leave it null if the
  label stands. Use `notes` for response or evidence issues.

The score reports five rates with numerator and denominator. Factual correctness
uses all answerable questions. Claim and citation support use all reviewed claims
and citations respectively. Correct and false refusals use absent and answerable
questions respectively. Empty denominators are `N/A`. The automatic span rate is
reported separately.

See the [completed review](results/answer-review-development.json) and
[aggregate report](results/answer-quality-development.json) for one AI-reviewed
development run using the runner's default `llama3.2:1b`. The earlier `llama3` runs timed out
on IF-019 in two attempts on this host.

## RQ-02 frozen development benchmark

The remediation evaluator is versioned separately from Task 12. Its
[manifest](stress/manifest.json) binds the original source files and question
file, the stress documents and development labels, and the review rubric.
The original question file is hashed as bytes. Capture loads only the original
development split. Stress documents are fictional fixtures authored for this
repository and distributed under its MIT license. The five
[security scenarios](stress/security/cases.json) use separate datasets and
decision counts.

The [original label audit](stress/original-audit.json) lists the required facts
or absence rationale for all 30 development questions. Stress labels in
[the case file](stress/cases.jsonl) distinguish version and role, permit
paraphrases, and require every listed fact. A broad shuttle question requires
both applicable rates and their traveler classes. Cases labeled absent have no
fact in the scoped documents.

Run with the backend environment active and a native loopback Ollama service
as documented in [RQ-01](results/rag-quality/rq-01.md). The index commands start
fresh Chroma and SQLite instances. Use a temporary output directory for raw
captures and intermediate judgments.

```sh
python eval/rq02.py validate
python eval/rq02.py index --corpus original
python eval/rq02.py index --corpus stress

rq_state=$(mktemp -d)
python eval/rq02_replay.py "$rq_state"
for rq_corpus in original stress; do
  for rq_pass in first second; do
    python eval/rq02.py score --corpus "$rq_corpus" \
      --capture "$rq_state/$rq_corpus-capture.json" \
      --review "$rq_state/$rq_corpus-review.json" \
      --output "$rq_state/$rq_corpus-$rq_pass.json"
  done
  cmp "$rq_state/$rq_corpus-first.json" "$rq_state/$rq_corpus-second.json"
done
```

For a later authorized live run, the CLI can record the authenticated ask route,
ranking depth, gate outcomes, generation attempts and exact citation location.
Run each corpus in its own process. Choose a judge with a different underlying
model from the tested generator. The two blinded review contexts share judge
weights. A separate context adjudicates disputes using the same evidence rubric.
Unresolved judgments stay visible and cannot earn credit. Review inputs have
the original evidence and question, candidate answer, and cited material.
Generation receives only the question and the production retrieval context.

```sh
HF_HUB_OFFLINE=1 python eval/rq02.py capture --corpus stress --device mps \
  --generation-model llama3.2:1b --output "$rq_state/stress-live.json"
python eval/rq02.py review --corpus stress --judge llama3:latest \
  --capture "$rq_state/stress-live.json" --output "$rq_state/stress-judgments.json"
python eval/rq02.py score --corpus stress --capture "$rq_state/stress-live.json" \
  --review "$rq_state/stress-judgments.json" --output "$rq_state/stress-score.json"
```

The score includes unique gold span coverage, first relevant reciprocal rank and
all-required-evidence recall at the recorded ranking depth. Factual and grounded
correctness share the full answerable denominator. Claim and citation metrics
report the number of observed claims and emitted citations. Check the separate
decision-coverage rate before comparing runs. For security, supply scoped
observations as a JSON map from case ID to boolean check results, using the check
names in [the security evaluator](rq02_security.py). The security CLI reports
missing observations as unresolved.

```sh
python eval/rq02.py security --observations "$rq_state/security-observations.json" \
  --output "$rq_state/security-score.json"
```

## RQ-03 live diagnostics

The [RQ-03 report](results/rag-quality/rq-03.md) records the commands for
the authenticated loopback baseline, repeat-order controls, bounded stress
capture and local judge calibration. These commands use the frozen
development suites and temporary SQL, Chroma and upload directories.
Use a private temporary output directory for raw traces. The evaluator
records operational failures separately from refusals.

The RQ-03 judge checks each answer unit and required fact under a constrained
schema. It uses a separate local Ollama model, grades the known-outcome
controls before accepting a live capture, and leaves disagreements unresolved
unless the adjudication agrees with one validated blinded review. The
deterministic scorer replay can be verified independently of model inference.

## RQ-04 retrieval stability

The [RQ-04 report](results/rag-quality/rq-04.md) records the complete stress
ranking pass, same-index API parity, repeat-order controls, generator residency
check and pinned MPS/CPU comparison. Use its replay commands to reproduce
retrieval independently of generation.
