"""Typed DomainError subclasses mapping to the 8 OrdersStatus codes."""

from __future__ import annotations

from typing import Any

from shared.errors import DomainError

from orders_payments.domain.entities import OrdersStatus


class InsufficientCreditsError(DomainError):
    def __init__(
        self,
        message: str = "Insufficient credits",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.INSUFFICIENT_CREDITS,
            message=message,
            details=details,
            code="INSUFFICIENT_CREDITS",
        )


class HoldAlreadyActiveError(DomainError):
    def __init__(
        self,
        message: str = "An active credit hold already exists for this user",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.HOLD_ALREADY_ACTIVE,
            message=message,
            details=details,
            code="HOLD_ALREADY_ACTIVE",
        )


class HoldExpiredOrNotFoundError(DomainError):
    def __init__(
        self,
        message: str = "Credit hold expired or not found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=404,
            domain_status=OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND,
            message=message,
            details=details,
            code="HOLD_EXPIRED_OR_NOT_FOUND",
        )


class DuplicateClaimOrUtrError(DomainError):
    def __init__(
        self,
        message: str = "Duplicate claim or UTR",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.DUPLICATE_CLAIM_OR_UTR,
            message=message,
            details=details,
            code="DUPLICATE_CLAIM_OR_UTR",
        )


class InvalidInputError(DomainError):
    def __init__(
        self,
        message: str = "Invalid input",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=400,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="INVALID_INPUT",
        )


class PaymentProviderUnavailableError(DomainError):
    def __init__(
        self,
        message: str = "Payment provider unavailable",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=OrdersStatus.PAYMENT_PROVIDER_UNAVAILABLE,
            message=message,
            details=details,
            code="PAYMENT_PROVIDER_UNAVAILABLE",
        )


class ServiceDisabledError(DomainError):
    def __init__(
        self,
        message: str = "Orders and payments service is currently disabled",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=OrdersStatus.SERVICE_DISABLED,
            message=message,
            details=details,
            code="SERVICE_DISABLED",
        )


class InvalidStateTransitionError(DomainError):
    def __init__(
        self,
        entity: str,
        current: str,
        target: str,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=f"Invalid {entity} transition: {current} -> {target}",
            details={"entity": entity, "current": current, "target": target},
            code="INVALID_STATE_TRANSITION",
        )


class InvalidWebhookSignatureError(DomainError):
    def __init__(
        self,
        message: str = "Invalid or missing webhook signature",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=401,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="INVALID_WEBHOOK_SIGNATURE",
        )


class ResourceNotFoundError(DomainError):
    def __init__(
        self,
        message: str = "Resource not found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=404,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="NOT_FOUND",
        )


class RefundIneligibleError(DomainError):
    def __init__(
        self,
        message: str = "Refund or reversal is not eligible",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="REFUND_INELIGIBLE",
        )


class InvalidApprovalTokenError(DomainError):
    def __init__(
        self,
        message: str = "Invalid or expired approval token",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=401,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="INVALID_APPROVAL_TOKEN",
        )


class AnonymizationBlockedError(DomainError):
    def __init__(
        self,
        message: str = "User has active holds or pending manual claims",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=409,
            domain_status=OrdersStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="ANONYMIZATION_BLOCKED",
        )
