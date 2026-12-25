# InsightForge RAG quality progress

[Remediation plan](../RAG_QUALITY_PLAN.md) · [Original roadmap](../IMPLEMENTATION_PLAN.md)

| Card | Status | Predecessor | Checkpoint | Local evidence |
| --- | --- | --- | --- | --- |
| RQ-01 | Complete | `e653b12473cd670c55897b827cece95c26ca12f9` | Commit introducing this ledger on `rag-quality/01` | [Verified checkpoint, M1 inventory and isolated smoke](../eval/results/rag-quality/rq-01.md) |
| RQ-02 | Complete | `95edc41ce5d646e440a90328b59d019a6044c66e` | Commit updating this ledger on `rag-quality/02` | [Frozen development benchmark and proof](../eval/results/rag-quality/rq-02.md) |
| RQ-03 | Complete | `3d0a7c5a778caeb58e445cb002a5e1fd87cc817d` | Commit updating this ledger on `rag-quality/03` | [Live API, calibrated judge and failure analysis](../eval/results/rag-quality/rq-03.md) |
| RQ-04 | Complete | `bac594589cca1d911644ebafdf24676ef9da6859` | Commit updating this ledger on `rag-quality/04` | [Full stress ranking and retrieval controls](../eval/results/rag-quality/rq-04.md) |
| RQ-05 | Complete | `de4a9a090c5a0beec1603e0e37924c65d5e8fb91` | Commit updating this ledger on `rag-quality/05` | [Oracle and live-context generator comparison](../eval/results/rag-quality/rq-05.md) |
| RQ-06 | Complete | `7a7b810c9af5ac2859961a312c948f166e3f1edb` | Commit updating this ledger on `rag-quality/06` | [Evidence-ID protocol and paired generation proof](../eval/results/rag-quality/rq-06.md) |
| RQ-07 | Complete | `64c8c0051a2772f02d4d72ede6977cce2673be9d` | Commit updating this ledger on `rag-quality/07` | [Source ranges, retrieval A/B, worker and rollback](../eval/results/rag-quality/rq-07.md) |
| RQ-08 | Complete | `2881ae5bd1cd2d0a753002081aa546914d314740` | Commit updating this ledger on `rag-quality/08` | [Context coverage and native prompt measurements](../eval/results/rag-quality/rq-08.md) |

Resolve the local RQ-01 checkpoint with `git rev-parse rag-quality/01`. Verify
that its parent is the recorded Task 12 SHA and that its diff contains only the
saved remediation plan, this ledger and the RQ-01 report. Remote Task 12 and
PR #4 were verified. The remediation checkpoint is local.

For each subsequent card, record its verified predecessor, checkpoint, proof
commands, observed results and limitations. Use the previous completed card's
verified commit as the branch base. Keep the original numeric roadmap and
checker in place.

The native smoke deliberately left Redis, workers and Docker off. Deployment
readiness and end-to-end quality and performance remain later acceptance checks.
The unchanged Task 12 baseline has 77 inherited mypy findings.

Resolve the local RQ-02 checkpoint with `git rev-parse rag-quality/02`.
Verification covered both clean indexes, 99 development evidence references,
40 evaluation tests, 115 backend tests, byte-identical fixture replay and the
unchanged 77 mypy findings. The factual and security suites are separately
scored. Live quality and security acceptance remain later remediation work.

Resolve the local RQ-03 checkpoint with `git rev-parse rag-quality/03`.
The original API and direct rankings matched 30/30, with five grounded
answers out of 24 answerable questions. All 13 judge controls passed.
The timed stress capture covered 37/80. The older warehouse anomaly did
not recur and its cause remains unknown. The local diagnostic checkpoint
covers 51 evaluation tests, 115 backend tests and identical scoring replays.

Resolve the local RQ-04 checkpoint with `git rev-parse rag-quality/04`.
All 80 stress cases matched direct retrieval, with full top-five evidence
on 60/60 answerable questions and MRR@10 of 0.9833. Original benchmark ranks
matched the prior report. The pinned MPS runtime passed the repeated-order,
scope, pair mapping and model residency controls. The CPU runtime still
produced invalid scores in the comparison. No production code changed.

Resolve the local RQ-05 checkpoint with `git rev-parse rag-quality/05`.
Llama 3.2 1B, Qwen3 4B Instruct and Qwen2.5 3B Instruct completed the smoke
and full original development comparison across all four conditions.
Qwen3 provisionally leads on factual coverage and absent-case handling.
The live gate blocked 11/24 answerable questions for every candidate.
The score replay matched byte for byte, both frozen suites validated,
56 evaluation tests and 119 backend tests passed, and Ruff passed.
Backend mypy retained the identical 77 findings. Qwen3.5 was screened
out on resource headroom before installation.

Resolve the local RQ-06 checkpoint with `git rev-parse rag-quality/06`.
On the same 30 retrieved development contexts with the admission gate
bypassed, Qwen3 improved from 15 to 17 correct answers out of 24, with
six true refusals in both arms. Generated tokens fell from 1,921 to 1,217.
False refusals rose from three to five. Qwen2.5 produced 15 correct answers,
14 with sufficient cited support. One-model residency was verified but
system swapouts continued. The 20 reserved questions remain unevaluated.

The live Chromium highlight and JSON/SSE parity checks passed. The replay
matched byte for byte. All 160 backend, 60 evaluation and 13 frontend
tests passed. Both Ruff checks passed. Backend mypy matched the inherited
77 findings. The original roadmap and numeric checker are unchanged.

Resolve the local RQ-07 checkpoint with `git rev-parse rag-quality/07`.
At 250/48 with verified Nomic v1.5 prefixes, complete evidence at five
remained 24/24 and 60/60. Original MRR@10 stayed at 1.0 and stress rose
from 0.98333 to 0.98889. Stress indexing grew from 0.836 to 0.923 seconds.
All 99 evidence references resolved. The 20 reserved queries were not run.
Real Celery solo, HTTP Chroma and native Ollama verified scan rejection,
replacement failure, rollback and cleanup. Rebuild legacy indexes separately
before switching runtimes. No existing user data was reindexed.
All 173 backend and 60 evaluation tests, both Ruff checks and metric replay
passed. Mypy retained 74 inherited errors, three fewer than RQ-06.

Resolve the local RQ-08 checkpoint with `git rev-parse rag-quality/08`.
The dynamic selector retained all 99 references across 110 development
prompts. All 28 sampled native calls fit the conservative estimate. Both
arms answered 9/11 completely and refused all three sampled absences.
The mileage omission and retention refusal persist. No held-out cases ran.
All 49 focused, 181 backend and 60 evaluation tests passed. Both Ruff
checks passed and the frozen metrics replay matched byte for byte.
Mypy matched all 74 inherited findings. No Docker or model inventory changes.

Resolve the local RQ-09 checkpoint with `git rev-parse rag-quality/09`.
The [RQ-09 report](../eval/results/rag-quality/rq-09.md) records 110 matched
retrieval and evidence packs on the Apple M1. The mileage probe preserved
the required recording step and the API retained its existing admission
refusal. The live retention and historical lodging-rate answers recovered.
Stress complete grounded answers rose from 29/60 to 31/60, supported
citations from 34/40 to 35/36, and false refusals fell from 30/60 to
29/60. Original responses matched across arms. Both suites refused all
26 absent questions and every published citation matched its indexed span.
The frozen data and sealed split were preserved.

All 204 backend and 60 evaluation tests passed. Both Ruff checks and the
deterministic score replay passed. Mypy reproduced 74 inherited diagnostics.
The stress verifier p50/p95 rose from 0.49/4.28 ms to 2.37/9.62 ms.

## RQ-10 and selected RQ-11 native optimizations

From `083b6fc` on `rag-quality/10`, see the [local results](../eval/results/rag-quality/rq-10.md).
After targeted checks, 66/84 development questions were complete, compared
with 38/84 before. False refusals fell from 43 to 15. The new four-PDF suite
returned 24/30 complete answers. All 32 absent questions were refused.
The 90% correctness, 10% false refusal and PDF latency goals remain open.
This combined implementation has no final acceptance or deployment sign-off.

## Accepted RAG checkpoint

The frozen implementation at `8255fab` includes Task 12 and the accepted
RAG remediation through targeted recovery and evidence alignment. One
authenticated live pass covered 146 development questions. The same rubric
was applied to the prior live run at `65bff1d`, reusing AI reviews for
matching answers and evidence.

| Metric | `65bff1d` | `8255fab` |
|---|---:|---:|
| Overall accuracy | 138/146 (94.52%) | 139/146 (95.21%) |
| Answerable accuracy | 108/114 | 107/114 |
| False refusals | 6/114 | 7/114 |
| Correct refusals | 30/32 | 32/32 |
| Claim support | 120/120 | 117/117 |
| Citation support | 134/137 | 131/131 |

`RQ2-072` and `PDF-32` now correctly refuse. All three previously
unsupported citations were removed. `PDF-27` regressed because the
verifier rejected a correct rule whose source states its condition using
negation. The public-PDF suite had 26/30 correct answerable responses
(86.67%) and 4/30 false refusals (13.33%). It missed the 90% accuracy and
10% false-refusal targets applied to this suite. Original and stress
development suites met their quality targets.

The owner accepted this implementation for integration with the remaining
quality limitations recorded. Full RQ-12 acceptance and deployment
readiness remain open. The held-out split is reserved for Task 17.
Task 13 remains the next roadmap card.
