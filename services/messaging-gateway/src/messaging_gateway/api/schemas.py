"""Pydantic request/response schemas for messaging-gateway API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from messaging_gateway.domain.messages import InteractivePayload


class AdminBlocklistRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["add", "remove"]
    channel_user_id: str = Field(min_length=1)
    channel: str | None = Field(default=None, min_length=1)
    reason: str | None = None


class AdminAllowlistRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["add", "remove"]
    channel_user_id: str = Field(min_length=1)
    channel: str | None = Field(default=None, min_length=1)
    is_tester: bool = False
    note: str | None = None


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    channel: str = Field(min_length=1)
    channel_user_id: str = Field(min_length=1)
    message_type: Literal["text", "voice", "image", "interactive"]
    text: str | None = None
    media_id: str | None = None
    caption: str | None = None
    fallback_text: str | None = None
    interactive: InteractivePayload | None = None
    turn_id: str | None = None


class TypingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    channel: str = Field(min_length=1)
    channel_user_id: str = Field(min_length=1)


class AdminMetricsData(BaseModel):
    inbound_received: int = 0
    inbound_deduped: int = 0
    inbound_blocked: int = 0
    inbound_paused: int = 0
    bursts_flushed: int = 0
    stt_succeeded: int = 0
    stt_failed: int = 0
    outbound_accepted: int = 0
    outbound_window_closed: int = 0
    outbound_failed: int = 0
    outbound_uncertain: int = 0
    outbox_pending: int = 0
    outbox_dead_letter: int = 0
