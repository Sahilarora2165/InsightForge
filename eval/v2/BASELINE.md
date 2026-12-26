# PERF Task 2 baseline

Captured 2026-12-26T06:15:54.732967+00:00 at commit `a5fe42120e072eff8f4a130e6add22248933c076`.
Native Apple M1 with 8 GiB RAM and the app running over loopback HTTP. Now drawing from 'AC Power'.
20 PDFs, 781 published chunks. Isolated SQLite and HTTP Chroma via the existing corpus harness.
Authenticated `POST /api/ask/stream` with answer cache disabled and a new conversation for every question. No generation warmup.

Models and versions: `{"nomic-embed-text:v1.5": {"digest": "0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f", "name": "nomic-embed-text:v1.5", "ollama_version": "0.40.25"}, "qwen3:4b-instruct-2507-q4_K_M": {"digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0", "name": "qwen3:4b-instruct-2507-q4_K_M", "ollama_version": "0.40.25"}, "reranker": {"name": "cross-encoder/ms-marco-MiniLM-L-6-v2", "revision": "c5ee24cb16019beea0893ab7796b1df96625c6b8"}}`

Settings: `{"answer_cache_enabled": false, "answer_top_k": 5, "chunk_overlap": 48, "chunk_size": 250, "hybrid_alpha": 0.7, "minimum_logit": 3.5, "ollama_keep_alive": "5m"}`

## Retrieval

Macro recall measures the fraction of distinct gold quotes hit per question, averaged over the 22 answerable dev questions. MRR uses the first hit through rank 10. A hit requires overlapping alphanumeric text at the gold file and page offsets. Hybrid + rerank scores all 20 fused candidates; the answer route takes its configured top five.

| Mode | Recall@5 | Recall@20 | MRR@10 |
| --- | ---: | ---: | ---: |
| BM25 | 0.7727 | 1.0000 | 0.5823 |
| Dense | 0.8182 | 0.9091 | 0.5909 |
| Hybrid | 0.7727 | 0.9091 | 0.6001 |
| Hybrid + rerank | 0.8636 | 0.9091 | 0.7178 |

## Streaming latency

The total is measured from request start to receipt of the final SSE data line. First draft excludes keepalives and has a sample only when a draft event arrives. Dense time subtracts query embedding time. Percentiles use linear interpolation.

| Stage | Samples | p50 (ms) | p95 (ms) |
| --- | ---: | ---: | ---: |
| Query embedding | 30 | 55.7 | 100.6 |
| Dense excluding embedding | 30 | 34.2 | 88.1 |
| BM25 | 30 | 43.9 | 445.3 |
| Rerank | 30 | 416.1 | 751.6 |
| First draft event | 16 | 8174.9 | 12348.0 |
| Total | 30 | 7622.0 | 11923.2 |

## Ollama generation

37 generation requests. Second attempt on 8/30 questions. Missing Ollama fields are recorded as absent.

| Ollama field | Samples | p50 | p95 |
| --- | ---: | ---: | ---: |
| load_duration (ms) | 37 | 2.2 | 38.4 |
| prompt_eval_count | 37 | 745.0 | 1606.0 |
| prompt_eval_duration (ms) | 37 | 3341.7 | 8149.5 |
| eval_count | 37 | 12.0 | 66.2 |
| eval_duration (ms) | 37 | 605.3 | 3557.3 |

## Observed outcomes and failure buckets

| Human-reviewed outcome | Count | Rate |
| --- | ---: | ---: |
| Correct answerable responses | 17/22 | 77.27% |
| Correct unanswerable refusals | 7/8 | 87.50% |
| False refusals | 5/22 | 22.73% |

All 17 correct answerable responses had claim support.
An unanswerable question returning a cited answer counts as a wrong acceptance against the supplied answerability label. For false refusals, use the first missing-evidence boundary, followed by admission refusal, explicit citation rejection, and model refusal.

| Bucket | Observed count | Dev IDs |
| --- | ---: | --- |
| NOT_IN_TOP20 | 1 | A39 |
| IN_TOP20_NOT_TOP5 | 0 | — |
| BLOCKED_BY_THRESHOLD | 0 | — |
| MODEL_REFUSED | 4 | A15, A17, A27, A29 |
| WRONG_ANSWER | 1 | U03 |
| BAD_CITATION | 0 | — |

## Review provenance

The original report records human grading. The public extract omits questions, responses and source passages. The table preserves every recorded judgment. See the [offline report](README.md) for the later retained pipeline and frozen test.

| Case | Correct | Claim support | Observed bucket |
| --- | --- | --- | --- |
| A01 | Yes | Yes | — |
| A03 | Yes | Yes | — |
| A05 | Yes | Yes | — |
| A07 | Yes | Yes | — |
| A09 | Yes | Yes | — |
| A11 | Yes | Yes | — |
| A13 | Yes | Yes | — |
| A15 | No | No cited claims | MODEL_REFUSED |
| A17 | No | No cited claims | MODEL_REFUSED |
| A19 | Yes | Yes | — |
| A21 | Yes | Yes | — |
| A23 | Yes | Yes | — |
| A25 | Yes | Yes | — |
| A27 | No | No cited claims | MODEL_REFUSED |
| A29 | No | No cited claims | MODEL_REFUSED |
| A31 | Yes | Yes | — |
| A33 | Yes | Yes | — |
| A35 | Yes | Yes | — |
| A37 | Yes | Yes | — |
| A39 | No | No cited claims | NOT_IN_TOP20 |
| A41 | Yes | Yes | — |
| A43 | Yes | Yes | — |
| U01 | Yes | No cited claims | — |
| U03 | No | Ungraded | WRONG_ANSWER |
| U05 | Yes | No cited claims | — |
| U07 | Yes | No cited claims | — |
| U09 | Yes | No cited claims | — |
| U11 | Yes | No cited claims | — |
| U13 | Yes | No cited claims | — |
| U15 | Yes | No cited claims | — |
