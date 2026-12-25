"""PII-safe aggregate metrics and provider circuit breaker health use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from llm_service.application.dto import MetricsResult
from llm_service.domain.state_machine import circuit_state_to_dict
from llm_service.ports.repositories import CircuitBreakerStore, LlmUnitOfWork


class MetricsUseCase:
    """Queries PII-safe usage aggregates and live circuit breaker states."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], LlmUnitOfWork],
        circuit_store: CircuitBreakerStore,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._circuit_store = circuit_store
        self._now_fn = now_fn

    async def get_metrics(self, *, window_hours: int = 24) -> MetricsResult:
        now = self._now_fn() if self._now_fn is not None else datetime.now(UTC)
        async with self._uow_factory() as uow:
            agg = await uow.usage_logs.aggregate_metrics(
                window_hours=window_hours,
                now=now,
            )
        cb_states = await self._circuit_store.list_all_states()

        by_task_type: dict[str, dict[str, int]] = {
            task_type: {
                "calls": stats.calls,
                "spend_usd_micros": stats.spend_usd_micros,
            }
            for task_type, stats in agg.by_task_type.items()
        }
        circuit_breakers: dict[str, dict[str, Any]] = {
            provider.value: circuit_state_to_dict(state)
            for provider, state in cb_states.items()
        }

        return MetricsResult(
            window_hours=agg.window_hours,
            total_calls=agg.total_calls,
            total_spend_usd_micros=agg.total_spend_usd_micros,
            cache_hit_rate=agg.cache_hit_rate,
            backup_failover_rate=agg.backup_failover_rate,
            latency_p50_ms=agg.latency_p50_ms,
            latency_p95_ms=agg.latency_p95_ms,
            by_task_type=by_task_type,
            by_status=dict(agg.by_status),
            circuit_breakers=circuit_breakers,
        )
