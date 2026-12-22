import asyncio
from collections.abc import Iterator

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from testcontainers.community.postgres import PostgresContainer

from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.main import create_app


@pytest.fixture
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
