from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, make_url, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import ProgrammingError
from testcontainers.community.postgres import PostgresContainer

from abi_batch_document_processor.data.schema import batches, claims

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    with PostgresContainer("postgres:17-alpine", driver=None) as postgres:
        database_url = postgres.get_connection_url()
        monkeypatch.setenv("APP_ENV", "test")
        monkeypatch.setenv("DATABASE_URL", database_url)
        url = make_url(database_url).set(drivername="postgresql+psycopg")
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()


def test_upgrade_head_and_repeat_preserve_data(engine: Engine) -> None:
    config = Config(ROOT / "alembic.ini")
    command.upgrade(config, "head")
    assert set(inspect(engine).get_table_names()) == {
        "alembic_version",
        "batches",
        "claims",
    }

    with engine.begin() as connection:
        batch_id, created_at = connection.execute(
            batches.insert()
            .values(idempotency_key=uuid4(), request_fingerprint=bytes(32))
            .returning(batches.c.id, batches.c.created_at)
        ).one()
        assert isinstance(batch_id, UUID)
        assert created_at.tzinfo is not None
        claim_id, claim_created_at, status = connection.execute(
            claims.insert()
            .values(
                batch_id=batch_id,
                provider_code="AXA",
                external_claim_id="007",
                policy_number="P-1",
                claimant_name="Example Claimant",
                claim_type="MOTOR",
                claimed_amount_minor_units=180,
                currency="EUR",
                received_at=datetime.now(UTC),
                document_text="Claim document",
            )
            .returning(claims.c.id, claims.c.created_at, claims.c.status)
        ).one()
        assert isinstance(claim_id, UUID)
        assert claim_created_at.tzinfo is not None
        assert status == "in_progress"

    command.upgrade(config, "head")
    command.check(config)

    with engine.connect() as connection:
        assert (
            connection.scalar(batches.select().with_only_columns(batches.c.id))
            == batch_id
        )
        assert (
            connection.scalar(claims.select().with_only_columns(claims.c.id))
            == claim_id
        )


def test_failed_upgrade_rolls_back_and_can_retry(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE claims (migration_probe integer)"))

    config = Config(ROOT / "alembic.ini")
    with pytest.raises(ProgrammingError, match="already exists"):
        command.upgrade(config, "head")
    assert inspect(engine).get_table_names() == ["claims"]

    with engine.begin() as connection:
        connection.execute(text("DROP TABLE claims"))

    command.upgrade(config, "head")
    assert set(inspect(engine).get_table_names()) == {
        "alembic_version",
        "batches",
        "claims",
    }
