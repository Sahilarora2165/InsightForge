# InsightForge | ordered delivery

Use `python3 scripts/task.py next` from the last published checkpoint. Each card is one locally verified branch stacked on its predecessor. Run CI and merge during final delivery. Keep IDs and headings stable. The former migration is archived in commit a63fd45. Evidence belongs in the PR or a reproducible report. Never mark work based on a mock when the proof requires live services.

## [x] 01 Restore a trustworthy PR baseline

Inspect .github/workflows/ci.yml, backend/tests/{conftest,test_ask}.py, frontend/package.json and docker-compose.yml. Run the current checks first. Compare stale ask/history paths, citations and status expectations with Flask routes and the React client. Isolate model calls using deterministic fixtures. Repair actual CI setup failures without changing product behavior. Build the worker from repository root with worker/Dockerfile. Run image checks on PRs too so planned checks do not skip. Record exact setup and commands in docs/testing.md.
Proof — fresh environments run the documented checks. Assert one successful answer and one explicit service failure separately. No blanket 200-or-503 acceptance. Verify all PR jobs, including images, complete successfully. If inherited issues require more work, isolate fixes in reviewable commits on this branch.

## [x] 02 Enforce document and collection permissions

Trace backend/app/api/documents.py, collection routes, membership models and the download caller. Centralize the role decision for list, detail, download, upload, delete, reprocess and membership. Preserve private legacy documents. Send authenticated downloads through the existing API client.
Proof — table-driven tests for owner, editor, viewer, outsider and revoked user. Assert denied operations have no side effects. In a browser open an allowed file and verify permission changes take effect.

## [x] 03 Share authorized retrieval across both ask routes

In backend/app/api/ask.py and services/rag.py resolve the allowed document set once per request. Apply it to Chroma metadata filters and the BM25 SQL query before ranking. Empty scope returns no results. Route JSON and stream through the same preparation function. Bypass existing answer and serialized BM25 caches until card 13. Remove unsafe pickle reads.
Proof — test two collections with a shared term, one shared document and one private document. Assert candidate IDs, prompt, stream, citations and JSON stay within scope. Include empty scope, revoked access and All Documents. Exercise both engines against an isolated Chroma instance and test DB.

## [x] 04 Keep chat history inside its original scope

Inspect _fetch_chat_history, QAHistory, session listing, feedback and frontend/src/pages/ChatPage.tsx. Bind conversations to the authenticated user and selected collection. Restore the scope on session selection. Check source access again before reusing, displaying or exporting history. Hide unverifiable legacy answers conservatively.
Proof — two users, session switches, membership removal and document deletion. Verify follow-up context, history, export and feedback. A revoked source never appears in a subsequent prompt.

## [x] 05 Make document readiness truthful

Trace services/ingest.py, rag.embed_chunks, worker/tasks.py and document reprocessing. Mark ready only after embeddings persist. Filter both retrieval paths by readiness. Use deterministic per-version chunk identities and idempotent vector writes. Roll back or clean up incomplete versions. Prevent late jobs from restoring deleted files. Include reversible migration if needed.
Proof — simulate failure after a partial embedding batch, retry twice, reprocess changed text and delete during processing. Verify exactly one searchable current version, no partial results and explicit failure state.

## [x] 06 Queue uploads and reprocessing

Replace inline extraction/embedding in documents.py with Celery dispatch after commit. Align worker imports, task registration, broker, DB and shared upload path with Compose. Return 202 with document ID and status. Handle dispatch failure. Bound retries to transient errors with backoff. Validate file type and size before queuing.
Proof — with a real worker stopped, upload a synthetic PDF and observe queued state. Start the worker and retrieve the indexed passage. Test broker failure, malformed input and reprocessing. Verify work executes outside Flask.

## [x] 07 Show real upload progress

Update frontend/src/pages/UploadPage.tsx, types and API wrapper for 202. Track by document ID. Poll individual status with bounded backoff and cleanup. Show queued, processing, ready and failed states with a permitted retry. Preserve existing routes.
Proof — browser test two identical filenames, a refresh, failed processing and retry. Stop polling on terminal state or unmount. Confirm a ready document answers a known question.

## [x] 08 Build the evaluation corpus

Create eval/ as an AI-audited corpus with licensed or original public sample documents and 50 JSONL questions. Include 40 answerable and 10 absent answers, exact terms, paraphrases, similar policies and multi-source cases. Record expected answer, stable evidence key (file digest, page, passage), should_abstain and fixed split. Reserve 20 cases including four refusals for final reporting.
Proof — add a validator and run it twice after clean indexing. Check unique IDs, resolvable evidence, split counts, no overlapping questions and empty evidence for refusals. Audit each case against its source with deterministic checks and an independent AI judge. Report corrections and uncertainty. Mark complete when references resolve and no critical errors remain.

## [x] 09 Compare retrieval strategies

Add a CLI in eval/ using production retrieval functions. Compare BM25, dense, hybrid RRF and hybrid plus cross-encoder on the same development queries. Request at least ten ranked candidates for MRR. Disable answer caching. Record model versions, corpus digest, parameters, hardware, warmups and per-query timing.
Proof — test hand-calculated Recall@5 and MRR@10 with misses and multiple relevant passages. Exclude absent answers from retrieval averages. Run all four modes on development data and save measured p50/p95 retrieval time, sample counts and failures. Never silently substitute a missing reranker.

## [x] 10 Calibrate refusals and fallback behavior

In rag.py separate RRF rank scores from reranker output. The current k=60 normalized fusion score cannot reach 0.4. Use development cases to select a documented threshold for each supported score space. If fallback lacks reliable evidence, return a clear unavailable state. Share decisions with streaming. Keep model errors distinct from insufficient evidence.
Proof — test boundary values, empty results, missing reranker, unsupported questions and document text containing instructions. Record false refusals and unsupported answers on development cases. Do not tune on the held-out set.

## [x] 11 Return verifiable citations

In build_context, generate_answer and ask map source IDs to exact indexed spans. Validate cited IDs and quoted text against supplied evidence before finalizing. Return only cited sources. Retry once or abstain on invalid references. Preserve legacy fields. Render page or paragraph and highlight the matching passage in ChatPage. Remove raw score percentages.
Proof — test a quote beyond character 200, invented source, inaccurate quote, two sources, no page and refusal. Open the correct passage from a real answer. Manually check each claim against its evidence on a development subset.

## [x] 12 Measure answer quality

Extend eval/ with an end-to-end runner and a review sheet. Score factual correctness against expected answers, supported factual claims / all factual claims, supporting citations / reviewed citations, correct refusals / absent questions and false refusals / answerable questions. Record denominators and mark empty denominators N/A. Separate human judgments from automatic span checks.
Proof — unit-test scoring on known examples. Review development outputs with evidence, record label disagreements and save an aggregate report. Keep final cases untouched until card 17.

The accepted RAG checkpoint is `8255fab`. Its live development evaluation reached 139/146 correct outcomes, with one new false refusal on a public-PDF question. See [the RAG quality handoff](docs/RAG_QUALITY_PROGRESS.md#accepted-rag-checkpoint) for the comparison and open limitations.

## [ ] 13 Add versioned Redis caching

Replace the process-local answer dictionary with opt-in exact-match JSON caching. Recheck access first. Key by user, authorized scope and version, question, model, prompt and retrieval settings. Bypass contextual follow-ups. Invalidate on document or membership changes including All Documents. Limit TTL and payload size. Restore BM25 caching only if measured useful, using safe data formats.
Proof — two processes share a hit. Verify misses after edits, deletion, revocation, changed settings and new context. Redis outage or corrupt data falls back to normal retrieval. Compare warm and cold latency separately.

## [ ] 14 Trace latency and failures

Add request IDs and structured timing around embedding, sparse and dense search, reranking, LLM, cache and ingestion. Include model-reported token counts when available. Add optional Langfuse via the compatible official SDK, disabled by default. Capture metadata only and bound export time. Update .env.example.
Proof — inspect one successful trace, refusal, timeout and cache hit. Verify IDs and timings, no raw content or tokens used for authentication, and continued operation with tracing disabled or unreachable.

## [ ] 15 Deliver reliable streaming

Use the existing /api/ask/stream route and authenticated fetch in ChatPage. Reuse JSON preparation, refusal and citation validation. Frame events with a JSON serializer. Distinguish provisional text from validated final output. Discard invalid drafts, support cancellation and persist a completed answer exactly once. Keep JSON fallback.
Proof — test split UTF-8 frames, quotes, timeout, abort, retry and refusal. Compare final sources and access controls with JSON. Verify first visible output and completion through the actual proxy in a browser.

## [ ] 16 Validate a deployable demo build

Use isolated Compose volumes and synthetic data. Verify migrations, health and readiness, worker registration, Chroma persistence and Ollama reachability. Document host Ollama setup for Mac and Linux. Pin tested image versions. Disable public registration and privileged demo actions, set resource limits and rate limits, require real configuration outside development.
Proof — clean build and restart, then automated login, upload, poll, ask, citation, refusal and permission checks. Test a dependency outage and recovery. Document restore and rollback without touching personal data.

## [ ] 17 Publish reproducible benchmark results

Freeze configuration and run the four retrieval modes and selected answer pipeline on the held-out split once. Report sample sizes, raw counts, review method, retrieval vs total p95, model and hardware. Separate cache hits. Generate a compact static comparison table or chart from real results in docs/ and link the report in README. Explain one failure and the latency trade-off.
Proof — regenerate the table from saved sanitized results, validate every number and review citations manually. Label small samples and any training overlap. Never change thresholds after seeing test results without a new holdout.

## [ ] 18 Package the founder demo

Correct README clone URL, prerequisites, ports and unsupported claims. Provide a public-data demo script with an exact lookup, a paraphrase, a citation click and an unanswerable question. Include a 90-second walkthrough, benchmark link and one redacted trace. Prepare deployment and rollback instructions. Confirm hosting destination, spending and publication permission before external deployment.
Proof — test instructions from a fresh checkout. Verify allowed demo behavior, limits and links in a separate browser session. Record the live URL only after checking it. If hosting or recording is pending, state the blocker and keep this card open.
