"""Application-layer DTOs for messaging-gateway."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BlocklistCommand:
    action: str
    channel_user_id: str
    operator_id: str
    reason: str | None = None
    channel: str | None = None


@dataclass(frozen=True, slots=True)
class AllowlistCommand:
    action: str
    channel_user_id: str
    operator_id: str
    is_tester: bool = False
    note: str | None = None
    channel: str | None = None
