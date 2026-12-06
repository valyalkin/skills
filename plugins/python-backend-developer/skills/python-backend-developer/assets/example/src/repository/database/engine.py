"""The engine and the session factory: created once per process, disposed at shutdown."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from config.database import DatabaseSettings
from repository.database.unit_of_work import UnitOfWork


class Database:
    def __init__(self, settings: DatabaseSettings) -> None:
        self.engine: AsyncEngine = create_async_engine(
            str(settings.url),
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_timeout=settings.pool_timeout,
            # A pooled connection the database already closed fails the first query that uses it;
            # the ping costs one round trip and turns that into a transparent reconnect.
            pool_pre_ping=True,
            echo=settings.echo,
        )
        # expire_on_commit=False: an object read before commit stays readable after it, without
        # an implicit lazy reload - which under asyncio would be an error, not a query.
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def unit_of_work(self) -> AsyncIterator[UnitOfWork]:
        """One session per request. Uncommitted work is rolled back when the block exits."""
        async with self._sessions() as session:
            yield UnitOfWork(session)

    async def ping(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()
