# InsightForge

Local-first document Q&A with access-scoped hybrid retrieval, verbatim citations, and evidence-based abstention.

![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-API-333333?logo=flask&logoColor=white)
![React and TypeScript](https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&logoColor=white)
![PostgreSQL 15](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)
![Redis 7](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)
![Chroma 1.5.9 client](https://img.shields.io/badge/Chroma-1.5.9%20client-555555)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
[![CI](https://github.com/Sahilarora2165/InsightForge/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Sahilarora2165/InsightForge/actions/workflows/ci.yml)

[Architecture](#architecture) · [Benchmarks](#benchmarks) · [Engineering Highlights](#engineering-highlights) · [Quickstart](#quickstart) · [Reproducibility](#reproducibility) · [Documentation](#documentation)

## Why InsightForge

A basic RAG demo retrieves a few passages and asks a model to answer. An internal knowledge system also has to enforce document permissions, show inspectable evidence, and handle missing information explicitly. InsightForge applies those checks from document ingestion through answer delivery and saved history.

| Concern | Naive RAG Prototype | InsightForge |
| --- | --- | --- |
| Access Control | One shared index searched without user scope | Collection permissions constrain SQL and Chroma before ranking |
| Citations & Grounding | File names or model-generated references | Validated source IDs and verbatim quotes with an indexed passage in the UI |
| Unanswerable Queries | Best available matches always reach the model | Evidence admission, explicit refusals, and a distinct unavailable response for rank-only evidence |
| Streaming & Reliability | Token stream with ad hoc retries | Provisional drafts, a validated final event, and per-user request deduplication |

## Architecture

```mermaid
flowchart TB
    UI["React / TypeScript"] --> Edge["Nginx · loopback · rate limits · SSE buffering off"]
    Edge --> API["Flask API"]

    subgraph Ingest["Async ingestion"]
        Queue["Redis broker"] --> Worker["Celery worker"]
        Worker --> Index["Deterministic chunking and embeddings"]
        Index -->|Persist vectors| Chroma[("Chroma")]
        Index -->|Commit metadata, chunks and ready version| SQL[("PostgreSQL")]
    end

    subgraph Ask["Authorized retrieval and generation"]
        Scope["Resolve RBAC scope and verify history"]
        Scope --> Dense["Nomic embeddings + Chroma search"]
        Dense --> Sparse["BM25 over authorized SQL chunks"]
        Dense --> Fusion["Weighted RRF · k=60"]
        Sparse --> Fusion
        Fusion --> Rank["MiniLM cross-encoder"]
        Rank --> Gate["Evidence admission"]
        Gate --> Generate["Ollama · structured generation"]
        Generate --> Verify["Verify source IDs and verbatim spans"]
        Verify --> Response["JSON or authoritative SSE final"]
        Gate -->|Insufficient evidence or rank-only| Response
    end

    API -->|Upload / reprocess| Queue
    API -->|Ask| Scope
    Chroma -.-> Dense
    SQL -.-> Scope
    SQL -.-> Sparse
    Response --> Edge
```

1. **Accept and index.** Flask queues uploads in Redis. Celery extracts and chunks the document, persists embeddings in Chroma, then publishes the searchable version and chunk metadata in PostgreSQL. BM25 builds its index from eligible SQL chunks at query time.
2. **Authorize and rank.** Flask resolves readable document IDs and rechecks saved history. Nomic dense search and BM25 run sequentially within that scope. Weighted reciprocal rank fusion combines their rankings before MiniLM reranks the candidates.
3. **Admit evidence and generate.** The evidence gate uses the cross-encoder’s raw logits and a topic-match check. Admitted passages go to Ollama as reference data. Flask validates the returned evidence IDs and quotes against the indexed passages.
4. **Deliver the result.** JSON and SSE share the preparation and validation path. The browser can display provisional drafts. The `final` event carries the authoritative result, and retries reuse the same request ID.

## Benchmarks

**20 held-out questions** (16 answerable, 4 absent) across **16 documents and 16 chunks**, with 18 labeled evidence references. Task 17 evaluated the synthetic policy corpus on an **8 GiB Apple M1** with local **Qwen3-4B-Instruct Q4_K_M**, **Nomic-Embed-Text v1.5**, and MPS MiniLM reranking. Settings and thresholds were frozen before the run. Answers and citation support received a case-by-case AI review. Exact spans were also checked against the saved capture and source files.

| Retrieval mode | Completed | Any evidence @5 | Gold references @5 | Recall@5 | MRR@10 | Retrieval p95 | Total p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 20/20 | 16/16 | 18/18 | 1.000 | 0.917 | 11.9 ms | — |
| Dense | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 123.3 ms | — |
| Hybrid RRF | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 44.4 ms | — |
| Hybrid RRF + cross-encoder | 20/20 | 16/16 | 18/18 | 1.000 | 1.000 | 531.7 ms | — |

| Answer metric | Count and rate |
| --- | ---: |
| Factually correct answers | 13/16 (81.25%) |
| Claims supported by citations | 26/30 (86.67%) |
| Citations supporting a claim | 15/16 (93.75%) |
| Correct refusals | 4/4 (100.00%) |
| False refusals | 1/16 (6.25%) |
| Exact indexed citation spans | 16/16 (100.00%) |

Hybrid RRF reached **1.000 Recall@5 and MRR@10 at 44.4 ms p95**. Reranking took **531.7 ms p95** with the same rank metrics on this split. The authenticated JSON pipeline used reranking, answered 15 requests, and returned five model refusals. Across its 20 uncached requests, p95 was **413.3 ms** for retrieval, **413.5 ms** with preparation, and **8,663.4 ms** end to end. It correctly refused all four absent questions and verified all 16 citation spans. This single synthetic run used a fixed mode order, and answer quality was measured only on the selected pipeline.

See the [held-out benchmark report](docs/benchmark.md) for the protocol, model SHA-256 digests, reproduction scripts, and IF-032, where the model refused after the correct passage ranked first and cleared the evidence gate.

## Engineering Highlights

- **Pre-retrieval collection RBAC.** `owner`, `editor`, and `viewer` permissions determine the document allowlist before SQL BM25 scoring or Chroma ranking. Saved conversation evidence is rechecked against current access.
- **Calibrated abstention.** Weighted RRF supplies rankings. The evidence gate uses the reranker’s separate score space, a development-calibrated raw-logit cutoff of `3.5`, and topic matching. Ollama receives trusted instructions in its `system` field and document passages as reference data.
- **Verbatim span verification.** The validator resolves citations to authorized indexed chunks and checks each quote against its passage. The source drawer highlights the quote and shows the stored page or paragraph when available.
- **Idempotent SSE delivery.** The UTF-8 stream reader handles split frames. `draft` events are provisional, `final` is authoritative, and Stop uses `AbortController` to clear the in-flight draft. Retry and JSON fallback reuse `request_id` so a completed answer is saved once per user and ID.
- **Retryable ingestion.** Celery uses deterministic chunk IDs and publishes readiness only after vectors persist. A newer indexing attempt or deletion prevents an older job from publishing its results.
- **Observability and versioned caching.** Structured request-ID telemetry records stage latencies. Langfuse export is optional and metadata-only. The opt-in Redis cache serves eligible new-session JSON asks, rechecks scope and citations on a hit, and makes stale keys unreachable when source or access versions change.

## Quickstart

Use Git, Docker with Compose v2, host Ollama, and OpenSSL. Allocate at least 4 GiB to Docker and leave additional memory for Ollama. The live smoke script requires Python 3.10+.

**1. Clone the repository and start Ollama.**

```sh
git clone https://github.com/Sahilarora2165/InsightForge.git
cd InsightForge
```

On macOS with Docker Desktop, start Ollama in a separate terminal if it is stopped.

```sh
OLLAMA_HOST=127.0.0.1:11434 ollama serve
```

On Linux with Docker Engine, bind Ollama to the Docker host gateway in a separate terminal. Keep port 11434 restricted to the Docker host interface. For an engine with a custom host gateway, see the [demo guide](docs/demo.md#start-host-ollama).

```sh
gateway=$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')
OLLAMA_HOST="$gateway:11434" ollama serve
```

In the clone terminal on Linux, export the same listener address before pulling. On macOS, use the default Ollama CLI address.

```sh
# Linux only
gateway=$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')
export OLLAMA_HOST="$gateway:11434"
```

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull nomic-embed-text:v1.5
```

**2. Configure and launch the stack.** Use a private Compose env file based on [`.env.demo.example`](.env.demo.example). Its `OLLAMA_HOST` is the container-side address, `http://host.docker.internal:11434`.

```sh
project="insightforge-smoke-$(date +%Y%m%d%H%M%S)"
demo_env=$(mktemp)
chmod 600 "$demo_env"
for key in POSTGRES_PASSWORD SECRET_KEY JWT_SECRET_KEY; do
  printf '%s=%s\n' "$key" "$(openssl rand -hex 32)" >> "$demo_env"
done
printf 'DEMO_PORT=8080\nDEMO_ORIGIN=http://localhost:8080\n' >> "$demo_env"
printf 'OLLAMA_HOST=http://host.docker.internal:11434\n' >> "$demo_env"

compose() { env -u OLLAMA_HOST docker compose -p "$project" --env-file "$demo_env" "$@"; }

compose config -q
compose build backend
compose up --build -d --wait --wait-timeout 150
compose ps -a
```

The backend build supplies the shared local image to the migration and Celery worker services. The demo publishes only Nginx at `127.0.0.1:8080`. Open **http://localhost:8080** for the UI and its same-origin API. PostgreSQL, Redis, Chroma, and Flask run on the Compose network.

**3. Verify readiness and create an account.**

```sh
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:8080/ready
compose exec -T backend alembic current
compose exec backend flask create-user --role editor editor@example.com 'Demo Editor'
```

`/health` checks Nginx liveness. `/ready` checks PostgreSQL, Redis, Chroma, and both Ollama model tags. The migration service should exit successfully. Enter a unique password of at least 16 characters at the account prompt.

**4. Walk through the public-data demo.** Sign in, upload [`expense-claims.txt`](eval/corpus/expense-claims.txt) to your private collection, and wait for **Ready**.

1. **Exact lookup.** Ask “How many calendar days does a domestic traveler have to file a claim after returning?” Expect **14 calendar days**.
2. **Paraphrase.** In a new chat, ask “I lost the receipt for a $29 purchase. What should I write on the substitute form?” Expect a missing receipt declaration with the **item, merchant, and date**.
3. **Inspect the citation.** Open the source from the answer and find the highlighted wording in the indexed passage.
4. **Unanswerable question.** In a new chat, ask “What is the warranty period for the orbital telescope mirror?” Expect an evidence-based refusal with no citations.

See the [90-second walkthrough](docs/demo.md#90-second-walkthrough) for a presentation sequence and an example request trace.

## Reproducibility

### Tests and CI

The local baseline is **242 backend tests** with isolated Redis and **16 frontend tests**. Use Python 3.11+ and Node.js 20+ for local testing. The Compose and CI frontend builds use Node.js 24.

**Backend** from the repository root. Run an isolated Redis instance at `127.0.0.1:6379` for the cache tests.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt pytest==9.2.0 pytest-cov==7.1.0 ruff==0.17.8 mypy==2.5.0
(
  cd backend
  REDIS_URL=redis://127.0.0.1:6379/0 python -m pytest -q --cov=app --cov-report=term
  ruff check .
  python -m mypy app --ignore-missing-imports
)
```

**Frontend** from the repository root.

```sh
(
  cd frontend
  npm ci
  npm run lint
  npm run type-check
  npm run build
  npm test -- --run
)
```

[GitHub Actions](https://github.com/Sahilarora2165/InsightForge/actions/workflows/ci.yml) runs backend lint and tests, frontend lint and build, and Compose image and startup checks. The workflow reports mypy and dependency audit findings as non-blocking.

### Regenerate the held-out tables

The renderer reads [the saved JSONL capture](eval/results/held-out.jsonl) and [case review](eval/results/held-out-review.json). Run this from the repository root. An empty diff confirms a byte-for-byte match without rerunning inference.

```sh
python3 eval/held_out_report.py > /tmp/insightforge-held-out-tables.md
sed -n '/^<!-- BEGIN GENERATED BENCHMARK TABLES -->$/,/^<!-- END GENERATED BENCHMARK TABLES -->$/p' docs/benchmark.md \
  | diff - /tmp/insightforge-held-out-tables.md
```

## Documentation

| Reference | Contents |
| --- | --- |
| [Benchmark](docs/benchmark.md) | Held-out results, model digests, latency definitions, and failure analysis |
| [Demo and operations](docs/demo.md) | Host Ollama setup, live smoke checks, restore, and rollback |
| [Testing](docs/testing.md) | Local test setup and focused verification for permissions, citations, caching, and streaming |
