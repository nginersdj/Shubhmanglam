"""Repository and UnitOfWork protocols for db_llm."""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Protocol

from llm_service.domain.entities import (
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
)


class TaskProfileRepo(Protocol):
    async def get_by_task_type(self, task_type: str) -> TaskProfile | None: ...

    async def list_all(self) -> list[TaskProfile]: ...

    async def upsert(self, profile: TaskProfile, *, updated_by: str) -> None: ...


class ProviderKeyRepo(Protocol):
    async def get_by_provider(
        self, provider_name: ProviderName
    ) -> ProviderKeyRecord | None: ...

    async def list_all(self) -> list[ProviderKeyRecord]: ...

    async def upsert(self, record: ProviderKeyRecord) -> ProviderKeyRecord: ...

    async def update_status(
        self,
        provider_name: ProviderName,
        status: ProviderKeyStatus,
        *,
        updated_by: str,
        updated_at: datetime,
    ) -> ProviderKeyRecord | None: ...


class UsageLogRepo(Protocol):
    async def insert(self, record: LlmUsageLogRecord) -> None: ...


class LlmUnitOfWork(Protocol):
    @property
    def task_profiles(self) -> TaskProfileRepo: ...

    @property
    def provider_keys(self) -> ProviderKeyRepo: ...

    @property
    def usage_logs(self) -> UsageLogRepo: ...

    async def __aenter__(self) -> LlmUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
