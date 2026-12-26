# Local and hosted generation on the same development evidence

This comparison used the separate Groq feature revision `08438615d5abfa25c6aaba3a09da272ef149b018`. The release supports Ollama only. The experiment included the older answer recovery logic, **11 numbered PDFs, 696 chunks and 30 development questions**. It excluded the nine additional PDFs in the [frozen benchmark](benchmark.md) and used no held-out questions.

| Measure | Ollama Qwen3 4B Instruct Q4_K_M | Groq openai/gpt-oss-20b |
| --- | ---: | ---: |
| Correct overall | 24/30 | 25/30 |
| Correct answerable | 17/22 | 19/22 |
| Correct refusals | 7/8 | 6/8 |
| False refusals | 5/22 | 3/22 |
| Supported claim groups | 16/18 | 17/21 |
| Verbatim indexed citations | 24/24 | 23/23 |
| Adjusted p50 / p95 | 7.57 / 11.59 s | 1.34 / 2.27 s |
| Excluded pacing, total | 0.00 s | 31.63 s |

Both arms used local Nomic embeddings, MiniLM reranking and the same verifier with answer caching disabled. The ordered file hashes, page numbers and passages matched for all 30 pairs. Initial prompt hashes and packed evidence matched on 29 generated pairs. One pair stopped at admission with no packed input on either side.

**Timing.** The harness timed the authenticated Flask test client's JSON ask call, including retrieval, verification, persistence and inference. Groq timing includes the hosted round trip. The harness paced upstream starts at least 6.2 seconds apart and accounted for token limits. It subtracted measured scheduling waits per request before computing percentiles. A caller waiting in that queue experiences the additional delay. The frozen v2 run used loopback SSE with different timing boundaries.

**Grading.** AI review compared complete answers with reference facts, allowing source-backed rounding where exact precision was unnecessary. Absence labels determined correct refusals. Reviewers scored support against the actual citations separately, including claims on wrong acceptances. Automated checks confirmed verbatim indexed spans. A supported statement can still answer the wrong question.

**Decision.** Hosted inference was faster in this sample and gained one net pass while making one more wrong acceptance. Model, hardware and serving environment changed together. A small development comparison cannot establish generalization. A hosted service also receives questions and document evidence and imposes external availability and quota constraints. Local generation avoids that transfer.

[All 60 outcomes and timings](../eval/v2/providers.csv) · [Offline calculation](../eval/v2/README.md)
