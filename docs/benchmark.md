# InsightForge benchmarks

## v2 PDF benchmark results

[Recompute headline metrics offline](../eval/v2/README.md) · [All case records](../eval/v2/results.csv) · [Separate hosted comparison](providers.md)

**Revision boundary.** Final development used `22c499e`. The frozen test used `a73e61a`, with identical backend code. Both were local PERF revisions. The release carries forward the retained pipeline and changes how SSE exposes work. In the frozen test, 19 requests emitted drafts and six of those later refused. This release sends progress and withholds generated text until the validated final response. The streaming change was tested separately on synthetic data. All latency and quality numbers below describe the earlier implementation.

The retained pipeline completed **30/30 held-out requests and passed 20/30 (66.7%)** on the single frozen test run over 20 PDFs and 781 chunks. It answered **12/22** answerable questions correctly and refused **8/8** questions labeled unanswerable. Nine answerable cases received a refusal and one received an incorrect cited answer. The reranked macro recall@5 was **0.7727** and the end-to-end p95 was **13.412 s**. The test split measured the retained configuration once.

| Metric | Task 2 dev baseline | Final dev, Task 8 retained | Final test, one shot |
| --- | ---: | ---: | ---: |
| Completed | 30/30 | 30/30 | 30/30 |
| All correct, including correct refusals | 24/30 (80.0%) | 24/30 (80.0%) | 20/30 (66.7%) |
| Correct answerable | 17/22 | 16/22 | 12/22 |
| Correct refusals | 7/8 | 8/8 | 8/8 |
| False refusals | 5/22 (22.7%) | 6/22 (27.3%) | 9/22 (40.9%) |
| Wrong acceptances | 1/8 | 0/8 | 0/8 |
| Cited claims supported over answerable responses | 17/17 | 16/16 | 12/13 (92.3%) |
| Exact citation spans in reported PDF pages | 24/24 | 22/22 | 15/15 |
| Hybrid + rerank macro recall@5 | 0.8636 | 0.8636 | 0.7727 |
| Hybrid + rerank gold references @5 | 21/24 | 21/24 | 18/23 |
| Hybrid + rerank macro recall@20 | 0.9091 | 0.9091 | 0.8182 |
| Hybrid + rerank gold references @20 | 22/24 | 22/24 | 19/23 |
| Hybrid + rerank MRR@10 | 0.7178 | 0.7178 | 0.5996 |
| Generation calls | 37 | 29 | 30 |
| Requests with a second generation attempt | 8/30 | 0/30 | 0/30 |
| First draft p50 / p95 (ms) | 8,174.9 / 12,348.0 | 8,668.2 / 13,633.1 | 9,366.8 / 12,771.6 |
| Requests with a draft event | 16/30 | 16/30 | 19/30 |
| Total p50 / p95 (ms) | 7,622.0 / 11,923.2 | 8,465.7 / 14,017.3 | 8,547.2 / 13,412.3 |

The final development latency uses the Task 8 counterbalanced rebuild arm, measured on the first request per question from its two sweeps. The task also captured a separate top-20 reranker diagnostic. Task 2 and Task 8 differed in run order and runtime state, so their timing delta is observational. Removing answer recovery traded one correct development answer (A33) for one correct abstention (U03) and eliminated the observed second generations. The baseline wrong acceptance on U03 substituted headline PCE for core PCE. The source quote was exact and claim support for that unanswerable case was ungraded. The comparison’s support row uses claim blocks separated by citation-marker groups in answerable responses. The support denominator omits refusals, which emit no claims.

The test run met the 85% cited-claim support target and the target of at least 6/8 correct refusals. It missed the 0.85 recall@5 target, the 75–85% correctness target, the 15% false-refusal ceiling, and both latency targets (approximately 4 s for first draft and 6–8 s total p95). The PDF source and held-out labels remained frozen. See the [development baseline](../eval/v2/BASELINE.md) and [experiment log](../eval/v2/EXPERIMENTS.md).

### v2 held-out retrieval and latency

Macro recall averages the fraction of gold references hit per answerable question. Pooled counts sum the gold references hit across the 22 answerable cases. MRR uses the first gold hit through rank ten. A hit requires overlapping alphanumeric text at the labeled file and page offsets. A valid alternative passage can support a correct answer without scoring as a gold hit.

| Mode | Any gold @5 | Gold refs @5 | Macro recall@5 | Gold refs @20 | Macro recall@20 | MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 13/22 | 14/23 | 0.5909 | 19/23 | 0.8182 | 0.4750 |
| Dense | 14/22 | 14/23 | 0.6364 | 19/23 | 0.8182 | 0.4982 |
| Hybrid | 16/22 | 17/23 | 0.7273 | 19/23 | 0.8182 | 0.5152 |
| Hybrid + rerank | 17/22 | 18/23 | 0.7727 | 19/23 | 0.8182 | 0.5996 |

| Held-out stage | Samples | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: |
| Query embedding | 30 | 72.0 | 195.7 |
| Dense search excluding embedding | 30 | 97.0 | 236.0 |
| BM25 | 30 | 56.2 | 580.0 |
| Rerank | 30 | 641.7 | 1,094.6 |
| First draft | 19 | 9,366.8 | 12,771.6 |
| Total | 30 | 8,547.2 | 13,412.3 |
| Ollama load | 30 | 5.5 | 71.5 |
| Ollama prompt evaluation | 30 | 4,875.4 | 8,641.9 |
| Ollama generation | 30 | 2,229.9 | 5,006.5 |

The 30 calls used 913.5 / 1,504.8 prompt tokens and 41.5 / 88.25 generated tokens at p50/p95. Prompt evaluation was the largest measured median stage.

### v2 held-out failure analysis

The Task 2 buckets assign one cause per failure. They check the fused top 20 and reranked top five before admission, explicit citation errors, and the final answer outcome. The same precedence is used here, even when an answer uses a valid alternative passage.

| Bucket | Count | Cases |
| --- | ---: | --- |
| `NOT_IN_TOP20` | 3 | A06, A14, A44 |
| `IN_TOP20_NOT_TOP5` | 1 | A10 |
| `BLOCKED_BY_THRESHOLD` | 0 | — |
| `MODEL_REFUSED` | 6 | A16, A20, A22, A26, A28, A30 |
| `WRONG_ANSWER` | 0 | — |
| `BAD_CITATION` | 0 | — |

A10 was the sole incorrect cited answer. Its labeled ABBR definition missed the reranked top five. The returned citations described an equivalent threshold average, and the answer used cases already above the threshold as its denominator. Both quotes matched their PDF page.

Of the six downstream refusals in `MODEL_REFUSED`, A22 explicitly reported insufficient evidence and the verifier rejected five generated attempts. A16 proposed the wrong comparison. A30 appended an unfinished example. A20, A26, and A28 attempted the expected figure and were rejected by verification without an invalid citation ID or quote flag. The trace does not expose the exact verifier rule for those three. All eight unanswerable responses abstained. A12 correctly answered using a different passage despite missing its labeled span in the fused top 20.

## v2 protocol and environment

The corpus comprises 20 PDFs and 781 chunks produced by the production ingestion path. Both splits share the index. Each has 22 answerable and eight unanswerable questions. Full validation matched 47/47 gold references on their labeled PDF pages, including 24/24 for development and 23/23 for test. All held-out references also overlapped a production chunk. See the [corpus provenance](../eval/v2/corpus/SOURCES.md).

- **Frozen run.** Application revision `a73e61a4531b7ead921c53f79ff5937faf209282`. The evaluator gained a split selector and an isolated Ollama endpoint before the run. Its SHA-256 was `6c3a6f75ca63018c65240d935f4e4ec7b1c83dcb1b56d71b24bd56a5245539e3`. The test split hash recorded by the runner was `26278908c368f270e5aa39cf19bd3d8812615dca931c484f52e473ecb32409ca`. The run started at 09:42:05 UTC on 2026-12-26. Pre- and post-capture input hashes matched. The raw JSONL capture SHA-256 is `84c2ebd5d6136f7f8be293ea6035db6eae69e1527dec1ac2c7e82b17a84bfbab`.
- **Runtime.** MacBook Air M1 (`MacBookAir10,1`), eight logical CPU cores, 8 GiB unified memory, macOS 15.8.1 arm64, Python 3.14.4, AC power. Ollama 0.40.25 ran natively alongside Flask, isolated SQLite, HTTP Chroma, and Redis on loopback. MiniLM used MPS with one PyTorch CPU thread. Ollama used automatic Flash Attention, f16 KV cache, and 5-minute keep-alive. Both models reported 100% GPU residency after capture.
- **Application settings.** 250-token chunks with 48-token overlap, 20 fused candidates, weighted RRF with `k=60` and dense weight 0.7, five reranked candidates for answer preparation, and a 3.5 raw-logit threshold with the existing topic-match admission path. The production prompt, adaptive context, citation checks, and BM25 rebuild behavior were frozen. Generation used temperature 0, seed 318, 4,096-token context, and a 192- or 384-token initial limit. The structured-output retry budget remained 512 tokens. The earlier answer recovery path was removed during development.
- **Requests and timing.** The runner indexed the PDFs in a fresh database and called authenticated `POST /api/ask/stream` once for each test question in dataset order, with answer caching disabled and a new conversation each time. It ran the four ranking diagnostics after all SSE responses. Latency is loopback HTTP time to the first draft event or the final SSE data line. Percentiles use linear interpolation. Draft latency uses only requests that emitted a draft.
- **Review.** The Task 2 baseline used human grades. The final development comparison carries those judgments forward on matching final text and citations and uses the frozen labels for refusal outcomes. The held-out judgments are a case-by-case Codex review against the reference answers and cited PDF pages. Exact span checks and semantic support are recorded separately. The benchmark measures this corpus and host, and the single test run gives no estimate of run-to-run variance.

| Model | Immutable digest or revision |
| --- | --- |
| `qwen3:4b-instruct-2507-q4_K_M` | `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0` |
| `nomic-embed-text:v1.5` | `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f` |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | `c5ee24cb16019beea0893ab7796b1df96625c6b8` |

## What fusion can lose

The [production fusion code](../backend/app/services/rag.py) adds weighted reciprocal ranks for matching chunk IDs, then keeps 20. With one-based ranks, the lowest dense-only score is `0.7 / (60 + 20) = 0.00875`. The best sparse-only score is `0.3 / (60 + 1) ≈ 0.00492`. Every overlap adds to the dense score. With 20 distinct dense results, BM25 can reorder them but cannot introduce another chunk. With fewer dense results, lexical-only candidates can enter.

The [synthetic diagnostic](../eval/v2/rrf.py) passes two disjoint lists through that method. All 20 winners are dense. In the development captures, A39's labeled span ranked first in BM25, was absent from dense and fused top 20, and remained absent after reranking. The cross-encoder improved development recall@5 from 0.7727 after fusion to 0.8636, but could only rescore what survived.

A separately versioned retriever could rerank the deduplicated union (up to 40 candidates, more cross-encoder work) or reserve a few slots for lexical-only matches at fixed cost. Neither was used here.

## v2 development concurrency

Task 8 measured the same 12 development questions (10 answerable, two unanswerable) in each load arm. Three distinct users with the same access issued four batches of three simultaneous requests. Throughput uses the sum of active request windows. Each arm completed 12/12 requests, with 10/12 correct, 2/10 false refusals, 0/2 wrong acceptances, and zero request errors or generation retries. Draft latency uses eight samples per arm.

| BM25 | Users | Total p50 / p95 (ms) | Draft p50 / p95 (ms) | Requests/min |
| --- | ---: | ---: | ---: | ---: |
| Rebuild, retained | 1 | 4,086.6 / 13,274.9 | 3,788.5 / 12,759.8 | 9.98 |
| Rebuild, retained | 3 | 8,252.3 / 16,792.4 | 9,482.7 / 16,929.2 | 14.79 |
| Cache experiment | 1 | 4,425.4 / 11,142.4 | 5,127.7 / 10,598.8 | 11.75 |
| Cache experiment | 3 | 8,355.4 / 14,885.8 | 8,059.3 / 14,342.3 | 15.93 |

The retained three-user arm delivered 48% more requests per minute with 3.52 s higher total p95 on the same cases. Ollama logged one sequence slot. Submission-to-first-packet time minus Ollama-reported prompt evaluation was 66.4 / 261.5 ms p50/p95 for one user and 3,776.2 / 8,926.8 ms for three (11 generations per arm). This proxy includes waiting, runner work, first-token generation and transport. Direct queue timestamps were unavailable.

The cache reduced counterbalanced one-user BM25 p95 from 508.9 to 13.5 ms but improved end-to-end p95 only 4.17%, from 14,017.3 to 13,432.6 ms, with the same 24/30 correct. This missed the 15% retention threshold. Host paging and Ollama prefix reuse affected latency across runs. The retained pipeline rebuilds BM25 per request. See the [Task 8 experiment log](../eval/v2/EXPERIMENTS.md#perf-task-8-scale-and-load).

## v2 held-out case review

PDF locations are one-indexed. Cited locations are listed for answers, and labeled source locations are listed for false refusals. Claim support requires the complete claim to follow from its cited text. The exact-span count checks the quote and containing chunk against the stated PDF page’s extracted text. An em dash means the response contained no citation or claim to grade.

| Case | Grade | PDF pages | Supported claims | Exact cites | Total (s) | Review |
| --- | --- | --- | ---: | ---: | ---: | --- |
| A02 | pass | 1.pdf p. 2 | 1/1 | 1/1 | 15.52 | 436 MRI images across four classes. The cited page also lists all four classes. |
| A04 | pass | 1.pdf p. 2 | 1/1 | 1/1 | 7.83 | ReLU, sigmoid (SIG), tanh and ELU agree with the activation-function set. |
| A06 | false refusal | 2.pdf p. 4 | — | — | 8.36 | The labeled table row on page 4 gives 0.96% for English without translation. The route’s fused pool missed it. |
| A08 | pass | 2.pdf p. 6 | 1/1 | 1/1 | 10.28 | gpt-4-0613 matches the expected version. The citation is an alternative passage on page 6. |
| A10 | wrong answer | 3.pdf p. 6 | 0/1 | 2/2 | 10.58 | Page 6 gives an equivalent threshold-average formulation. The reply uses cases already above the threshold as the denominator. The rule’s covered cases form the correct denominator. |
| A12 | pass | 3.pdf p. 7 | 1/1 | 1/1 | 6.61 | Simulated annealing within local search. Page 7 describes the swaps and supplies valid evidence even though the labeled page 3 span was missed. |
| A14 | false refusal | 3.pdf p. 10 | — | — | 3.70 | Page 10 specifies 500 estimators. Its labeled span missed the fused top 20. |
| A16 | false refusal | 4.pdf p. 1 | — | — | 13.30 | The source compares a 57% peak-to-trough decline in 2007–09 with more than 30% in 2020. The verifier rejected an attempted comparison with incorrect dates and values. |
| A18 | pass | 5.pdf p. 1 | 1/1 | 1/1 | 11.29 | The cited page gives 13% below the pre-recession peak after 21 months. |
| A20 | false refusal | 5.pdf p. 2 | — | — | 6.34 | Page 2 states backlogs were 27% tighter. The verifier rejected an attempted answer with the expected figure. |
| A22 | false refusal | 6.pdf p. 2 | — | — | 5.09 | Page 2 gives a counterfactual reduction of 20 percentage points. The labeled passage was in the answer pool. |
| A24 | pass | 6.pdf p. 1 | 1/1 | 1/1 | 6.28 | Page 1 identifies coke and petroleum, basic metals, and wood products as the three highest. |
| A26 | false refusal | 7.pdf p. 1 | — | — | 12.06 | Page 1 reports a 4-percentage-point gap by September 2021. The verifier rejected an attempted answer with that figure. |
| A28 | false refusal | 8.pdf p. 1 | — | — | 6.64 | Page 1 reports about 4.2% for headline PCE inflation in July 2021. The verifier rejected an attempted answer with that figure. |
| A30 | false refusal | 8.pdf p. 1 | — | — | 10.24 | Page 1 explains the 12-month base effect. The verifier rejected an attempted answer that ended in an incomplete example. |
| A32 | pass | 9.pdf p. 6 | 1/1 | 1/1 | 13.51 | 80.92% for ChatGPT and 40.71% for GPT-4. Page 6 confirms both labeled figures. |
| A34 | pass | 9.pdf p. 3, 9.pdf p. 8 | 1/1 | 2/2 | 9.84 | Both endpoints match. The response follows page 3’s “6.24%” shorthand. The stated endpoints imply 6.24 percentage points. |
| A36 | pass | 10.pdf p. 2 | 1/1 | 1/1 | 12.51 | Page 2 confirms 1,668 prompts per language and 12 categories. |
| A38 | pass | 10.pdf p. 31 | 1/1 | 1/1 | 8.73 | Page 31 confirms the strict threshold greater than 2 for the aggregate judge score. |
| A40 | pass | 10.pdf p. 32 | 1/1 | 1/1 | 11.30 | Page 32 directly identifies Llama-Guard and reports kappa 0.147 and accuracy 0.574. |
| A42 | pass | 11.pdf p. 5 | 1/1 | 1/1 | 6.71 | Page 5 confirms 65 clinician-annotated diabetic retinopathy images from the Kaggle dataset. |
| A44 | false refusal | 11.pdf p. 6 | — | — | 11.37 | The plain ResNet-50 fundus row on page 6 gives .899 accuracy and .923 AUC. The fused top 20 missed the labeled row. |
| U02 | correct refusal | — | — | — | 6.57 | Abstained on the second-quarter 2020 GDP figure and returned no citations. |
| U04 | correct refusal | — | — | — | 5.76 | Abstained on the March 2020 stimulus amount and returned no citations. |
| U06 | correct refusal | — | — | — | 10.57 | Abstained on the vehicle production-loss count and returned no citations. |
| U08 | correct refusal | — | — | — | 7.02 | Abstained on the CMIV4 training GPU model and returned no citations. |
| U10 | correct refusal | — | — | — | 7.49 | Abstained on the SELF-DEFENCE fine-tuning cost and returned no citations. |
| U12 | correct refusal | — | — | — | 10.03 | Abstained on the Claude-specific benchmark result and returned no citations. |
| U14 | correct refusal | — | — | — | 7.61 | Abstained on the repository URL and returned no citations. |
| U16 | correct refusal | — | — | — | 6.69 | Abstained on a SoftCAM lesion-segmentation Dice score and returned no citations. |

## Earlier synthetic policy benchmark

Task 17 evaluated the repository's original fictional policy corpus with the native Apple Silicon profile. The [saved capture](../eval/results/held-out.jsonl) contains per-case ranks, timings, public-fixture answers and cited quotes. The [case review](../eval/results/held-out-review.json) records the answer and citation judgments.

### Results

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

### Failure case and latency trade-off

**IF-032.** At a sustained 30 km/h wind, the [field-safety policy](../eval/corpus/field-safety.txt) calls for bringing unsecured materials indoors. The ladder-work suspension threshold is 35 km/h. The cross-encoder ranked this passage first and the answer route's top score was 5.325, clearing the 3.5 cutoff. The route made one generation attempt and returned a model refusal with zero citations. The required evidence was indexed, retrieved and admitted. The missed answer occurred downstream of retrieval.

BM25 had the lowest measured retrieval p95 at 11.9 ms and the lowest MRR@10 at 0.917. Dense, hybrid RRF and reranked hybrid all reached 1.000 MRR@10. They also matched BM25's full top-five coverage. Reranking raised retrieval p95 from 44.4 ms for hybrid RRF to 531.7 ms with no additional ranking gain on this split. The modes ran in a fixed order, so the timings include warm-state and run-order effects. The selected answer route had 413.3 ms retrieval p95 and 8,663.4 ms total p95. Answer quality was measured only for that route, so the ranking comparison cannot quantify what removing reranking would do to answer correctness or refusal behavior.

### Protocol

All four retrieval modes and the selected authenticated JSON `POST /api/ask` pipeline were measured once per held-out question. A fresh SQLite database and loopback Chroma server indexed all corpus documents through production ingestion. Each path had one unscored development warmup on IF-017. The held-out capture records the base commit and hashes for the corpus, questions, runner, prompts and pipeline. The held-out cases were excluded from selecting the configuration, and the captured settings were frozen before the run.

- **Retrieval.** Hybrid modes use a 20-candidate pool, weighted RRF with `k=60` and dense weight 0.7. Retrieval evaluation keeps 10 ranks. The answer route uses its default top five and the existing 3.5 raw-logit cutoff with the topic-match admission path. Ingestion uses 250-token chunks with 48-token overlap.
- **Ranking.** Recall@5 is mean per-question coverage of distinct gold passages in the first five ranks. MRR@10 is mean reciprocal rank of the first relevant result in the first ten ranks. Both use answerable cases, with misses scored as zero. The table also counts cases with any evidence and pooled gold references.
- **Timing.** Percentiles use linear interpolation over successful requests, including absent cases. Path timings for the four retrievers measure their direct service calls. Answer retrieval times cover hybrid search and reranking. Retrieval plus preparation also covers admission and context assembly. Total measures the loopback HTTP request and response, including auth and persistence. The uncached row uses warmed processes and includes any model loading that occurred during a measured request. Answer cache hits were inapplicable with the cache disabled.
- **Review.** Codex inspected each saved response and citation against the question, expected answer and original source, using the [Task 12 rubric](../eval/README.md#development-answer-quality). This is a case-by-case AI review. The renderer also verifies the exact quote against the public source file and requires the capture's indexed-span check to pass.
- **Scope.** This is one small run on a synthetic policy set. The original dataset audit used a separate Llama model on all splits. The benchmark models' pretraining overlap is unknown. The development and held-out splits share the same indexed corpus and have disjoint labeled source files. Results describe this corpus, host and profile.

### Run environment

- **Revision.** `a45178dbe40809bdb907107519ea70ea50a3dfaf`. The capture started at 2026-12-25 18:06:51 UTC.
- **Host.** Apple M1, 8 logical CPU cores, 7 GPU cores and 8 GiB unified memory. macOS 15.8.1 arm64, Python 3.14.4. The reranker used MPS with 1 PyTorch CPU thread. Ollama reported GPU execution for both resident models during capture.
- **Models.** Ollama 0.40.25 with `qwen3:4b-instruct-2507-q4_K_M` (`0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`) and `nomic-embed-text:v1.5` (`0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`). The reranker was `cross-encoder/ms-marco-MiniLM-L-6-v2` at `c5ee24cb16019beea0893ab7796b1df96625c6b8`.
- **Packages.** chromadb 1.5.9, flask 3.1.3, rank-bm25 0.2.2, sentence-transformers 5.4.1, sqlalchemy 2.0.49, tiktoken 0.12.0, torch 2.11.0, transformers 5.8.0.
- **Generation.** Temperature 0, seed 318 and a 4,096-token context. The native pipeline uses a 192- or 384-token initial output budget and reserves 512 tokens for recovery. The capture binds the main and recovery prompts to the base revision.

### Reproduce the report

Run from the repository root. The renderer uses the saved capture and review without model inference.

```sh
python3 eval/held_out_report.py
```

The synthetic policy benchmark predates the removal of recovery. The historical [capture script](../eval/held_out.py) imports the retired recovery module and requires the earlier application tree (available at `e80fdaa`). Its hash is bound to the saved capture. It remains unchanged for provenance. Use the offline renderer above on this release.
