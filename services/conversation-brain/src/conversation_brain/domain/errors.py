"""Domain error types for conversation-brain."""

from __future__ import annotations

from typing import Any

from shared.errors import DomainError


class BrainError(DomainError):
    """Base domain error for conversation-brain."""


class OrdersPermanentError(BrainError):
    """Non-retryable 400/404 response from orders-payments (dead-letter outbox)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 404,
        domain_status: str = "Hold Expired / Not Found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=status_code,
            domain_status=domain_status,
            message=message,
            details=details,
        )


class OrdersTransientError(BrainError):
    """Retryable 5xx/network error from orders-payments (backoff outbox)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 503,
        domain_status: str = "Service Unavailable",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=status_code,
            domain_status=domain_status,
            message=message,
            details=details,
        )
