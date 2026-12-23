# Testing

Run these commands from the repository root.

## Unit test hooks

Run `npm ci --prefix ui` and `make install-hooks` once per clone. The Git pre-commit hook runs strict mypy on `src/`, the UI TypeScript check, then `make test-unit`. Any failure blocks the commit. That command runs Pytest unit tests and Vitest without Docker.

In a trusted Codex project, use `/hooks` to review and trust the project’s `Stop` hook. It runs the same unit tests when Codex hands control back. A failure prompts one follow-up attempt. If the tests still fail, the hook reports the failure and allows handoff.

## GitHub CI

On pull requests targeting `main` and pushes to `main`, three jobs run in parallel on separate runners.

- Unit tests run alongside Ruff, mypy, the frontend typecheck and the frontend build in one job.
- Integration tests use PostgreSQL through Testcontainers.
- Playwright runs Chromium against FastAPI, Compose PostgreSQL and the React UI.

The required **Unit and end-to-end tests** check passes only when all three jobs succeed.

## Backend

```sh
uv run --locked ruff check .
uv run --locked mypy
uv run --locked pytest tests/unit
uv run --locked pytest tests/integration
```

Unit tests run without Docker. Integration tests require a running Docker engine. Testcontainers starts PostgreSQL 17, and the claim integration tests apply the Alembic migrations to disposable databases inside that instance.

## Frontend

```sh
npm ci --prefix ui
npm --prefix ui test
npm --prefix ui run typecheck
npm --prefix ui run build
```

To build using Vite's staging mode, run `npm --prefix ui run build -- --mode staging`.

## Full stack

Open a terminal and run `make dev`. From another terminal, install Chromium and run the Playwright suite against the running stack.

```sh
cd ui
npx playwright install chromium
npm run test:e2e
```

Playwright defaults to `http://127.0.0.1:5173`. Set `PLAYWRIGHT_BASE_URL` to test a different running frontend backed by a test database. The suite checks system health, JSON upload and preview, validation feedback, duplicate inspection with draft preservation, manual entry, combined history filters, and original batch and document inspection. The retry test lets the API commit a batch, drops the receipt in the browser, and verifies that retrying with the same key returns the original receipt.

Reviewer tests generate unique synthetic identifiers and leave successful submissions in the test database. Press Ctrl+C in the terminal running `make dev`, then run `make stop` from the repository root.
