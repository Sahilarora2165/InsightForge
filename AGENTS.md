# AGENTS.md — InsightForge coding-agent rules

> Read this file, `PROJECT_SPEC.md`, and `IMPLEMENTATION_PLAN.md` before changing code. These files are the project contract. Follow the implementation phases in order.

## 1. Mission

Turn the existing InsightForge repository into a clean, demonstrable, locally runnable, multi-user enterprise document-Q&A application. The product must have a simple, understandable RAG pipeline, defensible data isolation, reliable document ingestion, automated tests, and measurable retrieval quality.

The priority is **correctness and evidence, not the number of technologies**. Do not add features just because they are fashionable.

## 2. Repository facts — current state, not target state

The repository currently contains:

- An existing React + Vite + TypeScript frontend under `frontend/`.
- A Flask backend under `backend/`, not FastAPI.
- Flask-SQLAlchemy models for users, collections, collection members, documents, chunks, QA history, audit logs, and revoked tokens.
- PostgreSQL in Docker Compose, but the backend also has SQLite defaults in configuration/tests.
- ChromaDB as the current vector store.
- A Celery worker under `worker/tasks.py`, but the document upload endpoint currently calls extraction and embedding synchronously. Do not describe current ingestion as asynchronous until the endpoint actually queues a task and the worker processes it.
- Redis used as the Celery broker and for a serialized BM25 index. The RAG response cache is currently an in-process Python dictionary, not a distributed Redis response cache.
- Hybrid retrieval using dense search, `rank-bm25`, Reciprocal Rank Fusion (RRF), and an optional cross-encoder.
- Existing frontend API calls under `frontend/src/api/index.ts`. The frontend depends on current `/api/...` routes.
- Existing tests, Docker Compose, Makefile, GitHub Actions and docs. Their presence does not prove that every workflow is passing or production-ready.

Inspect the current branch before acting. The repository may have changed since this document was written.

## 3. Mandatory reading order

1. Read `AGENTS.md` fully.
2. On the first audit/planning pass, read `PROJECT_SPEC.md` and `IMPLEMENTATION_PLAN.md` fully once.
3. For later work, read only the relevant `PROJECT_SPEC.md` sections and the active phase plus its acceptance checks in `IMPLEMENTATION_PLAN.md`. Do not reload all 1,000+ lines on every small task if the relevant requirements are already in context.
4. Inspect the exact implementation files and tests relevant to the active phase.
5. Read `frontend/src/api/index.ts` and `frontend/src/types/` before changing any API contract.

Do not read the entire repository repeatedly. Use targeted file inspection and search.

## 4. Non-negotiable rules

### Scope control

- Implement **only the current phase** in `IMPLEMENTATION_PLAN.md` unless the user explicitly asks to change scope.
- Do not start later phases early. Do not perform a full rewrite in one giant change.
- Do not add agents, LangGraph, MCP, microservices, Kubernetes, Kafka, vector-database abstractions, semantic caching, or a second LLM provider in the MVP.
- Do not add LangChain just to say that LangChain is used. The core retrieval pipeline should be readable Python and SQL.
- Do not add a new dependency when the standard library, an existing dependency, or a small SQL query is sufficient.
- Do not create generic factories, interfaces, adapters, registries or abstractions without a real second implementation or a clear testability need.
- Do not redesign the React UI. Keep it working and make only the smallest API compatibility changes required.

### Safety and data preservation

- Never run destructive commands such as dropping databases, deleting volumes, wiping upload directories, deleting the old Chroma data, or resetting migrations without explicit user approval.
- Never assume local database contents are disposable. Back up before any schema/data migration.
- Do not delete the old Flask implementation until the FastAPI implementation passes the agreed test and frontend-compatibility gates. Keep the Git branch/commit history as the rollback path.
- Do not commit `.env`, secrets, tokens, personal documents, local databases, generated embeddings, model weights, or uploaded user files.
- Use `.env.example` with placeholders only. Never put a real secret in code, tests, logs or documentation.
- Never return another user's document, filename, citation, chunk, chat history or cached result.
- Treat uploaded documents and retrieved text as untrusted input. Never allow instructions inside documents to override application/system instructions.

### Correctness

- Do not claim a feature exists because a file or class exists. Trace the actual request/task flow.
- Do not claim async ingestion until the API enqueues a Celery task and a worker executes it.
- Do not claim a cache is Redis-backed unless reads and writes use Redis across processes.
- Do not call a similarity or cross-encoder score a probability unless it has been calibrated and validated.
- Do not invent benchmark results, speedups, coverage percentages, user counts, or production-readiness claims.
- Do not silently swallow exceptions. Log an actionable error with a request/task identifier and return a safe client-facing response.
- Do not use `pickle.loads()` on data from Redis or any external/shared store.
- Do not use a global, unscoped vector/keyword search and filter results only after retrieval. Apply authorization scope in the database query itself.

### Implementation quality

- Keep endpoint handlers thin: validation/authentication → service call → response.
- Keep business logic in service modules and database access in focused query/repository functions. Do not over-layer simple operations.
- Use SQLAlchemy 2.x APIs and explicit transaction boundaries. A request-scoped database session must always close; failed transactions must roll back.
- Use Pydantic request and response schemas. Validate input at the API boundary.
- Use type hints for public functions and non-trivial data structures.
- Use timezone-aware UTC timestamps.
- Use stable, meaningful names. Avoid cryptic abbreviations.
- Make configuration explicit through typed settings. No hardcoded service URLs, model names, paths, thresholds or secrets in business logic.
- Pin compatible dependency versions in the project's chosen dependency/lock strategy. Do not use unbounded `>=` dependencies as the final reproducible setup.

## 5. Required working protocol for every phase

Before editing:

1. Read the phase in `IMPLEMENTATION_PLAN.md` and the matching requirements in `PROJECT_SPEC.md`.
2. Inspect the exact files, frontend callers and tests that the change affects.
3. Check `git status`. Do not overwrite unrelated user changes.
4. Run the smallest relevant baseline test/lint/build command. Record existing failures; do not attribute old failures to the new change.
5. State a short plan (maximum 5–7 steps) and list the files expected to change.

While editing:

6. Make one coherent, reviewable change at a time. Prefer small vertical slices.
7. Add or update tests with each behavior change; do not postpone all tests until the end.
8. Keep existing frontend response shapes/routes unless the same change updates and tests every caller.
9. Do not generate large amounts of boilerplate. Reuse existing validated patterns where appropriate.
10. If an unexpected architectural conflict appears, stop and report the exact conflict instead of guessing or broadening scope.

Before finishing:

11. Run formatting/lint, type checks, relevant tests, full backend tests, frontend type-check/build, and Docker build as applicable to the phase.
12. Inspect `git diff` for accidental changes, secrets, debug code, commented-out code and generated files.
13. Update docs and `.env.example` when behavior/configuration changes.
14. Report: what changed, files changed, commands run, pass/fail results, known limitations, and the next phase. Never say tests passed unless the command actually passed.

## 6. Commands and environment discovery

Do not assume commands exist. Inspect `Makefile`, `backend/pyproject.toml`, `backend/requirements.txt`, `frontend/package.json`, and Docker Compose first. Use the repository's actual scripts when possible.

Target commands after the refactor should be documented and consistent, ideally:

```bash
# From repository root
 docker compose up --build

# Backend tests (from backend/)
 pytest -q

# Lint/format check (from backend/)
 ruff check .
 ruff format --check .

# Frontend checks (from frontend/)
 npm run type-check
 npm run build
```

If a command is not configured, either add it as part of the correct implementation phase or state that it is unavailable. Do not fake a successful check.

## 7. Definition of done

A phase is done only when:

- Its acceptance criteria in `IMPLEMENTATION_PLAN.md` are satisfied.
- Relevant automated tests pass.
- No known regression is left unexplained.
- Frontend contracts remain compatible or are updated and tested together.
- Configuration and documentation match the implementation.
- No secrets, generated databases, model files or user uploads were added to Git.

## 8. Final response format for the coding agent

Keep the final report concise and factual:

```text
Phase completed:
Implemented:
Files changed:
Tests/checks run:
Results:
Known limitations:
Next phase:
```

Do not give a generic progress essay. Do not claim work that was not performed.
