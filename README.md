# ABI Batch Document Processor

An async FastAPI service that ingests insurance claims into PostgreSQL in atomic batches, with a React workspace to submit JSON or enter claims manually, search, and inspect accepted batches.

## Run locally

Install uv, Node.js 24 with npm, and Docker with Compose. With Docker running, install frontend dependencies and start the stack. [Install uv](https://docs.astral.sh/uv/)

```sh
npm ci --prefix ui
make dev
```

Open the reviewer workspace on port 5173. Choose **Submit batch**, then **JSON import**, to upload the sample JSON, preview it and submit. Use **Claims** to search and inspect it, and **System status** to check API and database health. [Reviewer workspace](http://127.0.0.1:5173) · [Sample JSON](examples/batch.json)

The launcher waits for local PostgreSQL and applies Alembic migrations before starting the API. Run `make api` or `make ui` for one server. Press Ctrl+C to stop the foreground servers, then `make stop` to stop Compose while preserving database data. [Development guide](docs/development.md)

Run `make observability` to start the optional local metrics and tracing stack. [Observability guide](docs/observability.md)

## Test

```sh
make test-unit
uv run --locked ruff check .
uv run --locked mypy
uv run --locked pytest tests/integration
npm --prefix ui run typecheck
npm --prefix ui run build
```

The integration suite uses a disposable PostgreSQL instance and requires Docker. With `make dev` running, install Chromium with `npx playwright install chromium` from `ui/` and run `npm run test:e2e` there. [Testing guide](docs/testing.md)

## API

| Route | Behavior |
| --- | --- |
| `POST /api/v1/batches` | Accepts JSON and a client-generated UUID in `Idempotency-Key`. Returns a receipt with HTTP 201 on commit or 200 when replaying an equivalent batch under the same key. |
| `GET /api/v1/claims` | Searches claim metadata by provider, external claim ID, policy number, UTC submission date range and batch ID. Uses cursor pagination. Use `batch_id` and `limit=100` to inspect an accepted batch. |
| `GET /api/v1/claims/{claim_id}/document` | Reads the stored text for one claim on demand. |

Use the development guide to submit your own JSON with curl and reproduce a successful submission, a safe replay, and a database rollback. FastAPI serves interactive request schemas and a machine-readable contract. [Submission examples](docs/development.md#submit-with-curl) · [Swagger UI](http://127.0.0.1:8000/docs) · [OpenAPI](http://127.0.0.1:8000/openapi.json)

### Input rules

Send an `application/json` object with a `claims` array of 1–100 items. All sample fields are required. The API rejects extra fields, including client-supplied status. Each accepted claim starts as `in_progress`. [Sample JSON](examples/batch.json)

- `provider_code` is trimmed and uppercased. Supported values are ALLIANZ, AXA, ZURICH, AIG, AVIVA and GENERALI.
- `external_claim_id` and `policy_number` are case-sensitive strings up to 128 characters. `claimant_name` is up to 255 characters. These fields are trimmed and must be nonblank and free of control characters. Leading zeros, punctuation and internal spacing are preserved.
- `claim_type` is MOTOR, HEALTH, LIFE, PROPERTY, TRAVEL, LIABILITY or OTHER. `claimed_amount_minor_units` is a JSON integer from 1 to 9,007,199,254,740,991. Supported currencies are EUR, USD, GBP and INR (two decimal places), JPY (zero) and KWD (three).
- `received_at` is a UTC timestamp with seconds and a `Z` or `+00:00` suffix, at most five minutes ahead of the server clock. `document_text` is pre-extracted, nonblank text of up to 50,000 Unicode code points, free of NUL characters. The API preserves its formatting.

The full encoded JSON body, including whitespace and escapes, must fit within 10 MiB (10,485,760 bytes). A test batch with 100 documents of 50,000 ASCII characters each totaled 5,028,602 bytes and returned 201. A 15,028,602-byte request returned 413.

Errors contain a stable `code`, a `message`, and an `errors` array. Where applicable, each issue identifies its zero-based `claim_index` and `field`. The API reports issues at the first failing stage, from request parsing and schema validation through business rules and database conflicts. The `X-Request-ID` response header correlates requests with logs.

Malformed JSON returns 400, an oversized body 413, an unsupported media type 415, and invalid claim fields or in-batch duplicates 422. Stored duplicates and idempotency key conflicts return 409 with distinct codes. A missing claim document returns 404. A busy or unavailable database returns 503.

## Project assumptions about access

The reviewer UI runs inside a private network where reviewers can reach the backend. Deployment infrastructure must keep the API off the public internet and restrict access to trusted reviewers. This repository assumes that network boundary and does not provision it.

All reviewers are assumed to have administrator access to the shared dataset. The application does not authenticate users or check permissions. Anyone who can reach the API directly has the same access as a reviewer, including the ability to submit batches and read claims and document text across providers.

Before granting different levels of access, the deployment infrastructure will need to integrate with an identity provider and pass verified reviewer identities to the API. The backend will need to enforce role-based access control (RBAC) on each operation and record reviewer actions for auditing.

## Architecture decision

The batch processor has one ingestion channel (HTTP) and one database (PostgreSQL). The design keeps HTTP handling in `api/`, business rules and transaction ownership in `services/`, and SQL in `data/`. Each write in a batch uses the same database connection.

Each package owns its models, errors and package-specific configuration. HTTP request and response types belong in `api/`, use-case inputs and results in `services/`, and SQLAlchemy tables in `data/`. Shared business types belong in `domain/`. The root `config.py` holds application-wide environment settings.

We deferred a full hexagonal architecture because there is only one implementation of each integration today. If a queue consumer needs to submit batches or a second storage backend is introduced, we can define ports around those use cases and add adapters while keeping the ingestion rules in the service.

### Storage and transactions

`batches` records each accepted submission with a generated UUID, UTC creation time, unique idempotency key and fingerprint of the normalized claims. `claims` references its batch and stores metadata and document text. The database enforces unique `(provider_code, external_claim_id)` pairs, required columns, the batch foreign key and the integer amount range. The API maintains the allowlists and batch limits.

The service validates before writing, then inserts the batch and bulk-inserts claims in one transaction. If a stored claim conflicts, the service raises inside that transaction so PostgreSQL rolls back both the new claims and their batch. A unique key serializes concurrent submissions that share an idempotency key. A committed replay returns the original receipt, while changing the payload under a committed key returns 409. Fingerprints ignore JSON formatting and claim order after normalization and preserve differences in document text.

Filtering runs in SQL with indexes for batch order, batch membership, external IDs and policy numbers. Results sort by batch time and batch UUID descending, then provider and external ID ascending. The cursor continues that order with the same filters. Date bounds apply to batch submission time, with an inclusive start and exclusive end. Claim lists select metadata only, and the document endpoint reads the text by claim ID.

### Frontend contract

The React client validates responses through Zod and accepts extra response fields. Ship additive backend support before the UI depends on it. Roll back the dependent UI first and version breaking changes. Drafts and retry keys stay in memory. An unclear outcome lets the reviewer retry the unchanged draft with its original key while the page remains open.

## Product trade-offs

### Should one invalid claim block every other claim?

This project requires atomic ingestion. If one claim in a batch of 100 fails validation, the reviewer must correct the problem and resubmit before any of the 99 valid claims can proceed.

I’d ask reviewers and operations staff whether they reconcile each batch as a unit or work on claims independently. For reconciled batches, I’d keep all-or-nothing submission. For independent claims, I’d explore an explicit partial-acceptance workflow that returns a result for each claim and lets reviewers correct and resubmit only the rejected ones. I’d compare time spent correcting errors and reconciliation discrepancies before changing the default. Partial acceptance is outside this implementation.

### How should reviewers correct imported claims?

The lightweight UI design starts with JSON paste or upload, a preview and manual entry. I’d watch reviewers correct a failed import to see where they lose time. A next iteration could turn JSON or CSV into editable claim rows with inline errors, local dates and familiar currency amounts. Reviewers could then fix a claim without editing JSON or calculating minor units.

### What I deferred

I kept the first pass focused on atomic submission and inspection of pre-extracted text. OCR and binary uploads would add a separate document workflow. The claim lifecycle beyond ingestion would cover status transitions, adjudication, approved amounts and payments. A real rollout would first add identity, backend permissions and reviewer audit logging. I would then prioritize editable JSON/CSV imports, recovery after refresh, and revisit the batch size using reviewer feedback. Provider registration and deactivation, claim type registries, and provider-specific identifier normalization can follow once the upstream contracts and lifecycle requirements are known. Feature flags could coordinate releases when backend and UI deploy independently.

### Time spent

About 2 hours 40 minutes elapsed from the start of exploration at 09:50 UTC on December 23, 2026, to the start of final verification, including design and discussion. That estimate excludes the existing scaffold and the usage-limit pause from 12:21 to 14:53 UTC. Implementation began around 12:07 UTC.

### Extending this with AI

A junior engineer working with an AI agent could accidentally turn a duplicate into a successful partial batch by catching the conflict inside the transaction or writing through a second connection. Keep the conflict exception outside the commit path and use the PostgreSQL rollback and concurrency tests to check any changes to ingestion.
