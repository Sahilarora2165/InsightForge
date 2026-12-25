# Held-out benchmark

Task 17 evaluated the repository's original fictional policy corpus with the native Apple Silicon profile. The [saved capture](../eval/results/held-out.jsonl) contains per-case ranks, timings, public-fixture answers and cited quotes. The [case review](../eval/results/held-out-review.json) records the answer and citation judgments.

## Results

<!-- BEGIN GENERATED BENCHMARK TABLES -->
**Sample.** 20 held-out questions, 16 answerable and 4 absent, across 16 indexed documents and 16 chunks. The answerable cases contain 18 labeled evidence references.

| Retrieval mode | Completed | Any evidence @5 | Gold references @5 | Recall@5 | MRR@10 | Retrieval p95 | Total p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 20/20 | 16/16 | 18/18 | 1.000 | 0.917 | 11.9 ms | — |
| Dense | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 123.3 ms | — |
| Hybrid RRF | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 44.4 ms | — |
| Hybrid RRF + cross-encoder | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 531.7 ms | — |

| Selected answer pipeline | Requests | Retrieval p95 | Retrieval + preparation p95 | Total p95 |
| --- | ---: | ---: | ---: | ---: |
| Uncached | 20 | 413.3 ms | 413.5 ms | 8663.4 ms |
| Cache hit | 0 | — | — | — |

| Answer metric | Count and rate |
| --- | ---: |
| Factually correct answers | 13/16 (81.25%) |
| Claims supported by citations | 26/30 (86.67%) |
| Citations supporting a claim | 15/16 (93.75%) |
| Correct refusals | 4/4 (100.00%) |
| False refusals | 1/16 (6.25%) |
| Exact indexed citation spans | 16/16 (100.00%) |

**Pipeline outcomes.** `answered` 15, `model_refusal` 5.
<!-- END GENERATED BENCHMARK TABLES -->

## Failure case and latency trade-off

**IF-032.** At a sustained 30 km/h wind, the [field-safety policy](../eval/corpus/field-safety.txt) calls for bringing unsecured materials indoors. The ladder-work suspension threshold is 35 km/h. The cross-encoder ranked this passage first and the answer route's top score was 5.325, clearing the 3.5 cutoff. The route made one generation attempt and returned a model refusal with zero citations. The required evidence was indexed, retrieved and admitted. The missed answer occurred downstream of retrieval.

BM25 had the lowest measured retrieval p95 at 11.9 ms and the lowest MRR@10 at 0.917. Dense, hybrid RRF and reranked hybrid all reached 1.000 MRR@10. They also matched BM25's full top-five coverage. Reranking raised retrieval p95 from 44.4 ms for hybrid RRF to 531.7 ms with no additional ranking gain on this split. The modes ran in a fixed order, so the timings include warm-state and run-order effects. The selected answer route had 413.3 ms retrieval p95 and 8,663.4 ms total p95. Answer quality was measured only for that route, so the ranking comparison cannot quantify what removing reranking would do to answer correctness or refusal behavior.

## Protocol

All four retrieval modes and the selected authenticated JSON `POST /api/ask` pipeline were measured once per held-out question. A fresh SQLite database and loopback Chroma server indexed all corpus documents through production ingestion. Each path had one unscored development warmup on IF-017. The held-out capture records the base commit and hashes for the corpus, questions, runner, prompts and pipeline. The held-out cases were excluded from selecting the configuration, and the captured settings were frozen before the run.

- **Retrieval.** Hybrid modes use a 20-candidate pool, weighted RRF with `k=60` and dense weight 0.7. Retrieval evaluation keeps 10 ranks. The answer route uses its default top five and the existing 3.5 raw-logit cutoff with the topic-match admission path. Ingestion uses 250-token chunks with 48-token overlap.
- **Ranking.** Recall@5 is mean per-question coverage of distinct gold passages in the first five ranks. MRR@10 is mean reciprocal rank of the first relevant result in the first ten ranks. Both use answerable cases, with misses scored as zero. The table also counts cases with any evidence and pooled gold references.
- **Timing.** Percentiles use linear interpolation over successful requests, including absent cases. Path timings for the four retrievers measure their direct service calls. Answer retrieval times cover hybrid search and reranking. Retrieval plus preparation also covers admission and context assembly. Total measures the loopback HTTP request and response, including auth and persistence. The uncached row uses warmed processes and includes any model loading that occurred during a measured request. Answer cache hits were inapplicable with the cache disabled.
- **Review.** Codex inspected each saved response and citation against the question, expected answer and original source, using the [Task 12 rubric](../eval/README.md#development-answer-quality). This is a case-by-case AI review. The renderer also verifies the exact quote against the public source file and requires the capture's indexed-span check to pass.
- **Scope.** This is one small run on a synthetic policy set. The original dataset audit used a separate Llama model on all splits. The benchmark models' pretraining overlap is unknown. The development and held-out splits share the same indexed corpus and have disjoint labeled source files. Results describe this corpus, host and profile.

## Run environment

- **Revision.** `a45178dbe40809bdb907107519ea70ea50a3dfaf`. The capture started at 2026-12-25 18:06:51 UTC.
- **Host.** Apple M1, 8 logical CPU cores, 7 GPU cores and 8 GiB unified memory. macOS 15.8.1 arm64, Python 3.14.4. The reranker used MPS with 1 PyTorch CPU thread. Ollama reported GPU execution for both resident models during capture.
- **Models.** Ollama 0.40.25 with `qwen3:4b-instruct-2507-q4_K_M` (`0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`) and `nomic-embed-text:v1.5` (`0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`). The reranker was `cross-encoder/ms-marco-MiniLM-L-6-v2` at `c5ee24cb16019beea0893ab7796b1df96625c6b8`.
- **Packages.** chromadb 1.5.9, flask 3.1.3, rank-bm25 0.2.2, sentence-transformers 5.4.1, sqlalchemy 2.0.49, tiktoken 0.12.0, torch 2.11.0, transformers 5.8.0.
- **Generation.** Temperature 0, seed 318 and a 4,096-token context. The native pipeline uses a 192- or 384-token initial output budget and reserves 512 tokens for recovery. The capture binds the main and recovery prompts to the base revision.

## Reproduce the report

Run from the repository root. The renderer uses the saved capture and review without model inference.

```sh
python3 eval/held_out_report.py > /tmp/insightforge-held-out-tables.md
sed -n '/^<!-- BEGIN GENERATED BENCHMARK TABLES -->$/,/^<!-- END GENERATED BENCHMARK TABLES -->$/p' docs/benchmark.md \
  | diff - /tmp/insightforge-held-out-tables.md
```

For a separately authorized reproduction on these same fixtures, use the backend Python environment, the model digests in the capture, the pinned reranker snapshot in the local Hugging Face cache, and native Ollama on `127.0.0.1:11434`. From the root of a clean checkout containing this runner and the recorded application revision, run the development preflight before opening a new results file for an evaluation. Use a new holdout when changing the pipeline based on this report.

```sh
python eval/held_out.py --preflight
python eval/held_out.py --output /tmp/insightforge-holdout-reproduction.jsonl
```
