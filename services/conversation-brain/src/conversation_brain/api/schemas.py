"""Pydantic v2 HTTP schemas matching docs/tech/contracts/api/conversation-brain.yaml."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from shared.envelope import SignalEnvelope


class ButtonReplySchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply_type: Literal["button_reply"]
    id: str
    title: str


class ListReplySchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply_type: Literal["list_reply"]
    id: str
    title: str
    description: str | None = None


class FlowResponseSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply_type: Literal["flow_response"]
    flow_token: str | None = None
    response_json: dict[str, Any]


InteractiveReplySchema = ButtonReplySchema | ListReplySchema | FlowResponseSchema


class TurnItemSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    item_index: int
    original_modality: Literal["text", "voice", "interactive"]
    text: str
    detected_language: str | None = None
    audio_media_id: str | None = None
    audio_duration_sec: float | None = None
    interactive_reply: InteractiveReplySchema | None = None
    arrived_at: datetime


class TurnPayloadSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    turn_id: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    channel_user_id: str = Field(min_length=1)
    is_burst_combined: bool = False
    received_at: datetime
    items: list[TurnItemSchema] = Field(min_length=1)


TurnReceivedSignal = SignalEnvelope[TurnPayloadSchema]


class ReceiveTurnData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    turn_id: str
    disposition: Literal["processed", "queued", "crisis_bypassed", "deduplicated"]


class ResumeUserData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str
    abuse_paused: bool
    is_underage_blocked: bool


class UpdateRoutingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tester_group: str | None = None
    flow_override: Literal["legacy", "conv_v2", "agent_trial", "goal_guided"] | None = (
        None
    )


class UpdateRoutingData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str
    tester_group: str | None
    flow_override: str | None


class DeleteUserData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    user_id: str
    media_deleted_count: int


class CallbackAckData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str
    outcome: str


class MoneyAmountSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    amount_minor: int
    currency: str = Field(min_length=1)


class PaymentConfirmedPayloadSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    pack_id: str = Field(min_length=1)
    credits_granted: int = Field(ge=0)
    new_available_balance: int = Field(ge=0)
    verification_source: Literal["automatic_gateway", "manual_admin"]
    amount: MoneyAmountSchema


PaymentConfirmedSignal = SignalEnvelope[PaymentConfirmedPayloadSchema]


class CreditsReleasedPayloadSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hold_id: str | None = None
    user_id: str = Field(min_length=1)
    credits_released: int = Field(ge=0)
    new_available_balance: int = Field(ge=0)
    release_reason: Literal["caller_release", "timeout_auto_release", "admin_refund"]
    note: str | None = None


CreditsReleasedSignal = SignalEnvelope[CreditsReleasedPayloadSchema]


class DeliveryUpdatedPayloadSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: str = Field(min_length=1)
    turn_id: str | None = None
    channel: str | None = None
    channel_user_id: str | None = None
    status: Literal["Pending", "Accepted", "Delivered", "Read", "Failed", "Uncertain"]
    failure_reason: str | None = None
    updated_at: datetime | None = None


DeliveryUpdatedSignal = SignalEnvelope[DeliveryUpdatedPayloadSchema]
