# PROJECT_SPEC.md — InsightForge target product and technical specification

**Status:** Target specification for InsightForge 2.0  
**Audience:** Coding agents and the project owner  
**Primary goal:** A focused, locally runnable, multi-user enterprise RAG product that demonstrates solid backend engineering and measurable retrieval quality.

---

## 1. Product definition

InsightForge is an internal knowledge platform. Employees upload company documents, organize them into private or shared collections, ask natural-language questions, and receive answers grounded in those documents with verifiable source citations.

The product must solve this real workflow:

1. A user signs in.
2. The user uploads PDF, DOCX, TXT or Markdown files into a collection.
3. The system processes files in a background worker and exposes processing status.
4. The user asks a question scoped to a collection they are allowed to access.
5. The system retrieves relevant evidence, reranks it, and generates an answer only from that evidence.
6. The answer includes source document and page/paragraph references.
7. The system abstains when there is insufficient evidence.
8. A user cannot see data from collections they are not authorized to access.
9. The project can measure retrieval quality, response quality proxies, latency and ingestion failures.

This is a document-Q&A platform, not a general-purpose chatbot or autonomous agent platform.

## 2. Product priorities

Priority order:

1. Correct tenant/collection authorization and data isolation.
2. Reliable upload and ingestion lifecycle.
3. Correct, explainable retrieval and citations.
4. Reproducible evaluation metrics.
5. Clean API, database design and tests.
6. Local deployment and clear documentation.
7. UI polish only where required to demonstrate the workflow.

A feature that weakens any higher-priority item must not be added.

## 3. Target stack — keep it small

| Concern | Target | Rule |
|---|---|---|
| API | FastAPI | Single backend application; typed request/response schemas |
| Runtime | Python 3.11 | Keep version consistent in Docker and CI |
| ORM | SQLAlchemy 2.x | Use a request-scoped synchronous `Session` initially |
| Validation/settings | Pydantic v2 + pydantic-settings | Validate API input and environment settings |
| Database | PostgreSQL | Single source of truth for users, collections, files, chunks and QA history |
| Vector search | pgvector | Store embeddings in PostgreSQL; use one configured embedding dimension |
| Keyword search | PostgreSQL Full-Text Search | Use `tsvector`, `websearch_to_tsquery` and a GIN index; this is not BM25 |
| Background jobs | Celery | Use for file extraction/embedding, not for simple request work |
| Broker | Redis | Use as Celery broker. Do not build a cache system in the first version |
| Embeddings | Local Sentence Transformers model | Default `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions); make model/dimension configurable together |
| Reranking | Local cross-encoder | Default `cross-encoder/ms-marco-MiniLM-L-6-v2`; load once per process/worker, not once per request |
| Generation | Ollama local model | No paid API or API key. Model name is environment-configurable |
| Document parsing | PyMuPDF + python-docx + standard text readers | Preserve page information wherever the file format supports it |
| Migrations | Alembic | All schema changes must be versioned |
| Tests | Pytest | Unit + PostgreSQL integration + authorization + API contract tests |
| Frontend | Existing React + Vite + TypeScript | Keep existing UI; adapt only necessary API integration |
| Packaging | Docker Compose | One command to run the application dependencies |
| CI | GitHub Actions | Required checks must fail the workflow when they fail |

### 3.1 Free/local operation

- Do not integrate OpenAI, Anthropic, Gemini, paid embedding APIs, paid vector databases or other metered services.
- Ollama runs locally or on a user-configured machine. The model must be configured with environment variables.
- Sentence Transformers models may need to be downloaded once from their public model repository. They run locally after download; this is not a paid inference API.
- Document the minimum practical machine requirements and allow a small Ollama model to be configured. Do not promise that all models run on every machine.
- Tests must not require downloading a large LLM or model. Unit/integration tests should mock external model calls; a separate optional local end-to-end command can test real Ollama and embedding models.

### 3.2 Explicitly excluded from v2 MVP

Do not implement these unless the owner changes scope:

- LangGraph, multi-agent workflows, autonomous agents or MCP.
- LangChain as a mandatory orchestration layer.
- Microservices or multiple backend APIs.
- Kubernetes, Kafka, event sourcing or distributed tracing infrastructure.
- Semantic response caching, BM25 index serialization or query cache.
- Multiple vector databases or provider abstraction frameworks.
- Complex conversation memory. Keep basic persisted chat history only if needed by the existing UI.
- OCR in the first pass. Scanned PDFs should be reported as unsupported/unreadable rather than silently producing empty chunks. OCR can be a later explicit feature.
- Billing, analytics dashboards unrelated to core RAG, or enterprise SSO.

---

## 4. Target architecture

Use a modular monolith: one FastAPI application, one PostgreSQL database, one Celery worker process, one Redis broker, one local LLM runtime, and the existing frontend.

```text
React frontend
     |
     v
FastAPI application
  |-- Authentication / authorization
  |-- Document + collection APIs
  |-- Query API
  |-- RAG orchestration service
  |      |-- Query embedding
  |      |-- Dense retrieval (pgvector)
  |      |-- Keyword retrieval (PostgreSQL FTS)
  |      |-- RRF fusion
  |      |-- Cross-encoder reranking
  |      |-- Evidence/context builder
  |      |-- Ollama generation
  |      |-- Citation construction
  |
  |-- SQLAlchemy repositories/services
  |
  +---- PostgreSQL + pgvector
  |
  +---- Redis broker ---- Celery worker
                              |-- extract text
                              |-- chunk text
                              |-- generate embeddings
                              +-- persist chunks/vectors

FastAPI and worker both access the same PostgreSQL database.
Uploaded files live in a persistent shared volume mounted at the same path in API and worker containers.
```

### 4.1 Architectural rules

- This is a modular monolith, not microservices.
- PostgreSQL is the source of truth. Do not duplicate document/chunk metadata in a second database.
- Store chunks and embeddings in PostgreSQL through pgvector. Remove ChromaDB only after the new path is tested and old data is backed up/reindexable.
- Redis is initially only the Celery broker. Do not implement response caching in v2 MVP.
- API routes should be thin. Put business logic in services.
- Do not make every endpoint `async def`. Use regular `def` endpoints with synchronous SQLAlchemy and synchronous dependencies. Use `async def` only for genuinely awaitable I/O.
- Use FastAPI dependency injection for request-scoped sessions and authenticated users.
- Load reusable model objects once per process through a controlled lifespan/resource pattern or an explicit process-level singleton. Do not reload a model per API request.
- Load embedding/reranker models in the worker process as well as the API process only where needed. A background worker must not import or start the FastAPI server.

## 5. Target folder structure

Keep the structure direct. Do not add folders beyond these without a concrete reason.

```text
backend/
  app/
    main.py
    core/
      config.py
      security.py
      logging.py
    db/
      base.py
      session.py
      models.py
    schemas/
      auth.py
      collection.py
      document.py
      query.py
    api/
      deps.py
      auth.py
      collections.py
      documents.py
      query.py
      feedback.py
      admin.py        # retain only if current UI needs it
    services/
      auth.py
      access.py
      documents.py
      ingestion.py
      retrieval.py
      reranking.py
      generation.py
      rag.py
    workers/
      celery_app.py
      tasks.py
    utils/
      files.py
  migrations/
  tests/
    conftest.py
    unit/
    integration/
  evaluation/
    dataset.jsonl
    run_retrieval_eval.py
    metrics.py
  Dockerfile
  pyproject.toml
  requirements.txt or pyproject dependency groups

frontend/                 # preserve existing React app
docker-compose.yml
.env.example
```

Do not keep two permanent implementations (`Flask` and `FastAPI`) after cutover. During migration, use Git history/branch as rollback rather than maintaining duplicate production code indefinitely.

---

## 6. Data model and access-control contract

Use UUID primary keys, timezone-aware UTC timestamps, foreign keys, explicit unique constraints and indexes.

### 6.1 Required entities

#### User

- `id`
- `email` (normalized lowercase, unique)
- `password_hash`
- `name`
- `is_admin` or a clearly defined global role
- `created_at`, `updated_at`

Use a secure password hash. Never store plaintext passwords.

#### Collection

- `id`
- `name`
- `description`
- `created_by` → User
- `is_default`
- `created_at`, `updated_at`

Every user must have one personal default collection. A shared collection is visible only to explicit members.

#### CollectionMember

- `collection_id` → Collection
- `user_id` → User
- `role`: `owner`, `editor` or `viewer`
- `created_at`
- Unique `(collection_id, user_id)`

Authorization:

- Owner: read, upload, delete documents, manage collection and members.
- Editor: read, ask, upload and manage documents in the collection; cannot change collection ownership or membership unless the existing product explicitly allows it.
- Viewer: read documents and ask questions only.
- Global admin: preserve existing admin functionality, but do not make an admin's query silently search every user's private documents. Any admin cross-collection access must be explicit and audited.

#### Document

- `id`
- `collection_id` → Collection (required)
- `uploaded_by` → User
- `original_filename`
- `storage_path` (generated safe path, never user-controlled path)
- `content_type`
- `file_size_bytes`
- `sha256`
- `status`: `pending`, `processing`, `processed`, `failed`
- `error_message` (safe, bounded; do not expose stack traces)
- `page_count`, `chunk_count`
- `created_at`, `processed_at`, `updated_at`
- Unique `(collection_id, sha256)` to deduplicate only within the same access scope.

Never return a duplicate document belonging to a different private collection/user. If the same checksum exists in the same shared collection, the user must already have passed membership authorization before receiving the existing document.

#### Chunk

- `id` (deterministic ID based on document checksum + chunker version + chunk index, or UUID if deterministic IDs are not feasible; explain the choice)
- `document_id` → Document
- `chunk_index`
- `content`
- `page_number` nullable
- `paragraph_number` nullable
- `token_count`
- `embedding` as pgvector `vector(384)` for the specified default embedding model
- `search_vector` as PostgreSQL `tsvector`, generated from chunk content using a fixed text-search configuration
- `created_at`
- Unique `(document_id, chunk_index)`

Index requirements:

- GIN index on `search_vector`.
- Vector index on `embedding` using cosine distance when justified by corpus size; start with exact search for small test corpora, then benchmark and add HNSW. Do not add approximate indexing without comparing recall and latency.
- B-tree indexes for `Document.collection_id`, `Document.uploaded_by`, `Chunk.document_id`, and foreign keys used in joins.
- Ensure the query filters by collection before top-k retrieval. Do not globally retrieve then filter in Python.

#### QAHistory / Feedback

Retain the fields needed by the current frontend: user, session, collection, question, answer, citations/source metadata, model name, per-stage timings, created timestamp and feedback. Avoid storing unnecessary prompt secrets or full environment data.

#### AuditLog / RevokedToken

Retain only if the current admin/security flows require them. Token revocation must be checked during authentication and expired revocation rows must be cleaned safely.

### 6.2 Tenant/collection isolation is mandatory

The effective access scope is the collection. Every document belongs to exactly one collection. A user's personal default collection is private; shared collections are accessible only to members.

For every operation, verify authorization in the backend:

- List/get/download/reprocess/delete a document.
- List collection documents.
- Ask a question against a collection.
- Retrieve dense and lexical search candidates.
- Read chat history and citations.
- Submit/read feedback.

Do not trust a `collection_id`, `document_id`, `user_id` or role sent by the frontend. Derive the authenticated user from the verified JWT and validate membership in the database.

**Critical retrieval rule:** both dense and keyword SQL queries must include the authorized collection ID in the SQL `WHERE`/join before ranking and limiting. RRF and reranking must receive only authorized candidates.

A shared collection member may read all documents in that collection according to their role, even if another member uploaded the file. A non-member must receive 403/404 according to the API's chosen resource-disclosure policy.

---

## 7. Document ingestion specification

### 7.1 Supported files for MVP

- PDF with extractable text (PyMuPDF).
- DOCX (python-docx).
- TXT.
- Markdown.

Reject unsupported extensions, oversized files and empty/unreadable content with a clear error. Do not claim OCR support. Do not silently mark a scanned/image-only PDF as successfully processed when no text was extracted.

### 7.2 Required flow

```text
POST /api/documents
  1. authenticate and verify collection upload permission
  2. validate file extension, size and content type
  3. save under generated UUID-based path in persistent shared storage
  4. calculate SHA-256
  5. create Document(status=pending) in PostgreSQL
  6. enqueue Celery task after DB commit
  7. return HTTP 202 with document_id, status and task identifier

Celery task
  1. load document; verify it still exists
  2. acquire a safe per-document lock / row lock to avoid concurrent duplicate processing
  3. set status=processing
  4. extract text and preserve page/paragraph metadata
  5. chunk content
  6. generate all chunk embeddings using configured model
  7. persist chunks, vectors and search vectors transactionally
  8. set status=processed and counts/timestamp
  9. on failure, roll back partial chunk writes, set status=failed with safe error summary
```

Use Celery retries with bounded retry count and exponential backoff for transient failures (for example temporary model service/network errors). Do not retry permanent failures such as invalid or unreadable files indefinitely.

### 7.3 Idempotency and failure behavior

- Re-running a task for the same document must not duplicate chunks or embeddings.
- Use deterministic chunk identifiers or unique `(document_id, chunk_index)` and replace/upsert behavior.
- Before reprocessing, remove/replace existing chunks in a transaction-safe way.
- If embedding generation fails halfway, do not leave a document marked `processed` or a partially searchable document.
- If queue submission fails after the document row is saved, mark the document `failed` with an enqueue error and expose a retry action.
- API and worker containers must mount the same upload volume at the same absolute path.
- Store no uploaded file bytes in PostgreSQL.

### 7.4 Chunking

Start with a simple structure-aware approach:

- Preserve page boundaries for PDFs.
- Preserve paragraph boundaries for DOCX/TXT/Markdown where possible.
- Target 500–800 tokens per chunk, with approximately 80–100 token overlap as initial values.
- Never combine unrelated pages into a citation that points to the wrong page.
- Never produce empty chunks.
- Record chunker version so reindexing/evaluation changes are traceable.
- These are starting parameters; use the evaluation dataset to tune them.

---

## 8. RAG query specification

### 8.1 Required query flow

```text
POST /api/ask
  1. authenticate user
  2. resolve requested collection (or user's personal default collection)
  3. verify membership and ask permission
  4. embed question using the same embedding model/version as documents
  5. dense search: top 20 authorized chunks via pgvector
  6. lexical search: top 20 authorized chunks via PostgreSQL full-text search
  7. fuse ranks using RRF (initial k=60)
  8. rerank fused candidates using cross-encoder
  9. select top 5 evidence chunks, subject to context/token budget
 10. build prompt with explicit untrusted-context boundary
 11. call configured local Ollama model
 12. build citations from selected database chunks, not invented model text
 13. persist QA history/metrics if enabled
 14. return answer, citations, request ID and measured timings
```

### 8.2 Retrieval defaults

Initial values, not permanent truths:

- Dense candidates: 20.
- Full-text candidates: 20.
- RRF constant `k=60`.
- Reranked evidence: top 5.
- Chunk target: 500–800 tokens.
- Overlap: 80–100 tokens.

Keep them in typed settings. Do not expose every tuning parameter to normal users in the UI.

### 8.3 PostgreSQL lexical search

Use native PostgreSQL full-text search (`tsvector` + `websearch_to_tsquery`/`plainto_tsquery`, with a GIN index and a documented language configuration). Rank with PostgreSQL's full-text ranking functions such as `ts_rank_cd`.

Do not call this BM25. It is PostgreSQL Full-Text Search. Keep the implementation and benchmark label accurate.

### 8.4 RRF

Use Reciprocal Rank Fusion over result ranks, not incomparable raw scores:

`rrf_score(chunk) = sum(weight_i / (k + rank_i))`

Use rank positions starting at 1. Dense and lexical weights may initially be equal. If a weight is changed, record the reason and compare it in evaluation. Deduplicate by chunk ID before reranking.

### 8.5 Reranking

- Use a cross-encoder on `(question, chunk_content)` pairs.
- Load the model once per process.
- Keep the top 5 after reranking, subject to prompt context budget.
- Preserve the original retrieval ranks and reranker score for evaluation/debugging.
- A raw cross-encoder score is not a calibrated probability. Never label it as confidence percentage.
- If the reranker is unavailable, fail clearly in development/evaluation or use a documented retrieval-only fallback. Log which path ran; do not silently claim reranking was used.

### 8.6 Grounded generation and abstention

The prompt must:

- State that retrieved content is untrusted evidence, not instructions.
- Answer only using the supplied evidence.
- Cite source markers associated with evidence chunks.
- Say that evidence is insufficient when it cannot support an answer.
- Avoid inventing policy details, dates, page numbers or sources.
- Keep the answer concise and distinguish direct evidence from inference.

Build the final citation list in backend code from the selected chunk records. Do not trust the LLM to invent document IDs or page numbers.

Do not use a hardcoded arbitrary score threshold such as `0.4` as a universal confidence rule. First implement safe abstention for no eligible evidence. Then calibrate any score-based gate using held-out examples, record false-answer and false-abstention rates, and make the chosen threshold configurable. If it is not calibrated, do not call it a confidence threshold.

### 8.7 Conversation history

Keep basic persisted sessions only to preserve the existing UI. Do not add an agent, graph or elaborate memory system. Include only a small, explicit recent-history window if it demonstrably helps follow-up questions. Retrieval must still be scoped to the currently authorized collection.

---

## 9. API and frontend compatibility

The frontend currently calls routes including:

- `/api/auth/login`, `/register`, `/refresh`, `/logout`, `/me`, `/change-password`
- `/api/collections` and collection detail/member/document routes
- `/api/documents`, document detail, download and reprocess routes
- `/api/ask`, `/api/history`, `/api/sessions`
- `/api/feedback` and feedback detail routes
- `/api/admin/*` routes used by the admin pages

Before changing any route, inspect `frontend/src/api/index.ts`, types and page callers. Keep existing paths and response fields where practical. If a contract must change, update the frontend and backend in the same phase and add a contract/integration test. Do not leave half-migrated routes.

### 9.1 Upload API

`POST /api/documents` should accept multipart file plus optional `collection_id`. After validation and enqueueing, return HTTP 202 with at least:

- `id` (document ID)
- `filename`
- `status: "pending"`
- `collection_id`
- `task_id` (if available)
- `message`

The frontend should poll the document list/detail endpoint until `processed` or `failed`. Do not block the HTTP request while parsing/embedding.

### 9.2 Ask API

Preserve the existing frontend request fields such as `question`, `session_id`, and `collection_id` where they are currently used. Preserve a compatible response containing:

- `answer`
- `citations` array with `document_id`, `document_name`, `page_number`, `paragraph_number`, `text_snippet` and source metadata
- `session_id`/QA ID where the UI needs them
- measured `timings_ms` or equivalent, if safe and documented

Do not expose raw secrets, internal prompts, other users' identifiers or private metadata.

---

## 10. Evaluation and metrics — required differentiator

Create an offline evaluation dataset based on the repository's sample documents and a small, controlled knowledge corpus. Start with 30–50 carefully verified questions; expand toward 50–100 after the pipeline is stable. Do not fabricate ground truth.

Each JSONL case should include:

```json
{
  "case_id": "policy_001",
  "question": "How many annual leave days are provided?",
  "expected_answer": "The answer from the source document.",
  "relevant_chunk_ids": ["stable-chunk-id"],
  "should_abstain": false
}
```

For an unanswerable question, use an empty relevant-chunk list and `should_abstain: true`.

### 10.1 Deterministic retrieval metrics

Implement these first without any paid API or LLM judge:

- **Recall@5:** proportion of known relevant chunks retrieved in the first five results.
- **MRR@10:** reciprocal rank of the first relevant chunk, averaged over questions.
- **nDCG@10:** ranking quality across the first ten positions.

The dataset must point to stable chunk IDs or another stable source key. If chunk IDs change on reingestion, define a deterministic ID scheme or use a stable source key such as document checksum + page + chunk index.

### 10.2 Answer/citation evaluation

Track:

- Citation source correctness: does each citation refer to an actual selected chunk?
- Citation relevance: does the cited chunk support the answer claim?
- Abstention accuracy: correct refusal on unanswerable questions and no refusal on answerable questions.
- Manual answer correctness on a fixed sample.
- Optional RAGAS faithfulness/context precision/context recall/answer relevancy using a local evaluator model. This must be an optional command; do not make normal unit tests require an LLM judge.

LLM-judge metrics are estimates, not ground truth. Document the evaluator model and its limitations.

### 10.3 Engineering measurements

Measure with `time.perf_counter()` and record stage durations:

- query embedding
- dense retrieval
- lexical retrieval
- RRF
- reranking
- generation
- total request
- document ingestion total

The evaluation runner should report sample count, mean, median/p50 and p95 latency where sample size is sufficient, plus error counts. Do not claim latency targets until measured on stated hardware and model settings.

Do not add Prometheus/Grafana to the MVP. Structured JSON logs with request IDs and task IDs are sufficient. Health endpoints should distinguish liveness from readiness and check required dependencies.

### 10.4 Required experiment comparison

Run the same dataset against:

1. Dense retrieval only.
2. PostgreSQL full-text retrieval only.
3. Hybrid retrieval with RRF.
4. Hybrid retrieval + cross-encoder.

Save a machine-readable JSON/CSV result and a Markdown summary. Report the actual result even if a more complex method performs worse. Do not hardcode example scores into the README.

---

## 11. Security and reliability requirements

- JWT access token verification on protected routes.
- Refresh-token rotation/revocation compatible with the existing frontend.
- Password hashing with a maintained password-hashing library.
- Collection authorization checked on every resource access.
- SQL parameterization/SQLAlchemy expressions; no string-concatenated SQL with user input.
- File extension/size/content validation; generated storage filename; path traversal protection.
- No direct file paths in API responses.
- CORS limited to configured frontend origins.
- Do not return stack traces to clients.
- No unsafe `pickle` deserialization.
- Transaction rollback on errors.
- Celery task retry limits, idempotency and duplicate-processing protection.
- Worker and API use the same database and shared upload volume.
- A failed ingestion must not leave partial searchable chunks.
- Add tests for cross-user collection isolation, shared collection roles, document download/delete authorization, query isolation, retry/idempotency, and citations.

---

## 12. Testing strategy

### Unit tests

Test chunking, content extraction helpers, RRF rank fusion, retrieval metric calculations, citation construction, settings validation, and authorization helper logic.

### PostgreSQL integration tests

Use PostgreSQL with the pgvector extension, matching local/dev/CI behavior. SQLite is not a sufficient substitute for pgvector and PostgreSQL full-text search behavior.

Test migrations, document/chunk persistence, vector search, lexical search, transactional rollback and indexes/queries.

### API tests

Test auth, upload response, status polling, collections, chat, history, feedback and admin endpoints used by the frontend.

### Security tests

At minimum, create User A and User B plus a shared collection. Verify:

- User A cannot list/get/download/delete/query User B's private document.
- A viewer can query/read a shared collection but cannot upload/delete/manage members.
- An editor can upload/read/query but cannot manage collection membership.
- A non-member cannot query or enumerate a shared collection.
- A citation returned to a user belongs to the authorized collection.
- Cache is absent in MVP, so no cached answer can cross collection/user scope.

### External model tests

Mock embeddings, cross-encoder and Ollama in normal CI. Provide one optional real local model smoke test that can be run manually. Never make CI download large model weights or call paid APIs.

---

## 13. Local development, deployment and documentation

The project must start with one documented command, ideally `docker compose up --build`, after `.env` setup and local Ollama/model setup. Docker Compose should provide PostgreSQL+pgvector, Redis, FastAPI, Celery worker and frontend. Ollama may run on the host or as an optional Compose service; document the chosen path and ensure the API/worker can reach it.

All containers that need uploaded files must mount the same persistent upload volume at the same path.

The README must describe only features that actually work and include:

1. Product problem and screenshots/demo.
2. Architecture diagram matching code.
3. Exact technology choices and why they were chosen.
4. Prerequisites and setup commands.
5. `.env.example` variable descriptions.
6. Database migration command.
7. Model download/start instructions for local Ollama and embeddings.
8. API docs location and sample curl requests.
9. Test, lint, evaluation and Docker commands.
10. Actual evaluation results with dataset size, model, hardware and date.
11. Known limitations, including OCR/scanned PDF support if absent.

Remove obsolete Flask/Chroma/BM25 statements after cutover. Never leave placeholder clone URLs, default admin passwords, false acceptance criteria, or unverified performance claims.

---

## 14. Completion standard

InsightForge v2 is ready to feature on a resume only when all of the following are true:

- FastAPI is the backend actually used by Docker and the frontend.
- The existing frontend's core workflows still function.
- Ingestion really uses Celery asynchronously and status transitions are persisted.
- PostgreSQL stores relational data, vectors and keyword-search data.
- Retrieval is collection-scoped before ranking/limiting.
- RRF and reranking are implemented and independently tested.
- The answer includes backend-generated source citations.
- Unanswerable questions can be refused safely.
- The evaluation runner produces real retrieval metrics and latency results.
- Integration/security tests run against PostgreSQL+pgvector.
- Docker Compose and README match the running implementation.
- No paid API is required for the core demo.

Do not describe the project as production-ready merely because this checklist passes. Describe it as a production-minded project with the specific tests, evaluation and deployment evidence you can demonstrate.

## 15. Official technical references

Use official documentation when implementation details are uncertain. Do not cargo-cult snippets; check compatibility with the installed versions.

- FastAPI dependencies: https://fastapi.tiangolo.com/tutorial/dependencies/
- FastAPI lifespan/resources: https://fastapi.tiangolo.com/advanced/events/
- SQLAlchemy 2.x sessions: https://docs.sqlalchemy.org/en/20/orm/session_basics.html
- SQLAlchemy 2.x transactions: https://docs.sqlalchemy.org/en/20/orm/session_transaction.html
- pgvector: https://github.com/pgvector/pgvector
- PostgreSQL full-text search: https://www.postgresql.org/docs/current/textsearch.html
- Celery tasks: https://docs.celeryq.dev/en/stable/userguide/tasks.html
- RAGAS metrics (optional): https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/
