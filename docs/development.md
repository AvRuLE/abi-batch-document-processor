# Local development

Run the commands from the repository root. The API uses Python 3.13, which uv can install. Install frontend dependencies with `npm ci --prefix ui` before starting the UI.

| Command | Services |
| --- | --- |
| `make api` | Starts Compose PostgreSQL, waits for its health check, and runs FastAPI on `127.0.0.1:8000`. |
| `make ui` | Starts Vite on `127.0.0.1:5173`. The UI can open without the API and reports request failures. |
| `make dev` | Starts PostgreSQL, then runs FastAPI and Vite together. If a foreground server exits, the launcher stops its peer. |
| `make stop` | Stops and removes the Compose containers and network. PostgreSQL data stays in the named volume. |

Ctrl+C stops the foreground processes. PostgreSQL runs in the background until you run `make stop`. Have ports 5432, 8000, and 5173 available for the combined stack.

## Configuration

The backend supports `APP_ENV=local`, `test`, `staging`, and `production`. In `local` mode, the default `DATABASE_URL` is `postgresql://abi:abi@127.0.0.1:5432/abi`, matching the loopback-only Compose database. In all other modes, set `DATABASE_URL` explicitly. See [the backend environment template](../.env.example). Keep deployment credentials in the deployment environment.

Vite forwards local browser requests for `/api` to `http://127.0.0.1:8000`. Set `API_PROXY_TARGET` in the UI development environment to override the local proxy target. Configure the public `VITE_API_BASE_URL` at build time for staging or production when the API is served at a separate origin. Keep secrets out of `VITE_*` values because the browser bundle can expose them.

For example, with `DATABASE_URL` already set in the deployment environment, run the staging API and build the frontend from the repository root. This example assumes an HTTPS reverse proxy on the same host as the API:

```sh
APP_ENV=staging CORS_ORIGINS='["https://ui.example.com"]' \
  uv run --locked uvicorn abi_batch_document_processor.main:app --host 127.0.0.1 --port 8000
VITE_API_BASE_URL=https://api.example.com npm --prefix ui run build -- --mode staging
```

Set `CORS_ORIGINS` to a JSON list of exact frontend HTTP(S) origins when serving the frontend and API on different origins. The default is `[]`. The local Vite proxy uses the browser's same origin and requires no CORS setting. For production, use `APP_ENV=production` and Vite's default production build mode (`npm --prefix ui run build`).

## Scaffold layout

The API exposes `GET /api/v1/health/live` for process liveness and `GET /api/v1/health/ready` for PostgreSQL readiness. The readiness endpoint returns HTTP 503 when its database check fails.

Backend code lives in `src/abi_batch_document_processor/`, with package boundaries for the API, services, data, and middleware. The React application and npm lockfile live under `ui/`. This scaffold covers health checks and local startup.
