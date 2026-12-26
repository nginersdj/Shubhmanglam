"""Domain errors and AstrologyStatus vocabulary."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from shared.errors import DomainError


class AstrologyStatus(StrEnum):
    """Exact 9-status domain vocabulary per REQ-ASTRO-028 and astrology-kundli.yaml."""

    SUCCESS = "Success"
    NOT_FOUND = "Not Found"
    INVALID_INPUT = "Invalid Input"
    NEEDS_LOCATION_BOUNDARY_REVIEW = "Needs Location / Boundary Review"
    PARTIAL_RESULT = "Partial Result"
    IMAGE_STORAGE_FAILED = "Image Storage Failed"
    QUOTA_BUDGET_EXCEEDED = "Quota / Budget Exceeded"
    SERVICE_DISABLED = "Service Disabled"
    ALL_PROVIDERS_FAILED = "All Providers Failed"


class InvalidInputError(DomainError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "invalid_input",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=400,
            domain_status=AstrologyStatus.INVALID_INPUT.value,
            message=message,
            details=details,
            code=code,
        )


class KundliNotFoundError(DomainError):
    def __init__(
        self,
        message: str = "Kundli not found",
        *,
        code: str = "not_found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=404,
            domain_status=AstrologyStatus.NOT_FOUND.value,
            message=message,
            details=details,
            code=code,
        )


class BoundaryReviewError(DomainError):
    def __init__(
        self,
        message: str,
        *,
        code: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=422,
            domain_status=AstrologyStatus.NEEDS_LOCATION_BOUNDARY_REVIEW.value,
            message=message,
            details=details,
            code=code,
        )


class QuotaExceededError(DomainError):
    def __init__(
        self,
        message: str = "Astrology provider quota exceeded",
        *,
        code: str = "quota_exceeded",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=429,
            domain_status=AstrologyStatus.QUOTA_BUDGET_EXCEEDED.value,
            message=message,
            details=details,
            code=code,
        )


class ImageStorageFailedError(DomainError):
    def __init__(
        self,
        message: str = "Chart image storage failed",
        *,
        code: str = "image_storage_failed",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=502,
            domain_status=AstrologyStatus.IMAGE_STORAGE_FAILED.value,
            message=message,
            details=details,
            code=code,
        )


class ServiceDisabledError(DomainError):
    def __init__(
        self,
        message: str = "Astrology service is currently disabled",
        *,
        code: str = "service_disabled",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=AstrologyStatus.SERVICE_DISABLED.value,
            message=message,
            details=details,
            code=code,
        )


class AllProvidersFailedError(DomainError):
    def __init__(
        self,
        message: str = "All astrology calculation providers failed",
        *,
        code: str = "all_providers_failed",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status=AstrologyStatus.ALL_PROVIDERS_FAILED.value,
            message=message,
            details=details,
            code=code,
        )


class ProviderCalculationError(Exception):
    """Typed provider-level failure raised by AstrologyCalculationEngine adapters."""
