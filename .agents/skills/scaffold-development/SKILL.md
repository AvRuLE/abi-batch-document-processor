---
name: scaffold-development
description: Work on local startup, health checks, or environment configuration in ABI Batch Document Processor.
---

# Scaffold development

- Read [the development guide](../../../docs/development.md) for the service and environment contract.
- Start the full stack with `make dev`. Use `make api` to run the API with Compose PostgreSQL and `make ui` to run Vite independently.
- Keep the local database settings in Compose and the backend defaults aligned. Set an explicit database URL in test, staging, and production.
- Verify API liveness and database readiness at `/api/v1/health/live` and `/api/v1/health/ready`. Follow [the testing guide](../../../docs/testing.md) for unit, integration, and browser checks.
- After verifying a stack you started, stop its foreground servers and use `make stop` to stop Compose.
