from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, make_url
from sqlalchemy.engine import URL, Connection
from sqlalchemy.exc import ArgumentError
from sqlalchemy.pool import NullPool

from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.data.schema import metadata

config = context.config
# A caller supplying a connection already manages logging for its process.
if config.config_file_name is not None and config.attributes.get("connection") is None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def database_url() -> URL:
    try:
        url = make_url(Settings().database_conninfo)
    except ArgumentError:
        raise ValueError("DATABASE_URL must be a PostgreSQL URL") from None
    if url.drivername in {"postgres", "postgresql"}:
        return url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must be a PostgreSQL URL for Psycopg 3")
    return url


def run_online(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
else:
    connection = config.attributes.get("connection")
    if connection is not None:
        run_online(connection)
    else:
        engine = create_engine(database_url(), poolclass=NullPool, hide_parameters=True)
        try:
            with engine.connect() as migration_connection:
                run_online(migration_connection)
        finally:
            engine.dispose()
