"""Pure per-provider circuit breaker state machine (llm.md §7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any


class CircuitState(StrEnum):
    """Per-provider circuit breaker states."""

    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass(frozen=True, slots=True)
class CircuitBreakerState:
    """Immutable snapshot of a provider's circuit breaker."""

    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    open_until: datetime | None = None
    probe_expires_at: datetime | None = None


def circuit_state_to_dict(state: CircuitBreakerState) -> dict[str, Any]:
    """Serialize a CircuitBreakerState into a JSON-safe dictionary."""
    return {
        "state": state.state.value,
        "consecutive_failures": state.consecutive_failures,
        "open_until": state.open_until.isoformat() if state.open_until else None,
        "probe_expires_at": (
            state.probe_expires_at.isoformat() if state.probe_expires_at else None
        ),
    }


@dataclass(frozen=True, slots=True)
class CircuitTransitionResult:
    """Outcome of a pure circuit breaker state transition."""

    next_state: CircuitBreakerState
    opened: bool


def record_circuit_success(current: CircuitBreakerState) -> CircuitTransitionResult:
    """Transition circuit state after a successful provider response."""
    _ = current
    return CircuitTransitionResult(
        next_state=CircuitBreakerState(
            state=CircuitState.CLOSED,
            consecutive_failures=0,
            open_until=None,
            probe_expires_at=None,
        ),
        opened=False,
    )


def record_circuit_failure(
    current: CircuitBreakerState,
    *,
    now: datetime,
    failure_threshold: int,
    cooldown_sec: int,
    immediate_open: bool = False,
    ignore_failure: bool = False,
) -> CircuitTransitionResult:
    """Transition circuit state after a provider failure."""
    if ignore_failure:
        return CircuitTransitionResult(next_state=current, opened=False)

    new_failures = current.consecutive_failures + 1
    should_open = (
        immediate_open
        or current.state == CircuitState.HALF_OPEN
        or new_failures >= failure_threshold
    )
    if should_open:
        opened_now = current.state != CircuitState.OPEN
        return CircuitTransitionResult(
            next_state=CircuitBreakerState(
                state=CircuitState.OPEN,
                consecutive_failures=new_failures,
                open_until=now + timedelta(seconds=cooldown_sec),
                probe_expires_at=None,
            ),
            opened=opened_now,
        )

    return CircuitTransitionResult(
        next_state=CircuitBreakerState(
            state=CircuitState.CLOSED,
            consecutive_failures=new_failures,
            open_until=None,
            probe_expires_at=None,
        ),
        opened=False,
    )
