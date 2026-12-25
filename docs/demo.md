# Run an isolated InsightForge demo

Use Docker Engine with Compose v2 or newer, Python 3.10+, and host Ollama. Allocate at least 4 GiB to Docker and leave additional memory for Ollama. Run builds before the smoke suite on 8 GiB hosts so model loading does not compete with image builds. The stack publishes only the Nginx listener on loopback. Use synthetic accounts and documents. PostgreSQL, Redis, Chroma, the API and the worker communicate on a project-specific Compose network.

## Start host Ollama

- **macOS with Docker Desktop:** start `OLLAMA_HOST=127.0.0.1:11434 ollama serve` if Ollama is stopped. Docker Desktop routes `host.docker.internal` to the host, including a loopback Ollama listener. [Docker Desktop host networking](https://docs.docker.com/desktop/features/networking/networking-how-tos/)
- **Linux with Docker Engine:** get the Docker bridge gateway with `docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}'`. Start Ollama with `OLLAMA_HOST=<bridge-gateway>:11434 ollama serve`. Compose maps `host.docker.internal` to the engine's host gateway. If the engine uses a custom host gateway, bind Ollama to that address instead. Restrict the listener to Docker's host interface and keep port 11434 inaccessible from external interfaces. [Compose host gateway](https://docs.docker.com/compose/how-tos/networking/)

Pull the configured models from the host. On Linux, set `OLLAMA_HOST` for the CLI to the same bridge address used by the server.

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull nomic-embed-text:v1.5
```

## Start a clean stack and run the live smoke suite

From the repository root, create a new project and a private env file. Use a different free port if 8080 is occupied, and update the origin to match. The environment file template is [`.env.demo.example`](../.env.demo.example).

```sh
project="insightforge-smoke-$(date +%Y%m%d%H%M%S)"
demo_env=$(mktemp)
chmod 600 "$demo_env"
for key in POSTGRES_PASSWORD SECRET_KEY JWT_SECRET_KEY; do
  printf '%s=%s\n' "$key" "$(openssl rand -hex 32)" >> "$demo_env"
done
printf 'DEMO_PORT=8080\nDEMO_ORIGIN=http://localhost:8080\n' >> "$demo_env"
compose() { env -u OLLAMA_HOST docker compose -p "$project" --env-file "$demo_env" "$@"; }

compose config -q
compose build --no-cache backend frontend
compose up -d --no-build --wait --wait-timeout 150
compose ps -a
compose exec -T backend alembic current
python3 scripts/demo_smoke.py --project "$project" --env-file "$demo_env" \
  --base-url http://localhost:8080 --exercise-lifecycle
```

The one-shot migration must exit zero. The worker health check looks for both ingestion task registrations on that worker. API readiness checks PostgreSQL, Redis, Chroma and both Ollama model tags. Nginx uses a separate liveness endpoint. The smoke script uses the same HTTP routes as the browser and verifies citation quotes against the uploaded bytes. With `--exercise-lifecycle`, it recreates the Chroma container, checks the same document's answer, stops Redis, checks both HTTP 503 responses, and retries the same upload after recovery.

Open `http://localhost:8080` to use the app. Provision a browser account from the operator console with a unique synthetic email and a password of at least 16 characters.

```sh
compose exec backend flask create-user --role editor editor@example.com 'Demo Editor'
```

Public registration is closed. Demo mode blocks admin routes, document deletion and reprocessing, collection deletion and sharing changes, account edits, and metrics. Users retain their own private collections and can upload, ask and download sources. The proxy enforces per-peer limits of 10 API requests per second, 10 authentication requests per minute and 15 upload/ask requests per minute, each with a small burst. HTTP 429 includes `Retry-After`. This is a local or tunneled demo. If operated through a TLS gateway, retain the local bind, restrict ingress and account for clients sharing one proxy address.

## 90-second walkthrough

Prepare the demo account and index the [synthetic expense policy](../eval/corpus/expense-claims.txt) before starting.

| Time | Show |
| --- | --- |
| 0–15s | Open the private collection and show the policy marked **Ready**. |
| 15–40s | Ask how many calendar days a domestic traveler has to file a claim after returning. The policy says **14 calendar days**. Open the citation to show the highlighted wording. |
| 40–65s | Start a fresh chat and ask what to write on the substitute form for a lost $29 receipt. The policy calls for a declaration with the item, merchant, and date. |
| 65–90s | Start a fresh chat and ask about an orbital telescope mirror warranty. Show the refusal and empty sources, then open the [benchmark](benchmark.md) for the measured results. |

This excerpt from the saved IF-032 benchmark capture illustrates how the answer route exposes a downstream refusal. It contains only stage timings and the outcome.

```json
{"http_status": 200, "status": "model_refusal", "top_logit": 5.325, "generation_attempts": 1, "retrieval_ms": 216.4, "total_ms": 5299.5}
```

## Clean restore and rollback

- To restore a clean synthetic demo, use the same validated release checkout, choose a new project name and port, and rerun setup and the smoke suite. Compose creates fresh project volumes for PostgreSQL, Redis, Chroma and shared uploads. Retain the previous project's env file and volumes until the replacement passes.
- For a reversible upgrade, leave the validated project intact and start the candidate under another project name and port, with its own env file. Set a distinct `DEMO_IMAGE_TAG` if rebuilding a project. If the candidate fails, stop that project and resume the previous project's images and matching volumes with `up -d --no-build --wait` from its release checkout. Verify `/ready` and the known synthetic answer at its port before switching the demo link or tunnel back.
- After validation, run `compose down` to stop a disposable demo and retain its data. Keep any volume deletion explicitly scoped to an identified disposable synthetic project. To preserve indexed data across a backup and restore, restore PostgreSQL together with the matching Chroma and upload snapshots.

Chroma persists under `/data` in its dedicated volume. Legacy stacks may have mounted `/chroma/chroma` against a newer Chroma image. This setup starts with separate volumes and leaves legacy storage alone.
