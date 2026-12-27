"""Domain entities for messaging-gateway (channel-neutral)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from messaging_gateway.domain.state_machine import OutboxStatus


@dataclass(slots=True)
class BlocklistEntry:
    id: str
    channel_user_id: str
    reason: str | None = None
    created_at: datetime | None = None
    created_by: str = "system"


@dataclass(slots=True)
class AllowlistEntry:
    id: str
    channel_user_id: str
    is_tester: bool = False
    note: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    updated_by: str = "system"


@dataclass(slots=True)
class ChannelSessionState:
    channel: str
    channel_user_id: str
    last_inbound_at: datetime | None = None
    last_activity_at: datetime | None = None
    last_inbound_provider_msg_id: str | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class BurstBuffer:
    burst_id: str
    turn_id: str
    channel: str
    channel_user_id: str
    status: str
    item_count: int
    voice_count: int
    first_item_at: datetime
    last_item_at: datetime
    run_at: datetime
    trace_id: str
    stt_started_at: datetime | None = None
    locked_until: datetime | None = None
    failure_reason: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class BurstItem:
    id: str
    burst_id: str
    item_index: int
    provider_message_id: str
    original_modality: str
    arrived_at: datetime
    text: str | None = None
    audio_media_id: str | None = None
    provider_media_id: str | None = None
    media_fetch_status: str = "stored"
    fetch_locked_until: datetime | None = None
    audio_duration_sec: float | None = None
    detected_language: str | None = None
    interactive_reply_json: dict[str, Any] | None = None


@dataclass(slots=True)
class NormalizedInboundEvent:
    channel: str
    channel_user_id: str
    provider_message_id: str
    modality: str
    arrived_at: datetime
    text: str | None = None
    provider_media_id: str | None = None
    interactive_reply: dict[str, Any] | None = None


@dataclass(slots=True)
class NormalizedDeliveryEvent:
    channel: str
    provider_message_id: str
    status: str
    occurred_at: datetime
    failure_reason: str | None = None


@dataclass(slots=True)
class ProviderSendResult:
    status: str
    provider_message_id: str | None = None
    failure_reason: str | None = None


@dataclass(slots=True)
class MediaSourceInfo:
    source_url: str
    auth_header: str
    mime_type: str


@dataclass(slots=True)
class OutboundMessage:
    message_id: str
    idempotency_key: str
    channel: str
    channel_user_id: str
    message_type: str
    status: str
    trace_id: str
    turn_id: str | None = None
    media_id: str | None = None
    provider_message_id: str | None = None
    used_text_fallback: bool = False
    failure_reason: str | None = None
    response_json: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class OutboxEvent:
    event_id: str
    event_type: str
    target_path: str
    payload_json: dict[str, Any]
    trace_id: str
    turn_id: str | None = None
    status: str = OutboxStatus.PENDING
    attempts: int = 0
    run_at: datetime | None = None
    locked_until: datetime | None = None
    last_error: str | None = None
    created_at: datetime | None = None
