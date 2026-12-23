from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import make_url
from sqlalchemy.engine import Connection
from testcontainers.community.postgres import PostgresContainer

from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.postgres import Postgres
from abi_batch_document_processor.main import create_app

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def postgres_container() -> Iterator[PostgresContainer]:
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        yield postgres


@pytest.fixture
async def migrated_app(postgres_container: PostgresContainer) -> AsyncIterator[FastAPI]:
    container_url = postgres_container.get_connection_url()
    database_name = f"test_{uuid4().hex}"
    with psycopg.connect(container_url, autocommit=True) as connection:
        connection.execute(
            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name))
        )

    url = make_url(container_url).set(database=database_name)
    app = create_app(
        Settings(
            app_env="test",
            database_url=SecretStr(url.render_as_string(hide_password=False)),
        )
    )

    def migrate(connection: Connection) -> None:
        config = Config(ROOT / "alembic.ini")
        config.attributes["connection"] = connection
        command.upgrade(config, "head")

    async with app.router.lifespan_context(app):
        postgres: Postgres = app.state.postgres
        async with postgres.engine.begin() as connection:
            await connection.run_sync(migrate)
        yield app
