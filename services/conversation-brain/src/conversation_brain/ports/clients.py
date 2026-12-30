"""Internal service HTTP client protocols for conversation-brain."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class SendMessageResult:
    status: str
    message_id: str | None = None
    failure_reason: str | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class ReachabilityResult:
    reachable: bool
    reason: str
    window_expires_at: datetime | None = None


@dataclass(frozen=True)
class HoldSettlementResult:
    status: str
    hold_id: str
    credits_affected: int = 0


@dataclass(frozen=True)
class HoldHeartbeatResult:
    status: str
    hold_id: str
    expires_at: datetime | None = None


@dataclass(frozen=True)
class TransitsResult:
    kundli_id: str
    status: str = "Success"
    raw_data: dict[str, Any] | None = None


@dataclass(frozen=True)
class BatchDeleteResult:
    deleted_count: int
    results: dict[str, str] | None = None


@dataclass(frozen=True)
class MediaInfoResult:
    media_id: str
    status: str  # "active" | "not_found" | "expired"
    file_type: str | None = None
    size_bytes: int | None = None


@dataclass(frozen=True)
class LocationCandidate:
    city: str
    district: str
    state: str
    latitude: float
    longitude: float
    timezone: str = "Asia/Kolkata"


@dataclass(frozen=True)
class LocationResolveResult:
    match_type: str  # "exact" | "ambiguous"
    resolved: LocationCandidate | None = None
    candidates: tuple[LocationCandidate, ...] = ()


@dataclass(frozen=True)
class KundliResult:
    kundli_id: str
    cache_hit: bool = False
    approximate_time: bool = False
    boundary_caution: bool = False
    chart_image_media_id: str | None = None
    raw_data: dict[str, Any] | None = None


@dataclass(frozen=True)
class ChartImageResult:
    kundli_id: str
    media_id: str
    reused: bool = False


@dataclass(frozen=True)
class EntitlementCheckResult:
    eligible: bool
    credits_required: int
    available_credits: int
    held_credits: int
    shortfall_credits: int
    resolved_action_type: str
    is_free_allowance: bool = False
    welcome_just_granted: bool = False
    profile_already_unlocked: bool = False


@dataclass(frozen=True)
class BalanceHistoryResult:
    available_credits: int
    held_credits: int
    welcome_granted: bool


@dataclass(frozen=True)
class SpendCreditsResult:
    status: str
    credits_spent: int
    available_credits: int = 0
    service_order_id: str | None = None
    ledger_entry_id: str | None = None


@dataclass(frozen=True)
class ReserveHoldResult:
    status: str
    hold_id: str
    credits_held: int = 0
    expires_at: datetime | None = None


class MediaClient(Protocol):
    async def check_media_info(
        self,
        media_id: str,
        *,
        trace_id: str | None = None,
    ) -> MediaInfoResult: ...

    async def batch_delete(
        self,
        media_ids: list[str],
        *,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> BatchDeleteResult: ...


class AstrologyClient(Protocol):
    async def resolve_location(
        self,
        *,
        query: str,
        state_hint: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> LocationResolveResult: ...

    async def get_or_create_chart(
        self,
        *,
        birth_date: str,
        birth_time: str,
        time_accuracy: str,
        latitude: float,
        longitude: float,
        timezone: str = "Asia/Kolkata",
        ayanamsa: str = "lahiri",
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> KundliResult: ...

    async def generate_or_get_chart_image(
        self,
        *,
        kundli_id: str,
        display_birth_label: str | None = None,
        force_regenerate: bool = False,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> ChartImageResult: ...

    async def get_chart(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> KundliResult: ...

    async def get_transits(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        include_marriage_windows: bool = True,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> TransitsResult: ...


class MessagingGatewayClient(Protocol):
    async def send_message(
        self,
        *,
        channel: str,
        channel_user_id: str,
        message_type: str,
        idempotency_key: str,
        text: str | None = None,
        media_id: str | None = None,
        fallback_text: str | None = None,
        caption: str | None = None,
        interactive: dict[str, Any] | None = None,
        turn_id: str | None = None,
    ) -> SendMessageResult: ...

    async def show_typing(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> None: ...

    async def check_reachability(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> ReachabilityResult: ...


class OrdersClient(Protocol):
    async def check_entitlement(
        self,
        *,
        user_id: str,
        action_type: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> EntitlementCheckResult: ...

    async def get_balance_history(
        self,
        *,
        user_id: str,
        limit: int = 1,
        trace_id: str | None = None,
    ) -> BalanceHistoryResult: ...

    async def spend_credits(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> SpendCreditsResult: ...

    async def reserve_hold(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReserveHoldResult: ...

    async def release_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        reason: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult: ...

    async def commit_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult: ...

    async def heartbeat_hold(
        self,
        *,
        hold_id: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldHeartbeatResult: ...

    async def get_catalog_offers(
        self,
        *,
        user_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[dict[str, Any]]: ...

    async def start_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]: ...

    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]: ...


class LlmClient(Protocol):
    async def generate(
        self,
        *,
        task_type: str,
        instructions: str,
        inputs: list[dict[str, str]] | dict[str, Any],
        expected_output_format: str = "plain_text",
        output_schema: dict[str, Any] | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> dict[str, Any]: ...


class VoiceSpeechClient(Protocol):
    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]: ...
