"""Encrypted provider key management use case."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from llm_service.application.dto import (
    ProviderKeyMetadataResult,
    UpsertProviderKeyCommand,
)
from llm_service.domain.entities import ProviderKeyRecord, ProviderKeyStatus
from llm_service.domain.errors import InvalidInputError, NotFoundError
from llm_service.domain.rules import compute_key_fingerprint
from llm_service.ports.crypto import SecretCipher
from llm_service.ports.repositories import LlmUnitOfWork


class ManageKeysUseCase:
    """Encrypts, upserts, rotates, and disables provider API keys."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], LlmUnitOfWork],
        cipher: SecretCipher,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._now_fn = now_fn

    async def upsert_key(
        self, command: UpsertProviderKeyCommand
    ) -> ProviderKeyMetadataResult:
        now = self._now_fn() if self._now_fn is not None else datetime.now(UTC)

        if command.status == ProviderKeyStatus.DISABLED and command.api_key is None:
            async with self._uow_factory() as uow:
                updated = await uow.provider_keys.update_status(
                    command.provider_name,
                    ProviderKeyStatus.DISABLED,
                    updated_by=command.operator_id,
                    updated_at=now,
                )
                if updated is None:
                    raise NotFoundError(
                        f"Provider key not found for {command.provider_name.value}"
                    )
                await uow.commit()
            return ProviderKeyMetadataResult(
                provider_name=updated.provider_name,
                key_fingerprint=updated.key_fingerprint,
                status=updated.status,
                rotated_at=updated.rotated_at,
            )

        if not command.api_key or not command.api_key.strip():
            raise InvalidInputError(
                "api_key must be provided when activating a provider key"
            )

        raw_key = command.api_key.strip()
        encrypted = self._cipher.encrypt(raw_key)
        fingerprint = compute_key_fingerprint(raw_key)

        record = ProviderKeyRecord(
            provider_name=command.provider_name,
            encrypted_api_key=encrypted,
            key_fingerprint=fingerprint,
            status=command.status,
            rotated_at=now,
            updated_by=command.operator_id,
            updated_at=now,
        )
        async with self._uow_factory() as uow:
            saved = await uow.provider_keys.upsert(record)
            await uow.commit()

        return ProviderKeyMetadataResult(
            provider_name=saved.provider_name,
            key_fingerprint=saved.key_fingerprint,
            status=saved.status,
            rotated_at=saved.rotated_at,
        )
