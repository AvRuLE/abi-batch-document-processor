# ABI Batch Document Processor

- Submit insurance claims in atomic batches through FastAPI and PostgreSQL.
- Use the React reviewer workspace to enter claims, preview JSON, search, and inspect accepted batches.

## Run locally

- Install uv, Node.js 24 with npm, and Docker with Compose. [Install uv](https://docs.astral.sh/uv/)
- Start Docker, then run these commands from the repository root.

```sh
npm ci --prefix ui
make dev
```

- Open **Submit batch → JSON import** to upload, preview, and submit the sample. [Reviewer workspace](http://127.0.0.1:5173) · [Sample JSON](examples/batch.json)
- Open **Claims** to inspect submissions or **System status** to check service health.
- Use Ctrl+C to stop the servers, then `make stop` to stop Compose and keep database data.
- Use `make api` or `make ui` for one server. [Development guide](docs/development.md)
- Use `make observability` for local metrics and tracing. [Observability guide](docs/observability.md)

## Test

- Run `make test-unit` for Python and React unit tests.
- Run `uv run --locked pytest tests/integration` with Docker for disposable PostgreSQL tests.
- Start `make dev` before running the browser suite. [Testing guide](docs/testing.md)

## API

- `POST /api/v1/batches` accepts JSON and a UUID in `Idempotency-Key`. A new commit returns 201. A replay returns 200 with the original receipt.
- `GET /api/v1/claims` searches by provider, external claim ID, policy number, UTC submission range, or batch ID. Pages default to 20 and allow up to 100. Use `batch_id` and `limit=100` to inspect a batch.
- `GET /api/v1/claims/{claim_id}/document` loads stored text for one claim.
- Try a commit, replay, and rollback from your shell. [Submission examples](docs/development.md#submit-with-curl)
- Inspect request and response schemas. [Swagger UI](http://127.0.0.1:8000/docs) · [OpenAPI](http://127.0.0.1:8000/openapi.json)

### Input rules

- Send an `application/json` object with a `claims` array of 1–100 items. All sample fields are required. The API rejects extra fields, including client-supplied status. Each accepted claim starts as `in_progress`. [Sample JSON](examples/batch.json)

- `provider_code` is trimmed and uppercased. Supported values are ALLIANZ, AXA, ZURICH, AIG, AVIVA and GENERALI.
- `external_claim_id` and `policy_number` are case-sensitive strings up to 128 characters. `claimant_name` is up to 255 characters. These fields are trimmed and must be nonblank and free of control characters. Leading zeros, punctuation and internal spacing are preserved.
- `claim_type` is MOTOR, HEALTH, LIFE, PROPERTY, TRAVEL, LIABILITY or OTHER. `claimed_amount_minor_units` is a JSON integer from 1 to 9,007,199,254,740,991. Supported currencies are EUR, USD, GBP and INR (two decimal places), JPY (zero) and KWD (three).
- `received_at` is a UTC timestamp with seconds and a `Z` or `+00:00` suffix, at most five minutes ahead of the server clock. `document_text` is pre-extracted, nonblank text of up to 50,000 Unicode code points, free of NUL characters. The API preserves its formatting.

- The full encoded JSON body, including whitespace and escapes, must fit within 10 MiB (10,485,760 bytes).

- Errors contain a stable `code`, a `message`, and an `errors` array. Where applicable, each issue identifies its zero-based `claim_index` and `field`. The API reports issues at the first failing stage, from request parsing and schema validation through business rules and database conflicts. The `X-Request-ID` response header correlates requests with logs.

- Malformed JSON returns 400, an oversized body 413, an unsupported media type 415, and invalid claim fields or in-batch duplicates 422. Stored duplicates and idempotency key conflicts return 409 with distinct codes. A missing claim document returns 404. A busy or unavailable database returns 503.

## Project assumptions about access

- Deploy the UI and API on a private network accessible to trusted reviewers. The deployment owns that network boundary.
- Anyone who reaches the API can submit and read claims across providers. The app assumes every reviewer has administrator access.
- Add verified identity, backend role-based permissions, and audit logs before supporting different access levels.

## Architecture decision

- `api/` owns HTTP models and errors. `services/` owns business rules and transactions. `data/` owns SQL and tables.
- Packages own their models and configuration. `domain/` holds shared business types, and root `config.py` holds environment settings.
- Keep the layered design for one ingestion channel and one database. Revisit hexagonal ports when adding a queue consumer or another store.

### Storage and transactions

- `batches` stores the UUID, UTC creation time, unique idempotency key, and fingerprint. `claims` references its batch and stores metadata and text.
- PostgreSQL enforces claim identity uniqueness on `(provider_code, external_claim_id)`, the foreign key, required columns, and the amount range. The API enforces allowlists and batch limits.
- Validate before writing. Insert the batch and claims on one connection in one transaction. A duplicate raises inside the transaction and rolls back both writes.
- The unique idempotency key coordinates concurrent retries. An equivalent replay returns the original receipt. A changed payload returns 409. Fingerprints ignore JSON formatting and claim order after normalization and preserve document text differences.
- Indexed filters run in SQL. Cursor order is batch time and UUID descending, then provider and external ID ascending. Date filters use an inclusive start and exclusive end. Claim lists omit document text.

### Frontend contract

- Zod validates API responses and accepts added fields.
- Deploy additive API changes first. Roll back dependent UI changes first. Version breaking contract changes.
- Drafts and retry keys stay in memory. After an unclear outcome, retry the unchanged draft with the original key while the page is open.

## Product trade-offs

### Should one invalid claim block every other claim?

- Atomic ingestion means one invalid claim blocks all 100 until the reviewer corrects and resubmits the batch.
- Keep atomic submission for batches reconciled as a unit. For independent claims, explore explicit per-claim results and retries for rejected claims.
- Compare correction time and reconciliation discrepancies before changing the workflow.

### How should reviewers correct imported claims?

- The current UI supports JSON paste and upload, preview, and manual entry.
- Observe reviewers handling failed imports. Add editable JSON or CSV rows with inline errors, local dates, and familiar currency amounts if that helps.

### What I deferred

- OCR and binary uploads require a separate document workflow.
- Claim lifecycle management would cover adjudication, status transitions, approved amounts, and payments.
- Prioritize identity, access controls, and audit logs before rollout. Then consider editable imports, refresh recovery, and a batch size informed by reviewer feedback.
- Revisit provider registration and deactivation, claim type registries, and provider-specific normalization once upstream contracts are known. Feature flags can coordinate independent releases.

### Time spent

- About 2 hours 40 minutes elapsed from exploration to final verification, excluding the existing scaffold and a usage-limit pause. Implementation began around 12:07 UTC on December 23, 2026.

### Extending this with AI

- A teammate could break atomicity by catching a duplicate inside the transaction or writing through a second connection.
- Let the conflict escape the transaction and run the PostgreSQL rollback and concurrency tests after ingestion changes.
