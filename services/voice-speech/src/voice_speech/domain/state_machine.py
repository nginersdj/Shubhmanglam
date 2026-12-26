"""Domain state machines and enums for voice-speech."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from voice_speech.domain.entities import VoiceProviderHealth


class VoiceStatus(StrEnum):
    """Exact 6-value VoiceStatus vocabulary (REQ-VOICE-024, voice-speech.yaml)."""

    SUCCESS = "Success"
    NEEDS_CLARIFICATION = "Needs Clarification"
    INVALID_INPUT = "Invalid Input / Limit Exceeded"
    BUDGET_EXCEEDED = "Budget Exceeded"
    SERVICE_DISABLED = "Service Disabled"
    PROVIDER_FAILED = "Provider Failed / Retry Exhausted"


class ProviderHealthState(StrEnum):
    """Provider circuit-breaker health state."""

    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    MANUALLY_BYPASSED = "manually_bypassed"


def record_provider_success(health: VoiceProviderHealth) -> None:
    """Reset provider health to healthy after a successful call."""
    health.state = ProviderHealthState.HEALTHY
    health.consecutive_failures = 0
    health.cooldown_until = None
    health.last_error_code = None


def record_provider_failure(
    health: VoiceProviderHealth,
    *,
    threshold: int,
    cooldown_sec: int,
    now: datetime,
    error_code: str | None = None,
) -> None:
    """Record a provider failure and open cooldown when threshold is reached."""
    health.consecutive_failures += 1
    health.last_error_code = error_code
    if (
        health.state == ProviderHealthState.UNHEALTHY
        or health.consecutive_failures >= max(1, threshold)
    ):
        health.state = ProviderHealthState.UNHEALTHY
        health.cooldown_until = now + timedelta(seconds=max(1, cooldown_sec))


def is_provider_available(
    health: VoiceProviderHealth | None,
    *,
    now: datetime,
    is_manually_bypassed: bool,
) -> bool:
    """Return True if a provider can be attempted right now."""
    if is_manually_bypassed:
        return False
    if health is None:
        return True
    if health.state == ProviderHealthState.MANUALLY_BYPASSED:
        return False
    if health.state == ProviderHealthState.UNHEALTHY:
        return health.cooldown_until is not None and now >= health.cooldown_until
    return True


def set_provider_manual_bypass(health: VoiceProviderHealth, bypassed: bool) -> None:
    """Toggle manual bypass state on a provider health record."""
    if bypassed:
        health.state = ProviderHealthState.MANUALLY_BYPASSED
        health.cooldown_until = None
    elif health.state == ProviderHealthState.MANUALLY_BYPASSED:
        health.state = ProviderHealthState.HEALTHY
        health.consecutive_failures = 0
        health.cooldown_until = None
        health.last_error_code = None
