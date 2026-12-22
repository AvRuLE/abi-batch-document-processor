from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from abi_batch_document_processor.api.health import router
from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.postgres import Postgres


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        postgres = Postgres(config.database_conninfo)
        async with postgres.pool:
            app.state.postgres = postgres
            yield

    app = FastAPI(title="ABI Batch Document Processor", lifespan=lifespan)
    if config.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[str(origin).rstrip("/") for origin in config.cors_origins],
        )
    app.include_router(router)
    return app


app = create_app()
