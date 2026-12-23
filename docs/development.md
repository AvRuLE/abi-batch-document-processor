# Local development

Run the commands from the repository root. The API uses Python 3.13, which uv can install. Install frontend dependencies with `npm ci --prefix ui` before starting the UI.

| Command | Services |
| --- | --- |
| `make api` | Starts local Compose PostgreSQL, waits for its health check, applies migrations and runs FastAPI on `127.0.0.1:8000`. |
| `make ui` | Starts Vite on `127.0.0.1:5173`. The UI can open without the API and reports request failures. |
| `make dev` | Prepares the local database as `make api` does, then runs FastAPI and Vite together. If a foreground server exits, the launcher stops its peer. |
| `make migrate` | Applies Alembic migrations to the database selected by the API configuration. |
| `make observability` | Starts the optional Grafana, Prometheus, and Tempo stack. See the [observability guide](observability.md). |
| `make stop` | Removes Compose containers and the network. Named data volumes are preserved. |

Ctrl+C stops the foreground processes. PostgreSQL runs in the background until you run `make stop`. Have ports 5432, 8000, and 5173 available for the combined stack.

## Configuration

The backend supports `APP_ENV=local`, `test`, `staging`, and `production`. For local Compose, copy [the environment template](../.env.example) to `.env` and set `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. Compose initializes PostgreSQL with those credentials. FastAPI uses them for its loopback connection, and the Compose health check runs an authenticated query over TCP using SCRAM-SHA-256. The defaults use `abi` for all three values.

PostgreSQL applies the initialization values when creating a fresh data volume. For an existing volume, keep its credentials in `.env` and change the role in PostgreSQL when rotating the password. Set `DATABASE_URL` explicitly for test, staging, production, or an external local database. Keep deployment credentials in the deployment environment.

Vite forwards local browser requests for `/api` to `http://127.0.0.1:8000`. Set `API_PROXY_TARGET` in the UI development environment to override the local proxy target. Configure the public `VITE_API_BASE_URL` at build time for staging or production when the API is served at a separate origin. Keep secrets out of `VITE_*` values because the browser bundle can expose them.

The staging and production API requires HTTPS for all requests, including health checks and CORS preflights. The app returns `403 HTTPS_REQUIRED` before reading the body when the ASGI server reports HTTP.

When terminating TLS at a reverse proxy, restrict access to the API listener to that proxy and have the proxy overwrite incoming `X-Forwarded-Proto` and `X-Forwarded-For` with values it establishes. Enable Uvicorn proxy headers and set `--forwarded-allow-ips` to the immediate trusted proxy addresses. The app uses the scheme supplied by Uvicorn. Configure health checks through the HTTPS proxy or an HTTPS listener. See [Uvicorn's proxy guidance](https://uvicorn.dev/deployment/#proxies-and-forwarded-headers).

With `DATABASE_URL` set in the deployment environment, apply migrations, run the staging API and build the frontend in a separate terminal. These commands assume an HTTPS reverse proxy running on the API host and connecting over IPv4 loopback.

```sh
APP_ENV=staging make migrate
APP_ENV=staging CORS_ORIGINS='["https://ui.example.com"]' \
  uv run --locked uvicorn abi_batch_document_processor.main:app \
    --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log
```

```sh
VITE_API_BASE_URL=https://api.example.com npm --prefix ui run build -- --mode staging
```

For separate frontend and API origins, set `CORS_ORIGINS` to a JSON list of exact HTTPS frontend origins in staging and production. The `test` environment also accepts exact HTTP origins. An empty list disables cross-origin access in those environments. Local development allows all origins regardless of the list and uses synthetic data only. The local Vite proxy uses the browser's same origin. For production, use `APP_ENV=production` and Vite's default production build mode (`npm --prefix ui run build`).

## Database migrations

Start with a local database at the latest revision (`make migrate`). Edit [the SQLAlchemy schema](../src/abi_batch_document_processor/data/schema.py), then run `make migration message="Describe the schema change"`. Alembic compares the configured database with the edited metadata and writes a draft under `migrations/versions/`.

Review both migration directions, especially renames, destructive operations, and any required data backfills. Keep revisions independent of live application models. Run `make migrate` followed by `make migration-check` to verify that Alembic detects no remaining differences. Commit the schema and revision together.

The local launcher applies `alembic upgrade head` after the Compose database is healthy and stops if migration fails. For an external database, run `make migrate` with the matching environment before starting the API. Deployments should run one migration step before rolling out API workers. If a migration fails, resolve the error and rerun `make migrate` before startup.

## Application layout

The API exposes `GET /api/v1/health/live` for process liveness and `GET /api/v1/health/ready` for PostgreSQL readiness. The readiness endpoint returns HTTP 503 when its database check fails.

Backend code lives in `src/abi_batch_document_processor/`, with package boundaries for the API, services, data, and middleware. The React application and npm lockfile live under `ui/`. Its API boundary lives in `ui/src/api/`, with submission and claim review under `ui/src/features/`.

## Database access

The backend uses async SQLAlchemy Core with Psycopg 3. Existing `postgresql://` URLs work, and `postgresql+psycopg://` selects the same driver explicitly. Each server process owns one pool with a hard limit of `DATABASE_POOL_SIZE` connections (default 4). When the pool fills, application checkouts wait up to `DATABASE_POOL_TIMEOUT` seconds (default 5). Budget connections across all server processes and replicas. The health probe has its own one-second deadline.

For writes, the service owns the transaction and passes the same connection to each database operation. The block commits on success and rolls back if an exception escapes. Ingestion raises a claim conflict inside the transaction, and the API maps the exception after rollback. Keep file or network work outside the transaction. [Ingestion service](../src/abi_batch_document_processor/services/ingestion.py)

## Submit with curl

Run these examples from the repository root in a second terminal while `make dev` or `make api` is running. Use a local test database and synthetic claim data. The commands show the HTTP status, headers and body.

```sh
api=http://127.0.0.1:8000/api/v1
sample_key=04d84bba-4988-48dc-95a8-d03278a0dfaf
rollback_key=80490e76-e488-46bc-9c2a-bfb847167c0e

submit_batch() {
  curl -sS -i "$api/batches" \
    -H 'Content-Type: application/json' \
    -H "Idempotency-Key: $1" \
    --data-binary "$2"
}

# On a fresh database this returns 201 with replayed=false.
submit_batch "$sample_key" @examples/batch.json

# This returns 200 with replayed=true and the original batch ID and timestamp.
submit_batch "$sample_key" @examples/batch.json

# This returns 422 VALIDATION_ERROR because a batch needs at least one claim.
submit_batch "$rollback_key" '{"claims":[]}'

# This returns 409 DUPLICATE_CLAIMS and flags claim_index 1.
submit_batch "$rollback_key" @examples/batch-conflict.json

# The fresh claim in the conflicting batch was rolled back. Expect items: [].
curl -sS --get "$api/claims" \
  --data-urlencode 'provider_code=AXA' \
  --data-urlencode 'external_claim_id=DEMO-ATOMIC-002'
```

Copy the `batch_id` from the receipt, then copy a claim's `id` from the search result.

```sh
batch_id='paste-batch-uuid-here'
curl -sS --get "$api/claims" \
  --data-urlencode "batch_id=$batch_id" \
  --data-urlencode 'limit=100'

claim_id='paste-claim-uuid-here'
curl -sS "$api/claims/$claim_id/document"
```

For your own data, copy `examples/batch.json` to `my-batch.json`, edit the claim fields with unique provider and external ID pairs, and generate a UUID for the new batch. Use the same key and payload again after a timeout or interrupted response. If the original request committed, the retry returns its receipt. [Input rules](../README.md#input-rules)

```sh
my_batch_key=$(uuidgen)
submit_batch "$my_batch_key" @my-batch.json
```
