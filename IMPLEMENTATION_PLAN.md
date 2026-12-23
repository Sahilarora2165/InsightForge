# IMPLEMENTATION_PLAN.md — InsightForge 2.0 ordered migration plan

**Execution rule:** Complete one phase at a time. Do not start the next phase until the current phase's acceptance checks pass. Commit or create a clear Git checkpoint between phases.

**Target:** Replace the Flask/Chroma implementation with FastAPI + PostgreSQL/pgvector while preserving the current React product and making RAG measurable.  
**Do not:** rewrite the frontend, add agents, add paid APIs, add semantic caching, or refactor unrelated code.

---

## Phase 0 — Protect the repository and establish a baseline

**Why first:** The project already contains a working UI, a Flask API, database models, tests and sample data. A blind rewrite can destroy working functionality or local data.

### Tasks

- [ ] Inspect `git status`, current branch and latest commit. Do not overwrite user changes.
- [ ] Create a migration branch such as `refactor/insightforge-fastapi-v2`.
- [ ] Make a local backup of any PostgreSQL database, SQLite database, upload directory and Chroma data that may contain useful records. Do not commit backups.
- [ ] Inspect `frontend/src/api/index.ts`, `frontend/src/types/` and all page callers. Create a list of API routes and response fields the UI currently consumes.
- [ ] Run existing backend tests, frontend type-check/build, lint and Docker build where possible. Record failures before making changes.
- [ ] Inspect current models and migrations. Map existing entities to the target model in `PROJECT_SPEC.md`.
- [ ] Inspect the current Celery task module, upload route, RAG service and Docker Compose. Confirm which flows actually execute.
- [ ] Identify tracked runtime artifacts such as `backend/data/chroma`, uploaded PDFs, `.db` files, logs, model files or local `.env` files. Do not delete them during this phase.
- [ ] Create a short `MIGRATION_NOTES.md` only if needed to record endpoint/schema compatibility decisions.

### Acceptance checks

- [ ] Working tree is understood and user changes are safe.
- [ ] A rollback branch/checkpoint exists.
- [ ] Baseline failures are recorded.
- [ ] Frontend route/contract inventory exists.
- [ ] No code has been deleted or data reset.

**Stop here if the baseline or data state is unclear. Report the blocker instead of guessing.**

---

## Phase 1 — FastAPI application foundation

**Goal:** Introduce a running FastAPI application without changing the RAG algorithm or database backend in the same step.

### Tasks

- [ ] Replace Flask app bootstrap with FastAPI app bootstrap in a controlled way.
- [ ] Add typed settings using Pydantic Settings. Fail fast on missing production secrets; safe development defaults must not be used in production mode.
- [ ] Add a request-scoped SQLAlchemy 2.x session dependency. Ensure sessions close after each request and transactions roll back on exceptions.
- [ ] Add authentication dependency that validates the existing Bearer JWT contract.
- [ ] Add consistent error response handling and request IDs.
- [ ] Add `/health/live` and `/health/ready`. Readiness should check required dependencies, not merely return a constant success.
- [ ] Add `/docs` through FastAPI's generated OpenAPI docs.
- [ ] Keep route prefixes and response shapes used by the frontend. Move route groups one at a time.
- [ ] Remove Flask-specific imports/extensions only after the equivalent FastAPI route and tests exist.
- [ ] Do not implement vector search or Celery integration in this phase unless needed to make a minimal smoke-tested route run.

### Acceptance checks

- [ ] FastAPI starts locally and in Docker.
- [ ] `/health/live`, `/health/ready` and `/docs` work.
- [ ] One protected test route rejects missing/invalid JWT and accepts valid JWT.
- [ ] Frontend can reach the API base URL.
- [ ] Existing login/refresh flow has an integration test or a documented compatibility blocker.
- [ ] No Flask code remains on the active request path after cutover; temporary unused files are clearly documented until the phase is complete.

---

## Phase 2 — Database foundation: SQLAlchemy 2.x + PostgreSQL + pgvector

**Goal:** Make PostgreSQL the single source of truth for relational records, chunk content, vectors and full-text search.

### Tasks

- [ ] Add a PostgreSQL Docker image containing the pgvector extension, matching one pinned PostgreSQL major version used by local development and CI.
- [ ] Add the `vector` extension in an Alembic migration.
- [ ] Create SQLAlchemy 2.x declarative models based on `PROJECT_SPEC.md`.
- [ ] Preserve users, collections, collection members, documents, chunks, QA history, audit logs and revoked tokens only where required by existing workflows.
- [ ] Use UUID IDs, UTC timestamps, foreign keys, unique constraints and indexes.
- [ ] Add `vector(384)` for `all-MiniLM-L6-v2`; make the model name and dimension a paired configuration. Validate actual embedding dimension before insert.
- [ ] Add a stored `tsvector` column for chunk text and a GIN index. Use a fixed documented text-search configuration.
- [ ] Add B-tree indexes for collection/document joins and access filters.
- [ ] Create Alembic migrations. Never use `metadata.create_all()` as the production schema migration mechanism.
- [ ] Create a local database initialization command that enables extensions and runs migrations.
- [ ] Configure tests to use PostgreSQL+pgvector. Do not rely on SQLite for vector/full-text integration tests.
- [ ] Keep existing data safe. If old schema cannot be migrated cleanly, use a separate v2 database and write a deliberate export/reindex path. Do not drop the old database.

### Acceptance checks

- [ ] Empty database can be created entirely through migrations.
- [ ] User/collection/document/chunk foreign keys and unique constraints work.
- [ ] pgvector extension is available and a test vector can be inserted/queried.
- [ ] Full-text search index is populated and a test query can find known text.
- [ ] PostgreSQL integration tests pass.
- [ ] Re-running migrations is safe and leaves schema unchanged.

---

## Phase 3 — Authentication, collection permissions and tenant isolation

**Goal:** Prove that users can only access documents and conversations they are allowed to access before any RAG work is connected.

### Tasks

- [ ] Port register, login, refresh, logout, current-user and password-change endpoints.
- [ ] Preserve the frontend's JWT token field names and refresh behavior.
- [ ] Implement a current-user dependency based only on verified JWT claims plus database lookup where required.
- [ ] Implement reusable `require_collection_member`, `require_collection_role` and `get_accessible_document` helpers. Keep these simple and directly testable.
- [ ] Ensure every user has a personal default collection.
- [ ] Implement owner/editor/viewer permissions exactly as stated in `PROJECT_SPEC.md`.
- [ ] Port list/create/get/update/delete collection and member endpoints.
- [ ] Fix shared-collection access semantics: members can access documents in their shared collection even if another member uploaded them.
- [ ] Every document detail/download/reprocess/delete endpoint must use collection membership/role checks, not only `uploaded_by` checks.
- [ ] Ensure document list queries are scoped to the current user's own default collection or explicitly requested collections where membership is verified.
- [ ] Add tests for every role and cross-user access scenario.

### Acceptance checks

- [ ] User A cannot access User B's private collection or documents.
- [ ] A viewer can read/query but cannot upload/delete/manage collection members.
- [ ] An editor can read/query/upload but cannot change collection membership/ownership.
- [ ] An owner can manage the collection and its members.
- [ ] A shared collection member can access documents uploaded by another member of that same collection.
- [ ] User IDs or roles submitted in request bodies cannot override the authenticated identity.
- [ ] All authorization tests run against PostgreSQL.

**Do not connect retrieval until these tests pass.**

---

## Phase 4 — Document upload and asynchronous ingestion

**Goal:** Make the Celery worker genuinely responsible for file processing. The HTTP request must not parse documents or generate embeddings.

### Tasks

- [ ] Port document upload/list/detail/download/delete/reprocess endpoints.
- [ ] Validate extension, size, content type and empty-file conditions.
- [ ] Save files under generated UUID-based paths. Use one persistent volume mounted at the same absolute location in API and worker containers.
- [ ] Calculate SHA-256 and deduplicate only inside the same collection/access scope.
- [ ] Save a document row with `pending` status and commit it before queue submission.
- [ ] Enqueue the Celery task and return HTTP 202 immediately with document ID and `pending` state.
- [ ] If queue submission fails, mark the document failed with a safe actionable error; do not leave it pending forever.
- [ ] Implement worker task: pending → processing → processed/failed.
- [ ] Extract text for PDF/DOCX/TXT/Markdown and preserve page/paragraph metadata.
- [ ] Reject scanned/image-only or empty-text PDFs with a clear failure reason. Do not add OCR in this phase.
- [ ] Implement structure-aware chunking at the initial settings in `PROJECT_SPEC.md`.
- [ ] Generate embeddings using the configured local Sentence Transformers model. Validate vector dimension.
- [ ] Persist all chunks, embeddings and search vectors consistently. Use a transaction and clean handling for partial failures.
- [ ] Add bounded retry with exponential backoff for transient failures.
- [ ] Make processing idempotent. Re-running a document task must not duplicate chunks.
- [ ] Add a manual reprocess endpoint that queues the same idempotent task.
- [ ] Update frontend polling only if the current document polling cannot represent the new pending/processing/processed/failed state.

### Acceptance checks

- [ ] Upload returns before file extraction/embedding completes (HTTP 202).
- [ ] Worker receives and completes a document task.
- [ ] Frontend sees status changes without blocking the upload request.
- [ ] A valid document creates the expected chunks with page metadata and vectors.
- [ ] Invalid/empty document becomes failed with a readable error.
- [ ] A temporary worker/model failure can be retried within a bounded policy.
- [ ] Reprocessing the same document creates no duplicate chunks/vectors.
- [ ] Deleting a document removes database chunks/vectors and stored file safely.
- [ ] No document becomes searchable before its chunk/vector persistence succeeds.

---

## Phase 5 — Core RAG retrieval pipeline

**Goal:** Implement one transparent, tested pipeline. Do not add cache or conversation-memory complexity.

### Tasks

- [ ] Implement `embed_query()` using exactly the same embedding model/version and dimension as document ingestion.
- [ ] Implement collection-scoped dense retrieval using pgvector cosine distance.
- [ ] Implement collection-scoped PostgreSQL full-text search using `tsvector`, a GIN index and `ts_rank_cd`.
- [ ] Implement RRF with stable rank positions and deduplication by chunk ID.
- [ ] Implement cross-encoder reranking of fused candidates and keep top 5 evidence chunks.
- [ ] Load embedding/reranker models once per process. Add a documented fallback behavior if a model is unavailable; make the fallback visible in logs/metrics.
- [ ] Add a context builder that respects a configured context token budget and retains all source metadata.
- [ ] Add a local Ollama generation client with timeout, structured error handling and environment-configured model name.
- [ ] Write a grounded prompt that treats source text as untrusted data and tells the LLM to abstain when evidence is insufficient.
- [ ] Construct citations from database chunk rows, not from arbitrary LLM-produced identifiers.
- [ ] Persist question, answer, collection/session, citations, model and stage timings if the existing chat UI needs history.
- [ ] Port `/api/ask`, `/api/history` and `/api/sessions` contracts.
- [ ] Keep retrieval scoped by authorized collection in both dense and lexical SQL before `ORDER BY`/`LIMIT`.
- [ ] Do not implement response caching, semantic caching, BM25 or agents.

### Acceptance checks

- [ ] Dense search returns relevant chunks from the selected collection only.
- [ ] Full-text search returns lexical matches from the selected collection only.
- [ ] RRF ranks/deduplicates correctly (unit tests with fixed ranked lists).
- [ ] Cross-encoder reorders fixed examples as expected (mock in normal unit tests; optional real-model smoke test).
- [ ] Answer citations correspond to actual selected chunks and include document/page metadata.
- [ ] A question against an empty collection abstains safely.
- [ ] A question whose evidence is absent does not receive a fabricated factual answer in the curated test set.
- [ ] No unauthorized collection data appears in retrieved candidates, answers or citations.
- [ ] API request/response remains compatible with the frontend.

---

## Phase 6 — Evaluation dataset, metrics and reproducible experiments

**Goal:** Make retrieval improvements measurable. This is a core project feature, not optional polish.

### Tasks

- [ ] Select sample documents that can legally be committed as project fixtures. Do not commit private or copyrighted documents without permission.
- [ ] Prepare 30–50 manually verified question cases initially; expand to 50–100 when the first set is reliable.
- [ ] Store cases in `backend/evaluation/dataset.jsonl` with case ID, question, expected answer, relevant chunk/source keys and `should_abstain`.
- [ ] Make chunk/source identifiers stable across re-ingestion, or use a stable source key based on file checksum, page and chunk index.
- [ ] Implement Recall@5, MRR@10 and nDCG@10 with unit tests on known ranking examples.
- [ ] Implement citation correctness and abstention accuracy checks.
- [ ] Add an evaluation runner that can run dense-only, lexical-only, hybrid+RRF, and hybrid+RRF+reranking configurations against the same dataset.
- [ ] Record stage timings and calculate mean, p50 and p95 where sample counts permit.
- [ ] Save structured results to JSON and a human-readable Markdown report.
- [ ] Add optional RAGAS evaluation using a local Ollama judge only after deterministic retrieval metrics work. Keep it out of regular CI.
- [ ] Record model names, chunk settings, top-k settings, dataset version, hardware and date with every report.

### Acceptance checks

- [ ] Metric functions have deterministic unit tests.
- [ ] Evaluation runner completes against the local test corpus.
- [ ] All four retrieval configurations produce comparable output files.
- [ ] Reports contain sample count and real computed scores, not hardcoded example numbers.
- [ ] A reader can explain which retrieval configuration performs better and where it fails.
- [ ] No paid LLM API is used.

---

## Phase 7 — Reliability, observability, CI and Docker cleanup

**Goal:** Make the project reproducible and prove the key workflows automatically.

### Tasks

- [ ] Add structured logs with request IDs and Celery task IDs. Do not log passwords, JWTs, raw document contents or secrets.
- [ ] Record stage-level query timings and ingestion durations.
- [ ] Add liveness/readiness checks for FastAPI and required dependencies.
- [ ] Add API integration tests for auth, upload lifecycle, ask, citations, collections, roles, history and feedback.
- [ ] Add PostgreSQL+pgvector service to GitHub Actions. Enable the extension before tests.
- [ ] Make Ruff, pytest, frontend type-check/build and Docker image build required gates. Remove `continue-on-error: true` from mandatory jobs.
- [ ] Keep the default CI path independent of downloading LLM/reranker weights. Mock those calls.
- [ ] Add optional manual command for local model end-to-end smoke test.
- [ ] Update Docker Compose to run `db`, `redis`, `api`, `worker` and `frontend`. Remove Chroma service only after pgvector implementation passes.
- [ ] Pin compatible Docker image major versions. Do not silently move PostgreSQL major versions with an existing data volume.
- [ ] Verify API and worker mount the same upload storage volume.
- [ ] Ensure production-mode configuration refuses weak default secrets and debug mode.

### Acceptance checks

- [ ] A fresh clone can be set up using the README.
- [ ] `docker compose up --build` starts the documented services.
- [ ] Migrations apply on a fresh PostgreSQL+pgvector database.
- [ ] Backend tests, frontend checks and Docker builds pass in CI.
- [ ] CI does not silently ignore failure of required quality checks.
- [ ] Logs allow one request/task to be traced without exposing private content.
- [ ] Liveness and readiness endpoints return truthful status.

---

## Phase 8 — Cutover, remove dead code, docs and demo

**Goal:** Finish with one understandable codebase, not a half-migrated hybrid.

### Tasks

- [ ] Verify the frontend works against the FastAPI backend for login, upload, status polling, collections, query, citations, history and feedback. Verify admin pages if they remain in scope.
- [ ] Run the full backend test suite, frontend type-check/build, evaluation runner and Docker build from a clean checkout.
- [ ] Reindex required sample documents from original files into pgvector. Do not attempt to rely on the old Chroma binary store as the new source of truth.
- [ ] Keep a backup of old relational data/Chroma data until the new version has been verified. Do not delete user data without approval.
- [ ] Remove Flask packages, Flask extensions, Flask application code and obsolete configuration only after no active references remain.
- [ ] Remove ChromaDB, `rank-bm25`, pickle-based BM25 cache code and obsolete Redis cache code after proving they are unused.
- [ ] Remove tracked generated databases, vector files and local runtime artifacts from Git history/current tree only with care; add suitable `.gitignore` rules. Do not rewrite Git history unless explicitly requested.
- [ ] Update README architecture, screenshots, API examples, setup, model instructions, tests, evaluation results and known limitations.
- [ ] Ensure README uses the actual repo URL/path and contains no default production credentials or fake acceptance numbers.
- [ ] Add a short architecture decision record explaining why pgvector replaced Chroma and why the app uses hybrid search + RRF + reranking.
- [ ] Deploy a demo only if free hosting and model constraints make it viable. Otherwise document a reproducible local demo; do not spend time fighting expensive hosting.
- [ ] Update resume bullets only to match features that are implemented and tested.

### Final acceptance checklist

- [ ] FastAPI is the only active backend.
- [ ] Frontend core flows work.
- [ ] Celery ingestion is genuinely asynchronous and idempotent.
- [ ] PostgreSQL+pgvector stores chunks and embeddings.
- [ ] PostgreSQL full-text search is implemented and correctly named.
- [ ] Dense + lexical + RRF + reranking works.
- [ ] Citations are backend-derived and verifiable.
- [ ] Access-control and tenant-isolation tests pass.
- [ ] Evaluation produces genuine Recall@5, MRR@10, nDCG@10 and latency results.
- [ ] CI gates pass and use PostgreSQL+pgvector.
- [ ] Docker Compose starts from a clean setup.
- [ ] README describes the actual implementation, not the old Flask/Chroma state.
- [ ] No paid API key is required for the core demo.

---

## How the owner should ask an AI coding agent to work

Use one phase per request. Do not ask the agent to "finish all of InsightForge 2.0" in one prompt.

### First prompt — audit only

```text
Read AGENTS.md, PROJECT_SPEC.md and IMPLEMENTATION_PLAN.md fully.
Execute Phase 0 only. Do not modify application code. Inspect the repository, frontend API contracts, tests, data files and current Git state. Return the baseline report and migration map required by Phase 0. Do not start Phase 1.
```

### Subsequent prompt — one phase at a time

```text
Read AGENTS.md, PROJECT_SPEC.md and IMPLEMENTATION_PLAN.md.
Implement Phase <N> only. First inspect all relevant code and tests, state a plan of no more than 7 steps, then implement the smallest complete changes for this phase. Add/update tests as you go. Preserve frontend API contracts. Do not start later phases. Run the phase's acceptance checks and report exact commands and results. Do not claim a check passed unless it actually passed.
```

### When an AI agent starts making unnecessary changes

```text
Stop. Re-read AGENTS.md. Revert only the unrelated changes you introduced in this turn. Continue the current phase only. Do not add dependencies or features outside its acceptance checklist. Show the exact failing test or requirement that justifies each remaining change.
```

### When context/token budget is low

```text
Do not restart or re-explain the whole project. Read AGENTS.md and only the relevant sections of PROJECT_SPEC.md / the current IMPLEMENTATION_PLAN.md phase. Inspect git diff and the current phase checklist, then continue from the first unchecked item. Do not repeat completed work. Before stopping, update the checklist and report exact remaining tasks and test state.
```
