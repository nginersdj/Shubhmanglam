"""Domain exceptions mapped to the 7 LlmStatus values."""

from __future__ import annotations

from typing import Any

from shared.errors import DomainError

from llm_service.domain.entities import LlmStatus


class InvalidInputError(DomainError):
    """422 Invalid Input / Limit Exceeded."""

    def __init__(
        self,
        message: str = "Invalid input or limit exceeded",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status=LlmStatus.INVALID_INPUT,
            message=message,
            details=details,
            code="INVALID_INPUT",
        )


class ProviderRefusedError(DomainError):
    """422 Refused / Blocked by Provider."""

    def __init__(
        self,
        message: str = "Generation refused by provider safety policy",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status=LlmStatus.REFUSED,
            message=message,
            details=details,
            code="PROVIDER_REFUSED",
        )


class BudgetExceededError(DomainError):
    """429 Budget Exceeded."""

    def __init__(
        self,
        message: str = "LLM budget limit exceeded",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=429,
            domain_status=LlmStatus.BUDGET_EXCEEDED,
            message=message,
            details=details,
            code="BUDGET_EXCEEDED",
        )


class FormattingError(DomainError):
    """502 Formatting Error."""

    def __init__(
        self,
        message: str = "Structured output failed validation",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=502,
            domain_status=LlmStatus.FORMATTING_ERROR,
            message=message,
            details=details,
            code="FORMATTING_ERROR",
        )


class ServiceDisabledError(DomainError):
    """503 Service Disabled."""

    def __init__(
        self,
        message: str = "LLM service or task is disabled",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=LlmStatus.SERVICE_DISABLED,
            message=message,
            details=details,
            code="SERVICE_DISABLED",
        )


class AllProvidersFailedError(DomainError):
    """503 All Providers Failed."""

    def __init__(
        self,
        message: str = "All configured providers failed",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=LlmStatus.ALL_PROVIDERS_FAILED,
            message=message,
            details=details,
            code="ALL_PROVIDERS_FAILED",
        )


class NotFoundError(DomainError):
    """404 Not Found."""

    def __init__(
        self,
        message: str = "Resource not found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=404,
            domain_status="Not Found",
            message=message,
            details=details,
            code="NOT_FOUND",
        )


class CipherError(Exception):
    """Raised when symmetric key encryption or decryption fails."""
