"""Domain errors for messaging-gateway."""

from __future__ import annotations

from shared.errors import DomainError


class InvalidGatewayInputError(DomainError):
    """Raised on domain-level input validation failures (HTTP 400)."""

    def __init__(
        self, message: str, *, details: dict[str, object] | None = None
    ) -> None:
        super().__init__(
            http_status=400,
            domain_status="Invalid Input",
            message=message,
            details=details,
            code="INVALID_INPUT",
        )


class WebhookSignatureError(DomainError):
    """Raised when webhook HMAC-SHA256 signature verification fails (HTTP 401)."""

    def __init__(self, message: str = "Invalid webhook signature") -> None:
        super().__init__(
            http_status=401,
            domain_status="Unauthorized",
            message=message,
            code="INVALID_SIGNATURE",
        )
