"""Explicit status enums for conversation-brain state machines."""

from __future__ import annotations

from enum import StrEnum


class ConsentStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class ProfileConfirmStatus(StrEnum):
    COLLECTING = "collecting"
    PENDING_CONFIRM = "pending_confirm"
    CONFIRMED = "confirmed"


class FlowStage(StrEnum):
    ONBOARDING = "onboarding"
    BIRTH_COLLECTION = "birth_collection"
    CITY_DISAMBIGUATION = "city_disambiguation"
    PROBING = "probing"
    GENERATING_READING = "generating_reading"
    POST_OVERVIEW = "post_overview"
    AWAITING_PRECAUTIONARY_CONFIRM = "awaiting_precautionary_confirm"
    PAID_PROBING = "paid_probing"


class TurnStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CRISIS_BYPASSED = "crisis_bypassed"


class TurnDisposition(StrEnum):
    PROCESSED = "processed"
    QUEUED = "queued"
    CRISIS_BYPASSED = "crisis_bypassed"
    DEDUPLICATED = "deduplicated"


class CrisisCategory(StrEnum):
    NONE = "none"
    SELF_HARM = "self_harm"
    DOMESTIC_VIOLENCE = "domestic_violence"


class CrisisJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    SENT = "sent"
    SKIPPED_UNREACHABLE = "skipped_unreachable"
    FAILED = "failed"


class DelayedJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    SKIPPED_UNREACHABLE = "skipped_unreachable"


class OutboxAction(StrEnum):
    COMMIT = "commit"
    RELEASE = "release"


class OutboxStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    DEAD_LETTER = "dead_letter"
