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
        http_status: int | None = None,
        domain_status: str = "Hold Expired / Not Found",
        details: dict[str, Any] | None = None,
    ) -> None:
        resolved_status = http_status if http_status is not None else status_code
        super().__init__(
            http_status=resolved_status,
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


class UserNotFoundError(BrainError):
    """Raised when an operator or flow references a missing user_id."""

    def __init__(self, user_id: str) -> None:
        super().__init__(
            http_status=404,
            domain_status="Not Found",
            message=f"User {user_id!r} not found",
            code="USER_NOT_FOUND",
            details={"user_id": user_id},
        )


class InvalidConfigError(BrainError):
    """Raised when PATCH /v1/admin/config receives an invalid key, type, or bound."""

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status="Unprocessable Entity",
            message=message,
            code="INVALID_CONFIG",
            details=details,
        )


class OrdersConflictError(BrainError):
    """Raised on 409 from orders-payments (Insufficient Credits / Hold Active)."""

    def __init__(
        self,
        message: str,
        *,
        domain_status: str = "Insufficient Credits",
        code: str = "ORDERS_CONFLICT",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=domain_status,
            message=message,
            code=code,
            details=details,
        )


class AstrologyLocationError(BrainError):
    """Raised on 422 Needs Location / Boundary Review from astrology-kundli."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "not_found_in_india_gazetteer",
        domain_status: str = "Needs Location / Boundary Review",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status=domain_status,
            message=message,
            code=code,
            details=details,
        )


class AstrologyError(BrainError):
    """Raised on 429/502/503/5xx errors from astrology-kundli."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 503,
        domain_status: str = "All Providers Failed",
        code: str = "ASTROLOGY_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=status_code,
            domain_status=domain_status,
            message=message,
            code=code,
            details=details,
        )


class AstrologyNotFoundError(AstrologyError):
    """Raised on 404 Not Found from astrology-kundli (triggers silent re-create)."""

    def __init__(
        self,
        message: str = "Kundli not found",
        *,
        code: str = "NOT_FOUND",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=404,
            domain_status="Not Found",
            code=code,
            details=details,
        )


class LlmError(BrainError):
    """Raised on non-Success responses from the internal llm service."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 503,
        domain_status: str = "All Providers Failed",
        code: str = "LLM_ERROR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=status_code,
            domain_status=domain_status,
            message=message,
            code=code,
            details=details,
        )


class InvalidStageTransitionError(BrainError):
    """Raised when STRICT_STAGE_TRANSITIONS=true and a transition is disallowed."""

    def __init__(
        self,
        *,
        source: str,
        target: str,
        reason: str = "",
        user_id: str | None = None,
    ) -> None:
        msg = f"Invalid stage transition: {source} -> {target}"
        if reason:
            msg = f"{msg} ({reason})"
        super().__init__(
            http_status=409,
            domain_status="Invalid Stage Transition",
            message=msg,
            code="INVALID_STAGE_TRANSITION",
            details={
                "source": source,
                "target": target,
                "reason": reason,
                "user_id": user_id,
            },
        )
