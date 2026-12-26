"""Async SQLAlchemy UnitOfWork for astrology-kundli."""

from __future__ import annotations

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from astrology_kundli.adapters.db.repositories import (
    SqlAlchemyDailyTransitRepository,
    SqlAlchemyKundliRepository,
    SqlAlchemyQuotaCounterRepository,
)


class SqlAlchemyUnitOfWork:
    """Transactional Unit of Work backed by an AsyncSession."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._kundlis: SqlAlchemyKundliRepository | None = None
        self._daily_transits: SqlAlchemyDailyTransitRepository | None = None
        self._quota_counters: SqlAlchemyQuotaCounterRepository | None = None

    @property
    def kundlis(self) -> SqlAlchemyKundliRepository:
        if self._kundlis is None:
            raise RuntimeError("UnitOfWork must be entered before accessing kundlis")
        return self._kundlis

    @property
    def daily_transits(self) -> SqlAlchemyDailyTransitRepository:
        if self._daily_transits is None:
            raise RuntimeError(
                "UnitOfWork must be entered before accessing daily_transits"
            )
        return self._daily_transits

    @property
    def quota_counters(self) -> SqlAlchemyQuotaCounterRepository:
        if self._quota_counters is None:
            raise RuntimeError(
                "UnitOfWork must be entered before accessing quota_counters"
            )
        return self._quota_counters

    async def __aenter__(self) -> SqlAlchemyUnitOfWork:
        self._session = self._session_factory()
        self._kundlis = SqlAlchemyKundliRepository(self._session)
        self._daily_transits = SqlAlchemyDailyTransitRepository(self._session)
        self._quota_counters = SqlAlchemyQuotaCounterRepository(self._session)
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
            self._kundlis = None
            self._daily_transits = None
            self._quota_counters = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork not entered")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork not entered")
        await self._session.rollback()
