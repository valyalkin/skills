"""Alembic's runner, async-aware.

Two entry points. From the command line it builds its own async engine from `DATABASE_URL`. From
the tests it is handed an open connection in `config.attributes["connection"]`, so migrations run
on the suite's own event loop and its own container.
"""

import asyncio
import logging.config

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

# Every entity module must be imported so its table is on the metadata `alembic check` compares.
import repository.invoice.invoice_entity  # noqa: F401
from config.database import DatabaseSettings
from repository.database.base import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("connection") is None:
    logging.config.fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_with(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        # Each migration in its own transaction: a failure leaves the earlier ones applied and
        # recorded, rather than an all-or-nothing batch that is harder to reason about.
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    settings = DatabaseSettings()  # DATABASE_URL from the environment
    engine = create_async_engine(str(settings.url))
    try:
        async with engine.connect() as connection:
            await connection.run_sync(run_with)
            await connection.commit()
    finally:
        await engine.dispose()


provided = config.attributes.get("connection")
if isinstance(provided, Connection):
    run_with(provided)
elif context.is_offline_mode():
    msg = "Offline (--sql) mode is not supported; generate SQL against a throwaway database."
    raise SystemExit(msg)
else:
    asyncio.run(run_online())
