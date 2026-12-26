# Local test baseline

Run these commands from the repository root unless indicated. Use Python 3.11 or newer, Node.js 20 or newer, and Docker with Compose v2.

## Backend

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt pytest==9.2.0 pytest-cov==7.1.0 ruff==0.17.8 mypy==2.5.0
cd backend
python -m pytest -q tests/test_ask.py
# Set REDIS_URL to a disposable test service before the full suite.
python -m pytest -q --cov=app --cov-report=term
ruff check .
ruff format --check tests
mypy app --ignore-missing-imports
```

The first run needs network access if the `cl100k_base` tokenizer data is absent from the tiktoken cache. Tests use a per-test in-memory SQLite database and temporary directories. The JSON ask tests run the Flask route, RAG pipeline and history persistence with deterministic search, reranking and Ollama fixtures. They assert HTTP 200 with citations and HTTP 500 on a generation service failure in separate tests. The failure must leave no history row. Redis, Chroma and Ollama services are unnecessary for these tests.

For the full backend suite, set `REDIS_URL` to a disposable Redis instance before running pytest. CI also checks the shared backend and worker image and the Compose demo. The workflow treats mypy findings as non-blocking. The release check reproduced 63 existing errors across nine files with the local environment.

## Frontend

```sh
cd frontend
npm ci
npm run lint
npm run type-check
npm run build
npm test -- --run
```

## Worker image

The worker and API share the image built from the repository root using `backend/Dockerfile`. Follow the [demo guide](demo.md) for the Compose configuration, clean build and live checks.

## Document and collection permissions

Shared collection owners manage membership and collection settings. Owners and editors manage documents. Viewers can list, read and download documents. Reprocessing also requires the existing global editor or admin role. Personal collections stay with their creator, and unassigned documents stay with their uploader. A global admin needs collection membership for shared content. Access changes apply on the next document or collection request.

Run `python -m pytest -q tests/test_collection_permissions.py tests/test_documents.py` from `backend/`. The matrix covers all document routes and collection membership operations, including denial after revocation and checks for unchanged files, rows and vector writes on denied operations.

Back up the database before applying revision `90ab14ce3f28` with `flask --app app.main db upgrade`. The revision limits checksum uniqueness to a collection, so identical bytes can be uploaded independently to different collections. Legacy uploads deduplicate within the uploader's unassigned documents. Downgrade stops if existing copies would violate the former global checksum constraint.

For a browser check, sign in as a viewer in a shared collection and download a synthetic text file from Upload. Open the saved file and check its contents. Remove that viewer through the existing collection membership endpoint as the owner. Retry the original download in the still-open viewer session. The API should return HTTP 404 and the refreshed document list should omit the file.

## Authorized retrieval

Run `python -m pytest -q tests/test_authorized_retrieval.py tests/test_ask.py tests/test_services.py` from `backend/`. The integration tests index synthetic passages in a temporary Chroma instance and use an isolated SQL database. Only model calls use deterministic fixtures. The tests check top-ranked dense candidates, the BM25 input corpus, model prompts, JSON citations and final stream events. They cover shared and personal collections, membership revocation, empty scopes and All Documents.

Both ask routes resolve the caller's allowed document IDs before either engine ranks candidates. Chroma filters on the stored document ID. [Chroma metadata filters](https://docs.trychroma.com/docs/querying-collections/metadata-filtering)

The exact-answer Redis cache is opt-in (see [versioned answer cache](#versioned-answer-cache)). BM25 still rebuilds its index from authorized SQL rows on each query. Saved answers are eligible for future prompts only when their scope and source access can be verified.

## Versioned answer cache

Set `ANSWER_CACHE_ENABLED=true` in the backend process environment and use an
isolated Redis instance for tests. Configure `REDIS_URL`, `ANSWER_CACHE_TTL_SECONDS`
(default 300, maximum 3600) and `ANSWER_CACHE_MAX_BYTES` (default 65536, maximum
262144). In Compose, use a local override setting these environment variables
on the backend service. Do not enable caching on an untrusted Redis; it contains
answer and citation text. Use a unique production SECRET_KEY and private Redis.

Only new-session asks with validated citations are cached.
Follow-ups, refusals and errors use normal retrieval. Exact matching includes
the user, collection or All Documents scope, SQL user/collection/member roles
and timestamps, each visible document's active index version and metadata,
question, configured models, prompt and retrieval settings. Membership changes
update the collection timestamp in the same transaction. No Redis invalidation
event is required: old keys become unreachable and expire naturally. Model
developers must bump CACHE_VERSION when changing retrieval/grounding semantics
or replacing model weights under the same tag. Signed JSON is size-limited,
and Redis operations have short timeouts with no retry. Hits recheck SQL
scope and cited passages and persist a fresh session/history entry.

Run the Redis integration regression suite using an isolated running Redis:

```sh
cd backend
REDIS_URL=redis://127.0.0.1:6379/0 python -m pytest -q -s tests/test_versioned_cache.py
```

The suite exercises two Python processes sharing Redis and SQL, invalidations,
outages, corrupt/oversized values, TTL and context. It reports cold/warm latency
with simulated inference, not live model performance. Redis cache analytics
are deferred to Task 14; the admin metrics remain the existing placeholder.
Rollback: disable ANSWER_CACHE_ENABLED and allow keys to expire; no migration
or Redis flush is required. No semantic or BM25 cache is enabled.

## Scoped conversations

Back up the database before applying revision `da04490af318` with `flask --app app.main db upgrade`. It adds the session owner and immutable scope without rewriting prior answers. Existing sessions without a verified binding stay stored and hidden. Downgrade refuses to remove recorded bindings once new sessions exist.

Run `python -m pytest -q tests/test_scoped_history.py tests/test_ask.py tests/test_authorized_retrieval.py` from `backend/`. A named session always uses its original collection. An All Documents session uses the caller's current allowlist. Each saved answer records the source chunks for its own context and any prior turns passed to the model. History and feedback omit answers if one of those sources becomes inaccessible. The assistant also excludes those turns from new prompts.

For a browser check, switch between two saved sessions with different collections. Confirm that the collection picker follows each session. Export one while viewing the other and verify the Markdown contains only the exported session's scope and authorized turns. Leave feedback, revoke a source's collection membership, and confirm the next history or export request excludes that conversation. Repeat with document deletion in the automated suite.

## Document readiness

Back up the database before applying revision `b705dd474a20` with `flask --app app.main db upgrade`. The migration marks older processed and processing rows as failed because their SQL status doesn't establish that the vectors were written. Files and chunks remain stored. Reprocess those documents to publish a verified index. Downgrade restores the previous status for untouched legacy rows.

`processed` means every vector write completed and the version was committed in SQL. During a reprocess, the document stays out of dense and BM25 retrieval until publication succeeds. Failed writes leave the document failed and unsearchable. A retry of identical content upserts the same chunk IDs. An interrupted job can be retried, and a newer attempt or deletion prevents an earlier attempt from publishing. [Chroma upsert documentation](https://docs.trychroma.com/docs/collections/update-data)

From `backend/`, run `python -m pytest -q tests/test_document_readiness.py tests/test_documents.py tests/test_authorized_retrieval.py`. The readiness tests use isolated Chroma storage and inject an error after a vector batch. They check both retrievers during the failure, retry through Celery task entry points, replace changed content, and delete during embedding preparation. Upload and reprocess requests still run synchronously in Task 05.

## Queued uploads and reprocessing

Start the services with the [isolated Compose configuration](demo.md). The migration service upgrades PostgreSQL before the API and worker start. The API and worker share the broker, database, and `/app/data/uploads` volume. Compose runs `celery -A worker.tasks:celery_app`. For host development, use the same absolute `UPLOAD_PATH`, database URL and broker URL in both processes.

`POST /api/documents` and `POST /api/documents/<id>/reprocess` return HTTP 202 with the document ID and its current status after dispatch. The API reports `pending` for queued work. A duplicate of a ready document returns HTTP 200. If the broker rejects a job before the worker claims it, the API returns HTTP 503 and retains the file in `failed` state. Upload the same file again or use an authorized reprocess request to retry. A worker retries recoverable failures at most three times with 1, 2 and 4 second delays. Scheduled retries remain queued. Invalid documents fail without retry. [Celery task retry documentation](https://docs.celeryq.dev/en/stable/userguide/tasks.html#retrying)

From `backend/`, run `python -m pytest -q tests/test_document_queue.py tests/test_document_readiness.py`. On an isolated stack, stop the worker, upload a synthetic PDF and check that it is pending with no indexed results. Start the worker, wait for `processed`, and retrieve the known passage. Also verify malformed input, a stopped broker, and a successful index replacement after reprocessing. Stop only the test services when finished.

## Upload progress

Upload and reprocess responses include a `document` snapshot alongside the existing ID, status and message. The document list and detail responses include `can_reprocess`. The retry endpoint checks authorization on every request.

The upload view tracks each transfer separately until the API assigns a document ID. It polls `GET /api/documents/<id>` only for queued or processing rows, with backoff from one to sixteen seconds. Polling stops when a row becomes ready or failed, when access is lost, or when leaving the page. Reloading discovers active rows in the current document list.

Run `npm test -- --run src/__tests__/UploadPage.test.tsx` from `frontend/`. On an isolated stack, stop the worker and upload two files with the same name and different contents. Confirm two HTTP 202 responses with distinct IDs. Refresh and verify that both rows are queued and the browser requests their individual status URLs. Navigate away to confirm the requests stop, then return and start the worker. Exercise a controlled processing failure, verify that the failed row offers retry only with write access and the appropriate global role, and retry that ID. Confirm that a ready document answers a known question and appears in its citations.

## Refusals and rank-only fallback

JSON and streaming use the same preparation and validated answer payload. No searchable documents and insufficient evidence return an explanatory answer with empty citations. Rank-only evidence produces a distinct unavailable message. Prediction or generation failures retain the request-ID error path.

The reranker uses raw logits for the configured model snapshot. `RAG_RERANKER_MIN_LOGIT` defaults to 3.5 based on the [development calibration](../eval/README.md#development-refusal-calibration). The API retains the existing 0–1 citation relevance field for compatibility. Model generation takes trusted instructions through Ollama's separate `system` field and includes document excerpts as reference data in `prompt`. [Ollama generate API](https://docs.ollama.com/api/generate)

Run the refusal and route tests from `backend/` with `python -m pytest -q tests/test_rag_refusals.py tests/test_ask.py tests/test_authorized_retrieval.py`.


## Verifiable citations

Both ask routes check structured claims against request-scoped evidence IDs. The server derives verbatim quotes from indexed passages and checks numeric grounding. Incomplete generation can trigger one retry. Invalid references cause abstention. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

New citations include the answer-local `source_id`, indexed `chunk_id`, full `passage`, and matching `quote`. Chat opens the indexed passage and highlights the quote beside the stored page or paragraph label. The index stores one location per chunk, which can span several paragraphs or pages. Older history can still open its stored excerpt. Exact matching verifies quote provenance. Assess whether each quote supports its claim by reading the evidence.

## Streaming ask

Chat sends an authenticated `POST /api/ask/stream` with a UUID `request_id`.
A `progress` event carries only a fixed stage code (`searching`, `generating` or `verifying`). Cache hits and replays can skip every stage. The UI ignores unknown codes and legacy drafts. A terminal `error` carries no generated answer. `final` contains the same answer and citations as
`POST /api/ask`, or a refusal with no citations and a null `qa_id`.
Stop clears progress and closes the stream. A proxy may delay disconnect propagation, so a committed answer can still appear in history. Retry and the JSON fallback reuse
the original request ID. The database allows only one saved answer for that ID
and user. Replay rechecks the saved evidence against the current scope.

From `backend/`, run `python -m pytest -q tests/test_streaming.py
tests/test_ask.py tests/test_authorized_retrieval.py`. From `frontend/`, run
`npm test -- --run src/api/askStream.test.ts`. With the frontend routed through
its API proxy and an indexed synthetic document, verify that only progress appears
before the final answer and sources, then send another question and press Stop.
