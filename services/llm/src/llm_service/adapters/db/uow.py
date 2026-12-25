"""Async SQLAlchemy UnitOfWork for db_llm."""

from __future__ import annotations

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from llm_service.adapters.db.repositories import (
    SqlAlchemyBudgetRepo,
    SqlAlchemyProviderKeyRepo,
    SqlAlchemyTaskProfileRepo,
    SqlAlchemyUsageLogRepo,
)


class SqlAlchemyLlmUnitOfWork:
    """Async UnitOfWork managing one SQLAlchemy transaction."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._task_profiles: SqlAlchemyTaskProfileRepo | None = None
        self._provider_keys: SqlAlchemyProviderKeyRepo | None = None
        self._usage_logs: SqlAlchemyUsageLogRepo | None = None
        self._budgets: SqlAlchemyBudgetRepo | None = None

    @property
    def task_profiles(self) -> SqlAlchemyTaskProfileRepo:
        if self._task_profiles is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._task_profiles

    @property
    def provider_keys(self) -> SqlAlchemyProviderKeyRepo:
        if self._provider_keys is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._provider_keys

    @property
    def usage_logs(self) -> SqlAlchemyUsageLogRepo:
        if self._usage_logs is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._usage_logs

    @property
    def budgets(self) -> SqlAlchemyBudgetRepo:
        if self._budgets is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._budgets

    async def __aenter__(self) -> SqlAlchemyLlmUnitOfWork:
        self._session = self._session_factory()
        self._task_profiles = SqlAlchemyTaskProfileRepo(self._session)
        self._provider_keys = SqlAlchemyProviderKeyRepo(self._session)
        self._usage_logs = SqlAlchemyUsageLogRepo(self._session)
        self._budgets = SqlAlchemyBudgetRepo(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None
            self._task_profiles = None
            self._provider_keys = None
            self._usage_logs = None
            self._budgets = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork is not active")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork is not active")
        await self._session.rollback()
