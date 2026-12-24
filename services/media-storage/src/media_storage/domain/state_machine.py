"""Explicit lifecycle state machine for MediaRecord.status."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum


class MediaLifecycleStatus(StrEnum):
    """Lifecycle states of a MediaRecord."""

    ACTIVE = "active"
    DELETED = "deleted"
    EXPIRED = "expired"


_ALLOWED_TRANSITIONS: dict[MediaLifecycleStatus, frozenset[MediaLifecycleStatus]] = {
    MediaLifecycleStatus.ACTIVE: frozenset(
        {MediaLifecycleStatus.DELETED, MediaLifecycleStatus.EXPIRED}
    ),
    MediaLifecycleStatus.DELETED: frozenset(),
    MediaLifecycleStatus.EXPIRED: frozenset(),
}


def can_transition(
    current: MediaLifecycleStatus,
    target: MediaLifecycleStatus,
) -> bool:
    """Return True iff current -> target is an allowed lifecycle transition."""
    return target in _ALLOWED_TRANSITIONS.get(current, frozenset())


def is_terminal(status: MediaLifecycleStatus) -> bool:
    """Return True iff status is a terminal lifecycle state."""
    return status in (MediaLifecycleStatus.DELETED, MediaLifecycleStatus.EXPIRED)


def is_effectively_expired(
    status: MediaLifecycleStatus,
    expires_at: datetime | None,
    now_utc: datetime,
) -> bool:
    """Return True if record is deleted/expired or past expires_at (lazy expiry)."""
    if status != MediaLifecycleStatus.ACTIVE:
        return True
    return expires_at is not None and expires_at <= now_utc
