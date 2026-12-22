# ABI Batch Document Processor

A scaffold with an async FastAPI API, PostgreSQL, and a React frontend. The browser displays API liveness and database readiness.

## Run locally

Install [uv](https://docs.astral.sh/uv/), Node.js 24 with npm, and Docker with Compose. With Docker running, install the frontend dependencies:

```sh
npm ci --prefix ui
make dev
```

Open [the frontend](http://127.0.0.1:5173) or [the API docs](http://127.0.0.1:8000/docs).

- `make api` starts PostgreSQL and the API.
- `make ui` starts the frontend independently.
- `make stop` stops Compose services and preserves the PostgreSQL data volume.

Press Ctrl+C to stop the foreground servers. See the [development guide](docs/development.md) for configuration and the [testing guide](docs/testing.md) for verification.
