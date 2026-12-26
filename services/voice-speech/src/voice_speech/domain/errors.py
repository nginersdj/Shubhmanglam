"""Domain errors for voice-speech."""

from __future__ import annotations

from typing import Any

from shared.errors import DomainError

from voice_speech.domain.state_machine import VoiceStatus


class UnknownProviderError(DomainError):
    """Raised when a requested speech provider ID is not registered."""

    def __init__(self, provider_id: str) -> None:
        super().__init__(
            http_status=422,
            domain_status=VoiceStatus.INVALID_INPUT,
            message=f"Unknown voice provider: {provider_id}",
            code="UNKNOWN_PROVIDER",
        )


class InvalidVoiceInputError(DomainError):
    """Raised when input validation or size/duration/length limits are exceeded."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "INVALID_VOICE_INPUT",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status=VoiceStatus.INVALID_INPUT,
            message=message,
            details=details,
            code=code,
        )


class VoiceBudgetExceededError(DomainError):
    """Raised when daily STT or TTS usage cap is reached."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "BUDGET_EXCEEDED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=429,
            domain_status=VoiceStatus.BUDGET_EXCEEDED,
            message=message,
            details=details,
            code=code,
        )


class VoiceServiceDisabledError(DomainError):
    """Raised when STT/TTS kill switch or media-storage is disabled."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "SERVICE_DISABLED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=VoiceStatus.SERVICE_DISABLED,
            message=message,
            details=details,
            code=code,
        )


class VoiceProviderFailedError(DomainError):
    """Raised when all providers fail within retry window or dependency unavailable."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PROVIDER_FAILED",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=VoiceStatus.PROVIDER_FAILED,
            message=message,
            details=details,
            code=code,
        )
