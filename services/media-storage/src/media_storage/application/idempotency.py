"""Shared idempotency lookup/conflict helper for media-storage use cases."""

from __future__ import annotations

from collections.abc import Callable

from media_storage.application.dto import UseCaseResponse
from media_storage.domain.errors import InvalidFileError
from media_storage.ports.repositories import MediaUnitOfWork


async def check_idempotency_replay(
    uow_factory: Callable[[], MediaUnitOfWork],
    idempotency_key: str,
    request_hash: str,
    *,
    require_existing: bool = False,
) -> UseCaseResponse | None:
    """Return stored response on key match, raise 409 on hash mismatch, or None."""
    async with uow_factory() as uow:
        existing = await uow.idempotency.get(idempotency_key)
    if existing is None:
        if require_existing:
            raise InvalidFileError(
                "Idempotency conflict could not be resolved",
                http_status=409,
            )
        return None
    if existing.request_hash != request_hash:
        raise InvalidFileError(
            "Idempotency key reused with different request parameters",
            http_status=409,
        )
    return UseCaseResponse(
        http_status=existing.http_status,
        envelope_json=existing.response_json,
    )
