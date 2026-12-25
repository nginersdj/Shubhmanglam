"""Fernet symmetric cipher adapter implementing SecretCipher."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from llm_service.domain.errors import CipherError


class FernetCipher:
    """cryptography.fernet.Fernet implementation of SecretCipher."""

    def __init__(self, encryption_key: str) -> None:
        if not encryption_key:
            raise CipherError("LLM_KEY_ENCRYPTION_KEY must not be empty")
        try:
            self._fernet = Fernet(encryption_key.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise CipherError("Invalid Fernet encryption key") from exc

    def encrypt(self, plaintext: str) -> str:
        try:
            return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")
        except Exception as exc:
            raise CipherError("Failed to encrypt secret") from exc

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except (InvalidToken, ValueError, TypeError) as exc:
            raise CipherError("Failed to decrypt secret") from exc
