# Local test baseline

Run these commands from the repository root unless indicated. Use Python 3.11 or newer, Node.js 20 or newer, and Docker with Compose v2.

## Backend

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt pytest==9.2.0 pytest-cov==7.1.0 ruff==0.17.8 mypy==2.5.0
cd backend
python -m pytest -q tests/test_ask.py
python -m pytest -q --cov=app --cov-report=term
ruff check tests
ruff format --check tests
```

The first run needs network access if the `cl100k_base` tokenizer data is absent from the tiktoken cache. Tests use a per-test in-memory SQLite database and temporary directories. The JSON ask tests run the Flask route, RAG pipeline and history persistence with deterministic search, reranking and Ollama fixtures. They assert HTTP 200 with citations and HTTP 500 on a generation service failure in separate tests. The failure must leave no history row. Redis, Chroma and Ollama services are unnecessary for these tests.

Repo-wide `ruff check .`, `ruff format --check .` and `python -m mypy app --ignore-missing-imports` have inherited findings. These are separate from the passing checks on the test files. GitHub Actions workflow changes and PR gates are deferred to the final stage. That work includes correcting the worker build context in Actions and verifying image jobs on PRs.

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

Run from the repository root with Docker running. The worker Dockerfile copies files from both `backend/` and `worker/`.

```sh
docker compose config -q
docker build -f worker/Dockerfile .
```
