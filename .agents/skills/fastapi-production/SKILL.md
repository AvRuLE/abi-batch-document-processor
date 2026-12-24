---
name: fastapi-production
description: Develop and review production FastAPI backend changes in ABI Batch Document Processor, including HTTP contracts, security, async PostgreSQL access, runtime operations, and document processing.
---

# Production FastAPI

## Project conventions

- Check locked framework versions before using new APIs.
- Keep HTTP models and errors in `api/`, transactions in `services/`, and SQL in `data/`.
- Use middleware for shared policies and dependencies for route-level access rules. Enforce ownership and tenant boundaries in data access.
- Create process resources in the FastAPI lifespan. Reuse the async SQLAlchemy engine with Psycopg 3.
- Use one connection per atomic write. Commit before returning HTTP success.
- Preserve the `/api/v1` contract and document models and errors in OpenAPI.
- Keep liveness independent of PostgreSQL. Bound the readiness probe.
- Verify success and failure paths. See the [testing guide](../../../docs/testing.md).
- Keep deployment credentials separate from frontend build settings. See the [development guide](../../../docs/development.md).

## References

- [HTTP contracts and security](references/http-security.md) for routes, schema changes, authentication, authorization, error handling, and browser access.
- [Async PostgreSQL](references/database.md) for transaction boundaries, pooling, query performance, migrations, and recovery.
- [Runtime and verification](references/runtime.md) for async I/O, deployment, observability, testing, and release checks.
- [Document processing](references/documents.md) for uploads, job durability, retries, and tenant data lifecycle.
