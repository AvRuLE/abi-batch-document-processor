# Testing

Run these commands from the repository root.

## Unit test hooks

Run `npm ci --prefix ui` and `make install-hooks` once per clone. The Git pre-commit hook runs strict mypy on `src/`, the UI TypeScript check, then `make test-unit`. Any failure blocks the commit. That command runs Pytest unit tests and Vitest without Docker.

In a trusted Codex project, use `/hooks` to review and trust the project’s `Stop` hook. It runs the same unit tests when Codex hands control back. A failure prompts one follow-up attempt. If the tests still fail, the hook reports the failure and allows handoff.

## GitHub CI

Changes to `main` require a pull request with a passing **Unit and end-to-end tests** check. CI runs both unit suites and the Playwright smoke test against FastAPI, PostgreSQL, and the React UI.

## Backend

```sh
uv run --locked ruff check .
uv run --locked mypy
uv run --locked pytest tests/unit
uv run --locked pytest tests/integration
```

Unit tests run without Docker. Integration tests require a running Docker engine. Testcontainers creates a disposable PostgreSQL instance and gives the tests its connection URL.

## Frontend

```sh
npm ci --prefix ui
npm --prefix ui test
npm --prefix ui run typecheck
npm --prefix ui run build
```

To build using Vite's staging mode, run `npm --prefix ui run build -- --mode staging`.

## Full stack

Open a terminal and run `make dev`. From another terminal, install the Playwright browsers and run the smoke test against the running stack:

```sh
cd ui
npx playwright install chromium
npm run test:e2e
```

Playwright defaults to `http://127.0.0.1:5173`. Set `PLAYWRIGHT_BASE_URL` to test a different running frontend. The smoke test checks the health status displayed in the browser using the running API and PostgreSQL. Press Ctrl+C in the terminal running `make dev`, then run `make stop` from the repository root.
