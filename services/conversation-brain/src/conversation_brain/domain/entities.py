"""Pure domain entities for conversation-brain."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from conversation_brain.domain.state_machine import (
    ConsentStatus,
    CrisisJobStatus,
    DelayedJobStatus,
    FlowStage,
    OutboundNotificationStatus,
    OutboxAction,
    OutboxStatus,
    TurnStatus,
)


@dataclass
class UserAccount:
    user_id: str
    channel: str
    channel_user_id: str
    consent_status: ConsentStatus = ConsentStatus.PENDING
    consent_accepted_at: datetime | None = None
    consent_declined_at: datetime | None = None
    held_first_message: str | None = None
    is_underage_blocked: bool = False
    is_opted_out: bool = False
    opted_out_at: datetime | None = None
    abuse_strike_count: int = 0
    abuse_last_strike_at: datetime | None = None
    abuse_paused: bool = False
    language: str = "hinglish"
    language_locked: bool = False
    non_hinglish_streak: int = 0
    last_detected_non_hinglish: str | None = None
    reply_mode: str = "voice"
    tester_group: str | None = None
    flow_override: str | None = None
    active_profile_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class ConversationState:
    user_id: str
    active_flow: str = "legacy"
    stage: FlowStage = FlowStage.ONBOARDING
    has_received_free_overview: bool = False
    probing_state_json: dict[str, Any] = field(default_factory=dict)
    pending_city_candidates_json: dict[str, Any] | None = None
    pending_precautionary_json: dict[str, Any] | None = None
    pending_utr_claim: bool = False
    pending_payment_order_id: str | None = None
    pending_payment_question: str | None = None
    fetched_chart_context_json: dict[str, Any] | None = None
    last_reading_cache_json: dict[str, Any] | None = None
    live_sheet_json: dict[str, Any] | None = None
    active_turn_id: str | None = None
    active_turn_locked_until: datetime | None = None
    active_turn_is_paid: bool = False
    active_hold_id: str | None = None
    suppress_delivery: bool = False
    last_wait_notice_at: datetime | None = None
    paywall_pitches_today: int = 0
    paywall_pitch_date_ist: date | None = None
    last_paywall_pitch_at: datetime | None = None
    non_ack_turns_since_pitch: int = 0
    last_angry_alert_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class TurnQueueItem:
    turn_id: str
    user_id: str
    channel: str
    channel_user_id: str
    payload_json: dict[str, Any]
    trace_id: str
    status: TurnStatus = TurnStatus.QUEUED
    attempts: int = 0
    locked_until: datetime | None = None
    created_at: datetime | None = None
    processed_at: datetime | None = None


@dataclass
class UserLongTermMemory:
    user_id: str
    facts_json: list[str] = field(default_factory=list)
    core_worry: str | None = None
    current_mood: str | None = None
    updated_at: datetime | None = None


@dataclass
class ChatMessage:
    id: str
    user_id: str
    direction: str
    content_text: str
    turn_id: str | None = None
    gateway_message_id: str | None = None
    original_modality: str = "text"
    audio_media_id: str | None = None
    chart_media_id: str | None = None
    delivery_status: str | None = None
    is_compacted: bool = False
    token_estimate: int = 0
    created_at: datetime | None = None


@dataclass
class CrisisCheckInJob:
    job_id: str
    user_id: str
    turn_id: str
    channel: str
    channel_user_id: str
    run_at: datetime
    status: CrisisJobStatus = CrisisJobStatus.PENDING
    attempts: int = 0
    locked_until: datetime | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass
class DelayedFlowJob:
    job_id: str
    user_id: str
    job_type: str
    run_at: datetime
    payload_json: dict[str, Any] = field(default_factory=dict)
    status: DelayedJobStatus = DelayedJobStatus.PENDING
    attempts: int = 0
    locked_until: datetime | None = None
    created_at: datetime | None = None


@dataclass
class HoldSettlementOutboxItem:
    id: str
    hold_id: str
    action: OutboxAction
    idempotency_key: str
    reason: str | None = None
    status: OutboxStatus = OutboxStatus.PENDING
    attempts: int = 0
    run_at: datetime | None = None
    locked_until: datetime | None = None
    last_error: str | None = None
    created_at: datetime | None = None


@dataclass
class BirthProfile:
    profile_id: str
    user_id: str
    relationship: str = "self"
    display_name: str | None = None
    gender: str | None = None
    birth_date: date | None = None
    birth_date_is_estimated: bool = False
    birth_time: time | None = None
    time_accuracy: str = "Exact"
    raw_birthplace: str | None = None
    resolved_city: str | None = None
    resolved_state: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    timezone: str = "Asia/Kolkata"
    kundli_id: str | None = None
    chart_media_id: str | None = None
    confirmation_status: str = "collecting"
    readback_count: int = 0
    boundary_caution: bool = False
    is_under_12: bool = False
    partial_dob_json: dict[str, Any] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass
class CompactedSummary:
    id: str
    user_id: str
    summary_text: str
    compacted_through_message_id: str
    token_estimate: int = 0
    created_at: datetime | None = None


@dataclass
class OutboundNotification:
    id: str
    user_id: str
    channel: str
    channel_user_id: str
    notification_type: str
    idempotency_key: str
    payload_json: dict[str, Any] = field(default_factory=dict)
    status: str = OutboundNotificationStatus.PENDING
    attempts: int = 0
    run_at: datetime | None = None
    locked_until: datetime | None = None
    last_error: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass
class ShadowTrialLog:
    id: str
    user_id: str
    turn_id: str
    trial_mode: str
    live_reply_text: str | None = None
    shadow_reply_text: str | None = None
    shadow_actions_json: list[dict[str, Any]] = field(default_factory=list)
    guardrail_flags_json: list[str] = field(default_factory=list)
    reasoning_summary: str | None = None
    cost_usd_micros: int = 0
    latency_ms: int = 0
    created_at: datetime | None = None
