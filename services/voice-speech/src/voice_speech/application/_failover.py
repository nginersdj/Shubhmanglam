"""Shared failover, circuit-breaker, backoff, and alert helpers for STT/TTS."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from typing import Any

from shared.alerts import AlertPayload, AlertSink

from voice_speech.domain.entities import VoiceProviderHealth
from voice_speech.domain.state_machine import (
    ProviderHealthState,
    is_provider_available,
    record_provider_failure,
    record_provider_success,
)
from voice_speech.ports.repositories import VoiceUnitOfWork

PROVIDER_BACKOFF_CAP_SEC = 8.0


async def emit_alert_safely(
    alert_sink: AlertSink,
    *,
    category: str,
    severity: str,
    message: str,
    trace_id: str,
    context: dict[str, Any] | None = None,
) -> None:
    """Emit an ops alert without letting alert-sink failures break request flow."""
    with suppress(Exception):
        await alert_sink.emit(
            AlertPayload(
                service="voice-speech",
                severity=severity,
                category=category,
                message=message,
                context={**(context or {}), "trace_id": trace_id},
            )
        )


def resolve_non_bypassed_order(
    *,
    registered_ids: list[str],
    configured_order: list[str],
    bypassed_cfg: set[str],
    health_map: dict[str, VoiceProviderHealth],
) -> list[str]:
    """Return ordered registered providers excluding config/DB manual bypasses."""
    registered_set = set(registered_ids)
    ordered = [pid for pid in configured_order if pid in registered_set]
    if not ordered:
        ordered = list(registered_ids)
    return [
        pid
        for pid in ordered
        if pid not in bypassed_cfg
        and (
            pid not in health_map
            or health_map[pid].state != ProviderHealthState.MANUALLY_BYPASSED
        )
    ]


def select_eligible_candidates(
    non_bypassed_order: list[str],
    health_map: dict[str, VoiceProviderHealth],
    *,
    now: datetime,
) -> list[str]:
    """Return healthy/probe-ready providers, falling back to full non-bypassed list."""
    eligible = [
        pid
        for pid in non_bypassed_order
        if is_provider_available(
            health_map.get(pid),
            now=now,
            is_manually_bypassed=False,
        )
    ]
    return eligible if eligible else non_bypassed_order


def compute_backoff_sleep(
    attempts: int,
    remaining_after: float,
    *,
    cap_sec: float = PROVIDER_BACKOFF_CAP_SEC,
) -> float:
    """Exponential backoff (1s->2s->4s->8s cap) clamped to remaining retry window."""
    backoff_sec = min(cap_sec, float(1 << min(max(0, attempts - 1), 3)))
    return min(backoff_sec, max(0.0, remaining_after))


async def persist_provider_success(
    uow_factory: Callable[[], VoiceUnitOfWork],
    health_map: dict[str, VoiceProviderHealth],
    *,
    provider_id: str,
    operation: str,
) -> None:
    """Mark provider healthy and persist immediately."""
    health = health_map.get(provider_id) or VoiceProviderHealth(
        provider_id=provider_id,
        operation=operation,
    )
    record_provider_success(health)
    health_map[provider_id] = health
    async with uow_factory() as uow:
        await uow.provider_health.upsert(health)
        await uow.commit()


async def persist_provider_failure(
    uow_factory: Callable[[], VoiceUnitOfWork],
    health_map: dict[str, VoiceProviderHealth],
    *,
    provider_id: str,
    operation: str,
    threshold: int,
    cooldown_sec: int,
    now: datetime,
    error_code: str,
) -> None:
    """Record provider failure, open cooldown when threshold reached, and persist."""
    health = health_map.get(provider_id) or VoiceProviderHealth(
        provider_id=provider_id,
        operation=operation,
    )
    record_provider_failure(
        health,
        threshold=threshold,
        cooldown_sec=cooldown_sec,
        now=now,
        error_code=error_code[:64],
    )
    health_map[provider_id] = health
    async with uow_factory() as uow:
        await uow.provider_health.upsert(health)
        await uow.commit()
