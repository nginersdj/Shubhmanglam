"""Repository, circuit breaker store, and UnitOfWork protocols for db_llm."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Protocol

from llm_service.domain.entities import (
    BudgetPolicy,
    ExecutionMode,
    LlmUsageLogRecord,
    ProviderKeyRecord,
    ProviderKeyStatus,
    ProviderName,
    TaskProfile,
    UsageMetricsAggregate,
)
from llm_service.domain.state_machine import CircuitBreakerState


@dataclass(frozen=True, slots=True)
class BudgetAlertEvent:
    """Queued budget alert emitted after DB transaction commits."""

    category: str
    severity: str
    policy_id: str
    scope_type: str
    scope_value: str
    period_type: str
    period_key: str
    spend_usd_micros: int
    call_count: int

    @classmethod
    def from_counter(
        cls,
        *,
        category: str,
        severity: str,
        policy: BudgetPolicy,
        period_key: str,
        spend_usd_micros: int,
        call_count: int,
    ) -> BudgetAlertEvent:
        """Build an alert event from a BudgetPolicy and its counter totals."""
        return cls(
            category=category,
            severity=severity,
            policy_id=policy.policy_id,
            scope_type=policy.scope_type.value,
            scope_value=policy.scope_value,
            period_type=policy.period_type.value,
            period_key=period_key,
            spend_usd_micros=spend_usd_micros,
            call_count=call_count,
        )


@dataclass(frozen=True, slots=True)
class BudgetReservationResult:
    """Outcome of atomic pre-call budget check & call_count reservation."""

    allowed: bool
    blocked_policy_id: str | None = None
    hard_stop_alerts: tuple[BudgetAlertEvent, ...] = ()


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

    async def aggregate_metrics(
        self,
        *,
        window_hours: int,
        now: datetime,
    ) -> UsageMetricsAggregate: ...


class BudgetRepo(Protocol):
    async def list_policies(self) -> list[BudgetPolicy]: ...

    async def upsert_policy(self, policy: BudgetPolicy) -> BudgetPolicy: ...

    async def check_and_reserve_call(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        now: datetime,
    ) -> BudgetReservationResult: ...

    async def add_spend_and_collect_warnings(
        self,
        *,
        execution_mode: ExecutionMode,
        source_tag: str,
        spend_usd_micros: int,
        now: datetime,
    ) -> list[BudgetAlertEvent]: ...


class CircuitBreakerStore(Protocol):
    async def get_state(self, provider: ProviderName) -> CircuitBreakerState: ...

    async def save_state(
        self, provider: ProviderName, state: CircuitBreakerState
    ) -> None: ...

    async def try_acquire_half_open_lease(
        self,
        provider: ProviderName,
        *,
        now: datetime,
        lease_seconds: int = 90,
    ) -> bool: ...

    async def list_all_states(self) -> dict[ProviderName, CircuitBreakerState]: ...


class LlmUnitOfWork(Protocol):
    @property
    def task_profiles(self) -> TaskProfileRepo: ...

    @property
    def provider_keys(self) -> ProviderKeyRepo: ...

    @property
    def usage_logs(self) -> UsageLogRepo: ...

    @property
    def budgets(self) -> BudgetRepo: ...

    async def __aenter__(self) -> LlmUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
