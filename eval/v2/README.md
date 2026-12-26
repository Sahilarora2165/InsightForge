# Reproduce the frozen metrics

From the repository root, use Python 3.10+ with no model or service running.

```sh
python3 eval/v2/report.py
```

The script reads [all 60 retained cases](results.csv) and the [60 separate provider observations](providers.csv). It computes grades, support totals, rank metrics and linearly interpolated latencies. It never calls a model. With the backend dependencies installed, run the production RRF diagnostic on synthetic rankings.

```sh
ENVIRONMENT=testing python eval/v2/rrf.py
```

## Evidence boundary

- The original PERF revisions are local identifiers. The final development sweeps at `22c499e` and test at `a73e61a` have identical backend trees. The [benchmark](../../docs/benchmark.md) records the runtime, model digests and full test review. [SHA-256 records](freeze.json) identify the original files, including the private capture launcher, raw grades, original evaluator, and identical pre/post check logs. The freeze checks covered 29 inputs. File names in the manifest refer to the original worktree. The raw output and grading hashes identify archived evidence, not pre-run commitments.
- Case rows omit document text, prompts, generated responses or user identifiers. The PDFs, original questions with quoted evidence, raw captures and indexes are excluded pending redistribution clearance. Public reproduction covers the arithmetic and the fusion diagnostic. Independent semantic regrading or full model replay requires authorized access to the private material.
- The historical runner measured the first draft and final event separately. The release emits progress instead. The [development runner](run.py) is a portable derivative with a dev-only CLI, private report output and relative examples. Its file hash differs from the archived evaluator. The checked-in score report is independent of the live runner.

## Reading the records

Each A row is answerable and each U row is labeled absent. A pass requires a correct answer or an appropriate refusal. The [baseline extract](BASELINE.md) records the original human grades. Final development carries them forward only for equivalent answers and citations after whitespace normalization and resolving source numbers to file, page and quote. Refusals are graded from the labels. The test uses the archived case-by-case Codex judgments. Claim groups end at a cluster of citation markers. Support requires the cited text to establish the full claim. Refusals contribute no claims. Every returned citation passed its span check, so `exact` also gives the denominator. The PDF check required quote in passage and passage in extracted page text. The [provider study](../../docs/providers.md) checked indexed passages.

The four rank columns give the first hit for each distinct labeled reference, in label order. Zero means no hit in 20. Empty fields indicate absent questions. Recall averages within question before averaging across the 22 answerable questions. Reciprocal rank uses the first hit through rank ten, with misses worth zero. Development uses the original four-mode diagnostics, cross-checked against the retained full reranking capture and live top five.

The development latency columns use the first arm per question across opposite-order sweeps to limit prompt reuse. Both arms produced equivalent answers and cited evidence. `cache_*` refers to the rejected BM25 cache. `draft` marks a historical provisional event. Provider times subtract `wait_ms` from `wall_ms` for each observation. `packed` records whether the request reached prompt packing.

## Private development captures

For authorized input holders only, place the hash-matched questions file at `eval/v2/questions.jsonl` and the 20 [PDFs](corpus/SOURCES.md) in `eval/v2/corpus/`. Use the project Python environment, Apple Silicon with MPS, local Ollama with the recorded model tags, the pinned MiniLM snapshot already cached, and isolated Redis. The harness starts temporary SQLite and HTTP Chroma storage. Keep any new output private.

```sh
python eval/v2/validate.py
mkdir -p scratch
python eval/v2/run.py scratch/dev.jsonl
```

To render an existing dev capture without inference, use `python eval/v2/run.py scratch/dev.jsonl --report-only` when its sibling `dev.local.md` does not exist. The generated review needs grading. Neither command replaces the published evidence. The held-out run is closed.
