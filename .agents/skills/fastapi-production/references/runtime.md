# Runtime and verification

## Async execution

- Await network and database I/O from `async def`. FastAPI offloads synchronous route handlers and dependencies to a thread pool. Calls to ordinary synchronous helpers from an async route run on its event-loop thread unless explicitly offloaded. Bound offloaded work and run sustained CPU-heavy jobs in worker processes. [FastAPI concurrency](https://fastapi.tiangolo.com/async/)
- Initialize shared clients in lifespan, set outbound deadlines and connection limits, and close clients on shutdown. Bound fan-out and queue depth. Let cancellation propagate after cleanup. Retry only transient failures when the operation is safe to replay. Use backoff, jitter, and a total time budget. [FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/), [Python asyncio tasks](https://docs.python.org/3.13/library/asyncio-task.html)

## Deployment

- Use the locked Python and dependency set for CI and deployment. Install runtime dependencies with `uv sync --locked --no-dev`. Build a reproducible runtime image if deploying containers, run as a non-root user, and inject secrets at runtime. Run Uvicorn without reload under a supervisor or orchestrator that forwards termination signals and restarts failed processes. [uv locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/), [FastAPI in containers](https://fastapi.tiangolo.com/deployment/docker/)
- Terminate HTTPS at the ingress or reverse proxy. Restrict backend access and trust forwarded headers only from configured proxies. Keep client request deadlines, ingress timeouts, upstream call budgets, and the termination grace period consistent with expected request work. Uvicorn's keep-alive timeout applies between requests. Set a separate request deadline where needed. [Uvicorn settings](https://uvicorn.dev/settings/), [Uvicorn server behavior](https://uvicorn.dev/server-behavior/)
- Start with one server process per container when an orchestrator manages replicas. On a standalone host, size the worker count from load tests and budget memory and PostgreSQL pool capacity per worker. Bound in-flight work and handle overload with prompt, documented responses. [FastAPI deployment concepts](https://fastapi.tiangolo.com/deployment/concepts/), [Uvicorn resource limits](https://uvicorn.dev/settings/#resource-limits)
- Use `/api/v1/health/live` for liveness and `/api/v1/health/ready` for readiness. Readiness can fail while PostgreSQL is unavailable. Use a startup probe if initialization needs more time. During a rollout, stop routing new work to terminating instances and give in-flight requests a bounded interval to finish. [Kubernetes probes](https://kubernetes.io/docs/concepts/workloads/pods/probes/)

## Observability

- Emit structured logs with correlation IDs and sanitized error details. Trace outbound HTTP, database operations, and worker handoffs as needed. Track request rates, latency distributions, errors, concurrency, pool saturation, and queue age and failures. Label HTTP metrics by route template and status, keeping request IDs, user IDs, and raw URLs out of metric labels. [OpenTelemetry HTTP metrics](https://opentelemetry.io/docs/specs/semconv/http/http-metrics/)
- Set availability and latency targets with owners. Alert on user-facing errors, sustained latency, and backlog that threatens completion targets. Test under representative traffic and verify recovery from a dependency outage, capacity exhaustion, and a rolling restart.

## Verification

- Use pytest for service logic and API contracts. Exercise FastAPI lifespan with context-managed `TestClient` or explicit lifespan handling around async ASGI tests. Reset dependency overrides after each test. Test authorization denials, invalid requests, and output filtering when relevant. [FastAPI lifespan tests](https://fastapi.tiangolo.com/advanced/testing-lifespan/), [FastAPI async tests](https://fastapi.tiangolo.com/advanced/async-tests/)
- Use the existing PostgreSQL Testcontainers setup for database behavior. Prove commit and rollback, constraints, and relevant concurrent writes against PostgreSQL. Run the existing browser smoke test for changes affecting UI-to-API behavior. [Repository testing guide](../../../../docs/testing.md)
- In CI, verify the lockfile, Ruff and mypy checks, unit and integration suites, and affected contracts. Scan dependencies and runtime images, and keep a patch cadence. Before promotion, verify probes, secrets, migration compatibility, failure paths, and an application rollback that still works with the deployed schema.
