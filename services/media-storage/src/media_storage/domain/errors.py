"""Service-specific DomainError subclasses mapped to the 7 MediaStatus values."""

from __future__ import annotations

from typing import Any

from shared.errors import DomainError


class MediaNotFoundError(DomainError):
    """404 Not Found."""

    def __init__(
        self,
        message: str = "Media not found",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=404,
            domain_status="Not Found",
            message=message,
            details=details,
            code="NOT_FOUND",
        )


class MediaExpiredOrDeletedError(DomainError):
    """410 Expired / Deleted (or 404 on internal download)."""

    def __init__(
        self,
        message: str = "Media has expired or been deleted",
        details: dict[str, Any] | None = None,
        *,
        http_status: int = 410,
    ) -> None:
        super().__init__(
            http_status=http_status,
            domain_status="Expired / Deleted",
            message=message,
            details=details,
            code="EXPIRED_OR_DELETED",
        )


class InvalidFileError(DomainError):
    """400 / 409 / 422 Invalid File / Limit Exceeded."""

    def __init__(
        self,
        message: str = "Invalid file or limit exceeded",
        details: dict[str, Any] | None = None,
        *,
        http_status: int = 400,
    ) -> None:
        super().__init__(
            http_status=http_status,
            domain_status="Invalid File / Limit Exceeded",
            message=message,
            details=details,
            code="INVALID_FILE_OR_LIMIT",
        )


class SourceDownloadFailedError(DomainError):
    """502 Source Download Failed."""

    def __init__(
        self,
        message: str = "Failed to download external media source",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=502,
            domain_status="Source Download Failed",
            message=message,
            details=details,
            code="SOURCE_DOWNLOAD_FAILED",
        )


class ServiceDisabledError(DomainError):
    """503 Service Disabled."""

    def __init__(
        self,
        message: str = "Media storage service is temporarily disabled",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status="Service Disabled",
            message=message,
            details=details,
            code="SERVICE_DISABLED",
        )


class StorageUnavailableError(DomainError):
    """503 Storage Unavailable."""

    def __init__(
        self,
        message: str = "Underlying media storage is unavailable",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            http_status=503,
            domain_status="Storage Unavailable",
            message=message,
            details=details,
            code="STORAGE_UNAVAILABLE",
        )


class StorageObjectMissingError(StorageUnavailableError):
    """Raised by StorageAdapter when a referenced object is missing on disk."""

    def __init__(self, storage_key: str) -> None:
        super().__init__(
            message=f"Storage object missing: {storage_key}",
            details={"storage_key": storage_key},
        )
