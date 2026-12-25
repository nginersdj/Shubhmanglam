"""Unit tests for FernetCipher and ManageKeysUseCase (1.3a#5)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from cryptography.fernet import Fernet
from llm_service.adapters.crypto.fernet_cipher import FernetCipher
from llm_service.adapters.db.fake_uow import FakeLlmDb, FakeLlmUnitOfWork
from llm_service.application.dto import UpsertProviderKeyCommand
from llm_service.application.manage_keys_use_case import ManageKeysUseCase
from llm_service.domain.entities import ProviderKeyStatus, ProviderName
from llm_service.domain.errors import CipherError, NotFoundError
from llm_service.domain.rules import compute_key_fingerprint


async def test_1_3a_5_fernet_cipher_and_manage_keys_use_case() -> None:
    """1.3a#5: Fernet round-trip, upsert/rotate/disable, 404 unknown, wrong key."""
    key_1 = Fernet.generate_key().decode("utf-8")
    key_2 = Fernet.generate_key().decode("utf-8")
    cipher_1 = FernetCipher(key_1)
    cipher_2 = FernetCipher(key_2)

    # (a) encrypt/decrypt round-trip & fingerprint
    plaintext_v1 = "sk-ant-live-secret-abcd"
    ciphertext_v1 = cipher_1.encrypt(plaintext_v1)
    assert ciphertext_v1 != plaintext_v1
    assert plaintext_v1 not in ciphertext_v1
    assert cipher_1.decrypt(ciphertext_v1) == plaintext_v1
    assert compute_key_fingerprint(plaintext_v1) == "...abcd"

    # (b) upsert active key, rotate with new plaintext, disable with api_key=None
    db = FakeLlmDb()
    t1 = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 26, 11, 0, tzinfo=UTC)
    clock = [t1]
    use_case = ManageKeysUseCase(
        uow_factory=lambda: FakeLlmUnitOfWork(db),
        cipher=cipher_1,
        now_fn=lambda: clock[0],
    )

    created = await use_case.upsert_key(
        UpsertProviderKeyCommand(
            provider_name=ProviderName.ANTHROPIC,
            api_key=plaintext_v1,
            status=ProviderKeyStatus.ACTIVE,
            operator_id="op_1",
        )
    )
    assert created.provider_name == ProviderName.ANTHROPIC
    assert created.key_fingerprint == "...abcd"
    assert created.status == ProviderKeyStatus.ACTIVE
    assert not hasattr(created, "api_key")
    stored_v1 = db.provider_keys[ProviderName.ANTHROPIC]
    assert stored_v1.encrypted_api_key != plaintext_v1
    assert cipher_1.decrypt(stored_v1.encrypted_api_key) == plaintext_v1

    # Rotate key
    clock[0] = t2
    plaintext_v2 = "sk-ant-live-rotated-9876"
    rotated = await use_case.upsert_key(
        UpsertProviderKeyCommand(
            provider_name=ProviderName.ANTHROPIC,
            api_key=plaintext_v2,
            status=ProviderKeyStatus.ACTIVE,
            operator_id="op_2",
        )
    )
    assert rotated.key_fingerprint == "...9876"
    assert rotated.rotated_at == t2
    stored_v2 = db.provider_keys[ProviderName.ANTHROPIC]
    assert cipher_1.decrypt(stored_v2.encrypted_api_key) == plaintext_v2

    # Disable existing key with api_key=None
    disabled = await use_case.upsert_key(
        UpsertProviderKeyCommand(
            provider_name=ProviderName.ANTHROPIC,
            api_key=None,
            status=ProviderKeyStatus.DISABLED,
            operator_id="op_2",
        )
    )
    assert disabled.status == ProviderKeyStatus.DISABLED
    assert db.provider_keys[ProviderName.ANTHROPIC].status == ProviderKeyStatus.DISABLED

    # (c) disable non-existent provider with api_key=None raises NotFoundError (404)
    with pytest.raises(NotFoundError) as exc_info:
        await use_case.upsert_key(
            UpsertProviderKeyCommand(
                provider_name=ProviderName.CEREBRAS,
                api_key=None,
                status=ProviderKeyStatus.DISABLED,
                operator_id="op_2",
            )
        )
    assert exc_info.value.http_status == 404

    # (d) decrypt with wrong Fernet key raises CipherError
    with pytest.raises(CipherError):
        cipher_2.decrypt(ciphertext_v1)
