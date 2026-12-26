"""Pure FIFO expiry-aware credit lot allocation and idempotency hash rules."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from orders_payments.domain.entities import CreditLot
from orders_payments.domain.errors import InsufficientCreditsError, InvalidInputError


@dataclass(frozen=True, slots=True)
class LotAllocation:
    lot_id: str
    credits_taken: int


def allocate_fifo_lots(
    lots: list[CreditLot],
    credits_needed: int,
    *,
    now: datetime,
) -> list[LotAllocation]:
    """Allocate credits oldest-expiring first (expires_at ASC NULLS LAST).

    Ties break by created_at ASC, then lot id ASC.
    Skips lots with remaining_credits <= 0 or expires_at <= now.
    Raises InsufficientCreditsError if eligible lots cannot satisfy credits_needed.
    """
    if credits_needed < 0:
        raise InvalidInputError("credits_needed must be non-negative")
    if credits_needed == 0:
        return []

    eligible = [
        lot
        for lot in lots
        if lot.remaining_credits > 0
        and (lot.expires_at is None or lot.expires_at > now)
    ]
    eligible.sort(
        key=lambda lot: (
            lot.expires_at is None,
            lot.expires_at or datetime.max.replace(tzinfo=UTC),
            lot.created_at,
            lot.id,
        )
    )

    allocations: list[LotAllocation] = []
    remaining = credits_needed
    for lot in eligible:
        if remaining == 0:
            break
        take = min(lot.remaining_credits, remaining)
        if take > 0:
            allocations.append(LotAllocation(lot_id=lot.id, credits_taken=take))
            remaining -= take

    if remaining > 0:
        raise InsufficientCreditsError(
            f"Insufficient non-expired credits: short by {remaining}",
            details={"shortfall_credits": remaining},
        )

    return allocations


def compute_request_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hex digest over a canonical JSON payload."""
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
