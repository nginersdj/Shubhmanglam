"""HTTP and fake adapters delivering outbox callbacks to conversation-brain."""

from __future__ import annotations

from typing import Any

import httpx
from shared.envelope import SignalEnvelope
from shared.http_client import SharedHttpClient
from shared.logging import bind_log_context

from orders_payments.ports.clients import CallbackDeliveryError


class HttpConversationBrainCallbackClient:
    """Delivers payment.confirmed and credits.released callbacks over HTTP."""

    def __init__(
        self,
        *,
        base_url: str,
        internal_api_key: str,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = SharedHttpClient(
            caller_service="orders-payments",
            internal_api_key=internal_api_key,
            base_url=base_url.rstrip("/"),
            transport=transport,
            timeout_seconds=timeout_seconds,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send_payment_confirmed(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None:
        await self._post("/v1/callbacks/payment-confirmed", envelope)

    async def send_credits_released(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None:
        await self._post("/v1/callbacks/credits-released", envelope)

    async def _post(
        self,
        path: str,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None:
        headers: dict[str, str] = {"X-Trace-Id": envelope.trace_id}
        if envelope.turn_id is not None:
            headers["X-Turn-Id"] = envelope.turn_id

        payload = envelope.model_dump(mode="json")
        try:
            with bind_log_context(
                trace_id=envelope.trace_id,
                turn_id=envelope.turn_id,
            ):
                response = await self._http.post(path, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise CallbackDeliveryError(
                f"Callback transport error: {type(exc).__name__}",
                status_code=None,
                is_transient=True,
            ) from exc

        if response.is_success:
            return

        status_code = response.status_code
        is_transient = status_code == 429 or status_code >= 500
        raise CallbackDeliveryError(
            f"Callback rejected with HTTP {status_code}",
            status_code=status_code,
            is_transient=is_transient,
        )


class FakeBrainCallbackClient:
    """Deterministic fake ConversationBrainCallbackClient for tests."""

    def __init__(self, outcomes: list[Exception | None] | None = None) -> None:
        self._outcomes: list[Exception | None] = list(outcomes or [])
        self.sent_payment_confirmed: list[SignalEnvelope[dict[str, Any]]] = []
        self.sent_credits_released: list[SignalEnvelope[dict[str, Any]]] = []

    async def send_payment_confirmed(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None:
        self.sent_payment_confirmed.append(envelope)
        if self._outcomes:
            outcome = self._outcomes.pop(0)
            if outcome is not None:
                raise outcome

    async def send_credits_released(
        self,
        envelope: SignalEnvelope[dict[str, Any]],
    ) -> None:
        self.sent_credits_released.append(envelope)
        if self._outcomes:
            outcome = self._outcomes.pop(0)
            if outcome is not None:
                raise outcome
