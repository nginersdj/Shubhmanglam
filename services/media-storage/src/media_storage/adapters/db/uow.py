"""Async SQLAlchemy UnitOfWork and engine helpers for db_media."""

from __future__ import annotations

from types import TracebackType
from typing import Self

from shared.logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from media_storage.adapters.db.repositories import (
    SqlAlchemyCleanupRunRepository,
    SqlAlchemyIdempotencyRepository,
    SqlAlchemyMediaRepository,
    SqlAlchemyTempLinkRepository,
)
from media_storage.ports.repositories import (
    CleanupRunRepository,
    IdempotencyRepository,
    MediaRepository,
    TempLinkRepository,
)


def create_media_engine(database_url: str) -> AsyncEngine:
    """Create async SQLAlchemy engine with pool_pre_ping and 5s statement timeout."""
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"server_settings": {"statement_timeout": "5000"}},
    )


async def check_db_ready(engine: AsyncEngine) -> bool:
    """Return True if PostgreSQL responds to SELECT 1."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        get_logger("media_storage.db").warning(
            "db_health_check_failed",
            error_type=type(exc).__name__,
        )
        return False


class SqlAlchemyMediaUnitOfWork:
    """Async UnitOfWork managing one SQLAlchemy transaction."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self.media: MediaRepository
        self.temp_links: TempLinkRepository
        self.idempotency: IdempotencyRepository
        self.cleanup_runs: CleanupRunRepository

    async def __aenter__(self) -> Self:
        session = self._session_factory()
        self._session = session
        self.media = SqlAlchemyMediaRepository(session)
        self.temp_links = SqlAlchemyTempLinkRepository(session)
        self.idempotency = SqlAlchemyIdempotencyRepository(session)
        self.cleanup_runs = SqlAlchemyCleanupRunRepository(session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork session is not open")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            return
        await self._session.rollback()
