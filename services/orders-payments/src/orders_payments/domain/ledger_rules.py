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


OUTBOX_BACKOFF_SCHEDULE_SEC: tuple[int, ...] = (5, 15, 45, 120, 300, 900, 1800)


def compute_outbox_backoff_seconds(attempt_number: int) -> int:
    """Return exponential backoff delay in seconds (capped at 30m = 1800s)."""
    if attempt_number <= 1:
        return OUTBOX_BACKOFF_SCHEDULE_SEC[0]
    idx = min(attempt_number - 1, len(OUTBOX_BACKOFF_SCHEDULE_SEC) - 1)
    return OUTBOX_BACKOFF_SCHEDULE_SEC[idx]


def is_hold_ceiling_exceeded(expires_at: datetime, *, now: datetime) -> bool:
    """Return True once the absolute hold ceiling (15m default) has been reached."""
    return now >= expires_at


def parse_lot_allocations(raw: list[dict[str, Any]]) -> list[LotAllocation]:
    """Validate and parse persisted lot_allocations_json into LotAllocation items."""
    allocations: list[LotAllocation] = []
    for item in raw:
        lot_id = item.get("lot_id")
        credits = item.get("credits")
        if (
            not isinstance(lot_id, str)
            or not lot_id.strip()
            or not isinstance(credits, int)
            or isinstance(credits, bool)
            or credits <= 0
        ):
            raise InvalidInputError("Invalid lot_allocations_json entry on hold")
        allocations.append(LotAllocation(lot_id=lot_id, credits_taken=credits))
    return allocations
