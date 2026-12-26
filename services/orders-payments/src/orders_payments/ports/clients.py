"""Outbound service client Protocols for orders-payments."""

from __future__ import annotations

from typing import Any, Protocol

from shared.envelope import SignalEnvelope


class CallbackDeliveryError(Exception):
    """Raised when a callback HTTP delivery fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        is_transient: bool = True,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_transient = is_transient


class ConversationBrainCallbackClient(Protocol):
    """Outbound callback client strictly targeting conversation-brain."""

    async def send_payment_confirmed(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None: ...

    async def send_credits_released(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None: ...
