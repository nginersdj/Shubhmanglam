"""Centralized stage transition table and guard for conversation-brain."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Coroutine
from typing import Any, Protocol

from shared.alerts import AlertPayload
from shared.logging import get_logger

from conversation_brain.domain.errors import InvalidStageTransitionError
from conversation_brain.domain.state_machine import FlowStage

logger = get_logger("conversation_brain.domain.flows.transitions")

__all__ = [
    "ALLOWED_STAGE_TRANSITIONS",
    "InvalidStageTransitionError",
    "StageTransitionGuard",
]

ALLOWED_STAGE_TRANSITIONS: dict[FlowStage, frozenset[FlowStage]] = {
    FlowStage.ONBOARDING: frozenset({FlowStage.BIRTH_COLLECTION}),
    FlowStage.BIRTH_COLLECTION: frozenset(
        {
            FlowStage.CITY_DISAMBIGUATION,
            FlowStage.PROBING,
            FlowStage.POST_OVERVIEW,
        }
    ),
    FlowStage.CITY_DISAMBIGUATION: frozenset({FlowStage.BIRTH_COLLECTION}),
    FlowStage.PROBING: frozenset(
        {
            FlowStage.BIRTH_COLLECTION,
            FlowStage.GENERATING_READING,
        }
    ),
    FlowStage.GENERATING_READING: frozenset(
        {
            FlowStage.POST_OVERVIEW,
            FlowStage.PROBING,
        }
    ),
    FlowStage.POST_OVERVIEW: frozenset(
        {
            FlowStage.BIRTH_COLLECTION,
            FlowStage.GENERATING_READING,
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            FlowStage.PAID_PROBING,
        }
    ),
    FlowStage.AWAITING_PRECAUTIONARY_CONFIRM: frozenset(
        {
            FlowStage.GENERATING_READING,
            FlowStage.POST_OVERVIEW,
            FlowStage.BIRTH_COLLECTION,
        }
    ),
    FlowStage.PAID_PROBING: frozenset(
        {
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            FlowStage.GENERATING_READING,
            FlowStage.POST_OVERVIEW,
        }
    ),
}


class _HasStage(Protocol):
    stage: FlowStage
    user_id: str


class _AlertSinkLike(Protocol):
    def emit(self, alert: AlertPayload) -> Any: ...


_pending_alert_tasks: set[asyncio.Task[None]] = set()


async def _await_alert(awaitable: Coroutine[Any, Any, Any] | Any) -> None:
    try:
        await awaitable
    except Exception:
        logger.warning("stage_transition_alert_emit_failed")


class StageTransitionGuard:
    """Validates and applies FlowStage transitions (D-082, D-083)."""

    def __init__(
        self,
        *,
        strict: bool = False,
        alert_sink: _AlertSinkLike | None = None,
    ) -> None:
        self._strict = strict
        self._alert_sink = alert_sink

    @property
    def strict(self) -> bool:
        return self._strict

    def is_allowed(self, source: FlowStage, target: FlowStage) -> bool:
        if source == target:
            return True
        return target in ALLOWED_STAGE_TRANSITIONS.get(source, frozenset())

    def transition(
        self,
        state: _HasStage,
        target: FlowStage,
        *,
        reason: str = "",
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> FlowStage:
        source = state.stage
        if source == target:
            return target

        if self.is_allowed(source, target):
            state.stage = target
            return target

        if self._strict:
            raise InvalidStageTransitionError(
                source=source.value,
                target=target.value,
                reason=reason,
                user_id=getattr(state, "user_id", None),
            )

        logger.error(
            "stage_transition_invalid",
            source=source.value,
            target=target.value,
            reason=reason,
            user_id=getattr(state, "user_id", None),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        self._emit_alert(
            source=source,
            target=target,
            reason=reason,
            user_id=getattr(state, "user_id", None),
            trace_id=trace_id,
            turn_id=turn_id,
        )
        # D-083: in non-strict (production) mode, apply the transition after
        # logging + alerting so live users are never stranded.
        state.stage = target
        return target

    def _emit_alert(
        self,
        *,
        source: FlowStage,
        target: FlowStage,
        reason: str,
        user_id: str | None,
        trace_id: str | None,
        turn_id: str | None,
    ) -> None:
        if self._alert_sink is None:
            return
        payload = AlertPayload(
            service="conversation-brain",
            severity="error",
            category="invalid_stage_transition",
            message=f"Invalid stage transition: {source.value} -> {target.value}",
            context={
                "source": source.value,
                "target": target.value,
                "reason": reason,
                "user_id": user_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            },
        )
        try:
            result = self._alert_sink.emit(payload)
            if inspect.isawaitable(result):
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    asyncio.run(_await_alert(result))
                else:
                    task = loop.create_task(_await_alert(result))
                    _pending_alert_tasks.add(task)
                    task.add_done_callback(_pending_alert_tasks.discard)
        except Exception:
            logger.warning("stage_transition_alert_dispatch_failed")
