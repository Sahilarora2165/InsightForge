# InsightForge | single-task workflow

Keep Flask, SQLAlchemy, PostgreSQL, Chroma, Redis, Celery, Ollama and React. Improve the running app in place. The former migration plan at a63fd45 is historical. No framework swap, agents, second provider, semantic cache or UI rewrite.

## Start in the repository root

1. Run `git status --short --branch`. Preserve other work. Use a clean worktree for a new task. Fetch the current checkpoint and run `python3 scripts/task.py next`. Start Task 01 from updated `main`. Start each later `task/NN` branch from the published, locally verified predecessor named by the script. Resume the same branch if it exists.
2. Read PROJECT_SPEC.md once per session and only the printed card. Inspect named functions, their callers and nearby tests. Check frontend/src/api/index.ts and frontend/src/types before API changes. Search before opening large files. Limit logs to the first actionable failure. Use actual locked versions and official docs when an API is uncertain.
3. State the outcome, files and proof in three lines. Create the printed branch from the base reported by the script if absent. Reproduce the issue or capture a baseline, write a failing regression test where applicable, implement the minimum fix, then rerun. Keep handlers thin, type public functions, validate inputs and roll back failed transactions. Avoid unrelated formatting, upgrades or new dependencies.

## Finish one card

- Run the card's proof plus the applicable checks below. Inspect the staged diff for accidental files, secrets, behavior changes and missing tests. Update docs and placeholder config for changed behavior.
- Only after local proof passes, change exactly the current `[ ]` to `[x]` in IMPLEMENTATION_PLAN.md. This records local acceptance for the stack. Stage explicit files. Run `git diff --cached --check` and `python3 scripts/task.py check`. Review `git diff --cached --stat`.
- With publication authorized, commit on the task branch, push with upstream tracking, run `python3 scripts/task.py pushed`, then report the branch, SHA, local checks, proof and any outstanding limitations. Defer PRs, CI and merges until the final delivery stage. Never force push or merge without authorization.
- Stop after one pushed checkpoint and wait for confirmation. Keep the same task on retry. At final delivery, use the verified stack for the PR to main, run CI on that final head, and resolve failures before merging with authorization.

## Checks from root

Use the project environment. Test only against isolated data. Install from the repo's dependency files as needed.

- Python or worker changes, run focused pytest first, then `(cd backend && python -m pytest -q && ruff check . && mypy app --ignore-missing-imports)`. Exercise changed worker code too.
- UI or API contract changes, run `(cd frontend && npm ci && npm run lint && npm run type-check && npm run build)` and `npm test -- --run` inside frontend for relevant Vitest suites. Check affected flows in a browser.
- Compose, dependencies or worker changes, run `docker compose config -q`, build affected images and exercise the real service path. Never substitute mocks for required integration evidence.
- Documentation only, verify commands, links and factual claims. Never suppress checks to obtain green CI.
