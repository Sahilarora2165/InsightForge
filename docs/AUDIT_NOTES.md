# AUDIT_NOTES.md — Task 0.2 read-only inventory (Phase 0)

**Date:** 2026-12-23
**Branch at time of audit:** `phase-0-baseline`
**Scope:** Factual, read-only summary of 14 files. No file listed here was modified.
**Comparison basis:** `PROJECT_SPEC.md` (target) and `AGENTS.md`. Mismatches against the
target spec are expected for a Flask/Chroma codebase and are recorded as migration input,
not as defects to fix in Phase 0.

---

## 1. `worker/tasks.py` (186 lines)

**What it does:** Defines the Celery application (`celery_app`) with Redis broker/backend
from `CELERY_BROKER_URL`/`CELERY_RESULT_BACKEND` env vars, JSON serializers, UTC timezone,
`task_time_limit=600`, `worker_prefetch_multiplier=1`, `task_acks_late=True`.

**Key functions:**
- `process_document(document_id)` — `bind=True, max_retries=3`; creates a Flask app via
  `app.main.create_app()`, runs `IngestService.process_document()`, then if status is
  `processed` runs `RAGService.embed_chunks()`. Retries with `countdown=2**retries`.
- `reprocess_document(document_id)` — deletes embeddings + chunks, then re-ingests and
  re-embeds. Retries are NOT bounded (plain `@celery_app.task(bind=True)`, re-raises).
- `cleanup_revoked_tokens()` — deletes `RevokedToken` rows with `expires_at < datetime.utcnow()`.
- `generate_embeddings_batch(chunk_ids)` — embeds a batch of chunks by ID.
- Beat schedule: `cleanup-revoked-tokens-daily` → `worker.tasks.cleanup_revoked_tokens`, 24 h.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- **Not wired to the API (verified):** `backend/app/api/documents.py` POST (line 121-125)
  and POST `/<id>/reprocess` (line 250-253) both call extraction/embedding **synchronously
  inside the HTTP request**. No celery import or `send_task` exists in `documents.py`.
  Per AGENTS.md §2, ingestion must not be described as async. Spec §7.2 (202 + enqueue
  after commit) is not implemented.
- **Beat task-name mismatch:** schedule references `worker.tasks.cleanup_revoked_tokens`,
  but the worker container runs `celery -A tasks.celery_app` (`worker/Dockerfile` CMD) with
  `tasks.py` at module root, so the registered name is `tasks.cleanup_revoked_tokens`.
  The beat entry will raise `NotRegistered` when it fires.
- **Spec §7.3 partial-state risk:** `process_document` marks the document `processed`
  inside `IngestService`; only afterwards does `embed_chunks()` run. If embedding fails,
  the document is already `processed` without vectors, then the task retries — a
  "processed but not searchable" window exists. Rollback of partial chunk writes is not
  visible in this file.
- **Spec §7.2 retry policy:** retries on *all* exceptions with exponential backoff (bounded
  at 3 for `process_document`), with no distinction between transient and permanent
  failures (invalid/unreadable files will also be retried).
- **Spec §6 timestamps:** `datetime.utcnow()` is naive, not timezone-aware UTC.
- `reprocess_document` in this file is never enqueued by any caller (backend reprocess
  route does the work synchronously).

---

## 2. `worker/Dockerfile` (27 lines)

**What it does:** Builds the worker image: `python:3.11-slim`, installs `libpq5` +
`libmagic1`, copies `backend/requirements.txt`, pip-installs it, copies `backend/app` to
`/app/app` (for `app.*` imports) and `worker/tasks.py` to `/app/tasks.py`. CMD:
`celery -A tasks.celery_app worker --loglevel=info --concurrency=2`.

**Key points:** Python 3.11 matches spec §3. `PYTHONUNBUFFERED`/`PYTHONDONTWRITEBYTECODE` set.
No model weights or embeddings baked into the image; no non-root user.

**Bugs / mismatches:**
- **CI references a different file:** `.github/workflows/ci.yml` docker-build job builds the
  worker with `context: ./backend`, `file: ./backend/Dockerfile.worker` — that file does
  **not exist** in the repo (verified: `ls backend/Dockerfile.worker` → No such file).
  Compose correctly uses `./worker/Dockerfile` (docker-compose.yml lines 99-101).
  The CI worker build step will fail when the job runs (only on push to `main`).
- The image has no `backend/migrations`/alembic — fine for current worker tasks, but any
  future worker-side migration run would fail.
- No shared upload volume is defined here (must be checked in docker-compose; spec §7.3
  requires API and worker to mount the same path).

---

## 3. `.github/workflows/ci.yml` (219 lines)

**What it does:** Six jobs —
1. `backend-lint` — ruff (required) + mypy (`continue-on-error: true`).
2. `backend-test` — needs lint; Redis 7 service; runs `pytest tests/ -v --cov=app
   --cov-report=xml` with `DATABASE_URL=sqlite:///test.db`; Codecov upload
   (`fail_ci_if_error: false`).
3. `frontend-lint` — `npm ci`, `npm run lint`, `npm run type-check`.
4. `frontend-build` — needs frontend-lint; `npm run build` with `VITE_API_URL`.
5. `docker-build` — needs backend-test + frontend-build; **only on push to `main`**;
   builds backend image, worker image (missing file, see §2), frontend image.
6. `security-scan` — `safety check` + `npm audit`, both `continue-on-error: true`.

Triggers: push/PR to `main` and `develop` only. Python 3.11, Node 20.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- **Spec §12 requires PostgreSQL+pgvector integration tests; CI runs tests on
  `sqlite:///test.db`.** No Postgres service exists in the workflow.
- **Coverage gate is not enforced:** no `--cov-fail-under` anywhere, despite README
  acceptance claim "Unit tests > 80% coverage". The number 80% exists only as a README
  claim, not as an executable gate.
- `IMPLEMENTATION_PLAN.md` (Phase 6) requires removing `continue-on-error: true` from
  mandatory jobs; currently mypy, safety and npm audit are non-blocking.
- Worker image build path is broken (see §2).
- Jobs only run for `main`/`develop`; the current branch `phase-0-baseline` gets no CI.
- Uses SQLite env for tests that per spec must exercise `tsvector` + pgvector — these
  tests cannot validate the target retrieval stack.

---

## 4. `scripts/setup.sh` (141 lines)

**What it does:** Interactive dev bootstrap: checks `python3`, `pip3`, `node`, `npm`,
`docker`, `docker-compose`; creates `backend/.venv` and installs
`backend/requirements.txt`; runs `npm install` in `frontend/`; copies `.env.example` →
`.env` and `frontend/.env.example` → `frontend/.env` (both templates exist — verified);
creates `backend/uploads`, `backend/chroma_data`, `backend/logs`; optionally
`docker-compose up -d postgres redis ollama`, pulls `llama3` and `nomic-embed-text` via
`docker exec -it`; runs `alembic upgrade head` with a "not yet configured" fallback;
prints start instructions.

**Bugs / mismatches:**
- Branding still "InternalKnowledgeHub" (lines 2, 7) — **out of scope for Task 0.2**,
  left untouched deliberately.
- References `docker-compose` (v1 binary); modern Docker ships the `docker compose`
  plugin — check_command will fail on machines without the v1 shim.
- Offers to start an `ollama` service, but the `ollama` service in `docker-compose.yml`
  is **commented out** (lines 27-47; Ollama is expected on the host) →
  `docker-compose up -d ... ollama` will error.
- Creates `backend/chroma_data` — Chroma is the *current* vector store; per spec §4 it is
  removed only after pgvector cutover. Phase 0 must not delete it.
- Start instructions are inconsistent with reality:
  - "Backend API: http://localhost:8000" but `flask run` (line 132) defaults to port 5000.
  - "Worker: `cd backend && celery -A worker.tasks worker -l info`" — `worker/` lives at
    repo root, not under `backend/`; this command cannot resolve `worker.tasks`.
- Pulls `llama3` while `run commands` (deleted in this task) and compose comments mention
  `llama3.2:1b` — model naming is inconsistent across the repo (spec §3.1 requires one
  configurable model name).

---

## 5. `frontend/src/pages/AdminPage.tsx` (345 lines)

**What it does:** Admin dashboard with three tabs.
- **Overview:** stat cards (users, collections, documents, questions, today, avg latency)
  via `adminApi.getStats` (30 s refetch); document-status counts; top-collections bars;
  satisfaction (feedback rate); performance panel via `adminApi.getPerformanceStats`
  (30 s refetch) showing cache hit rate/size, API request count, avg response time.
- **Users:** list via `adminApi.getUsers(1, 50)`, create-user form (name/email/password/
  role), inline role select, active badge, delete with `confirm()`.
- **Audit:** `adminApi.getAuditLogs(1, 20)`, enabled only when the tab is open.

**Key components:** `useCountUp` (rAF animation), `StatCard`, mutation handlers
create/update/delete with invalidation of `adminUsers`/`adminStats`.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- `adminApi.getAllFeedback(1, 10)` result is fetched but **never rendered** (dead query).
- `stats as any` / `perf as any` casts hide type gaps: `StatsResponse` in
  `types/index.ts` does not declare `avg_latency_ms`, `total_collections` or
  `top_collections`, all of which this page reads.
- **Spec §3.2 excludes response caching from v2 MVP**, yet the page presents a
  "Cache Hit %" metric sourced from `/api/admin/performance` — the target API should not
  advertise a cache that no longer exists (or the panel must be redefined).
- Role select lets an admin set any user's global `role` (`viewer|editor|admin`).
  Spec §6.1 defines roles as collection-scoped (`owner|editor|viewer`) plus a global
  admin flag — the current single `role` field conflates the two; the data-model mapping
  decision belongs to Phase 2.
- No pagination on the users list beyond page 1 / 50; audit list is page 1 / 20 only.

---

## 6. `frontend/src/pages/ChatPage.tsx` (421 lines)

**What it does:** Main Q&A screen. Left sidebar: collection picker (reads/writes
`uiStore.currentCollectionId`), "New chat", session list (`askApi.getSessions`), per-session
Markdown export. Center: message list; sends questions via **`askApi.ask()` — a plain
JSON POST to `/api/ask`** (`useMutation` with an optimistic `isLoading` message);
renders answers with `ReactMarkdown` + `DOMPurify`; citation chips open a right-hand
citation panel (document name, page, "Relevance" bar, excerpt); copy/regenerate/feedback
(thumbs via `feedbackApi.submit` with `qa_id`). History for the active session is loaded
via `askApi.getHistory(currentSessionId)`.

**Key functions:** `askMutation`, `feedbackMutation`, `handleSubmit`/`handleKeyDown`
(Enter to send), `startNewChat`, `regenerateAnswer`, `exportSession`.

### Does ChatPage handle SSE `qa_id`? — **NO.**
- No `EventSource`, no `fetch` stream, no `text/event-stream` handling anywhere in
  `frontend/src` (verified by grep).
- The backend *does* expose `POST /api/ask/stream` returning `text/event-stream`
  (`backend/app/api/ask.py` line 52) — the frontend never calls it.
- `qa_id` **is** consumed, but from the ordinary JSON `AskResponse`
  (`response.qa_id` at line 57), and reused as the message id for feedback submission.
  So: `qa_id` handling exists; SSE handling does not.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- **Spec §8.5:** the citation panel renders `relevance_score * 100` with a `%` sign under
  "Relevance" — a raw cross-encoder score presented as a percentage; spec forbids
  presenting uncalibrated scores as confidence/probability-style percentages.
- **Spec §8.2:** the request hardcodes tuning parameters `top_k: 5, alpha: 0.7` from the
  client; spec keeps retrieval defaults server-side in typed settings.
- **Spec §8.6 abstention:** no UI affordance for "abstained/insufficient evidence" —
  an abstention is only detectable by reading the answer text.
- **Spec §9.2:** response exposes a single `latency_ms`; no per-stage `timings_ms`
  breakdown (spec §10.3) exists in the contract.
- "All Documents" (no `collection_id`) sends `collection_id: undefined` — what scope the
  backend searches in that case (user default vs global) must be verified in
  `RAGService.ask` during Phase 1; if it is global, it conflicts with spec §6.2.
- Regenerate creates a second backend Q&A row for the same question (new `qa_id` is
  discarded; the old id stays on the message, so feedback still targets the original) —
  behavior is consistent but duplicates history server-side.
- Low-risk note: the final message uses the `question` state variable inside
  `onSuccess`; react-query v5 snapshots options at `mutate()` time, so the value is
  correct — flagged only as a fragility, not a confirmed bug.

---

## 7. `frontend/src/pages/CollectionsPage.tsx` (189 lines)

**What it does:** CRUD list of collections. Create (name + optional description), inline
edit (`PATCH`), delete with `confirm()` (hidden for `is_default`), "Chat" button that sets
`currentCollectionId`, clears the session and navigates to `/`. Shows `document_count`,
`member_count`, `created_at`, `default` badge.

**Key functions:** `createMutation`, `updateMutation`, `deleteMutation`, `startEdit`,
`openChat`.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- **No member-management UI.** The API client exposes `getMembers`/`addMember`/`removeMember`
  but no page calls them; spec §6.1 requires owner/editor/viewer membership management as
  a demonstrated workflow.
- The `Collection` type carries no per-user role, so the page cannot distinguish
  viewer/editor permissions (spec §6.1) — everyone sees edit/delete buttons; enforcement
  is server-side only (spec is satisfied on the backend, but the UI over-reports rights).
- Delete uses `confirm()` only; no server-side ownership re-check display (backend
  enforces — verified pattern in `collections.py`, membership-based).
- Matches contract otherwise: `GET/POST /api/collections`, `PATCH/DELETE /api/collections/:id`.

---

## 8. `frontend/src/pages/HistoryPage.tsx` (146 lines)

**What it does:** Two-pane QA history. Left: search box with client-side filtering over
question + answer, list with date (`date-fns format`) and feedback icons. Right: detail
view — question, answer, citations (document name, `p.<page>`, `¶<paragraph>`),
`model_name`, single `latency_ms`, created date. Data via `askApi.getHistory()` (no
session → whole user's history).

**Key components:** `HistoryPage` (named export), `selectedItem` detail state.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- Reads `data?.messages`, which matches both the API client
  (`{ messages, total }`) and the backend (`backend/app/api/ask.py` line 150-154) —
  **the pages are correct**; the stale artifact is `QAHistoryResponse` in
  `types/index.ts`, which declares `{ history, page, per_page, pages }` and is unused.
  Backend tests still assert the old route/shape (`/api/ask/history` with a `history`
  key, `backend/tests/test_ask.py` lines 62-76) — stale tests to reconcile later.
- No collection scope is shown per history item (spec §6.2 scoping is backend-side;
  the UI cannot show which collection an answer came from).
- No per-stage timings (spec §10.3) — only a single `latency_ms`.
- Search is client-side over the first 50 items only (`limit=50` default).

---

## 9. `frontend/src/pages/LoginPage.tsx` (123 lines)

**What it does:** Email/password form → `authApi.login()` → `authStore.login(user,
access_token, refresh_token)` → `navigate('/')`. Show/hide password, `minLength={6}`,
loading spinner, toasts. Renders the "InsightForge" brand heading (already branded).

**Key components:** `handleSubmit`, `showPassword` state, `Link` to `/register`.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- `catch` collapses **every** failure into "Invalid credentials" — network errors and
  500s are indistinguishable from a bad password. Spec §11 wants actionable error
  logging; the backend already returns structured errors that are discarded here.
- Tokens are persisted to `localStorage` via zustand `persist` (see `authStore.ts`) —
  XSS-exposed storage; spec §11 requires refresh-token rotation/revocation but does not
  mandate storage location — flag for a security decision in Phase 1.
- No client-side email normalization (spec §6 requires lowercase-unique email; backend
  must enforce — not verified here).
- Password `minLength=6` only; no complexity rule anywhere (acceptable if backend matches).

---

## 10. `frontend/src/pages/RegisterPage.tsx` (100 lines)

**What it does:** Name/email/password form → `authApi.register(email, password, name)` →
auto-login via `authStore.login()` → `navigate('/')`. Same visual shell as LoginPage.

**Key notes:** Uses a **named export** (`export function RegisterPage`) while
`LoginPage`/`UploadPage`/`ChatPage`/`CollectionsPage`/`AdminPage` use default exports —
`App.tsx` imports it correctly as named (verified), so this is an inconsistency, not a bug.

**Bugs / mismatches:**
- Generic error toast "Registration failed. Email may already be in use." for all
  failures — masks server errors (same issue as LoginPage).
- No password-confirmation field; `minLength=6` only.
- No indication of which collection the user's default personal collection is (spec §6.1:
  every user must have one) — backend responsibility, unverified here.

---

## 11. `frontend/src/pages/UploadPage.tsx` (250 lines)

**What it does:** Upload + document management. Collection selector (defaults to
"My Documents (default)", lists non-default collections), `react-dropzone` accepting
PDF/DOCX/MD/TXT, per-file upload progress (axios `onUploadProgress`), documents table
(`documentsApi.list(1, 50)`) with size/type/page count/collection, status icon+label
(pending/processing/processed/failed), actions: download, reprocess (only when `failed`),
delete with `confirm()`.

**Key functions:** `uploadMutation`, `deleteMutation`, `reprocessMutation`, `onDrop`,
`statusIcon`/`statusLabel`, `formatSize`.

### Does UploadPage poll document status? — **YES.**
- `useEffect` (lines 29-42): while any listed document is `pending` or `processing`, a
  `setInterval` (3 s) calls `invalidateQueries(['documents'])` +
  `refetchQueries(['documents'])`. The interval is cleared when no pending/processing
  documents remain and on unmount (`pollingRef` cleanup).
- Caveat: it only polls **page 1, 50 documents** — a pending document beyond the first 50
  would never trigger polling.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- **Download is broken-by-design:** `window.open('/api/documents/${id}/download')`
  (line 224) issues a request with **no `Authorization` header** — the endpoint is
  `@jwt_required()`. The correct authenticated helper `documentsApi.download()` exists in
  `api/index.ts` but is unused. (Vite's dev proxy forwards `/api` but cannot add the
  Bearer token.) Expected result: 401 / login redirect.
- **Spec §9.1 mismatch:** the upload contract expects HTTP **202 + `task_id`** and a
  polling loop against a background task. Current backend returns **201 synchronously**
  (processing happens inside the request; no `task_id` — verified in
  `documents.py` lines 121-136), and `DocumentUploadResponse` has no `task_id` field.
  The UI's polling works for documents whose status changes, but "pending" states today
  are set within a single synchronous request — async ingestion (spec §7.2) is not yet
  real.
- UI claims "max 50MB"; backend limit comes from `settings.MAX_UPLOAD_SIZE`
  (`main.py` line 42) — value must be confirmed against `.env.example` (not verified in
  this pass).
- `uploadProgress` is keyed by filename — two files with the same name in one drop
  overwrite each other's progress entries.
- Dropzone `accept` omits `.markdown` (only `.md`) and relies on MIME types that some
  browsers report incorrectly for `.md`/`.txt` — may silently reject valid files.
- Reprocess authorization on the backend uses the **global** role
  (`admin|editor`), not collection membership (spec §6.2 requires collection-scoped
  authorization for reprocess) — backend issue, recorded here because this page exposes
  the button to everyone who can see the document.

---

## 12. `frontend/src/store/authStore.ts` (57 lines)

**What it does:** Zustand store persisted to `localStorage` key `auth-storage` with
`partialize` keeping `user`, `accessToken`, `refreshToken`, `isAuthenticated`. Actions:
`setUser`, `setTokens`, `login`, `logout`.

**Bugs / mismatches vs PROJECT_SPEC.md:**
- Access **and** refresh tokens live in `localStorage` (persisted across reloads) —
  XSS-exposed; spec §11 requires refresh rotation/revocation compatible with the
  frontend but does not prescribe storage — decision needed in Phase 1 (documented risk).
- No expiry logic here: nothing schedules a refresh or logs out on token expiry —
  refresh handling (if any) lives in `frontend/src/api/client.ts`, which was **not**
  part of this inventory.
- `logout()` only clears local state; whether it calls `authApi.logout()` (server-side
  revocation, spec §11) depends on the caller — not verified in these 14 files.

---

## 13. `frontend/src/store/uiStore.ts` (58 lines)

**What it does:** Ephemeral UI state: `sidebarOpen`, `darkMode`, `currentSessionId`,
`currentCollectionId`. `darkMode` is toggled/applied to `document.documentElement` and
mirrored to `localStorage.darkMode`; module-init block restores dark mode from
localStorage or `prefers-color-scheme`.

**Bugs / mismatches:**
- `currentSessionId`/`currentCollectionId` are **not persisted** — a page reload loses the
  active session/collection and ChatPage starts with "All Documents" scope (behavioral
  note, not a spec violation).
- `toggleDarkMode` and `setDarkMode` both write `localStorage` directly while the store
  itself is not wrapped in `persist` — mixed persistence strategies.
- Module-level side effect on import (guarded by `typeof window !== 'undefined'`) runs
  `setDarkMode()` at load, which also writes localStorage — harmless but re-writes on
  every cold start.
- `darkMode` default is `false`, but the init block immediately overrides it from
  storage/system preference — correct behavior, listed for completeness.

---

## 14. `frontend/src/types/index.ts` (186 lines)

**What it does:** Declares the frontend's view of the API contract: `User`, `AuthResponse`,
`Collection`/`CollectionMember`/`CollectionListResponse`, `Document`/
`DocumentListResponse`/`DocumentUploadResponse`, `Citation`, `AskRequest`/`AskResponse`,
`ChatMessage`/`ChatSession`, `FeedbackRequest`, `StatsResponse`/`UserListResponse`,
`ApiError`, `QAHistoryItem`/`QAHistoryResponse`. Line 1 comment still says
"API Types for InternalKnowledgeHub" (**out of scope** for Task 0.2 — untouched).

**Bugs / mismatches vs PROJECT_SPEC.md:**
- `QAHistoryResponse` (`{ history, page, per_page, pages }`) does **not** match the live
  endpoint (`{ messages, session_id, total }`, `api/index.ts` + `ask.py`) — stale type;
  pages correctly use the client's inline return type instead. Also, backend tests still
  assert the old `/api/ask/history` shape (see §8).
- `Document.collection_id: string | null` — spec §6.1 makes `collection_id` **required**.
- `DocumentUploadResponse` lacks `task_id` and types `status` as plain `string` —
  spec §9.1 requires `task_id` and status `pending` (see §11).
- `Citation.relevance_score: number` has no calibration metadata; consumed as a
  percentage in ChatPage (spec §8.5 violation, see §6).
- `AskRequest` exposes `top_k`/`alpha` to the client — spec §8.2 keeps these in server
  settings, not in the public request contract.
- `StatsResponse` is missing `avg_latency_ms`, `total_collections`, `top_collections`
  that AdminPage reads through an `as any` cast (see §5).
- No per-stage timings type (spec §10.3 `timings_ms`) and no abstention flag on
  `ChatMessage`/`AskResponse` (spec §8.6).
- `User.role: 'admin'|'editor'|'viewer'` conflates the global admin flag with
  collection-scoped roles (spec §6.1 `is_admin` + membership `owner|editor|viewer`) —
  data-model decision for Phase 2.
- `Collection` has no per-viewer role field (see §7).

---

## Cross-cutting summary (for Phase 1+ planning)

| Finding | Severity | Phase |
|---|---|---|
| Upload + reprocess are synchronous; no Celery enqueue, no `task_id`, 201 not 202 | High (spec §7.2/§9.1) | 1 / 4 |
| `window.open` download sends no Bearer token (401) | High (functional bug) | 1 (frontend fix with contract test) |
| CI tests run on SQLite; no PostgreSQL+pgvector job | High (spec §12) | 6 |
| CI worker image path `backend/Dockerfile.worker` does not exist | High (CI red on main) | 6 |
| Celery beat task name `worker.tasks.*` ≠ registered `tasks.*` | Medium | 4 |
| No SSE usage in frontend despite `/api/ask/stream` existing | Medium (spec §8.1 flow is JSON today) | 4 (decide: keep JSON or adopt stream) |
| `relevance_score` displayed as % | Medium (spec §8.5) | 4 |
| History: stale `QAHistoryResponse` type + stale backend tests (`/api/ask/history`) | Medium | 1 (contract test) |
| No member-management UI; no role-aware UI | Medium (spec §6.1) | 5 |
| Admin performance panel advertises cache metrics (excluded from MVP) | Medium (spec §3.2) | 5 |
| Coverage gate (80%) exists only as a README claim, not in CI | Medium | 6 |
| Naive `datetime.utcnow()` in worker cleanup task | Low (spec §6) | 2 |
| Tokens in localStorage | Low–Medium (security decision) | 1 |
| Upload progress keyed by filename; 50-doc polling window | Low | 5 |
