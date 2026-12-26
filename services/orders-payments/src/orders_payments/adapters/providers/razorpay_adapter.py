"""Real Razorpay Payment Links API adapter and HMAC-SHA256 webhook verifier."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from shared.auth import verify_razorpay_signature

from orders_payments.domain.errors import PaymentProviderUnavailableError
from orders_payments.ports.providers import PaymentLinkResult

_MAX_TRANSIENT_RETRIES = 1


class RazorpayAdapter:
    """Concrete PaymentGatewayAdapter talking to Razorpay Payment Links API."""

    def __init__(
        self,
        *,
        key_id: str,
        key_secret: str,
        webhook_secret: str,
        base_url: str = "https://api.razorpay.com/v1",
        timeout_sec: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._key_id = key_id
        self._key_secret = key_secret
        self._webhook_secret = webhook_secret
        self._base_url = base_url.rstrip("/")
        self._timeout_sec = timeout_sec
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            auth=(self._key_id, self._key_secret),
            timeout=self._timeout_sec,
            transport=transport,
        )

    async def create_payment_link(
        self,
        *,
        order_id: str,
        reference_code: str,
        amount_minor: int,
        currency: str,
        description: str,
        expire_at: datetime,
        user_id: str,
        notes: dict[str, str],
    ) -> PaymentLinkResult:
        payload: dict[str, Any] = {
            "amount": amount_minor,
            "currency": currency,
            "description": description,
            "reference_id": reference_code,
            "expire_by": int(expire_at.timestamp()),
            "customer": {"name": user_id},
            "notes": dict(notes),
        }

        last_exc: Exception | None = None
        for attempt in range(_MAX_TRANSIENT_RETRIES + 1):
            try:
                response = await self._client.post("/payment_links", json=payload)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < _MAX_TRANSIENT_RETRIES:
                    continue
                raise PaymentProviderUnavailableError(
                    f"Razorpay payment link request failed: {type(exc).__name__}"
                ) from exc

            if 200 <= response.status_code < 300:
                try:
                    body = response.json()
                except ValueError as exc:
                    raise PaymentProviderUnavailableError(
                        "Razorpay returned invalid JSON for payment link"
                    ) from exc

                provider_link_id = body.get("id")
                payment_url = body.get("short_url")
                if not isinstance(provider_link_id, str) or not isinstance(
                    payment_url, str
                ):
                    raise PaymentProviderUnavailableError(
                        "Razorpay payment link response missing id or short_url"
                    )
                expire_by = body.get("expire_by")
                resolved_expire_at = (
                    datetime.fromtimestamp(int(expire_by), tz=UTC)
                    if isinstance(expire_by, (int, float))
                    and not isinstance(expire_by, bool)
                    else expire_at
                )
                return PaymentLinkResult(
                    provider_link_id=provider_link_id,
                    payment_url=payment_url,
                    expires_at=resolved_expire_at,
                )

            is_transient = response.status_code >= 500 or response.status_code == 429
            if is_transient and attempt < _MAX_TRANSIENT_RETRIES:
                continue

            raise PaymentProviderUnavailableError(
                f"Razorpay payment link creation failed with HTTP "
                f"{response.status_code}",
                details={"provider_http_status": response.status_code},
            )

        raise PaymentProviderUnavailableError(
            "Razorpay payment link creation exhausted retries"
        ) from last_exc

    def verify_webhook_signature(
        self,
        *,
        raw_body: bytes,
        signature: str,
    ) -> bool:
        return verify_razorpay_signature(raw_body, signature, self._webhook_secret)

    async def aclose(self) -> None:
        await self._client.aclose()
