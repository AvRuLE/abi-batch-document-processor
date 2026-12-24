---
name: scaffold-development
description: Work on local startup, health checks, or environment configuration in ABI Batch Document Processor.
---

# Scaffold development

- Run `make dev` for the full stack, `make api` for FastAPI and PostgreSQL, or `make ui` for Vite.
- Keep local Compose and API database credentials aligned. Set `DATABASE_URL` in test, staging, and production.
- Check `/api/v1/health/live` for liveness and `/api/v1/health/ready` for database readiness.
- Stop foreground servers and run `make stop` after verification.
- See the [development guide](../../../docs/development.md) and [testing guide](../../../docs/testing.md).
