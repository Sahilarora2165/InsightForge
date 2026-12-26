# InsightForge

InsightForge lets teams ask questions about internal documents, inspect the passage behind an answer and keep inference local. It is designed for people who need to check a policy or technical detail without searching every file or exposing another team's documents.

[Run the demo](docs/demo.md) · [Review the evidence](docs/benchmark.md) · [Check the implementation](docs/testing.md)

![A synthetic shuttle policy answer with the exact reimbursement sentence highlighted in the source panel](docs/verified-answer.png)

## How a document becomes an answer

```mermaid
flowchart LR
    UI[React] -->|Upload or ask| API[Flask]
    API -->|Queue via Redis| Worker[Celery]
    Worker -->|Nomic vectors| V[(Chroma)]
    Worker -->|Publish ready version| DB[(PostgreSQL)]
    API --> Scope[Resolve access and history]
    DB --> Scope
    Scope --> Cache{Valid Redis answer?}
    Cache -->|Miss| Search[Dense search and BM25]
    V --> Search
    DB --> Search
    Search --> Rank[Weighted RRF and MiniLM]
    Rank --> Gate{Sufficient evidence?}
    Gate -->|Yes| Model[Ollama Qwen3 4B Instruct]
    Model --> Check[Validate claims and citations]
    Gate -->|No| Final[Answer or refusal]
    Check --> Final
    Cache -->|Revalidated hit| Final
    Final -->|JSON or SSE final| UI
```

1. **Index asynchronously.** Celery extracts text, chunks it with source locations and embeds it in batches. The worker writes vectors before committing the searchable version and chunks through SQLAlchemy. Failed or superseded jobs cannot publish a partial index as ready.
2. **Scope before ranking.** Personal documents and shared collections use application-level access controls. Flask resolves readable document IDs, checks conversation history and limits both retrieval paths to that scope. Shared infrastructure still requires trusted database and service operators.
3. **Retrieve and verify.** Nomic dense search and BM25 feed a weighted reciprocal rank fusion pool. A MiniLM cross-encoder reranks it. The evidence gate can refuse before inference. Adaptive context selection packs passages for structured generation. Flask checks evidence IDs, numeric grounding and exact source text, then rechecks access before publishing cited answers.
4. **Show only the final answer.** Server-sent events carry progress during work. A rejected claim never becomes a provisional chat message. The browser supports Stop, retry and JSON fallback with the same request ID.
5. **Invalidate by version.** When enabled, eligible new conversations can reuse an exact Redis answer keyed by user, collection, question, pipeline settings and a SQL-derived access and document snapshot. Membership and index changes invalidate old keys. Hits require fresh evidence checks. The broker remains necessary for uploads.

## Measured results

The frozen v2 evaluation used **20 PDFs and 781 chunks** on an 8 GiB Apple M1. Each split had 22 answerable and eight unanswerable questions. Overall correctness includes correct refusals.

| Metric | Retained development | Held-out, one run |
| --- | ---: | ---: |
| Overall correct | 24/30 (80.0%) | 20/30 (66.7%) |
| Answerable correct | 16/22 | 12/22 |
| Correct refusals | 8/8 | 8/8 |
| False refusals | 6/22 | 9/22 |
| Recall@5 / Recall@20 / MRR@10 | 0.8636 / 0.9091 / 0.7178 | 0.7727 / 0.8182 / 0.5996 |
| Supported cited claim groups | 16/16 | 12/13 |
| Exact spans | 22/22 | 15/15 |
| Request p50 / p95 | 8.47 / 14.02 s | 8.55 / 13.41 s |

Development used recorded human grades for matching responses and labels for refusals. Held-out grading was AI-assisted. Exact spans were checked against PDF text. One held-out explanation cited two exact passages yet used the wrong denominator. Nine answerable questions received refusals.

The frozen test at `a73e61a` predates the presentation change. Six of 19 requests with drafts ultimately refused. The release withholds drafts and was checked separately on synthetic data. These measurements describe one laptop and corpus. [Methodology and every held-out case](docs/benchmark.md)

## Engineering decisions

- **Keep reranking.** Development recall@5 rose from 0.7727 after fusion to 0.8636 after reranking. A full dense pool still excludes lexical-only candidates. A future version could rerank the deduplicated union at higher cost. [Fusion diagnostic](docs/benchmark.md#what-fusion-can-lose)
- **Remove specialized answer recovery.** It gained one correct answer and lost one correct refusal. Both configurations scored 24/30. Incomplete structured output can still retry once.
- **Rebuild BM25.** Caching it cut stage p95 from 508.9 to 13.5 ms, yet total p95 fell only 4.17%. Prompt evaluation dominated local inference, with a held-out median of 4.88 s versus 2.23 s decoding. [Experiment log](eval/v2/EXPERIMENTS.md)
- **Keep generation local.** On a separate 11-PDF development index, hosted Groq scored 25/30 versus Ollama's 24/30 and responded faster, but refused fewer absent questions correctly. It also required sending evidence off-host. [Paired comparison](docs/providers.md)

## Run locally

Use Docker Compose, host Ollama and Python 3.10+ for the smoke script. Start Ollama with the [host settings for your OS](docs/demo.md#start-host-ollama). From the repository root, pull the models and inspect the saved results. The report works offline without the models.

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull nomic-embed-text:v1.5
python3 eval/v2/report.py
```

Follow the [isolated setup and smoke test](docs/demo.md#start-a-clean-stack-and-run-the-live-smoke-suite) to generate local secrets, build the stack and provision an editor. Try the [90-second walkthrough](docs/demo.md#90-second-walkthrough) with the included synthetic policy.

The [v2 evidence package](eval/v2/README.md) reproduces aggregate scores without inference. Original PDFs and private captures are excluded. Use the [synthetic corpus](eval/corpus) for a public demo.
