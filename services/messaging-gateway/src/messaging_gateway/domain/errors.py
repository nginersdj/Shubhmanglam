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


class UnknownChannelError(DomainError):
    """Raised when no adapter is registered for the requested channel (HTTP 404)."""

    def __init__(self, channel: str) -> None:
        super().__init__(
            http_status=404,
            domain_status="Not Found",
            message=f"Unknown channel: {channel}",
            code="UNKNOWN_CHANNEL",
        )


class WebhookChallengeForbiddenError(DomainError):
    """Raised when webhook challenge verification fails (HTTP 403)."""

    def __init__(self, message: str = "Invalid webhook verify token") -> None:
        super().__init__(
            http_status=403,
            domain_status="Forbidden",
            message=message,
            code="INVALID_VERIFY_TOKEN",
        )


class WebhookChallengeUnsupportedError(DomainError):
    """Raised when a channel does not support GET webhook challenge (HTTP 405)."""

    def __init__(self, channel: str) -> None:
        super().__init__(
            http_status=405,
            domain_status="Method Not Allowed",
            message=f"Webhook challenge not supported for channel: {channel}",
            code="CHALLENGE_NOT_SUPPORTED",
        )
