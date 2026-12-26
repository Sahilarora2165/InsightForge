<div align="center">
  <h1>InsightForge</h1>
  <p>Ask questions about private documents and trace each cited answer to its source, with inference on your own machine.</p>
  <p>
    <img alt="API · Flask" src="https://img.shields.io/badge/API-Flask-334155?style=flat-square&amp;labelColor=0f172a">
    <img alt="UI · React + TypeScript" src="https://img.shields.io/badge/UI-React%20%2B%20TypeScript-0369a1?style=flat-square&amp;labelColor=0f172a">
    <img alt="Inference · Local Ollama" src="https://img.shields.io/badge/Inference-Local%20Ollama-0f766e?style=flat-square&amp;labelColor=0f172a">
    <img alt="Storage · PostgreSQL + Chroma" src="https://img.shields.io/badge/Storage-PostgreSQL%20%2B%20Chroma-1d4ed8?style=flat-square&amp;labelColor=0f172a">
    <img alt="Jobs · Celery + Redis" src="https://img.shields.io/badge/Jobs-Celery%20%2B%20Redis-9f1239?style=flat-square&amp;labelColor=0f172a">
  </p>
  <p>
    <a href="#quickstart">Quickstart</a> ·
    <a href="#architecture">Architecture</a> ·
    <a href="#measured-results">Benchmarks</a> ·
    <a href="#engineering-decisions--trade-offs">Engineering Decisions</a> ·
    <a href="#repository-map">Repo Map</a>
  </p>
  <p><strong>8/8 Unanswerable Refusals</strong> · <strong>15/15 Exact Citation Spans</strong> · <strong>100% Local Inference</strong></p>
  <p><sub>Refusals and spans are from the frozen v2 held-out run. The local stack runs embedding, reranking, and generation on your machine.</sub></p>
</div>

<div align="center">
  <img src="docs/verified-answer.png" alt="InsightForge answers that the shuttle limit is $47 per trip with inline Source 1 and highlights the exact sentence in the source panel">
  <p><em>Local run against a synthetic shuttle policy. The inline <code>[Source 1]</code> citation opens the indexed passage and highlights the exact reimbursement sentence.</em></p>
</div>

## Why InsightForge

- **Access-scoped retrieval.** Resolve document and collection permissions before dense or lexical ranking. Recheck evidence access before delivering cited answers.
- **Hybrid and cross-encoder ranking.** Fuse BM25 keyword matches with Nomic dense retrieval, then use MiniLM to score the query against each retained candidate.
- **Pre- and post-generation verification.** An evidence gate can refuse before generation. Afterward, the verifier checks evidence IDs and numeric grounding, then maps citations to verbatim spans.
- **Version-invalidated caching.** Optional Redis answer caching keys off a SQL-derived snapshot of permissions and index state. A cache hit still requires evidence checks.

## Architecture

```mermaid
flowchart LR
    UI["React UI"] --> API["Flask API"]
    API -->|Upload| Queue
    API -->|Ask| Scope

    subgraph Ingestion["Offline Ingestion"]
        Queue["Redis and Celery"] --> Parse["Parse and chunk with source locations"]
        Parse --> Embed["Batch Nomic embeddings"]
        Embed --> Vectors[("Versioned Chroma vectors")]
        Vectors --> Publish[("Publish ready chunks in PostgreSQL")]
    end

    subgraph Online["Online Query &amp; Verification"]
        Scope["Resolve access and history"] --> Cache{"Valid Redis answer?"}
        Cache -->|Miss or disabled| Search["Scoped dense search and BM25"]
        Search --> Rank["Weighted RRF and MiniLM"]
        Rank --> Gate{"Sufficient evidence?"}
        Gate -->|Yes| Generate["Pack evidence and generate with Ollama"]
        Generate --> Check["Verify claims, citations, and access"]
        Check --> Final["Cited answer or refusal"]
        Gate -->|No| Final
        Cache -->|Revalidated hit| Final
    end

    Vectors --> Search
    Publish --> Scope
    Publish --> Search
    Final -->|JSON or final SSE event| UI
```

1. **Index asynchronously.** Celery extracts text, retains source locations, and embeds chunks in batches. The worker writes vectors before committing the searchable version in PostgreSQL.
2. **Scope before ranking.** Flask resolves readable document IDs and authorized conversation history. Both search paths use that scope.
3. **Retrieve and verify.** MiniLM reranks the fused candidates. The evidence gate and adaptive context selection decide what reaches Ollama. Flask validates structured claims against the evidence and rechecks access.
4. **Show only the final answer.** Server-sent events report progress during generation. The final event carries the validated answer or refusal. The browser supports Stop, retry, and JSON fallback using the same request ID.
5. **Invalidate by version.** When enabled, the exact-answer cache keys eligible new conversations by user, collection, question, pipeline settings, and the SQL snapshot. Membership and index changes invalidate prior keys.

## Measured Results

The frozen v2 benchmark used **20 PDFs and 781 chunks** on an **8 GiB Apple M1**. Each split contained 22 answerable and eight unanswerable questions. Overall correctness includes correct refusals.

| Metric | Retained development | Held-out (single run) |
| --- | ---: | ---: |
| Overall correct | 24/30 (80.0%) | 20/30 (66.7%) |
| Answerable correct | 16/22 | 12/22 |
| Correct refusals | 8/8 | 8/8 |
| False refusals | 6/22 | 9/22 |
| Recall@5 | 0.8636 | 0.7727 |
| Recall@20 | 0.9091 | 0.8182 |
| MRR@10 | 0.7178 | 0.5996 |
| Supported cited claim groups | 16/16 | 12/13 |
| Exact citation spans | 22/22 | 15/15 |
| Request p50 / p95 | 8.47 / 14.02 s | 8.55 / 13.41 s |

Development used recorded human grades for matching responses and labels for refusals. Held-out grading was AI-assisted, with exact spans checked against PDF text. One held-out answer cited two exact passages and still used the wrong denominator. Nine answerable questions received refusals.

Prompt evaluation was the largest measured median stage at **4.88 s**, with **2.23 s** for decoding. The held-out timings come from revision `a73e61a`, before the switch to progress-only streaming. The streaming change was validated separately on synthetic data. [Methodology and case review](docs/benchmark.md)

Recompute the published scores offline from the saved case records.

```sh
python3 eval/v2/report.py
```

## Engineering Decisions & Trade-offs

| Decision | Evidence and trade-off |
| --- | --- |
| **Keep reranking** | MiniLM raised development Recall@5 from **0.7727 to 0.8636** after fusion. With 20 dense hits at the current weights, the fused pool can exclude BM25-only evidence before reranking. [Fusion diagnostic](docs/benchmark.md#what-fusion-can-lose) |
| **Remove specialized answer recovery** | Recovery gained one correct answer and lost one correct refusal. Both configurations scored **24/30**. Incomplete structured output can still retry once. [Recovery experiment](eval/v2/EXPERIMENTS.md#recovery-retention-check) |
| **Rebuild BM25** | The cache experiment cut BM25 p95 from **508.9 ms to 13.5 ms**. End-to-end p95 improved **4.17%** with the same score, below the experiment’s 15% retention threshold. [Cache experiment](eval/v2/EXPERIMENTS.md#perf-task-8-scale-and-load) |
| **Keep generation local** | On the separate 11-PDF provider comparison, local Ollama scored **24/30**, correctly refused **7/8**, and had **11.59 s p95**. The local path keeps questions and document passages on the machine during inference. [Provider comparison](docs/providers.md) |

## Quickstart

Run the stack locally with Docker Compose v2 and host Ollama. You’ll also need Git, OpenSSL, and Python 3.10+ for the smoke test. Start Ollama for your OS before pulling the models. First-time image builds and model downloads depend on your machine. [Host setup](docs/demo.md#start-host-ollama)

### 1. Clone and pull the models

```sh
git clone https://github.com/Sahilarora2165/InsightForge.git
cd InsightForge
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull nomic-embed-text:v1.5
```

### 2. Generate the local environment and start Compose

<details>
<summary>Copy the environment and startup commands</summary>

Run this from the repository root, then continue in the same terminal. It creates a private `.env.demo.local`, protects any existing file from overwrite, and starts the app on loopback port 8080.

```sh
demo_env=.env.demo.local
project="insightforge-smoke-$(date +%Y%m%d%H%M%S)"

(
  set -eC
  umask 077
  {
    for key in POSTGRES_PASSWORD SECRET_KEY JWT_SECRET_KEY; do
      value=$(openssl rand -hex 32)
      printf '%s=%s\n' "$key" "$value"
    done
    printf 'DEMO_PORT=8080\nDEMO_ORIGIN=http://localhost:8080\n'
  } > "$demo_env"
) &&
env -u OLLAMA_HOST docker compose -p "$project" --env-file "$demo_env" \
  build backend frontend &&
env -u OLLAMA_HOST docker compose -p "$project" --env-file "$demo_env" \
  up -d --no-build --wait --wait-timeout 180
```

</details>

### 3. Run the smoke test and inspect a citation

The smoke test uploads a synthetic shuttle policy, waits for indexing, and checks the cited answer and an evidence refusal.

```sh
env -u OLLAMA_HOST python3 scripts/demo_smoke.py \
  --project "$project" --env-file "$demo_env" \
  --base-url http://localhost:8080
```

<details>
<summary>Open citations in the local UI</summary>

Create an editor with a unique email and a password of at least 16 characters.

```sh
env -u OLLAMA_HOST docker compose -p "$project" --env-file "$demo_env" \
  exec backend flask create-user --role editor editor@example.com 'Demo Editor'
```

Sign in at [localhost:8080](http://localhost:8080), upload the [synthetic expense policy](eval/corpus/expense-claims.txt), and wait until it is ready. Ask how many calendar days a domestic traveler has to file a claim after returning. Open the source to check the **14 calendar days** in context.

</details>

<details>
<summary>Sample JSON excerpts for a cited answer and an evidence-gate refusal</summary>

**Cited answer.** “What is the maximum reimbursement for the Redwood Field Lab shuttle?”

```json
{
  "answer": "The maximum reimbursement for the Redwood Field Lab shuttle is $47 per trip. [Source 1]",
  "citations": [
    {
      "source_id": 1,
      "document_name": "redwood-shuttle.txt",
      "paragraph_number": 1,
      "quote": "The maximum reimbursement for the Redwood Field Lab shuttle is $47 per trip."
    }
  ]
}
```

**Evidence-gate refusal.** The question has insufficient evidence in the indexed documents.

```json
{
  "answer": "I don't have enough information in the uploaded documents to answer this question confidently.",
  "citations": [],
  "qa_id": null
}
```

</details>

## Repository Map

```text
.
├── backend/
│   ├── app/
│   │   ├── api/ask.py              # Authenticated JSON and streaming endpoints
│   │   └── services/
│   │       ├── ingest.py           # Parsing, chunking, and index publication
│   │       ├── rag.py              # Retrieval, reranking, and generation
│   │       ├── claim_grounding.py  # Claim and numeric grounding checks
│   │       ├── permissions.py      # Document and collection access rules
│   │       └── cache.py            # Versioned Redis answer cache
│   └── tests/                      # API, retrieval, and ingestion regressions
├── worker/tasks.py                 # Celery ingestion and reprocessing
├── frontend/src/                   # React chat, uploads, and citation viewer
├── eval/
│   ├── corpus/                     # Synthetic documents for local demos
│   └── v2/                         # Frozen case records, scoring, and experiments
├── scripts/
│   └── demo_smoke.py               # Local ingestion, citation, and refusal checks
├── docs/                           # Architecture, API, demo, and benchmarks
└── docker-compose.yml              # Local service configuration
```
