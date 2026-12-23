import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST
from starlette.types import ASGIApp

from abi_batch_document_processor.api.exception_handlers import (
    BusinessResponseMiddleware,
    register_exception_handlers,
)
from abi_batch_document_processor.api.health import router as health_router
from abi_batch_document_processor.api.routes.batches import router as batches_router
from abi_batch_document_processor.api.routes.claims import router as claims_router
from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.middleware.https import RequireHTTPSMiddleware
from abi_batch_document_processor.middleware.request_size import (
    BatchRequestSizeMiddleware,
)
from abi_batch_document_processor.middleware.request_telemetry import (
    RequestTelemetryMiddleware,
)
from abi_batch_document_processor.observability import Observability


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    observability = Observability(config)
    postgres: Postgres | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal postgres
        database = Postgres(
            config.database_conninfo,
            pool_size=config.database_pool_size,
            pool_timeout=config.database_pool_timeout,
        )
        postgres = database
        app.state.postgres = database
        try:
            observability.start()
            yield
        finally:
            postgres = None
            try:
                await database.engine.dispose()
            finally:
                await asyncio.to_thread(observability.shutdown)

    class InstrumentedAPI(FastAPI):
        def build_middleware_stack(self) -> ASGIApp:
            # Wrap Starlette's error handler so its 500 response receives a request ID.
            return RequestTelemetryMiddleware(
                super().build_middleware_stack(), observability
            )

    app = InstrumentedAPI(
        title="ABI Batch Document Processor API",
        description="Inspect the API contract and try requests against this server.",
        lifespan=lifespan,
        telemetry={
            "auto_configure": False,
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
        },
    )
    register_exception_handlers(app)
    app.add_middleware(BatchRequestSizeMiddleware)
    app.add_middleware(BusinessResponseMiddleware)
    cors_origins = config.cors_allow_origins
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=[
                "Idempotency-Key",
                "X-Request-ID",
                "traceparent",
                "tracestate",
            ],
            expose_headers=["X-Request-ID"],
        )
    if config.requires_https:
        app.add_middleware(RequireHTTPSMiddleware)
    if config.expose_metrics:

        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(
                observability.scrape(postgres), media_type=CONTENT_TYPE_LATEST
            )

    app.include_router(health_router)
    app.include_router(batches_router)
    app.include_router(claims_router)
    return app


app = create_app()
