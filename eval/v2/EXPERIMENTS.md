# Development experiments

Historical PERF notes from the private research branch. Task numbers and commit IDs identify the original measurements. All references to drafts describe the earlier SSE behavior. Raw traces and experimental variants remain private. The [public evidence](README.md) covers the retained results and the counterbalanced cache comparison.

The retention rule (Rule 5) required at least two additional correct development responses or a 15% reduction in total p95 without lost correctness.

## PERF Task 3 keyword tokenization experiments

Measured 2026-12-26 UTC on `perf/01` at the human-graded baseline commit `9b85aad38dc4fa3e8f4777653181e37bf0a6b725`. The Task 3 variants were uncommitted.

## Method

The control and the three variants ran on the same production-ingested index of 20 PDFs and 781 chunks. Each ran all 30 development questions through the real authenticated `POST /api/ask/stream` route with the answer cache off and a new conversation per request. The test split was unused. The live run reused Task 2's local Ollama models, MPS reranker, and application settings.

For each question, the four arms ran in rotating order. This distributes first-request work across arms while allowing Ollama to reuse prompt prefixes within a question. The interleaved control supplies the latency comparison. The earlier sequential Task 2 timings are shown for context. Total latency is request start to the final SSE data line. Rule 5 uses total p95. The BM25 stage is reported separately.

- Control used `text.lower().split()` on both chunks and queries.
- A used one shared tokenizer with `casefold()` and `(?:\d+\.\d+|[^\W_]+)(?:[/-](?:\d+\.\d+|[^\W_]+))*`. This keeps decimals, slash units, and compound codes intact while stripping surrounding punctuation.
- B added the stopwords `a an and are as at be by for from in is it of on or that the this to was were what when where which who will with`. It kept `no` and `not`.
- C added PyStemmer 3.0.0 English stemming for ASCII alphabetic tokens. Numeric and compound tokens bypassed stemming.

## Retrieval

Recall and MRR use Task 2's gold quote overlap and the 22 answerable development cases. The hybrid columns measure fusion before reranking.

| Arm | BM25 recall@5 | BM25 MRR@10 | Hybrid recall@5 | Hybrid MRR@10 | Reranked recall@5 | Reranked MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Task 2 baseline | 0.7727 | 0.5823 | 0.7727 | 0.6001 | 0.8636 | 0.7178 |
| Task 3 control | 0.7727 | 0.5823 | 0.7727 | 0.6001 | 0.8636 | 0.7178 |
| A | 0.8182 | 0.5958 | 0.8182 | 0.6209 | 0.8636 | 0.7178 |
| B | 0.8636 | 0.5939 | 0.8182 | 0.6095 | 0.8636 | 0.7178 |
| C | 0.8182 | 0.6603 | 0.8182 | 0.6125 | 0.8636 | 0.7178 |

BM25 recall@20 was 1.0000 in every arm. Hybrid and reranked recall@20 were 0.9091 in every arm.

## Answers, latency, and Rule 5

All four live arms reproduced the Task 2 final response text and cited evidence for each development case. The human grades therefore apply directly. Every arm had 17/22 (77.27%) correct answerable responses, 7/8 (87.50%) expected refusals, and 5/22 (22.73%) false refusals. The five false refusals were A15, A17, A27, A29, and A39. U03 remained a wrong acceptance.

| Arm | Correct | False refusals | BM25 p50 (ms) | BM25 p95 (ms) | Total p50 (ms) | Total p95 (ms) | Total p95 reduction vs. control | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Task 2 baseline | 24/30 | 5/22 | 43.9 | 445.3 | 7,622.0 | 11,923.2 | — | Historical |
| Task 3 control | 24/30 | 5/22 | 54.2 | 303.9 | 2,939.5 | 11,973.3 | — | Keep |
| A | 24/30 | 5/22 | 76.2 | 181.9 | 2,997.7 | 11,948.1 | 0.21% | Revert |
| B | 24/30 | 5/22 | 80.1 | 292.8 | 3,028.6 | 10,514.8 | 12.18% | Revert |
| C | 24/30 | 5/22 | 86.4 | 193.5 | 3,345.2 | 10,668.8 | 10.90% | Revert |

B lowered total p95 by 12.00% against A. C increased total p95 by 1.46% against B. All variants gained zero correct development answers. A lowered BM25 p95 by 40.13% against the control while lowering total p95 by 0.21%. The 15% total p95 threshold was unmet for every variant.

## Backend verification

Added four experimental test cases covering punctuation and case-folding, integers and decimals, slash units and compound codes, and negation. The first test failed against the original code because it lacked the shared tokenizer.

| Tree | Backend pytest result |
| --- | --- |
| A | 246 passed in 65.22 s |
| B | 246 passed in 64.36 s |
| C | 245 passed, 1 failed in 64.43 s |
| Restored control | 242 passed in 64.34 s |

C's failure was `test_authorized_retrieval.py::test_retrieval_filters_candidates_before_ranking`. Its exact BM25 corpus assertion expected the original terms, including `conference schedule`, and received `confer schedul`. The four tokenizer cases passed in each variant. The tokenizer tests were reverted with the experimental code, and copies remain in the experiment directory.

Ruff passed on the restored tree. MyPy reported 64 errors in 10 files on backend source identical to the baseline commit.

## PERF Task 4 document and section context

Measured 2026-12-26 UTC on `perf/01` at `ff56f78c044dfdad165d97a2cacf8fcfe1253e89`. The contextual candidate was uncommitted. The control started at 06:54:13 UTC and the candidate at 07:00:03 UTC.

The candidate prepended the document title and nearest preceding section heading to the ranking text for embedding, BM25, and reranking. PDF headings came from bookmarks aligned to page text and standalone bold blocks. The title came from document metadata or PDF typography when available, with a filename fallback. DOCX and Markdown reused their extracted section metadata. The embedding prefix remained `search_document: `. A separate index fingerprint forced a fresh ingestion with the contextual vectors.

Both arms used isolated SQLite and HTTP Chroma indexes with the same 20 PDFs and 781 chunks. Each replayed the same 30 dev cases through the real authenticated streaming route, in the same order, with the same models and settings and the answer cache off. The test split was unused. Candidate verification matched all 781 saved passages, page and paragraph locations, token counts, and character offsets against control ingestion. Of those chunks, 685 received a heading. All ranking passages fit within the model input budget without clipping their source passage.

### Retrieval

Macro gold-quote recall and MRR use the same definitions as Task 2.

| Retrieval mode | Control recall@5 | Context recall@5 | Control recall@20 | Context recall@20 | Control MRR@10 | Context MRR@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.7727 | 0.7727 | 1.0000 | 1.0000 | 0.5823 | 0.5456 |
| Dense | 0.8182 | 0.8182 | 0.9091 | 0.9545 | 0.5909 | 0.5652 |
| Hybrid | 0.7727 | 0.8182 | 0.9091 | 0.9545 | 0.6001 | 0.6133 |
| Hybrid + rerank | 0.8636 | 0.8636 | 0.9091 | 0.9545 | 0.7178 | 0.6750 |

### Answers, latency, and Rule 5

| Arm | Verified correct or possible range | Correct answerable or possible range | Unanswerable refused | False refusals | Total p50 (ms) | Total p95 (ms) | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Control | 24/30 | 17/22 | 7/8 | 5/22 | 8,236.7 | 12,801.8 | Keep |
| Context | 16–22/30 | 9–15/22 | 7/8 | 7/22 | 7,023.2 | 10,948.8 | Revert |

Correctness carries forward the Task 2 human grades for matching final answers and cited evidence. Six changed cited responses remain ungraded (A05, A11, A23, A33, A35, A43). They bound the result to 16–22 correct. The context caused two new false refusals (A13 and A31). U03 remained a wrong acceptance. Even if all six changed responses pass, the candidate loses two correct dev cases. Total p95 fell by 14.47%, so neither Rule 5 condition was met.

| Stage | Control p50 (ms) | Control p95 (ms) | Context p50 (ms) | Context p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Query embedding | 60.4 | 86.9 | 54.4 | 84.5 |
| Dense excluding embedding | 80.7 | 123.0 | 38.9 | 106.4 |
| BM25 | 48.0 | 54.8 | 57.7 | 242.8 |
| Rerank | 501.9 | 723.2 | 460.5 | 727.1 |
| First draft event | 8,503.8 | 13,037.0 | 5,601.7 | 10,092.0 |
| Total | 8,236.7 | 12,801.8 | 7,023.2 | 10,948.8 |

These are sequential single-run timings. Ollama reported a first-question model load of 3,465.0 ms for control and 11.7 ms for context. The latency comparison includes that warm-state difference. The accuracy upper bound independently requires reversion.

### Backend verification

The contextual tree passed all 245 backend tests in 65.72 s, including three new tests for title and heading selection with exact PDF ranges, embedding input limits, and contextual ranking within authorized scope. After restoring the control, all 242 backend tests passed in 64.54 s. Ruff passed in both trees. MyPy reported the baseline's 64 errors on the restored tree and one additional missing `metadata` annotation in the discarded candidate.

## PERF Task 5 reranker depth and refusal threshold

Measured 2026-12-26 at 07:12:59 UTC on `perf/01` at `3fd82131c91ecc416d9208663483e32177c9491f`. Three arms each ran the same 30 dev questions through the authenticated streaming route with the answer cache off, using one isolated SQLite and HTTP Chroma index of 20 PDFs and 781 chunks. Models, evidence checks, and retrieval settings matched Task 2. The test split was unused.

The 10-candidate arm reranked the first 10 of the same 20 fused candidates and still selected from up to five reranked passages. The no-reranker arm used hybrid ranks for retrieval metrics and the existing fail-closed admission path for answers. Chunk size stayed at 250 tokens. Task 2 recorded one `NOT_IN_TOP20` failure, and each of the two dev cases with multiple gold quotes had a single top-20 chunk overlap all its quotes.

### Reranking depth at minimum logit 3.5

| Arm | Macro recall@5 | MRR@10 | Correct of 30 | Correct answerable of 22 | Correct refusals of 8 | False refusals of 22 | Wrong acceptances of 8 | Rule 5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Rerank 20 (control) | 0.8636 | 0.7178 | 24 | 17 | 7 | 5 | 1 | Keep |
| Rerank 10 | 0.8182 | 0.7009 | 20–23 | 13–16 | 7 | 6 | 1 | Reject |
| No rerank (fail closed) | 0.7727 | 0.6001 | 8 | 0 | 8 | 22 | 0 | Reject |

| Arm | Rerank p50 (ms) | Rerank p95 (ms) | Total p50 (ms) | Total p95 (ms) | Total p95 reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rerank 20 (control) | 530.4 | 1,043.7 | 7,634.7 | 13,844.5 | — |
| Rerank 10 | 544.4 | 745.5 | 4,515.6 | 11,449.5 | 17.30% |
| No rerank (fail closed) | 0.0 | 0.0 | 236.3 | 337.8 | 97.56% |

Task 2 human grades carry forward for final answers with matching cited evidence. The 10-candidate arm introduced a false refusal on A33. Three changed cited responses (A03, A35, A43) remain ungraded. Even if all three pass, the arm loses one correct answer, so its 17.30% p95 reduction fails Rule 5's accuracy condition. With no reranker, every request refused without generation and 16 fewer questions passed. Removing reranking would require a validated replacement refusal signal first.

Each question's three requests ran in rotating order within a single replay. Ollama could reuse prompt prefixes between arms. On the first question, model load took 3,361.0 ms for the control and 37.3 ms for the 10-candidate arm. The latency measurements include these effects.

### Threshold sweep

Replayed the production admission predicate on the measured top logits and topic-overlap decisions at each reranking depth. All 13 cutoffs had the same result as 3.5. At each depth, 29 questions took the topic-overlap path and U01 was below the lowest cutoff with no topic overlap. The entire sweep admitted the same questions, so there were no new generation requests or timing gains to attribute to the threshold. U03 remained the sole wrong acceptance in both reranked arms.

| Minimum logit | False refusals, rerank 20 | Wrong acceptances, rerank 20 | False refusals, rerank 10 | Wrong acceptances, rerank 10 |
| ---: | ---: | ---: | ---: | ---: |
| 0.0 | 5 | 1 | 6 | 1 |
| 0.5 | 5 | 1 | 6 | 1 |
| 1.0 | 5 | 1 | 6 | 1 |
| 1.5 | 5 | 1 | 6 | 1 |
| 2.0 | 5 | 1 | 6 | 1 |
| 2.5 | 5 | 1 | 6 | 1 |
| 3.0 | 5 | 1 | 6 | 1 |
| 3.5 | 5 | 1 | 6 | 1 |
| 4.0 | 5 | 1 | 6 | 1 |
| 4.5 | 5 | 1 | 6 | 1 |
| 5.0 | 5 | 1 | 6 | 1 |
| 5.5 | 5 | 1 | 6 | 1 |
| 6.0 | 5 | 1 | 6 | 1 |

### Backend verification

All 242 backend tests passed in 64.87 s against isolated Redis. Ruff passed. MyPy reproduced the same 64 errors in 10 files as the restored Task 4 control. Task 5 changed only this log.

## PERF Task 6 answer failures

Measured 2026-12-26 at 07:27:36 UTC on `perf/01` at `f14690eb034d6834ab7832765e7f30c21ffc1284`. Each arm ran the same 30 dev questions through the authenticated streaming route with the answer cache off. All 240 requests shared one isolated SQLite and HTTP Chroma index of 20 PDFs and 781 chunks. Models and retrieval settings matched Task 2. The test split was unused.

Task 2 attributed four failures to model refusals (A15, A17, A27, A29), one to a missing top-20 hit (A39), and one to a wrong acceptance (U03). Each arm changed one part of generation relative to the control. Reranker order first kept the existing evidence IDs and sent passages in the order assigned by retrieval. The scenario and numeric/date instructions were separate prompt changes. Fixed chunk counts used the specified number of deduplicated reranked chunks after the unchanged admission gate. Recovery off skipped the specialized evidence-selection path while preserving the ordinary retry for incomplete output.

All arms had identical measured retrieval and admission. Hybrid plus reranker macro recall@5 was **0.8636** and MRR@10 was **0.7178** before and after. The control packed 2, 3, 4, or 5 chunks on 12, 3, 1, and 13 admitted requests, respectively. Each fixed-count arm packed its specified number of chunks for all 29 admitted requests.

| Arm | Correct of 30 | False refusals of 22 | Wrong acceptances of 8 | Requests with second attempt | Total p50 (ms) | Total p95 (ms) | p95 change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Adaptive chunks, recovery on | 24 | 5 | 1 | 8 | 3,046.6 | 10,689.6 | — |
| Reranker order first | 21–24 | 5 | 1 | 7 | 4,462.5 | 12,814.4 | +19.88% |
| Apply the stated rule to the scenario | 19–24 | 5 | 1 | 9 | 9,957.9 | 22,985.3 | +115.02% |
| Send 3 chunks | 14–23 | 5 | 2 | 7 | 5,650.5 | 9,877.6 | -7.60% |
| Send 4 chunks | 12–21 | 7 | 2 | 9 | 5,698.0 | 11,386.8 | +6.52% |
| Send 5 chunks | 17–22 | 6 | 2 | 9 | 6,197.2 | 12,080.0 | +13.01% |
| Require cited numbers and dates in the prompt | 18–24 | 5 | 1 | 10 | 9,335.4 | 23,075.6 | +115.87% |
| Recovery off | 24 | 6 | 0 | 0 | 4,250.9 | 13,146.2 | +22.98% |

Correctness ranges reuse Task 2 human grades for matching answers and cited evidence. Changed cited responses on answerable questions remain ungraded. Refusals and wrong acceptances are counted from the observed outcomes and frozen labels. None of the four Task 2 model refusals produced a cited answer in any arm.

**Rule 5 reverts all six prompt and chunk changes.** Reranker order, the scenario instruction, and the numeric/date instruction could at best tie the 24/30 control and each raised measured p95. The 3-chunk arm cut p95 by 7.60% and could at best pass 23/30. The 4- and 5-chunk arms lost at least three and two passes, respectively, even if all changed cited answers pass human review. All fixed-count arms introduced a wrong acceptance on U13. The numeric/date instruction still accepted U03 because the cited passage contained the number for a different measure.

The initial run rotated the order of the eight arms by question. Ollama could reuse prompt prefixes across arms, so differing system prompts and neighbors affected timings. Treat these latency values as measurements of this replay.

### Recovery retention check

At 08:08:16 UTC, a follow-up replay alternated recovery on and off across the same 30 dev questions, with each arm going first on 15 questions. It used a fresh isolated index with the same 20 PDFs and 781 chunks. Recall@5 and MRR@10 reproduced 0.8636 and 0.7178.

| Arm | Correct of 30 | False refusals of 22 | Wrong acceptances of 8 | Requests with second attempt | Total p50 (ms) | Total p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Recovery on | 24 | 5 | 1 | 8 | 4,451.5 | 12,730.3 |
| Recovery off | 24 | 6 | 0 | 0 | 5,127.8 | 11,238.3 |

Recovery answered A33 correctly and incorrectly answered U03. Turning it off traded one correct answerable response for one correct abstention. It cut p95 by 11.72% in the alternating replay and increased p50 by 15.19%. The p95 direction flipped from the eight-arm replay.

**Remove recovery under Task 6's retention rule.** Recovery earned zero net additional passes, failed to demonstrate a p95 reduction in the alternating replay, and introduced a wrong acceptance. Neither arm demonstrated the 15% p95 improvement required for a speed-based decision. The production change removes the recovery selection code and changes the answer-cache key internally so prior answers generated through recovery cannot be served from that cache. Structured-output retries and scope and citation checks still apply.

### Backend verification

The control and six prompt or chunk variants each passed all 242 backend tests against isolated Redis. The recovery-off trial with the original suite passed 239 tests and failed the three assertions that expected a recovery call or result. The final suite verified the single-call refusal contract and passed all 237 tests in 64.76 s after removing five tests specific to the deleted recovery implementation. Ruff passed. MyPy reported 63 existing errors in 9 files. Comparing diagnostics with the control, the only difference was the removal of one error in the deleted module.

## PERF Task 7 generation latency

Started 2026-12-26 at 08:26:02 UTC from `f3c8fcf72a0007527f491eeb09b6e09fee2f5200`, the Task 6 removal commit. The native Apple M1 host has 8 GiB RAM. Each full arm used the same 30 development questions, ingested 20 PDFs into 781 chunks, and called the authenticated SSE route with the answer cache off and a fresh conversation per request. The test split stayed unused. The control used Ollama 0.40.25, Qwen3 4B, Nomic Embed Text v1.5, and the existing MPS reranker. It captured the machine drawing battery power at startup.

The local `ollama ps` was initially empty. With both control models resident, it showed **100% GPU** for Qwen at 3.2 GB and Nomic at 323 MB. The benchmark samples system-wide free memory and swap around each arm with `memory_pressure -Q`, `sysctl vm.swapusage`, and `vm_stat`. In the control, system-wide free memory fell from 58% before the first query to 14% at the warm preload sample. Swap used was 2,853 MiB before the arm, 3,902 MiB at that warm sample, and 8,045 MiB after the warm sweep. These are host-wide measurements. Model eviction and substantial paging made host conditions relevant to the timing comparisons.

The harness uses an isolated Ollama server and leaves the existing local server configuration alone. Ollama's runner log says the default automatic mode already enabled Flash Attention on this host. The forced setting and quantized cache profiles follow the server configuration described in the [Ollama FAQ](https://docs.ollama.com/faq#how-do-i-enable-flash-attention).

### Cold and preloaded startup

After an asynchronous unload outlasted the harness's first residency check, the harness waited for both models to disappear from `/api/ps` before each cold or preloaded sample. The resumed run started at 08:32:52 UTC, also on battery. It rebuilt the same corpus and matched the original control's model digests, dev hash, and retrieval settings. The six-question startup cohort used A01, A03, A07, A15, A17, and A33. The control loaded both models on demand. The app, index, and reranker were already initialized in both arms, so this isolates model startup. The candidate preloaded the same two models before answering and set `OLLAMA_KEEP_ALIVE=30m` on the server and generator requests.

| Startup condition | Requests | Total p50 (ms) | Total p95 (ms) | First draft p50/p95 (ms, 3 samples) |
| --- | ---: | ---: | ---: | ---: |
| Cold, on demand | 6 | 11,943.9 | 16,466.3 | 14,899.1 / 15,893.4 |
| Preloaded, query only | 6 | 9,969.4 | 14,620.7 | 11,934.4 / 14,299.0 |
| Preload time plus query | 6 | 11,580.2 | 18,515.0 | — |

Preloading took 1,739.0 ms p50 and 3,894.2 ms p95. The query-only p95 fell 11.21%. Including startup work raised p95 by 12.44%. Each query arm reproduced the same 3/6 correct answers.

### Warm runtime profiles

All four arms had the same gold-hit ranks and admission outcomes in the live route. The full top-20 diagnostic after the q8 sweep also matched the Task 6 ranking capture on all 30 cases. Reranked macro recall@5 was **0.8636** and MRR@10 was **0.7178**. Correctness uses existing human grades when the answer and cited evidence match Task 2. A changed cited answer stays ungraded. Frozen answerability labels identify false refusals and wrong acceptances.

| Warm profile | Correct of 30 | False refusals of 22 | Wrong acceptances of 8 | Total p50 (ms) | Total p95 (ms) | p95 change vs. control | First draft p50/p95 (ms, 16 samples) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Default Flash Attention, f16 KV, 5m | 24 | 6 | 0 | 7,624.5 | 12,682.2 | — | 8,281.0 / 12,145.1 |
| Preload and 30m keep-alive | 24 | 6 | 0 | 7,985.2 | 12,988.3 | +2.41% | 8,584.3 / 12,498.3 |
| Explicit Flash Attention, f16 KV | 24 | 6 | 0 | 9,104.4 | 14,907.4 | +17.55% | 9,457.7 / 14,291.8 |
| Explicit Flash Attention, q8_0 KV | 23–24 | 6 | 0 | 9,125.4 | 14,941.1 | +17.81% | 9,371.7 / 14,944.6 |

The q8_0 runner used a 306 MiB Qwen KV buffer at 4,096 context tokens, down from 576 MiB with explicit Flash Attention and f16. Both models showed 100% GPU in every profile. Warm-sweep swapouts fell from 791,209 to 342,212 host-wide pages between the explicit f16 and q8_0 arms. Swap used after those runs was 7,870 and 5,898 MiB, respectively. These sequential samples were taken under variable host memory pressure. The runner's KV allocation is the direct memory comparison. The q8_0 arm had one changed cited answer, A23, and its warm p95 increased 0.23% versus forced Flash Attention with f16.

**Rule 5 reverts all three runtime changes.** No arm demonstrated two additional correct answers, and no profile reduced warm total p95 versus the matched development control. The preloaded startup cohort also missed the 15% speed gate.

The warm control spent 5,017.1 ms p50 and 8,892.9 ms p95 in prompt evaluation versus 1,882.3 and 3,804.6 ms decoding. The sum of measured retrieval stages was 611.2 ms p50 and 856.0 ms p95. All 29 generations ended at a natural stop, with 35 tokens at p50 and a maximum of 79. Prompt processing was the larger cost. The existing JSON output was already short, and the generation cap was inactive on these requests. No output format, token cap, or retry change was indicated by the control. There were zero second generations across the four warm runtime arms.

### Prompt size

The candidate capped the existing adaptive selection at three chunks after admission and before building the evidence. It kept selected passages intact with their request-local evidence IDs. For each of the 30 dev questions, the control and candidate used the default Ollama settings, the same fresh index and a new conversation. Alternating the first arm across questions distributed prompt-cache reuse. Both arms retained the same measured retrieval ranks and admission decisions. The full diagnostic again measured 0.8636 recall@5 and 0.7178 MRR@10.

| Paired warm profile | Correct of 30 | False refusals of 22 | Wrong acceptances of 8 | Prompt tokens p50/p95 | Prompt evaluation p50/p95 (ms) | Total p50/p95 (ms) | First draft p50/p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Adaptive control | 24 | 6 | 0 | 1,014 / 1,608 | 4,215.0 / 11,728.9 | 7,347.8 / 16,202.0 | 7,242.2 / 15,724.4 (16) |
| At most three chunks | 18–25 | 5 | 0 | 781 / 1,042.6 | 4,249.1 / 8,426.2 | 7,219.1 / 12,198.1 | 7,022.6 / 11,563.7 (17) |

**Rule 5 reverts the three-chunk cap.** The paired total p95 fell 24.71%, clearing the speed threshold. A01, A03, A13, A21, A23, A33, and A43 produced changed cited answers with no matching human grade. A33 was the only newly answered case. The possible net change was −6 to +1 correct answers, so the replay could neither establish zero accuracy loss nor reach two extra passes.

### Smaller generator

The retained control was still above the 8 s total p95 target. The single alternative was the installed `qwen2.5:3b-instruct` at digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`. The 3B sweep changed only the generator tag and used the original adaptive context, Nomic embeddings, f16 KV cache, and 5m keep-alive. The 3B runner occupied 2.2 GB and showed 100% GPU. The 30 requests ran sequentially with both models resident, like the original warm 4B control. The follow-up session started at 08:50:55 UTC with AC power reported, while the original control started on battery. The shared data and configuration support an observed timing comparison, with power and host paging as sources of run-to-run variation.

| Sequential warm profile | Correct of 30 | False refusals of 22 | Wrong acceptances of 8 | Total p50/p95 (ms) | First draft p50/p95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 4B control | 24 | 6 | 0 | 7,624.5 / 12,682.2 | 8,281.0 / 12,145.1 (16) |
| Qwen2.5 3B | 9–26 | 4 | 0 | 6,487.0 / 9,990.2 | 6,833.3 / 9,248.5 (19) |

The 3B route had the same measured retrieval and admission as the 4B route, with 0.8636 recall@5 and 0.7178 MRR@10 on the diagnostic. Decoding fell from 1,882.3 / 3,804.6 ms to 1,630.2 / 2,790.3 ms p50/p95. All 29 generations ended at a natural stop. The 3B model newly refused A09 and gave cited answers on A17, A29, and A33. Seventeen cited answers did not match an existing human grade.

**Rule 5 reverts the 3B generator.** Total p95 fell 21.23% in the observed sequential comparison and remained above 8 s. The possible net change was −15 to +2 correct answers. The existing grades established neither the accuracy requirement for the speed gate nor two extra passes.

### First draft in the browser

Chromium rendered the provisional draft for A01 at **13,874 ms** and the final answer with cites at **14,868 ms** using the retained 4B profile. A DOM observer measured both events from the send action. The live request passed through the same-origin Vite proxy to the isolated Flask route. The initial browser fixture used a cross-origin API URL and timed out after its preflight request. The same-origin retry passed.

Across the original retained warm control, first draft arrived at **8,281.0 ms p50** and **12,145.1 ms p95** in the 16 responses that emitted a draft. That p95 exceeds the approximately 4 s target. The browser check establishes that the UI displays the provisional answer before finalization for A01.

### Backend verification and retained settings

| Profile | All backend tests |
| --- | --- |
| Task 6 commit and retained Task 7 control | 237 passed in 63.39 s |
| Preload and 30m keep-alive | 237 passed in 70.52 s |
| Explicit Flash Attention | 237 passed in 70.52 s |
| Explicit Flash Attention with q8_0 | 237 passed in 70.52 s |
| Three-chunk cap | 237 passed in 66.14 s |
| Qwen2.5 3B | 237 passed in 66.14 s |

Every suite used isolated Redis. The explicit Flash Attention suite reported one pytest temporary-directory cleanup warning. Ruff passed on the retained tree. MyPy reproduced the same 63 diagnostics in nine files as Task 6. The retained settings are Qwen3 4B, adaptive context, automatic Flash Attention with f16 KV cache, and 5m keep-alive. The only Task 7 worktree change is this log.

## PERF Task 8 scale and load

The initial capture started 2026-12-26 at 09:19:49 UTC from `22c499e6fa05042e7e9e7e188fc9aa5f91bcd36a`. Both arms exercised the authenticated SSE route with fresh conversations, the answer cache disabled, and 20 development PDFs ingested into 781 chunks in isolated SQLite and HTTP Chroma. The host was an 8 GiB Apple M1 on AC power running Ollama 0.40.25, Qwen3 4B, Nomic Embed Text v1.5, and the MPS reranker. The held-out split was unused.

The control rebuilt BM25 on each query. The candidate cached up to four per-process indexes, with at most 10,000 chunks per index. It reread the ready SQL index versions for the already authorized scope on each request and keyed the cache by sorted document ID and version pairs. The score calculation, retrieval and answer settings were identical. Across the standalone development sweep every BM25 result, score and rank matched. Cold candidate BM25 took 48.5 ms on its first build.

| BM25 stage | Control p50 / p95 (ms) | Cache p50 / p95 (ms) |
| --- | ---: | ---: |
| Standalone, 30 development cases | 35.0 / 39.6 | 1.9 / 2.7 |
| Live SSE, one user, 30 development cases | 69.2 / 322.0 | 9.5 / 15.3 |
| Live SSE, three users, 12 development cases | 281.0 / 669.0 | 55.5 / 86.5 |

Live control BM25 p95 exceeded the 50 ms experiment trigger. Standalone BM25 recall@5 and MRR@10 were 0.7727 and 0.5823 in both arms. The live one-user route returned the top five reranked entries with 0.8636 recall@5 and 0.7121 MRR at that returned depth. Both one-user arms reproduced the same 24/30 human-graded correct answers, 6/22 false refusals, and zero wrong acceptances. All 60 requests completed, with zero generation retries.

### One versus three users

Each load arm used the same 12-question subset (10 answerable, two unanswerable). Three-user load used three distinct authenticated users with identical access and four batches of three simultaneous requests. The one-user rows are the matching subset of the first 30-question sequential sweep. Completion is the final SSE event. Throughput divides completions by the sum of active request windows for each arm. The first-draft column uses the eight requests per row that emitted drafts. Every load row had 10/12 correct, two false refusals, and zero wrong acceptances, errors, or generation retries.

| BM25 mode | Users | Total p50 / p95 (ms) | First draft p50 / p95 (ms) | Requests/min |
| --- | ---: | ---: | ---: | ---: |
| Rebuild | 1 | 4,086.6 / 13,274.9 | 3,788.5 / 12,759.8 | 9.98 |
| Rebuild | 3 | 8,252.3 / 16,792.4 | 9,482.7 / 16,929.2 | 14.79 |
| Cache | 1 | 4,425.4 / 11,142.4 | 5,127.7 / 10,598.8 | 11.75 |
| Cache | 3 | 8,355.4 / 14,885.8 | 8,059.3 / 14,342.3 | 15.93 |

The Ollama runner logged one sequence slot. Time from submission to the first Ollama packet, less Ollama's reported prompt evaluation, was 66.4 / 261.5 ms p50/p95 with one user and 3,776.2 / 8,926.8 ms with three users in the control (11 generations per row). With the cache it was 122.3 / 460.4 ms and 3,842.0 / 8,847.8 ms. This estimates waiting plus runner, first-token and transport overhead. Queue entry and exit timestamps were unavailable. The three-user control p95 was 3.52 s longer than the one-user control on the same questions. Host-wide swap in use went from 3,719 to 9,153 MiB over the full capture. Prompt reuse and host paging contribute run-to-run variance. Only one- and three-user loads ran.

### Rule 5 verification

The first single-user sweep alternated which arm ran first on each question. The control returned in 4,054.4 / 13,458.8 ms p50/p95 and the candidate in 5,268.1 / 11,176.6 ms. The apparent p95 reduction was 16.96%. Median prompt evaluation for the first request was 3,613.7 ms in the control and 7,484.8 ms in the candidate. For the second request it fell to 56.8 ms and 57.1 ms respectively because Ollama reused prompt prefixes. The questions measured first therefore differed by arm, so the first sweep alone could not establish the end-to-end effect of BM25 caching.

A second sweep started at 09:28:36 UTC, rebuilt the same development corpus, and ran each question once through the arm that had answered it second in the first sweep. The counterbalanced comparison combines the two first requests per question, one from each arm. An independently measured top-20 diagnostic reproduced identical fused candidates across all 30 questions and measured 0.8636 reranked recall@5 and 0.7178 MRR@10 for both arms.

| Counterbalanced one-user arm | Correct | False refusals | BM25 p50 / p95 (ms) | Total p50 / p95 (ms) | First draft p50 / p95 (ms, 16 samples each) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rebuild | 24/30 | 6/22 | 64.8 / 508.9 | 8,465.7 / 14,017.3 | 8,668.2 / 13,633.1 |
| Cache | 24/30 | 6/22 | 7.4 / 13.5 | 7,980.4 / 13,432.6 | 8,171.8 / 12,697.9 |

**Rule 5 reverts the BM25 cache.** The counterbalanced median prompt evaluation times were 5,306.8 ms and 5,214.9 ms. Total p95 improved by 4.17% with zero additional correct responses. The three-user comparison also fell short of the speed gate with an 11.35% p95 reduction. The cached authorization regression showed that a viewer could only build or reuse a shared-only index after an owner warmed a broader scope. It also verified index reuse across reordered IDs and a new build when the SQL index version changed. That regression failed on the control at the first repeated-build assertion and passed on the cache candidate.

### Backend verification

| Backend tree | Full pytest suite | Ruff |
| --- | --- | --- |
| Starting control | 237 passed in 63.41 s | Passed |
| Cache candidate, including scope and version regression | 238 passed in 66.84 s | Passed |
| Restored control after Rule 5 | 237 passed in 67.15 s | Passed |

All suites ran against isolated Redis. MyPy reported 63 diagnostics in nine files on the candidate and restored control. The restored diagnostics matched the starting control exactly. The backend diff against the Task 7 commit was empty after reverting. The Task 8 log remains uncommitted.
