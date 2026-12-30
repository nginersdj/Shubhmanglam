"""Internal command and result DTOs for conversation-brain use cases."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from conversation_brain.domain.state_machine import TurnDisposition


@dataclass(frozen=True)
class InboundEvent:
    """Transport-agnostic inbound event DTO shared across REST and future consumers."""

    event_id: str
    event_type: str
    trace_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime | None = None
    turn_id: str | None = None


@dataclass(frozen=True)
class TurnItemDTO:
    item_index: int
    original_modality: str
    text: str
    arrived_at: datetime
    detected_language: str | None = None
    audio_media_id: str | None = None
    audio_duration_sec: float | None = None
    interactive_reply: dict[str, Any] | None = None


@dataclass(frozen=True)
class ReceiveTurnCommand:
    event_id: str
    turn_id: str
    channel: str
    channel_user_id: str
    trace_id: str
    received_at: datetime
    items: list[TurnItemDTO] = field(default_factory=list)
    is_burst_combined: bool = False


@dataclass(frozen=True)
class ReceiveTurnResult:
    turn_id: str
    user_id: str | None
    status: str
    disposition: TurnDisposition


@dataclass(frozen=True)
class ProcessTurnResult:
    turn_id: str
    user_id: str
    status: str


@dataclass(frozen=True)
class CrisisCheckInBatchResult:
    processed: int
    sent: int
    skipped_unreachable: int
    failed: int


@dataclass(frozen=True)
class OutboxBatchResult:
    processed: int
    delivered: int
    retried: int
    dead_lettered: int


@dataclass(frozen=True)
class ResumeUserResult:
    user_id: str
    abuse_paused: bool
    is_underage_blocked: bool


@dataclass(frozen=True)
class UpdateRoutingResult:
    user_id: str
    tester_group: str | None
    flow_override: str | None


@dataclass(frozen=True)
class DeleteUserResult:
    user_id: str
    media_deleted_count: int
