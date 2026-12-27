"""State enums and transition guards for messaging-gateway."""

from __future__ import annotations

from enum import StrEnum


class BurstStatus(StrEnum):
    COLLECTING = "collecting"
    TRANSCRIBING = "transcribing"
    COMPLETED = "completed"
    FAILED = "failed"


class DeliveryStatus(StrEnum):
    PENDING = "Pending"
    ACCEPTED = "Accepted"
    DELIVERED = "Delivered"
    READ = "Read"
    FAILED = "Failed"
    UNCERTAIN = "Uncertain"
    WINDOW_CLOSED = "Window Closed"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    DEAD_LETTER = "dead_letter"


_BURST_TRANSITIONS: dict[BurstStatus, frozenset[BurstStatus]] = {
    BurstStatus.COLLECTING: frozenset(
        {
            BurstStatus.COLLECTING,
            BurstStatus.TRANSCRIBING,
            BurstStatus.COMPLETED,
            BurstStatus.FAILED,
        }
    ),
    BurstStatus.TRANSCRIBING: frozenset({BurstStatus.COMPLETED, BurstStatus.FAILED}),
    BurstStatus.COMPLETED: frozenset(),
    BurstStatus.FAILED: frozenset(),
}

_DELIVERY_RANK: dict[DeliveryStatus, int] = {
    DeliveryStatus.ACCEPTED: 1,
    DeliveryStatus.DELIVERED: 2,
    DeliveryStatus.READ: 3,
}


def can_transition_burst(current: BurstStatus, target: BurstStatus) -> bool:
    """Return True if a BurstBuffer may transition from current to target."""
    return target in _BURST_TRANSITIONS[current]


def should_advance_delivery_status(
    current: DeliveryStatus,
    incoming: DeliveryStatus,
) -> bool:
    """Monotonic delivery receipt guard (Accepted < Delivered < Read; Failed)."""
    if current in {DeliveryStatus.FAILED, DeliveryStatus.READ}:
        return False
    if incoming == DeliveryStatus.FAILED:
        return current in {DeliveryStatus.ACCEPTED, DeliveryStatus.DELIVERED}
    if current in _DELIVERY_RANK and incoming in _DELIVERY_RANK:
        return _DELIVERY_RANK[incoming] > _DELIVERY_RANK[current]
    return False
