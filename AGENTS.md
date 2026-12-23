# InsightForge | single-task workflow

Keep Flask, SQLAlchemy, PostgreSQL, Chroma, Redis, Celery, Ollama and React. Improve the running app in place. The former migration plan at a63fd45 is historical. No framework swap, agents, second provider, semantic cache or UI rewrite.

## Start in the repository root

1. Run `git status --short --branch`. Preserve other work. Use a clean worktree for a new task. Run `git fetch origin main` then `python3 scripts/task.py next`. On a fresh task start at the fetched main commit. Resume the same branch if it exists, including an open PR. Never start the next task from a feature branch.
2. Read PROJECT_SPEC.md once per session and only the printed card. Inspect named functions, their callers and nearby tests. Check frontend/src/api/index.ts and frontend/src/types before API changes. Search before opening large files. Limit logs to the first actionable failure. Use actual locked versions and official docs when an API is uncertain.
3. State the outcome, files and proof in three lines. Create the printed branch from origin/main if absent. Reproduce the issue or capture a baseline, write a failing regression test where applicable, implement the minimum fix, then rerun. Keep handlers thin, type public functions, validate inputs and roll back failed transactions. Avoid unrelated formatting, upgrades or new dependencies.

## Finish one card

- Run the card's proof plus the applicable checks below. Inspect the staged diff for accidental files, secrets, behavior changes and missing tests. Update docs and placeholder config for changed behavior.
- Only after local proof passes, change exactly the current `[ ]` to `[x]` in IMPLEMENTATION_PLAN.md. This is a candidate until merged. Stage explicit files. Run `git diff --cached --check` and `python3 scripts/task.py check`. Review `git diff --cached --stat`.
- With publication authorized, commit on the task branch, push with upstream tracking, run `python3 scripts/task.py pushed`, then open or update one PR to main. Include task ID, test commands and outcomes, evidence, risks and rollback. Watch `gh pr checks --watch`. Fix failures on this branch and repeat checks on every new head. Never force push or merge without authorization.
- Stop after one PR. Report ID, observed proof, SHA, PR link and outstanding checks. Missing evidence, blocked tools, failed or absent CI mean incomplete. Keep the same task on retry. After merge start a fresh session on updated main. No chat transcript required.

## Checks from root

Use the project environment. Test only against isolated data. Install from the repo's dependency files as needed.

- Python or worker changes, run focused pytest first, then `(cd backend && python -m pytest -q && ruff check . && mypy app --ignore-missing-imports)`. Exercise changed worker code too.
- UI or API contract changes, run `(cd frontend && npm ci && npm run lint && npm run type-check && npm run build)` and `npm test -- --run` inside frontend for relevant Vitest suites. Check affected flows in a browser.
- Compose, dependencies or worker changes, run `docker compose config -q`, build affected images and exercise the real service path. Never substitute mocks for required integration evidence.
- Documentation only, verify commands, links and factual claims. Never suppress checks to obtain green CI.
