"""External payment gateway adapter Protocol."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PaymentLinkResult:
    provider_link_id: str
    payment_url: str
    expires_at: datetime


class PaymentGatewayAdapter(Protocol):
    """Port for external payment link creation and webhook signature verification."""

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
    ) -> PaymentLinkResult: ...

    def verify_webhook_signature(
        self,
        *,
        raw_body: bytes,
        signature: str,
    ) -> bool: ...
