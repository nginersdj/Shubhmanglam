"""Async SQLAlchemy UnitOfWork and engine helpers for db_voice."""

from __future__ import annotations

from types import TracebackType

from shared.logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from voice_speech.adapters.db.repositories import (
    SqlAlchemyBudgetCounterRepo,
    SqlAlchemyPersonaRepo,
    SqlAlchemyProviderHealthRepo,
    SqlAlchemySttCacheRepo,
    SqlAlchemyUsageLogRepo,
)

_LOG = get_logger("voice_speech.adapters.db.uow")


def create_voice_engine(database_url: str) -> AsyncEngine:
    """Create the async SQLAlchemy engine for db_voice with 5s query timeout."""
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=10,
        connect_args={"server_settings": {"statement_timeout": "5000"}},
    )


async def check_db_ready(engine: AsyncEngine) -> bool:
    """Run SELECT 1 to verify db_voice connectivity."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        _LOG.warning(
            "db_health_check_failed",
            error_type=type(exc).__name__,
        )
        return False


class SqlAlchemyVoiceUnitOfWork:
    """Async SQLAlchemy UnitOfWork managing one transaction per context."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._personas: SqlAlchemyPersonaRepo | None = None
        self._stt_cache: SqlAlchemySttCacheRepo | None = None
        self._budget_counters: SqlAlchemyBudgetCounterRepo | None = None
        self._usage_logs: SqlAlchemyUsageLogRepo | None = None
        self._provider_health: SqlAlchemyProviderHealthRepo | None = None

    @property
    def personas(self) -> SqlAlchemyPersonaRepo:
        if self._personas is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        return self._personas

    @property
    def stt_cache(self) -> SqlAlchemySttCacheRepo:
        if self._stt_cache is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        return self._stt_cache

    @property
    def budget_counters(self) -> SqlAlchemyBudgetCounterRepo:
        if self._budget_counters is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        return self._budget_counters

    @property
    def usage_logs(self) -> SqlAlchemyUsageLogRepo:
        if self._usage_logs is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        return self._usage_logs

    @property
    def provider_health(self) -> SqlAlchemyProviderHealthRepo:
        if self._provider_health is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        return self._provider_health

    async def __aenter__(self) -> SqlAlchemyVoiceUnitOfWork:
        self._session = self._session_factory()
        self._personas = SqlAlchemyPersonaRepo(self._session)
        self._stt_cache = SqlAlchemySttCacheRepo(self._session)
        self._budget_counters = SqlAlchemyBudgetCounterRepo(self._session)
        self._usage_logs = SqlAlchemyUsageLogRepo(self._session)
        self._provider_health = SqlAlchemyProviderHealthRepo(self._session)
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
            self._personas = None
            self._stt_cache = None
            self._budget_counters = None
            self._usage_logs = None
            self._provider_health = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork must be entered via 'async with'")
        await self._session.rollback()
