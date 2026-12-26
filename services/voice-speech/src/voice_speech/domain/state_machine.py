"""Domain state machines and enums for voice-speech."""

from __future__ import annotations

from enum import StrEnum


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
