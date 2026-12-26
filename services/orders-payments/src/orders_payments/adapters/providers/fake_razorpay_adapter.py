"""Deterministic fake Razorpay adapter for pytest & RAZORPAY_MODE=fake."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from shared.auth import verify_razorpay_signature

from orders_payments.ports.providers import PaymentLinkResult


class FakeRazorpayAdapter:
    """In-memory deterministic fake implementing PaymentGatewayAdapter."""

    def __init__(
        self,
        *,
        webhook_secret: str = "test-razorpay-webhook-secret",
        fail_with: Exception | None = None,
    ) -> None:
        self.webhook_secret = webhook_secret
        self.fail_with = fail_with
        self.calls: list[dict[str, Any]] = []
        self._counter = 0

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
        self.calls.append(
            {
                "order_id": order_id,
                "reference_code": reference_code,
                "amount_minor": amount_minor,
                "currency": currency,
                "description": description,
                "expire_at": expire_at,
                "user_id": user_id,
                "notes": dict(notes),
            }
        )
        if self.fail_with is not None:
            raise self.fail_with
        self._counter += 1
        plink_id = f"plink_fake_{self._counter:04d}_{order_id[-6:]}"
        return PaymentLinkResult(
            provider_link_id=plink_id,
            payment_url=f"https://rzp.io/i/{plink_id}",
            expires_at=expire_at,
        )

    def verify_webhook_signature(
        self,
        *,
        raw_body: bytes,
        signature: str,
    ) -> bool:
        return verify_razorpay_signature(raw_body, signature, self.webhook_secret)
