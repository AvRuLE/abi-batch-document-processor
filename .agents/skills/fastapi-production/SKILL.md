---
name: fastapi-production
description: Develop and review production FastAPI backend changes in ABI Batch Document Processor, including HTTP contracts, security, async PostgreSQL access, runtime operations, and document processing.
---

# Production FastAPI

Use this skill when implementing or reviewing backend behavior or preparing a deployment. Check the project's locked versions before using framework features from upstream docs. Apply the guidance relevant to the change.

## Project conventions

- Keep typed request and response models, routing, and HTTP error mapping in `api/`. Put business rules and transaction boundaries in `services/`, and SQLAlchemy Core queries in `data/`. Use `middleware/` for request-wide concerns and FastAPI dependencies for identity and route-level policy. Enforce ownership and tenant boundaries where the data is accessed.
- Use `create_app(settings)` and the FastAPI lifespan for process-owned resources. Reuse the async SQLAlchemy engine with Psycopg 3. Pass the same connection through every repository call in an atomic write and finish the transaction before returning HTTP success.
- Keep PostgreSQL username/password authentication in local Compose and supply an explicit `DATABASE_URL` in test, staging, and production. Keep deployment credentials and browser build configuration separate. See the [development guide](../../../docs/development.md).
- Preserve the `/api/v1` contract and document endpoints, models, and errors in OpenAPI. Keep process liveness independent of PostgreSQL and use a bounded database readiness probe.
- Verify with the repository's [testing guide](../../../docs/testing.md). Exercise the affected failure modes as well as success. For deployment reviews, distinguish verified behavior from assumptions that need staging or production evidence.

## References

- [HTTP contracts and security](references/http-security.md) for routes, schema changes, authentication, authorization, error handling, and browser access.
- [Async PostgreSQL](references/database.md) for transaction boundaries, pooling, query performance, migrations, and recovery.
- [Runtime and verification](references/runtime.md) for async I/O, deployment, observability, testing, and release checks.
- [Document processing](references/documents.md) for uploads, job durability, retries, and tenant data lifecycle.
