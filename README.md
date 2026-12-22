# ABI Batch Document Processor

A scaffold with an async FastAPI API, PostgreSQL, and a React frontend. The browser displays API liveness and database readiness.

## Run locally

Install [uv](https://docs.astral.sh/uv/), Node.js 24 with npm, and Docker with Compose. With Docker running, install the frontend dependencies:

```sh
npm ci --prefix ui
make dev
```

Open the [frontend](http://127.0.0.1:5173).

- `make api` starts PostgreSQL and the API.
- `make ui` starts the frontend independently.
- `make observability` starts the optional [local observability stack](docs/observability.md).
- `make stop` stops Compose services and preserves named data volumes.

Local PostgreSQL requires a username and password. To customize them, copy `.env.example` to `.env` and see the [database configuration](docs/development.md#configuration).

Press Ctrl+C to stop the foreground servers. See the [development guide](docs/development.md) for configuration and the [testing guide](docs/testing.md) for verification.

## API reference

With the API running, use [Swagger UI](http://127.0.0.1:8000/docs) to inspect schemas and send requests with **Try it out**. FastAPI generates the [OpenAPI spec](http://127.0.0.1:8000/openapi.json) from the routes and their typed models, so frontend engineers can import it into API tools.
