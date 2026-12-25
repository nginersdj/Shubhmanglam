"""Secret encryption protocol."""

from __future__ import annotations

from typing import Protocol


class SecretCipher(Protocol):
    """Symmetric cipher for encrypting provider API keys at rest."""

    def encrypt(self, plaintext: str) -> str: ...

    def decrypt(self, ciphertext: str) -> str: ...
