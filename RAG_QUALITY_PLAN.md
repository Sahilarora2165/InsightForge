# InsightForge — RAG Quality Remediation & M1 Optimization

**Execution directive for the coding AI | 24 December 2026**

Repository: https://github.com/Sahilarora2165/InsightForge\
Reference checkpoint: `task/12`, `e653b12473cd670c55897b827cece95c26ca12f9`\
Reference PR: https://github.com/Sahilarora2165/InsightForge/pull/4\
Target machine: **Apple MacBook Air M1, 8 GB unified memory, native macOS Ollama.**\

## 0. Read this first — your assignment

You are responsible for independently diagnosing, fixing, optimizing and validating InsightForge's RAG pipeline. The owner's priority is **accurate, genuinely supported answers with reasonable local latency**, not adding more AI features. The existing Task 12 evaluation demonstrated that the application is not yet reliable enough for production use.

Do not continue original Tasks 13–18 until this remediation phase passes its quality gate. Green CI, valid JSON, exact quote matching and successful HTTP responses are necessary but not sufficient.

### Non-negotiable operating rules

1. **Complete exactly one remediation card per execution/checkpoint.** Start with RQ-01; never jump ahead. Within that card, operate autonomously: inspect, investigate, run experiments, implement, test, fix regressions, independently evaluate, document and finish the checkpoint. Do not make the owner review individual cases, run terminal commands or choose arbitrary technical settings. Stop at the end of the card and give the next card's ID. Continue upon the next instruction.
2. Read `AGENTS.md`, `PROJECT_SPEC.md`, relevant repository docs and the current card before touching code. Inspect actual implementations, callers and tests rather than relying on this document's historical snapshot. If facts differ on the current branch, establish and record the actual state first.
3. Keep Flask, SQLAlchemy, Chroma, BM25/hybrid retrieval, Redis, Celery, Ollama and React. Preserve API compatibility, authorization, versioned indexing, document readiness, scoped history and citation navigation. No framework migration, second inference provider, cloud API, paid service, agent orchestration, fine-tuning, GraphRAG, semantic cache or speculative overhaul.
4. No fabricated results, guessed causes presented as facts, test weakening, blanket exception handling, benchmark shortcuts or manually tailored logic for named evaluation questions. Measure before modifying. Make one controlled change at a time and compare with the preceding checkpoint; revert changes that do not justify their cost.
5. All inference and evaluation of real user documents must remain local. Tests use isolated synthetic/publicly licensed fixtures only. Never log credentials, JWTs, raw documents, full prompts, answers or embeddings in production telemetry. Rich debug traces are allowed only in the explicitly isolated synthetic evaluation run, stored in ignored temporary paths. Commit sanitized synthetic results and reproducible recipes, not personal data, model weights, databases, raw runtime state or secrets.
6. Do not silently skip a failed case, retry until lucky, drop a difficult question, substitute mocks for required live service proof, score an absent answer as correct because it sounds plausible, or change frozen evaluation labels to favor an implementation. Missing/failed/timeout requests count as failures in quality and reliability reports. Distinguish actual absence of evidence, invalid output, verifier rejection and service failure.
7. All required experiments must be executed on the actual M1 when measuring M1 performance. A Linux build, mocked Ollama, cloud model, or developer's faster machine cannot prove local latency. If the coding AI does not have the Mac's terminal/files/model service, report the exact access blocker and do not claim completion. Resolve ordinary setup issues yourself within authorized access.
8. Do not promise 100% accuracy or a particular speed before evidence. Select the configuration with the best demonstrated balance, prioritizing grounded correctness and safe refusals over raw speed. When a proposed technique does not improve measured outcomes, document the negative result and use the simpler configuration.
9. Preserve the original held-out 20 questions (16 answerable / 4 absent). Do not inspect their question/answer labels for diagnostics, prompt construction, threshold optimization, model selection, or tuning; use the development-only loader. The shared source corpus may be indexed as originally intended. Do not run or score those cases until original Task 17, after configuration freeze.
10. Technical choices and routine evaluation are delegated to you. Ask the owner only when actually blocked on access, permission for an unrelated/destructive operation, or conflicting requirements. Never ask for manual evidence-label review as ordinary acceptance. Do not proceed by concealing unresolved technical failures.

### How to integrate this plan with the existing task system

The original `scripts/task.py` demands contiguous numeric task cards and branches of the form `task/NN`; inserting 12A into `IMPLEMENTATION_PLAN.md` or marking Task 13 completed without doing its work is incompatible.

- Use this document as a **separate remediation plan**; save it as `RAG_QUALITY_PLAN.md` in the repository during RQ-01. Do not renumber, edit, or falsely mark original Tasks 01–18. Preserve original reports and the existing Task 12 PR.
- Fetch read-only and verify `origin/task/12` and PR #4. At plan authoring, PR #4 was open and unmerged at the reference SHA. If the actual state differs, reconcile with `git log`, tree comparisons and an evidence-backed note. Never reset user's work or rewrite history. If the reference is no longer current, establish a verified descendant or equivalent intended tree; do not silently use stale code.
- Use a clean worktree and separate stacked branches `rag-quality/01` … `rag-quality/12` from the verified Task 12 checkpoint (or the reconciled base). Each later branch begins from the actual verified, completed previous remediation branch. Resume an existing branch if present. Check ancestry and equality with the saved checkpoint.
- The old checker does not recognize these branch names: do not bypass it by pretending they are original tasks. Keep a small, durable remediation ledger (for example `docs/RAG_QUALITY_PROGRESS.md`) with card status, previous/current SHA, proof commands, results, and remaining limitations. Verify predecessor, current card only, clean diff and proof for every checkpoint. If useful, add a narrow read-only remediation checkpoint helper with tests in RQ-01; do not weaken or rewrite the original checker.
- Before each task: `git status --short --branch`, fetch, verify base, create/resume the right worktree branch, read the relevant card. Briefly state the intended outcome, affected files and exact proof.
- At completion: stage only intended files; run focused and applicable full checks, `git diff --cached --check`, inspect `git diff --cached --stat` and actual diff; mark only the current RQ card complete in the ledger when its proof passes. Commit with an informative message. Push only with the owner's existing authorization to publish to this repository; if authorized, verify remote SHA equals local SHA, otherwise leave a local verifiable commit. No force push, merging or rewriting a published branch.
- RQ-12 produces the verified remediation tip. Preserve the original Task 12 checkpoint as an ancestor so the original task checker can continue. At the later authorized resumption, create original `task/13` from a verified remediation tip descending from `origin/task/12`, with the original plan untouched through Task 12. If ancestry has changed because of squash merges, reconcile transparently rather than suppressing checks. Coordinate final PR/merge with owner and existing rules; do not merge merely to make the checker pass.

### Common tests and evidence requirements (every card)

Use the actual project's installed/pinned dependencies; discover executable commands and existing tests first. Typical applicable checks from `AGENTS.md`:

- Backend: focused pytest, then `(cd backend && python -m pytest -q && ruff check . && mypy app --ignore-missing-imports)`.
- Evaluation: `python -m pytest -q eval`, Ruff on changed evaluation code, deterministic report regeneration from the identical frozen review inputs, validation against the original source corpus.
- Frontend/API contract changes: `(cd frontend && npm ci && npm run lint && npm run type-check && npm run build)`, relevant Vitest tests and actual browser flow.
- Compose/worker changes: `docker compose config -q`, build affected images, real isolated worker/API integration. Never run destructive volume operations or test on existing user data.
- Record existing inherited mypy failures (Task 12 reported 77 inherited findings). Compare against the unchanged baseline, not just the count; fix newly introduced findings, report existing ones explicitly. No invented or hidden green checks.
- Every card has its own local acceptance gate. The final performance/quality gate is RQ-12, not a reason to skip intermediate experimental evidence. A diagnostic task may complete with a documented negative result only if its proposed hypothesis has actually been investigated and its required proof exists.

## 1. Verified historical baseline — retain as evidence

The following values are from the committed reports at the Task 12 reference SHA, not measurements performed in this plan. Reconfirm on the current repository.

| Metric | Historical value |
|---|---:|
| Development questions | 30 (24 answerable, 6 absent) |
| Original corpus | 16 documents / 16 indexed chunks in recorded run |
| Answer correctness | 1/24 = 4.17% |
| False refusal | 20/24 = 83.33% |
| Supported claims | 1/7 = 14.29% |
| Supporting citations | 1/5 = 20% |
| Correct refusals | 5/6 = 83.33% |
| Exact citation span matching | 5/5 = 100% |
| Isolated hybrid + reranker Recall@5 | 100% on answerable development cases |
| Isolated hybrid + reranker MRR@10 | 1.000 |
| Isolated hybrid + reranker p95 | 179.7 ms — retrieval only, not total Q&A |

The Task 10 calibration at minimum raw reranker logit 3.5 reported 11/24 answerable cases rejected before generation and 0/6 absent cases admitted. Task 12's distinct response strings suggest 5/24 answerable cases rejected at the retrieval gate, 15/24 declined by the model or validation, and all 6 absent cases admitted to the generation/validation stage. Treat this second-stage attribution as an inference from response strings, not a directly traced fact. The runs used different execution paths; reproduce both under matched conditions.

**Major anomaly:** Task 12's five returned citations (IF-008, IF-019, IF-020, IF-021, IF-028) all reference Source 1 in `warehouse-receiving.txt`, despite questions about other policies. In the reference code, Source 1 maps to the first ranked chunk. This is a reason to inspect actual source order, model inputs and user scope. It does not establish a specific MPS, Ollama, or ranking bug by itself.

- The fixed 3.5 cross-encoder logit threshold is not calibrated answer probability. Task 10's threshold sweep at 0.4 admitted 20 total cases, including one absent case (19/24 answerable accepted); at 3.5 it admitted 13/24 answerable and no absent cases. Do not weaken the gate until factual support is reliably checked.
- `_verify_answer()` checks IDs, exact quote containment and markers, not semantic entailment or question relevance. It can attach citation markers to an unmarked answer. Exact spans are not support.
- The 1B LLM must simultaneously select evidence, answer, reproduce quotations and obey JSON/marker constraints. Model capacity is a plausible limitation, not yet proven to be the sole cause.
- Two earlier `llama3` runs reportedly timed out on IF-019; no complete performance comparison for that model exists.
- `embed_texts_batch()` is historically a loop over requests; Nomic's task prefixes are not used explicitly in the reference implementation. Verify the actual model tag/digest and preprocessing before changing either.
- Chunking may cross pages and retain only the last location, modify punctuation during long text splitting, and exceed desired lengths for single oversized sentences. The short corpus does not exercise these cases.
- Reference defaults differ: backend `llama3`, Compose `llama3.2:latest`, Task 12 runner `llama3.2:1b`. Dockerfile has four Gunicorn processes and worker concurrency 2. Verify current values. Model copies and shared CPU/GPU memory can create pressure; do not presume the specific cause.

### Important repository entry points

- `backend/app/services/rag.py` — embeddings, dense/sparse retrieval, RRF, reranking, context, refusal, answer verification and Ollama calls.
- `backend/app/api/ask.py` — authorized scope, authenticated JSON and streaming entry points.
- `backend/app/services/ingest.py`, document versions/models, worker — extraction, chunking, embedding publication.
- `backend/app/core/config.py`, `.env.example`, Compose, backend/worker Dockerfiles — effective configuration and process settings.
- `eval/benchmark.py`, `eval/calibrate_refusals.py`, `eval/answer_quality.py`, `eval/check_index.py`, `eval/validate.py`, `eval/results/` — use and extend these first.
- `backend/tests/`, frontend API types and citation UI — preserve existing behavior and regression coverage.

## 2. Ordered remediation cards

| Card | Scope | Depends on |
|---|---|---|
| RQ-01 | Verified checkpoint, environment and inventory | Task 12 |
| RQ-02 | Freeze evaluation, automated scoring, realistic development corpus | RQ-01 |
| RQ-03 | Live baseline trace and fault isolation | RQ-02 |
| RQ-04 | Restore stable retrieval and reranking | RQ-03 |
| RQ-05 | Oracle-context and generator model benchmark | RQ-04 |
| RQ-06 | Simplify generation and choose evidence deterministically | RQ-05 |
| RQ-07 | Fix semantic indexing, extraction, chunking and retrieval quality | RQ-06 |
| RQ-08 | Token-bounded context selection | RQ-07 |
| RQ-09 | Claim grounding and citation verification | RQ-08 |
| RQ-10 | Calibrate answerability, refusals and fallbacks | RQ-09 |
| RQ-11 | M1 profiling, final model selection and confirmed-unused model cleanup | RQ-10 |
| RQ-12 | Full automated acceptance, freeze and return to original roadmap | RQ-11 |

### [ ] RQ-01 — Establish a safe and reproducible local workspace

**Outcome:** verify the real starting point, not a guessed repo or machine configuration.

1. Implement the separate workflow described above. Record branch SHA, original plan status, existing PR status and tree equivalence/ancestry. Save this plan and initialize the ledger. Capture current tests and inherited findings.
2. Inspect real host: `uname -m`, `sw_vers`, `sysctl -n hw.memsize`, available disk (`df -h`), `ollama --version`, `ollama list`, `ollama ps`, local Ollama API reachability, Python/pip, Torch/Sentence Transformers/Chroma versions, MPS availability, Docker/Compose and current process profile. Use the supported CLI on the installed Ollama version; do not reinstall or upgrade the entire stack unnecessarily.
3. Identify effective generation and embedding model tags and digests from installed Ollama models and actual API configuration, plus reranker pinned revision, device, environment overrides and model options. Inspect defaults and configuration precedence (including legacy aliases). Redact secrets. Record installed model inventory with sizes and provenance, not only currently loaded models.
4. Protect existing data and unrelated processes. Ensure a temporary evaluation database, Chroma instance and upload directory; reserve enough disk for one model candidate at a time. Identify model consumers: InsightForge config, known local services, relevant project scripts and any custom local models. Unload only known idle/remediation-owned heavyweight models if needed (`ollama stop <exact-tag>`); do not stop another active session or delete models yet. See section 4.
5. Choose the lean native evaluation path: native macOS Ollama, isolated local backend and Chroma, a single evaluation process. Do not turn the entire Docker stack on unnecessarily. Preserve a separate deployment-like test for RQ-11/12.

**Proof:** environment and inventory report (no secrets), actual local health/smoke output, clean isolated workspace and verified predecessor; ledger created; original Task 12 data preserved. No feature changes. If unable to access actual M1, report blocked.

### [ ] RQ-02 — Make evaluation trustworthy and automatic

**Outcome:** establish a frozen, independently scored development benchmark that cannot reward refusals or memorized labels.

1. Keep original 30 development cases, original labels and 20 reserved test cases unchanged. Audit development-only labels against sources; preserve any historical scoring and clearly version independently justified corrections, never silently rewrite.
2. Add a separate realistic **development stress corpus**, using original synthetic or licensed non-private documents, created and frozen before tuning: target 80 labeled cases (60 answerable, 20 absent). Include multi-page PDF, DOCX, text/Markdown, tables, multi-chunk long passages, distractor policies with similar wording, superseded/conflicting versions with explicit date/scope, paraphrases, exact numeric/date/unit facts, multiple-document synthesis, truly absent facts and ambiguous wording. Include security checks: unauthorized document, revoked access, prompt injection in document text, citation to wrong page, reindex/version updates. Keep security tests separately identified from factual scores. Define handling of ambiguous or conflicting facts in labels; do not count ambiguity as absence without justification.
3. Record each question's ID, expected atomic facts, acceptable variants, evidence document digest/location/span, required evidence coverage, should-abstain flag, type, and relevant access scope. Validate evidence resolution on clean indexes. Freeze source and label manifests with hashes. Keep original reserved labels outside diagnostic capture. Never include expected answers or gold passages in actual generation prompts, except in the isolated oracle-context diagnostic where only the gold evidence (not the expected answer) is supplied.
4. Extend automated capture/scoring. Retain exact denominators, per-case result, refusal reason, error/timeout, retrieval Recall@K (unique required evidence coverage), MRR and all-required-evidence coverage, factual correctness, claim support, citation support, exact span validity and citation completeness (every substantive claim covered), answerable/absent confusion counts. Correct answers must answer the question and satisfy required facts, not merely quote related text. Count omissions, incomplete answers, wrong scope and misleading qualifiers as failures.
5. Use deterministic assertions for exact IDs, spans, numbers/units/dates where unambiguous, and known answer invariants. For semantic scoring use a separate evidence-only AI review with frozen rubric and original passages; the model under test must not judge its own output. Use an independent evaluation context/reviewer when available, blinded to candidate identity and metrics, with a second adjudication pass on disagreements. If no independent execution capability exists, use a separate blinded review pass and disclose its limitation; do not pretend two identical prompts constitute independent humans. Never send private documents to any external judge. Automate the judge input/output and score aggregation. Store judgments, concise source-backed reasons, uncertainty and review method. Label unresolved cases unverified; count conservatively and do not inflate acceptance.
6. Add tests for scorer edge cases: correct answer with wrong citation, unsupported quote, partially correct multi-source answer, refusal on answerable, absent hallucination, timeout, missing denominator, duplicate claim, and contradictory source. Serialize raw synthetic outputs and reviewed results separately; do not confuse deterministic re-scoring with live inference repeatability.

**Proof:** both development corpora frozen and validated, evaluation/scorer tests pass, no held-out tuning, scoring repeatable on known fixtures, every case has a judge decision or explicit unresolved flag. If evidence is malformed or evaluation is unreliable, fix the benchmark before proceeding.

### [ ] RQ-03 — Reproduce the failure through the real API

**Outcome:** collect enough diagnostic evidence to explain the Task 09/10/12 discrepancy.

1. Preserve the reference Llama 3.2 1B, Nomic and reranker configuration if available, using recorded tags/digests. If a digest has changed, never claim exact reproduction; label the current run separately. Avoid the known 8B timeout unless a limited diagnostic is justified.
2. Execute original development cases through actual `POST /api/ask` with authenticated scope, isolated SQL and Chroma, actual Ollama and reranker. Compare direct benchmark retrieval vs the exact API retrieval with same question, index, candidate depth, top-k, alpha, scope and reranker. Confirm settings read before/after lazy loading. Do not change threshold, prompt, embeddings or model yet.
3. Add opt-in synthetic-only diagnostics: query/request ID, case ID, authorized doc IDs, expected-public fixture coverage (evaluation layer only), dense/sparse ranks, candidate IDs and values, RRF contributions, reranker input pair ordering and logits, final ordered IDs and source map, context size/token estimate, model/options/digest, runtime response format, valid JSON/validation reason, explicit stage-level refusal, generated answer and citations. Include actual HTTP outcome. Compare raw generator output to finalized response. Never add raw prompts/outputs to production logs.
4. Measure each stage: embeddings, sparse/dense, RRF, rerank, context packing, generator request, verification/retry, total API wall clock. Capture Ollama `load_duration`, `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration`, `done_reason`, total_duration (nanoseconds), retry and HTTP timeouts. Measure warm and cold separately; don't average away timeouts or mix cheap refusals into answer latency.
5. Reproduce suspicious IDs and controls (e.g., IF-008/019/020/021/028 plus known successful/absent cases). Run A/B/A repeated questions, reversed/shuffled query order with fixed seed, fresh process, before vs after generation, repeated same-document embeddings and distinct-question embeddings. Verify vectors finite, shapes correct and queries not accidentally identical; compare stable IDs, text and score-to-pair association. Run candidate permutation and single-pair vs batched rerank. Compare gold evidence in top candidates, rank 1 and final context. Record exact discrepancies including repeated warehouse passage. Do not infer a bug simply because the first gold passage changes when genuinely tied.
6. Classify each failed case into primary/secondary stage reasons: wrong/missing retrieval, wrong rerank, over-aggressive gate, context omitted/truncated, generation refusal, wrong answer, invalid schema, unsupported citation or infrastructure error. Record unknowns as unknown. Isolate cached state from reranking or model behavior with controlled one-factor experiments.
7. Run the stress development baseline if it can be measured safely, separately from the original 30. Persist partial failures rather than running an unbounded loop. Benchmark within a predeclared time/resource budget; document incomplete baseline if hardware limits stop it.

**Proof:** reproducible scripts/commands and timestamped sanitized stage report, actual live API run, evidence of differing or consistent stage behavior, ranked root-cause hypotheses with discriminating tests and a concrete next fix. If no anomaly reproduces, document that honestly and retain the repeated-order regression checks; no speculative repair.

### [ ] RQ-04 — Stabilize retrieval and ranking before model replacement

**Outcome:** API receives reliably correct, authorized and correctly mapped evidence.

1. From RQ-03 results, identify the layer actually failing. Verify document/version filtering, SQL hydration joins, candidate deduplication, per-result scores and row order, RRF rank formulas and alpha edge cases, reranker ordering after internal batching/sorting, token truncation and finite logits. Check embedding consistency while generator is idle/loaded and across repeated calls. Ensure each query is independent and stale scopes/results cannot leak or repeat.
2. Compare current pinned MiniLM cross-encoder on native PyTorch MPS and a compatible CPU runtime (known prior CPU/toolchain failures must be investigated). If stability/speed warrants, try an isolated ONNX CPU backend with the same model revision first in FP32, then ARM64 INT8 only if supported by installed package versions. Measure rank agreement, score shifts, memory, latency and failure count. ONNX is optional, not assumed necessary or faster. Recalibrate any changed raw score space later.
3. Limit changes to demonstrated correctness/stability defects. Introduce deterministic tie-breaking and stable mappings when needed. If missing reranker or infrastructure makes answerability unreliable, report explicit unavailable state, not a hallucinated answer. No broad error swallowing.
4. Keep access/version checks before ranking and recheck evidence at finalization. Prevent plain RRF values from being treated as calibrated probabilities. Do not change the raw refusal threshold just to inflate recall.

**Proof:** failing regression tests first where reproducible, then passing order/permutation/scope tests; direct/API match on same index/config excluding legitimate ties; no unexplained recurring top-ranked warehouse document; repeatable retrieval results across query order and generation loading. Preserve original Recall@5/MRR where attainable and explain any differences, measure stress corpus ranks. Choose the most stable lightweight backend based on actual evidence. If API ranking remains unexplained/unstable, stop here and fix it; do not hide this with Qwen.

### [ ] RQ-05 — Oracle-context test and select the leading model candidates

**Outcome:** separate generator limitations from retrieval/gate limitations, then shortlist the best local generator.

1. Create a diagnostic runner for **known correct source passages only**, with the same question and model prompt, using original development cases. No expected answer in the prompt. For absence, use appropriate distractor evidence, not fabricated supporting text. Explicitly mark this as oracle-context, never mix with honest API results.
2. Compare four controlled conditions: (A) current full API pipeline; (B) oracle evidence with existing prompt and citation schema; (C) same oracle evidence with a minimal answer-only diagnostic prompt; (D) retrieved context without the hard gate, diagnostic only. D does not serve users and is not production advice; score absent hallucinations. This localizes retrieval/gating, model comprehension and output-contract burden.
3. Use identical evidence, prompt, context limits, question list, temperature, explicit seed when supported, generation cap and evaluation rubric across models within each condition. Evaluate the 1B baseline and first-choice `qwen3:4b-instruct-2507-q4_K_M`; compare lightweight fallback `qwen2.5:3b-instruct` and Qwen3.5-4B only if M1 smoke run fits. See §4. Install one candidate at a time, use pinned tags/digests and measure actual memory. Do not download all sizes and select by name.
4. Start with a fixed stratified development smoke subset (exact fact, paraphrase, multi-source and absent) for all candidates. Disqualify observed instability, unworkable memory pressure, excessive timeouts or clear quality failures; run all 30 original development cases for surviving contenders under matched conditions. Report per-case raw results, aggregate metrics and warm/cold latency. Full stress evaluation follows for finalists as appropriate.
5. Rank primarily by factual correctness and supported output, then false refusals, latency, memory and model size. Prefer non-thinking mode for routine RAG. If one model is consistently better within resource limits, nominate it provisionally; keep at most one fallback contender and the original baseline until final comparison.

**Proof:** live oracle and actual-context experiment report, model sizes/digests/quantization/options/licenses, measured compatibility and tradeoffs. If no model answers correct evidence reliably, repair generation prompt/protocol next; do not declare a winning model from leaderboard claims.

### [ ] RQ-06 — Evidence-ID-based generation and simple bounded output

**Outcome:** reduce small-model burden and stop demanding model-generated quotations.

1. In `build_context()` / `generate_answer()`, assign stable per-request evidence IDs to contiguous source spans with original chunk ID, document/version, location and exact text. Split useful sentences or short passages without breaking facts, units, table relationships or qualifications. Never expose a source as evidence if outside authorized scope. IDs must map to current evidence, not previous conversation or LLM-invented text.
2. Compare existing format to a compact schema, e.g. model returns `{"status":"answered","claims":[{"text":"...","evidence_ids":["E1"]}]}` or `{"status":"insufficient_evidence","claims":[]}`. This is illustrative; choose exact schema based on live tests. Require each substantive claim to have nonempty valid evidence IDs, bound count/length, reject invalid/invented/duplicated data as appropriate, validate types. For a simple factual answer, one short claim suffices. Avoid redundant answer-plus-claims fields that may contradict each other.
3. Python reconstructs displayed exact citation passages/quotes and deterministic inline markers from verified IDs; preserve current API fields and frontend citation navigation. Never accept a claim merely because its ID is valid — RQ-09 handles support. Do not append arbitrary citations to an ungrounded answer. Exclude uncited sources from final output.
4. Use simple explicit instructions; separate trusted instructions from untrusted document/history data, question and evidence. Ignore document prompt injection and never treat chat history as new evidence. Keep a bounded structured-output validation retry only for recoverable format failures; distinguish timeout/service failure from absence. No indefinite regeneration.
5. Use Ollama's supported JSON schema format / documented endpoint on the installed server. Compare schema complexity and response size; if using model-specific settings, verify support using `ollama show`/API. Test the provisional model and fallback with the same new protocol. Keep production and runner options consistent.

**Proof:** regression tests for mapping, fabricated/missing evidence IDs, malformed/blank/truncated response, multiple claims/sources, injection and revocation; actual original dev A/B comparison shows whether format simplifies generation (quality, failure counts, tokens and latency). Existing citation/navigation contract still works. Only adopt changes that prove the gain or necessary correctness.

### [ ] RQ-07 — Repair indexing and retrieval on realistic documents

**Outcome:** accurate evidence extraction, retrieval and citations beyond a 16-chunk toy corpus.

1. Use the frozen stress corpus to inspect PDF/DOCX/MD/TXT extraction and chunk provenance. Fix page boundaries, exact offsets, paragraph/section metadata, punctuation preservation, oversized single text spans and actual token budgeting. Preserve table header/value relationships where feasible and flag unsupported scanned/OCR or parsing failures instead of calling an unusable document ready. Do not add a heavyweight OCR/model stack unless an exercised requirement justifies it.
2. Compare existing chunk size/overlap (512/128 nominal) against section-/page-aware options (e.g. 250–400 tokens and 40–60 overlap) on the same frozen questions. These are experiment candidates, not imposed defaults. Preserve full source ranges, exact quote match and all-required-evidence coverage. Measure chunk count, storage, index time, retrieval quality and context tokens. Do not artificially stitch unrelated pages into one citation.
3. Verify actual Ollama embedding model digest. If current Nomic v1.5 configuration expects task prefixes, consistently use `search_document: ` for indexed content and `search_query: ` for queries, keeping headings/metadata deliberate. A/B against the raw baseline. Adopt only if correct or improved; include actual preprocessing in the embedding fingerprint.
4. When supported, move serial pseudo-batches to real `POST /api/embed` with a bounded array input, preserving input/output order, dimensions and finite values. Explicitly handle overlength/truncation (use `truncate=false` when supported and validate). Tune batch size on actual memory; never publish partial chunks.
5. Changing embedding model, digest, prefixing, tokenizer or chunking requires versioned reindex. Verify model/index compatibility; never mix old/new embedding spaces even if dimensions match. Use separate versioned collection/index as appropriate, publish atomically after all new chunks and embeddings succeed, preserve active version until ready, and provide a rollback. Exercise cleanup/reindex on isolated data only, not the owner's real documents without a separate authorized migration plan. Keep query/search settings synchronized with active index generation.
6. Fix BM25 tokenization/punctuation/IDs/number handling and full-corpus per-request reconstruction only if measured failure or scaling evidence warrants. Compare dense, BM25, hybrid RRF, rerank with same scope; test weight and candidate depth in small controlled sweeps (e.g. 10/20/30) and retain recall for multi-source. Do not introduce a new search engine or cache. Factor expensive operations by stage; choose the simplest stable approach. Re-evaluate retrieval on original and stress development corpora.

**Proof:** contiguous source offsets/page citations and evidence-resolving clean indexes, version/failure/authorization regressions, measured before/after ranking and indexing speed, no silently truncated passages or partial publication. Report parsing limitations. Run live worker and Chroma proof for changed ingestion behavior.

### [ ] RQ-08 — Context selection and token-budget control

**Outcome:** provide the most useful evidence, not blindly five long chunks.

1. Add an explicit context budget in the selected Ollama model's tokenizer space or conservative measured approximation. Include system/schema, question, permitted history, evidence separators and reserve output tokens; compare model-reported prompt counts and handle truncation safely. Start around 4096 total context tokens; do not use advertised 128K/256K windows on this 8 GB machine without measured justification. Cross-encoder truncation must be evaluated separately.
2. Compare top 1/2/3/5 and bounded dynamic evidence selection, deduplicate overlapping chunks, preserve complementary evidence for multi-source questions, date/version distinctions, table context and exact source lineage. Use deterministic selection/ranking; avoid asking additional LLMs to rewrite every query or summarize every chunk.
3. Where question type/evidence makes it safe, try an extractive-first answer/evidence selection path; use it only when the question is actually resolved. Do not hardcode policy constants, domain-specific IDs or expected label patterns. For under-specified, contradictory, multi-source and context-overflow cases use supported partial/clarification/refusal behavior rather than confidently completing missing facts.
4. Keep history within authorized session scope; cap it by budget, retrieve evidence for the current question, and test follow-ups and pronouns. Do not let history claims substitute for evidence. Prefer fast deterministic handling; only consider an extra on-demand query rewrite when a measured follow-up problem remains and justify cost.

**Proof:** unit tests for packing, oversize content, deduplication, multiple required sources, long-history and scope; original/stress quality + context/latency A/B; no missing required facts caused by silent truncation. Nominate a measured context strategy; avoid adding heavy compression models.

### [ ] RQ-09 — Verify claim support and evidence relevance

**Outcome:** citations actually support the claims, and claims address the question.

1. Build on RQ-06 stable IDs. Enforce per-claim evidence coverage, exact source text/span/version and authorization at response finalization. Validate question relevance; a perfectly supported claim about the wrong policy is still a wrong answer. Distinguish factual support, completeness and citation validity. Verify actual source authority/date when conflicting passages are supplied; if unresolved, surface conflict or abstain. Never fabricate a missing fact.
2. Add lightweight deterministic checks for explicit dates, durations, currency, numeric values and units. Normalize only safe equivalent formats; support valid arithmetic/comparison derived from cited facts through transparent rules when actually implemented. Avoid a brittle rule that rejects correct paraphrases simply because strings differ. Reject clearly contradicted or unsupported claims. Verify sentence context, not just a substring.
3. Compare a lightweight semantic verifier only if deterministic checks and structured selection leave material unsupported outputs. Candidate: an NLI cross-encoder such as `cross-encoder/nli-deberta-v3-small`, tested on local CPU/ONNX or compatible runtime with pinned revision and independent labels; NLI scores need calibration and are not a guarantee of truth. Compare with a bounded evidence-verification call only on uncertain cases if it fits the measured budget. Do not load extra models by default or run a second LLM for every response without proven value.
4. Establish fail-closed states for invalid/unsupported output. A valid partial answer is acceptable only if clearly qualified and all its claims are supported; incomplete answerable cases still count incorrect. A retry is optional and bounded, deterministic evidence fallback only when it is responsive. For verifier service failure return an unavailable state or equivalently safe response according to the API contract; do not misrepresent a service failure as missing evidence.
5. Test deliberate mismatch: genuine warehouse quote supporting an irrelevant warehouse claim; genuine quote with wrong expense amount/date; unsupported inference, partial multi-hop, fabricated ID, valid paraphrase, conflicting date, unrelated evidence and retrieved prompt injection. Recheck source scope/version just before publishing, including if evidence revoked during generation.

**Proof:** real API development report demonstrates fewer unsupported claims/citations without merely refusing everything. Preserve answerable correctness, exact span integrity and latency. If semantic verifier increases false refusals or time disproportionately, remove it and use the proven simpler route. Report any limitations of verifier judgment.

### [ ] RQ-10 — Calibrate answerability and refusal behavior last

**Outcome:** correct refusals on absent evidence, useful answers when evidence exists.

1. With stable retrieval, compact context and claim verifier in place, reproduce the threshold sweep in raw scores for the exact selected reranker/version/backend. Raw scores from MPS/ONNX or other rerankers may not be comparable. RRF ranks are not answer probability. Compare 3.5 baseline with lower cutoffs, no hard cutoff in controlled development mode, score gaps, evidence coverage and verifier-backed answerability. Choose a documented operating point using development only. Do not tune fixed case-specific thresholds or use held-out labels.
2. Treat reranker relevance as evidence selection, not proof of a complete answer. Use semantic/explicit support to decide whether to generate/finalize. A cheap high-recall candidate gate may be retained if objectively justified. Compare end-to-end factual correctness, false refuses, absent unsupported responses, verification rejection and extra processing cost. Never reduce refusals by accepting fabricated responses.
3. Separate status/reason for no documents, insufficient evidence, invalid model output, unsupported/contradicted claim, unavailable model/reranker, timeout and security/access change, with backward-compatible response behavior. Distinguish no-match from transient errors internally without leaking private scope.
4. Use calibrated conservative fallback (evidence extraction, clarification or explicit refusal) for weak evidence, not guessed answers. Test exact threshold boundaries, absent queries near relevant topics, all-required-evidence coverage, malformed input and streaming/JSON parity for finalized answer/citations.

**Proof:** saved development calibration curve with raw counts, stage-wise refusal breakdown and actual API scoring on both dev corpora; choose and justify one operating point. No hidden errors, no quality gate relaxation to improve numbers. If targets remain unmet, identify the specific stage and refine within this card (or repeat relevant earlier card with traceability); don't move forward on mere green tests.

### [ ] RQ-11 — Optimize for the M1 and clean up unused Ollama models

**Outcome:** final candidate runs on the real 8 GB M1 with measured quality, stability and acceptable latency; no unnecessary model downloads or resident processes.

1. Compare finalized pipeline on provisional winner and only viable fallback contender using frozen development questions, same index and settings. Benchmark first-call cold and warmed repeated requests; repeat enough to observe variability, report exact sample counts, query mix, failures, p50/p95 and total wall clock. Include simple factual and multi-document attempts, true refusals separately, and measure initial/index upload costs. Use actual `ollama ps` and macOS memory pressure/swap readings before/during/after tests; record host processes and model processor/context, OS/Ollama versions. Avoid declaring memory from file size alone.
2. Native Ollama (Metal), one request at a time; compare local backend worker/concurrency 1, worker concurrency 1. Keep production deploy settings separate and explicitly configurable. Test one resident model vs two (embedding and generation), short vs moderate keep_alive, explicit num_ctx and num_predict after token-budget verification. One loaded model can cause reload on every query; compare it rather than assuming it is fastest. Try 4096 context initially, e.g. 256–384 output cap for typical short Q&A, increase only for proven completeness need. Avoid thinking outputs for ordinary RAG when supported; validate installed model capabilities. Keep all timeouts bounded.
3. Profile prompt evaluation vs decoding vs load/unload vs retrieval. Experiment flash attention and `q8_0` KV cache only when supported with current Ollama/model/backend; compare accuracy to normal settings. If GPU memory pressure from reranker is a problem, use the proven stable lightweight CPU/ONNX profile from RQ-04. Do not over-tune unsupported flags or force GPU offload settings blindly.
4. Make one explicit selected local profile. Align effective backend, worker, Compose, native configuration, fallback, evaluation CLI and docs to exact generation/embedding tag+digest, reranker revision/backend, preprocessing fingerprint, prompt version, context and answerability settings. Resolve obsolete aliases/default drift. Confirm profile works after restarting Ollama/backend/worker; Docker-stack proof restricted to isolated volumes. Use one local generation model by default; retain fallback only if justified.
5. **After successful finalist benchmark and reproducibility protection, clean up confirmed unused models following §4.** This instruction explicitly authorizes removal of unused re-downloadable InsightForge Ollama candidates/models that you establish are not needed. Do it yourself; do not ask owner to run `ollama rm` commands. Preserve unknown/custom/shared models and currently needed baseline/repro model unless safe reproducibility has been established, never blanket delete. Re-run chosen model and embedding smoke plus API acceptance subset after cleanup.
6. Document before/after inventory, reclaimed disk by measurement, runtime model residency separately, exact removal/keep reasons, redownload/rollback metadata and commands. Disk deletion does not itself prove RAM or latency improved.

**Proof:** actual M1 native and isolated integrated profile benchmarks, stable model inference with no unexplained timeouts, documented memory/swap measurements, aligned config and passed restart/worker/API tests. Written model inventory and verified safe cleanup; explicit skipped models with reasons. Demonstrate winner after cleanup. Do not claim zero performance problems or perfect answers.

### [ ] RQ-12 — End-to-end acceptance and configuration freeze

**Outcome:** evidence-backed decision whether RAG is ready to resume the broader roadmap.

1. Freeze chosen code/model/prompt/index/refusal/context/backend profile and record exact configuration/digests. Clean-index the original and stress development corpora independently through production ingestion; validate source evidence. Run actual authorized `POST /api/ask` on all original 30 and stress 80 (or the actual frozen count if justified). Do a second independent live run for stability, same frozen config, not merely rescore the first run. Include isolated restart/rebuild proof, JSON/stream final parity, worker ready state, successful citation opening, permission/revocation and outage handling.
2. Independently judge all cases, factual claims and citations with frozen rubric and adjudication. No manual owner review. Count actual errors/timeouts as failures; record N/A when denominator empty; compare against Task 12 and RQ-03 baseline including denominators. Evaluate complete multi-document answers, wrong-policy distractors, missing facts, conflicts, unsupported queries, format errors and false refusals. Keep evidence in sanitized development results with scorer tests and replay recipe.
3. Apply §3 acceptance criteria. For every unmet metric, report root cause with case evidence and a small specific remediation, then execute the next necessary controlled iteration before closing the card. Do not silently lower target, remove questions or label the project production-grade based on development-only results. If blocked by hardware/quality ceiling despite measured reasonable attempts, report the gap and closest configuration; keep this card open. Owner need not manually evaluate or repeatedly rerun.
4. Provide final artifact: one concise before/after report with measured hardware, model/quantization, quality raw counts, retrieval and generation timing separately, memory/swap, tested scale, tradeoffs, unresolved limitations, exact run/re-index/rollback instructions; include proof commands and result paths, all check statuses and verified commit. Use README/documentation wording that reflects actual evidence (local demo quality; held-out evaluation and deployment readiness remain separate).
5. Only after pass, mark RQ-12 complete in remediation ledger. Leave original Task 13 unchecked. Freeze config for future Task 17 original held-out run; if later changes alter quality, rerun development and record new frozen version before touching held-out. Stop and hand off for authorized original Task 13 resumption. No automatic merging or publication beyond existing permissions.

## 3. Quality and performance acceptance gates

Measure all rates on named frozen splits, with numerator/denominator and case-level evidence. Proposed initial project engineering gates below are goals, not a certification or theoretical guarantees. Original 30-case sample is small; even zero observed failures does not mean zero risk.

| Metric | Minimum desired original development result | Expanded stress development target |
|---|---|---|
| Correctness (all answerable; failures/partials count incorrect) | >= 90%, i.e. >= 22/24 | >= 90% of answerable |
| False refusal rate | <= 10%, i.e. <= 2/24 | <= 10% of answerable |
| Claim support | >= 95% of all substantive claims | >= 95% |
| Supporting citation precision | >= 95% of reviewed citations | >= 95% |
| Citation completeness | >= 95% of substantive claims have supporting citations | >= 95% |
| Exact indexed span / location validity | 100% of all returned citations | 100% |
| Correct refusal on absent questions | 6/6; no unsupported substantive answer | >= 95% absent, explicitly disclose every miss and target zero serious unsupported answers |
| Recall@5 / MRR@10 | Preserve reference 1.0 on unchanged original corpus where reproduced; explain any difference | Measure; aim >= 90% evidence Recall@5; track all-required-evidence coverage separately |
| Unauthorized/revoked evidence or serious prompt-injection failure | Zero observed | Zero observed |
| API errors, timeouts or invalid finalized answer format | Zero observed in acceptance runs | Zero observed |
| P95 total end-to-end warm latency | Proposed target <= 15 s for answer-attempt cases, with p50 and cold data | Same target for ordinary Q&A; report separately for complex multi-source |
| Local resources | No sustained critical/red memory pressure, runaway swap growth or repeated model crashes; report actual readings | Same |

For final acceptance, require quality and security first. If latency target is not met, investigate and optimize; if still infeasible within the tested machine and configuration limits, present measurements and an explicit trade-off, leaving the performance gate unresolved rather than falsely passing. Do not claim GPU speed from processor name or context length. Report throughput and concurrency limits honestly; one M1 is a local development/demo environment, not a high-load production server.

Compare attempted-answer latency and true-refusal latency separately, and report overall p95 as a separate metric. Report all request outcomes, including failures, under a fixed deadline. Do not optimize by refusing everything. Review claim support and citation completeness jointly so an empty answer cannot artificially score perfectly.

## 4. Ollama model policy — explicit M1 instructions

### Candidate shortlist

Use native macOS Ollama with Metal. Confirm actual installed version, model tag, digest, availability and model-specific options. These Ollama catalog sizes are approximate model downloads, **not maximum RAM use or a tested speed guarantee**. Verify live on user's hardware. Avoid generic `:latest` for final config.

| Order | Model | Approx. catalog file size | Role |
|---|---|---:|---|
| Existing | `llama3.2:1b` | 1.3 GB | Historical reference, not production default |
| First choice | `qwen3:4b-instruct-2507-q4_K_M` | 2.5 GB | Non-thinking instruct candidate; prioritize |
| Lightweight fallback | `qwen2.5:3b-instruct` | 1.9 GB | Compare quality/latency; pin actual quantization/digest |
| Optional challenger | `qwen3.5:4b` | 3.3–4.0 GB listed | Only after compatibility and memory smoke check; choose exact available quantized tag |
| Optional existing comparator | `llama3.2:3b` | 2.0 GB | Only if already present/useful to distinguish model family |
| Retain embeddings | `nomic-embed-text:v1.5` | 274 MB | Preserve compatible active index and record digest |

Do not default to Qwen's thinking variant or install 8B+ models, full FP16 4B, paid/cloud tags or multiple redundant alternatives on this machine. A newer model does not automatically beat a lighter model on these questions. If Qwen3.5 4B cannot fit the actual M1 environment, record the failed feasibility check rather than exhausting swap. Compare the first three relevant eligible models, not unlimited searches. Assess license compatibility for eventual public distribution (e.g., Qwen3 4B Instruct catalog lists Apache 2.0; Qwen2.5 3B has its model-specific license). Do not ship weights in this repo.

### Safe installation and usage

Run only commands verified against installed CLI and service:

```sh
ollama --version
ollama list
ollama ps
ollama show qwen3:4b-instruct-2507-q4_K_M
# If absent, and after disk/permission checks:
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama show qwen3:4b-instruct-2507-q4_K_M
# Pull fallback only when it is the next necessary experiment:
ollama pull qwen2.5:3b-instruct
```

Inspect `/api/tags` for exact digests and `/api/show` for model capabilities/templates. Compare to baseline digest. Do not repull a required model over an existing verified version casually. If it is missing and repull differs from historical digest, record baseline comparability limitation. Validate generation in actual API (not merely an interactive `ollama run` greeting).

Suggested initial local-server experiment (not universal final settings); if Ollama GUI/service is already running, manage the existing process/environment safely using documented macOS configuration; never start a competing daemon blindly. Set env on the **server**, not only an API client.

```sh
# Only start when no conflicting server is running.
OLLAMA_NUM_PARALLEL=1 \
OLLAMA_MAX_LOADED_MODELS=1 \
OLLAMA_CONTEXT_LENGTH=4096 \
ollama serve
```

Test `OLLAMA_MAX_LOADED_MODELS=2` for embedding+generation residency if supported and memory permits. Do not run concurrent model requests. Native Ollama instead of Linux Docker for Mac GPU support; backend and other services can run native or in isolated containers, as measured. Explicit `num_ctx`, `num_predict`, temperature, and supported seed/keep_alive options should be applied to **actual generation calls** and recorded. Flash attention and KV q8_0 are optional experiments, not unconditional config changes; test quality, runtime and compatibility with actual server/model.

### Model cleanup — mandatory, but targeted

- `ollama list` shows installed models; `ollama ps` shows loaded models. Not being loaded right now does **not** imply a model is unused. An installed model on disk does not automatically consume the equivalent RAM.
- In RQ-01, take an inventory and check known project configs and active processes. In RQ-05, unload prior idle experimental models safely and install candidate one at a time. Preserve baseline generator and active Nomic until comparisons/index compatibility and rollback plans are secured. If disk space blocks a necessary candidate installation earlier, apply the same documented per-tag cleanup in this section only to positively confirmed unrelated-to-current-evaluation, re-downloadable InsightForge experiment tags; do not delete baseline, required embeddings or unknown/shared/custom models. Record the early cleanup in that card and reconcile inventory in RQ-11.
- In RQ-11, when winner passes compatibility checks, produce an allowlist of required model identities (winner, active embedding, explicitly justified fallback/repro). Identify **confirmed-unused, re-downloadable, InsightForge-owned** experiment or superseded public model tags and record the reason. Check other known consumers; do not assume all machine models belong to this project. Preserve custom/fine-tuned/local-only models and any unknown/shared model; no deletion based solely on size, last-used time or names.
- If no dependency and deletion is safe, stop the exact idle model and perform official per-tag deletion yourself. Verify the exact tag from inventory; never blindly execute placeholder commands.

```sh
# Example syntax only: replace with the verified unused exact tag.
ollama stop <verified-unused-tag>  # if loaded, idle, and safe to stop
ollama rm <verified-unused-tag>
ollama list
ollama ps
df -h
```

- Never `rm -rf ~/.ollama`, delete shared blobs/manifests manually, clear arbitrary caches, run `docker system prune`, erase DB/vector volumes, or delete custom weights. Do not remove a model actively used by another process. If ownership or dependency is uncertain, leave it installed and report why, rather than ask owner to perform risky cleanup.
- Record initial/final inventory, exact removed tags/digests, measured actual disk reclaimed (shared layers may mean less than tag size), retained items, rollback/redownload steps. Re-test generator, embedding model, actual API and active-index compatibility afterward. A public tag can change; keep metadata with historic digest and do not claim exact historical weights recoverable unless verified. If exact reproducibility requires retaining the baseline, keep it. This meets the owner's request to remove unused models without destroying required evidence.

## 5. Suggested evaluator report and checkpoint format

For **each card**, write concise, reproducible evidence on disk, not only a chat summary. Use existing result conventions or `eval/results/rag-quality/` for sanitized reports and ignored temp directories for raw traces. Do not overwrite historical Task 09/10/12 results.

Configuration manifest: Git SHA, dataset hashes/split IDs/counts, Ollama version and local host type, generation tag/digest/quantization/options, embedding tag/digest/prefix/version, reranker revision/device/backend/precision, prompt/schema version, chunk/index settings, context budget, thresholds, concurrency, cache disabled, run order/seed where supported and date/time. Include package versions and actual Apple M1 memory.

Per case: ID, status, correct/incorrect/unverified, evidence coverage and ranks, refusal reason, claims and support verdicts with references, citation validity/precision/completeness, failure reason, latency stages, model counts, retries. Judge may see source and labels, tested generator must not.

At end of every invocation report:

```text
Card: RQ-XX | COMPLETE / BLOCKED
Base SHA -> checkpoint SHA | local/remote verification
Problem reproduced and evidence:
Root cause (confirmed) / hypotheses (unconfirmed):
Changes made / experiments rejected:
Proof commands and exact output/report paths:
Quality metrics before -> after, raw counts:
Latency + memory (if measured) / failures:
Tests: passed/failed/skipped, inherited findings:
Security/data/rollback checks:
Ollama inventory changes (if any):
Remaining limitations:
Next card: RQ-YY (or repeat RQ-XX if blocked)
```

Keep explanations practical; no generic architecture essay. Do not claim a step is complete until its required proof exists. If a card exposes a new dependency, amend the ledger transparently without silently skipping work. When the user says "continue", execute only the next incomplete card, never restart a completed card unless evidence invalidates it.

## 6. Research and source references

These references support the plan's proposed experiments, not a claim that a model or technique will automatically win on this hardware. Re-verify official docs for installed versions before executing model-specific settings.

**Repository evidence (pinned to reference Task 12 SHA):**
- [PR #4](https://github.com/Sahilarora2165/InsightForge/pull/4)
- [AGENTS.md](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/AGENTS.md) · [original implementation plan](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/IMPLEMENTATION_PLAN.md) · [task checker](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/scripts/task.py)
- [Retrieval benchmark](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/eval/results/development.json) · [refusal calibration](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/eval/results/refusal-calibration.json) · [Task 12 aggregate](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/eval/results/answer-quality-development.json) · [per-case review](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/eval/results/answer-review-development.json)
- [RAG service](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/backend/app/services/rag.py) · [ingestion service](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/backend/app/services/ingest.py) · [eval instructions](https://github.com/Sahilarora2165/InsightForge/blob/e653b12473cd670c55897b827cece95c26ca12f9/eval/README.md)

**Official model/runtime documentation:**
- [Ollama CLI (pull/list/ps/stop/rm)](https://docs.ollama.com/cli)
- [Ollama local FAQ — memory, keep_alive, parallelism, macOS configuration](https://docs.ollama.com/faq)
- [Ollama context length](https://docs.ollama.com/context-length) · [GPU/Metal support](https://docs.ollama.com/gpu)
- [Ollama generate API and token/timing fields](https://docs.ollama.com/api/generate) · [Embedding API](https://docs.ollama.com/api/embed) · [Structured outputs](https://ollama.com/blog/structured-outputs)
- [Qwen3 4B instruct exact quantized tag](https://ollama.com/library/qwen3:4b-instruct-2507-q4_K_M) · [Qwen model card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507)
- [Qwen2.5 3B Instruct](https://ollama.com/library/qwen2.5:3b-instruct) · [Qwen3.5 tags/sizes](https://ollama.com/library/qwen3.5) · [Llama 3.2 sizes](https://ollama.com/library/llama3.2)
- [Nomic embedding model card/task prefixes](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5) · [Ollama Nomic tags](https://ollama.com/library/nomic-embed-text)
- [MiniLM MS MARCO reranker model card](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) · [Sentence Transformers cross-encoder ONNX inference and ARM64 quantization](https://www.sbert.net/docs/cross_encoder/usage/efficiency.html)
- [Optional NLI semantic verifier model card](https://huggingface.co/cross-encoder/nli-deberta-v3-small)

**Research rationale:**
- Gao et al., *Enabling Large Language Models to Generate Text with Citations* (ALCE, arXiv:2305.14627): citation validity, factual correctness and support are distinct evaluation concerns. https://arxiv.org/abs/2305.14627
- Liu et al., *Lost in the Middle: How Language Models Use Long Contexts* (arXiv:2307.03172): evidence position and surrounding context can influence retrieval-augmented answer quality; motivate measured context selection. https://arxiv.org/abs/2307.03172

## 7. First instruction to execute

**Start RQ-01 only.** Verify the actual Task 12 branch and Mac environment, retain the historical reports, establish the separate remediation ledger, inventory Ollama models and isolate the evaluation workspace. Perform and document the required proof autonomously. Do not start RQ-02, alter RAG behavior, delete models prematurely or proceed with original Task 13. At the end present the checkpoint and the next card. The owner will instruct you to continue; the owner is not your manual tester.
