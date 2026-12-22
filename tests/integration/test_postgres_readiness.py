import asyncio
from collections.abc import Iterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from testcontainers.community.postgres import PostgresContainer

from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.main import create_app


@pytest.fixture(scope="module")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer("postgres:17-alpine", driver=None) as container:
        yield container


async def test_readiness_with_real_postgres(postgres: PostgresContainer) -> None:
    settings = Settings(
        app_env="test", database_url=SecretStr(postgres.get_connection_url())
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            async with asyncio.timeout(10):
                while True:
                    ready = await client.get("/api/v1/health/ready")
                    if ready.status_code == 200:
                        break
                    await asyncio.sleep(0.1)
            assert ready.json() == {"status": "ok"}


async def test_live_and_unready_when_database_cannot_connect(
    postgres: PostgresContainer,
) -> None:
    server, _, _ = postgres.get_connection_url().rpartition("/")
    settings = Settings(
        app_env="test", database_url=SecretStr(f"{server}/missing_database")
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            ready = await client.get("/api/v1/health/ready")
            live = await client.get("/api/v1/health/live")

    assert ready.status_code == 503
    assert ready.json() == {"status": "unready"}
    assert live.status_code == 200


async def test_transaction_commits_or_rolls_back(postgres: PostgresContainer) -> None:
    settings = Settings(
        app_env="test", database_url=SecretStr(postgres.get_connection_url())
    )
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        database: Postgres = app.state.postgres

        async with database.engine.begin() as connection:
            await connection.execute(text("CREATE TABLE transaction_probe (id int)"))
            await connection.execute(text("INSERT INTO transaction_probe VALUES (1)"))

        with pytest.raises(RuntimeError, match="abort transaction"):
            async with database.engine.begin() as connection:
                await connection.execute(
                    text("INSERT INTO transaction_probe VALUES (2)")
                )
                raise RuntimeError("abort transaction")

        async with database.engine.connect() as connection:
            result = await connection.scalars(text("SELECT id FROM transaction_probe"))
            assert list(result) == [1]
