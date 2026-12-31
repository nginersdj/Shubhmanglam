"""Deterministic fake clients, alert sink, config repo, and in-memory UoW for tests."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry

from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    ConversationState,
    CrisisCheckInJob,
    DelayedFlowJob,
    HoldSettlementOutboxItem,
    OutboundNotification,
    ShadowTrialLog,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    CrisisJobStatus,
    DelayedJobStatus,
    OutboundNotificationStatus,
    OutboxStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    BalanceHistoryResult,
    BatchDeleteResult,
    ChartImageResult,
    EntitlementCheckResult,
    HoldHeartbeatResult,
    HoldSettlementResult,
    KundliResult,
    LocationCandidate,
    LocationResolveResult,
    MediaInfoResult,
    ReachabilityResult,
    ReserveHoldResult,
    SendMessageResult,
    SpendCreditsResult,
    TransitsResult,
)


@dataclass
class SentMessageCall:
    channel: str
    channel_user_id: str
    message_type: str
    idempotency_key: str
    text: str | None = None
    media_id: str | None = None
    fallback_text: str | None = None
    caption: str | None = None
    interactive: dict[str, Any] | None = None
    turn_id: str | None = None


def _coerce_send_result(
    outcome: SendMessageResult | str,
    counter: int,
) -> SendMessageResult:
    if isinstance(outcome, SendMessageResult):
        return outcome
    return SendMessageResult(
        status=outcome,
        message_id=f"msg_fake_{counter}" if outcome == "Accepted" else None,
    )


class FakeMessagingGatewayClient:
    """Deterministic fake MessagingGatewayClient for unit/contract/integration tests."""

    def __init__(self) -> None:
        self.sent_messages: list[SentMessageCall] = []
        self.typing_calls: list[tuple[str, str]] = []
        self.reachability_calls: list[tuple[str, str]] = []
        self.default_reachability = ReachabilityResult(
            reachable=True,
            reason="Window Open",
        )
        self.reachability_by_user: dict[tuple[str, str], ReachabilityResult] = {}
        self.reachability_errors: dict[tuple[str, str], Exception] = {}
        self.default_send_status: str = "Accepted"
        self.send_outcomes: (
            list[SendMessageResult | str] | dict[str, SendMessageResult | str]
        ) = {}
        self.send_handler: (
            Callable[
                [SentMessageCall],
                SendMessageResult | Awaitable[SendMessageResult] | None,
            ]
            | None
        ) = None
        self._msg_counter: int = 0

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
    ) -> SendMessageResult:
        self._msg_counter += 1
        call = SentMessageCall(
            channel=channel,
            channel_user_id=channel_user_id,
            message_type=message_type,
            idempotency_key=idempotency_key,
            text=text,
            media_id=media_id,
            fallback_text=fallback_text,
            caption=caption,
            interactive=interactive,
            turn_id=turn_id,
        )
        self.sent_messages.append(call)
        if self.send_handler is not None:
            handled = self.send_handler(call)
            if isinstance(handled, Awaitable):
                handled = await handled
            if handled is not None:
                return handled
        if isinstance(self.send_outcomes, dict):
            if idempotency_key in self.send_outcomes:
                return _coerce_send_result(
                    self.send_outcomes[idempotency_key],
                    self._msg_counter,
                )
        elif self.send_outcomes:
            return _coerce_send_result(
                self.send_outcomes.pop(0),
                self._msg_counter,
            )
        return SendMessageResult(
            status=self.default_send_status,
            message_id=f"msg_fake_{self._msg_counter}",
        )

    async def show_typing(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> None:
        self.typing_calls.append((channel, channel_user_id))

    async def check_reachability(
        self,
        *,
        channel: str,
        channel_user_id: str,
    ) -> ReachabilityResult:
        key = (channel, channel_user_id)
        self.reachability_calls.append(key)
        if key in self.reachability_errors:
            raise self.reachability_errors[key]
        return self.reachability_by_user.get(key, self.default_reachability)


@dataclass
class HoldSettlementCall:
    action: str
    hold_id: str
    idempotency_key: str
    reason: str | None = None
    trace_id: str | None = None
    turn_id: str | None = None


class FakeOrdersClient:
    """Deterministic fake OrdersClient for unit and integration tests."""

    def __init__(self) -> None:
        self.calls: list[HoldSettlementCall] = []
        self.entitlement_calls: list[dict[str, Any]] = []
        self.balance_history_calls: list[dict[str, Any]] = []
        self.spend_calls: list[dict[str, Any]] = []
        self.reserve_hold_calls: list[dict[str, Any]] = []
        self.heartbeat_calls: list[dict[str, Any]] = []
        self.errors_by_hold: dict[str, list[Exception | None]] = {}
        self.default_error: Exception | None = None
        self.entitlement_responses: list[EntitlementCheckResult] = []
        self.balance_history_error: Exception | None = None
        self.default_balance_history = BalanceHistoryResult(
            available_credits=0,
            held_credits=0,
            welcome_granted=False,
        )
        self.default_entitlement = EntitlementCheckResult(
            eligible=True,
            credits_required=0,
            available_credits=10,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="initial_overview",
            is_free_allowance=True,
            welcome_just_granted=False,
            profile_already_unlocked=False,
        )
        self.spend_error: Exception | None = None
        self.reserve_hold_error: Exception | None = None
        self.reserve_hold_outcomes: list[ReserveHoldResult | Exception] = []
        self.heartbeat_outcomes: list[HoldHeartbeatResult | Exception] = []
        self.heartbeat_error: Exception | None = None
        self.on_release: Callable[[str], None] | None = None
        self._hold_counter: int = 0

    def set_outcomes(self, hold_id: str, outcomes: list[Exception | None]) -> None:
        self.errors_by_hold[hold_id] = list(outcomes)

    def _next_error(self, hold_id: str) -> Exception | None:
        queue = self.errors_by_hold.get(hold_id)
        if queue:
            return queue.pop(0)
        return self.default_error

    async def check_entitlement(
        self,
        *,
        user_id: str,
        action_type: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> EntitlementCheckResult:
        self.entitlement_calls.append(
            {
                "user_id": user_id,
                "action_type": action_type,
                "profile_id": profile_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.entitlement_responses:
            return self.entitlement_responses.pop(0)
        return self.default_entitlement

    async def get_balance_history(
        self,
        *,
        user_id: str,
        limit: int = 1,
        trace_id: str | None = None,
    ) -> BalanceHistoryResult:
        self.balance_history_calls.append(
            {
                "user_id": user_id,
                "limit": limit,
                "trace_id": trace_id,
            }
        )
        if self.balance_history_error is not None:
            raise self.balance_history_error
        return self.default_balance_history

    async def spend_credits(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> SpendCreditsResult:
        self.spend_calls.append(
            {
                "user_id": user_id,
                "action_type": action_type,
                "idempotency_key": idempotency_key,
                "profile_id": profile_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.spend_error is not None:
            raise self.spend_error
        return SpendCreditsResult(
            status="Success",
            credits_spent=1,
            available_credits=9,
            service_order_id="srv_fake_1",
            ledger_entry_id="led_fake_1",
        )

    async def reserve_hold(
        self,
        *,
        user_id: str,
        action_type: str,
        idempotency_key: str,
        profile_id: str | None = None,
        turn_id: str | None = None,
        trace_id: str | None = None,
    ) -> ReserveHoldResult:
        self.reserve_hold_calls.append(
            {
                "user_id": user_id,
                "action_type": action_type,
                "idempotency_key": idempotency_key,
                "profile_id": profile_id,
                "turn_id": turn_id,
                "trace_id": trace_id,
            }
        )
        if self.reserve_hold_outcomes:
            outcome = self.reserve_hold_outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if self.reserve_hold_error is not None:
            raise self.reserve_hold_error
        self._hold_counter += 1
        return ReserveHoldResult(
            status="Success",
            hold_id=f"hld_fake_{self._hold_counter}",
            credits_held=1,
        )

    async def heartbeat_hold(
        self,
        *,
        hold_id: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldHeartbeatResult:
        self.heartbeat_calls.append(
            {
                "hold_id": hold_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.heartbeat_outcomes:
            outcome = self.heartbeat_outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if self.heartbeat_error is not None:
            raise self.heartbeat_error
        return HoldHeartbeatResult(
            status="Success",
            hold_id=hold_id,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )

    async def release_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        reason: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        if self.on_release is not None:
            self.on_release(hold_id)
        self.calls.append(
            HoldSettlementCall(
                action="release",
                hold_id=hold_id,
                idempotency_key=idempotency_key,
                reason=reason,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        )
        err = self._next_error(hold_id)
        if err is not None:
            raise err
        return HoldSettlementResult(
            status="Success",
            hold_id=hold_id,
            credits_affected=1,
        )

    async def commit_hold(
        self,
        *,
        hold_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> HoldSettlementResult:
        self.calls.append(
            HoldSettlementCall(
                action="commit",
                hold_id=hold_id,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        )
        err = self._next_error(hold_id)
        if err is not None:
            raise err
        return HoldSettlementResult(
            status="Success",
            hold_id=hold_id,
            credits_affected=1,
        )

    async def get_catalog_offers(
        self,
        *,
        user_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[dict[str, Any]]:
        return []

    async def start_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "status": "Success",
            "order_id": "ord_fake_1",
            "payment_url": "https://pay.example.com/ord_fake_1",
        }

    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        return {"status": "Success", "order_id": order_id}


class FakeLlmClient:
    """Deterministic fake LlmClient (configurable to raise or queue responses)."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.calls: list[dict[str, Any]] = []
        self.responses_by_task_type: dict[str, list[dict[str, Any] | Exception]] = {}
        self.response_handler: (
            Callable[
                [dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]] | None
            ]
            | None
        ) = None
        self.delay_sec: float = 0.0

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
    ) -> dict[str, Any]:
        call = {
            "task_type": task_type,
            "instructions": instructions,
            "inputs": inputs,
            "expected_output_format": expected_output_format,
            "output_schema": output_schema,
            "trace_id": trace_id,
            "turn_id": turn_id,
        }
        self.calls.append(call)
        if self.delay_sec > 0:
            await asyncio.sleep(self.delay_sec)
        if self.response_handler is not None:
            handled = self.response_handler(call)
            if isinstance(handled, Awaitable):
                handled = await handled
            if handled is not None:
                return handled
        queue = self.responses_by_task_type.get(task_type)
        if queue:
            nxt = queue.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        if self.fail_with is not None:
            raise self.fail_with
        return {"status": "Success", "text": "Namaste", "result_text": "Namaste"}


class FakeVoiceSpeechClient:
    """Deterministic fake VoiceSpeechClient."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "text": text,
                "language": language,
                "priority": priority,
                "turn_id": turn_id,
                "part_index": part_index,
                "protected_terms": protected_terms,
            }
        )
        return {"status": "Success", "media_id": "med_fake_tts"}


@dataclass
class BatchDeleteCall:
    media_ids: list[str]
    idempotency_key: str
    trace_id: str | None = None


class FakeMediaClient:
    """Deterministic fake MediaClient for unit/contract/integration tests."""

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.batch_delete_calls: list[BatchDeleteCall] = []
        self.info_calls: list[tuple[str, str | None]] = []
        self.media_status_by_id: dict[str, str] = {}
        self.info_error: Exception | None = None

    async def check_media_info(
        self,
        media_id: str,
        *,
        trace_id: str | None = None,
    ) -> MediaInfoResult:
        self.info_calls.append((media_id, trace_id))
        if self.info_error is not None:
            raise self.info_error
        status = self.media_status_by_id.get(media_id, "active")
        return MediaInfoResult(
            media_id=media_id,
            status=status,
            file_type="image/png" if status == "active" else None,
            size_bytes=12345 if status == "active" else None,
        )

    async def batch_delete(
        self,
        media_ids: list[str],
        *,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> BatchDeleteResult:
        self.batch_delete_calls.append(
            BatchDeleteCall(
                media_ids=list(media_ids),
                idempotency_key=idempotency_key,
                trace_id=trace_id,
            )
        )
        if self.fail_with is not None:
            raise self.fail_with
        return BatchDeleteResult(
            deleted_count=len(set(media_ids)),
            results={mid: "deleted" for mid in set(media_ids)},
        )


class FakeAstrologyClient:
    """Deterministic fake AstrologyClient for unit and integration tests."""

    def __init__(self) -> None:
        self.resolve_calls: list[dict[str, Any]] = []
        self.chart_calls: list[dict[str, Any]] = []
        self.get_chart_calls: list[dict[str, Any]] = []
        self.get_transits_calls: list[dict[str, Any]] = []
        self.chart_image_calls: list[dict[str, Any]] = []
        self.get_chart_outcomes: list[KundliResult | Exception] = []
        self.get_transits_outcomes: list[TransitsResult | Exception] = []
        self.get_transits_error: Exception | None = None
        self.location_responses: dict[str, LocationResolveResult | Exception] = {}
        self.default_location = LocationResolveResult(
            match_type="exact",
            resolved=LocationCandidate(
                city="Jaipur",
                district="Jaipur",
                state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                timezone="Asia/Kolkata",
            ),
            candidates=(
                LocationCandidate(
                    city="Jaipur",
                    district="Jaipur",
                    state="Rajasthan",
                    latitude=26.9124,
                    longitude=75.7873,
                    timezone="Asia/Kolkata",
                ),
            ),
        )
        self.chart_error: Exception | None = None
        self.chart_image_error: Exception | None = None
        self.boundary_caution: bool = False
        self._kundli_counter: int = 0
        self._media_counter: int = 0

    async def resolve_location(
        self,
        *,
        query: str,
        state_hint: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> LocationResolveResult:
        self.resolve_calls.append(
            {
                "query": query,
                "state_hint": state_hint,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        key = query.strip().lower()
        outcome = self.location_responses.get(key)
        if outcome is None:
            for resp_key, resp_val in self.location_responses.items():
                if resp_key.strip().lower() == key:
                    outcome = resp_val
                    break
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        return self.default_location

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
    ) -> KundliResult:
        self.chart_calls.append(
            {
                "birth_date": birth_date,
                "birth_time": birth_time,
                "time_accuracy": time_accuracy,
                "latitude": latitude,
                "longitude": longitude,
                "timezone": timezone,
                "ayanamsa": ayanamsa,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.chart_error is not None:
            raise self.chart_error
        self._kundli_counter += 1
        return KundliResult(
            kundli_id=f"knd_fake_{self._kundli_counter}",
            cache_hit=False,
            approximate_time=time_accuracy == "Approximate",
            boundary_caution=self.boundary_caution,
        )

    async def generate_or_get_chart_image(
        self,
        *,
        kundli_id: str,
        display_birth_label: str | None = None,
        force_regenerate: bool = False,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> ChartImageResult:
        self.chart_image_calls.append(
            {
                "kundli_id": kundli_id,
                "display_birth_label": display_birth_label,
                "force_regenerate": force_regenerate,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.chart_image_error is not None:
            raise self.chart_image_error
        self._media_counter += 1
        return ChartImageResult(
            kundli_id=kundli_id,
            media_id=f"med_chart_{self._media_counter}",
            reused=not force_regenerate,
        )

    async def get_chart(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> KundliResult:
        self.get_chart_calls.append(
            {
                "kundli_id": kundli_id,
                "reference_date": reference_date,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.get_chart_outcomes:
            outcome = self.get_chart_outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if self.chart_error is not None:
            raise self.chart_error
        return KundliResult(
            kundli_id=kundli_id,
            cache_hit=True,
            raw_data={
                "kundli_id": kundli_id,
                "lagna": "Mesh",
                "moon_sign": "Vrishabha",
                "active_dasha": "Jupiter-Saturn",
            },
        )

    async def get_transits(
        self,
        *,
        kundli_id: str,
        reference_date: str | None = None,
        include_marriage_windows: bool = True,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> TransitsResult:
        self.get_transits_calls.append(
            {
                "kundli_id": kundli_id,
                "reference_date": reference_date,
                "include_marriage_windows": include_marriage_windows,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        if self.get_transits_outcomes:
            outcome = self.get_transits_outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if self.get_transits_error is not None:
            raise self.get_transits_error
        return TransitsResult(
            kundli_id=kundli_id,
            status="Success",
            raw_data={
                "kundli_id": kundli_id,
                "jupiter_transit": "Taurus",
                "marriage_windows": [] if not include_marriage_windows else ["2027-Q1"],
            },
        )


class FakeAlertSink:
    """Captures emitted AlertPayload instances."""

    def __init__(self) -> None:
        self.emitted: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.emitted.append(alert)


class InMemoryConfigRepository:
    """In-memory ConfigRepository for unit tests."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        now = datetime.now(UTC)
        self._entries: dict[str, ConfigEntry] = {
            k: ConfigEntry(key=k, value=v, updated_at=now, updated_by="system")
            for k, v in (initial or {}).items()
        }

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self._entries:
                self._entries[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self._entries[key] = entry
        return entry


class InMemoryBrainStore:
    """Shared backing store for InMemoryBrainUnitOfWork instances in unit tests."""

    def __init__(self) -> None:
        self.users: dict[str, UserAccount] = {}
        self.profiles: dict[str, BirthProfile] = {}
        self.states: dict[str, ConversationState] = {}
        self.memories: dict[str, UserLongTermMemory] = {}
        self.turn_queue: dict[str, TurnQueueItem] = {}
        self.chat_messages: list[ChatMessage] = []
        self.compacted_summaries: list[CompactedSummary] = []
        self.crisis_jobs: dict[str, CrisisCheckInJob] = {}
        self.delayed_jobs: dict[str, DelayedFlowJob] = {}
        self.hold_settlement_outbox: dict[str, HoldSettlementOutboxItem] = {}
        self.notified_released_holds: set[str] = set()
        self.outbound_notifications: dict[str, OutboundNotification] = {}
        self.processed_events: dict[str, str] = {}
        self.shadow_trial_logs: list[ShadowTrialLog] = []


class _InMemoryUserRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get_by_id(self, user_id: str) -> UserAccount | None:
        return self._store.users.get(user_id)

    async def get_by_channel_user(
        self,
        channel: str,
        channel_user_id: str,
    ) -> UserAccount | None:
        for user in self._store.users.values():
            if user.channel == channel and user.channel_user_id == channel_user_id:
                return user
        return None

    async def create(self, user: UserAccount) -> UserAccount:
        self._store.users[user.user_id] = user
        return user

    async def save(self, user: UserAccount) -> UserAccount:
        self._store.users[user.user_id] = user
        return user

    async def delete(self, user_id: str) -> bool:
        if user_id not in self._store.users:
            return False
        del self._store.users[user_id]
        self._store.states.pop(user_id, None)
        self._store.memories.pop(user_id, None)
        self._store.turn_queue = {
            tid: item
            for tid, item in self._store.turn_queue.items()
            if item.user_id != user_id
        }
        self._store.chat_messages = [
            msg for msg in self._store.chat_messages if msg.user_id != user_id
        ]
        self._store.crisis_jobs = {
            jid: job
            for jid, job in self._store.crisis_jobs.items()
            if job.user_id != user_id
        }
        self._store.delayed_jobs = {
            jid: job
            for jid, job in self._store.delayed_jobs.items()
            if job.user_id != user_id
        }
        return True


class _InMemoryStateRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, user_id: str) -> ConversationState | None:
        return self._store.states.get(user_id)

    async def get_for_update(self, user_id: str) -> ConversationState | None:
        return self._store.states.get(user_id)

    async def create(self, state: ConversationState) -> ConversationState:
        self._store.states[state.user_id] = state
        return state

    async def save(self, state: ConversationState) -> ConversationState:
        self._store.states[state.user_id] = state
        return state


class _InMemoryMemoryRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, user_id: str) -> UserLongTermMemory | None:
        return self._store.memories.get(user_id)

    async def create(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        self._store.memories[memory.user_id] = memory
        return memory

    async def save(self, memory: UserLongTermMemory) -> UserLongTermMemory:
        self._store.memories[memory.user_id] = memory
        return memory


class _InMemoryBirthProfileRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get_by_id(self, profile_id: str) -> BirthProfile | None:
        return self._store.profiles.get(profile_id)

    async def list_for_user(self, user_id: str) -> list[BirthProfile]:
        return [p for p in self._store.profiles.values() if p.user_id == user_id]

    async def get_self_profile(self, user_id: str) -> BirthProfile | None:
        for p in self._store.profiles.values():
            if p.user_id == user_id and p.relationship == "self":
                return p
        return None

    async def create(self, profile: BirthProfile) -> BirthProfile:
        self._store.profiles[profile.profile_id] = profile
        return profile

    async def save(self, profile: BirthProfile) -> BirthProfile:
        self._store.profiles[profile.profile_id] = profile
        return profile


class _InMemoryCompactedSummaryRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, summary: CompactedSummary) -> CompactedSummary:
        self._store.compacted_summaries.append(summary)
        return summary

    async def list_for_user(self, user_id: str) -> list[CompactedSummary]:
        return [s for s in self._store.compacted_summaries if s.user_id == user_id]


class _InMemoryTurnQueueRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def get(self, turn_id: str) -> TurnQueueItem | None:
        return self._store.turn_queue.get(turn_id)

    async def insert_if_absent(self, item: TurnQueueItem) -> bool:
        if item.turn_id in self._store.turn_queue:
            return False
        self._store.turn_queue[item.turn_id] = item
        return True

    async def claim_next_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> TurnQueueItem | None:
        candidates = sorted(
            self._store.turn_queue.values(),
            key=lambda x: x.created_at or now,
        )
        for item in candidates:
            if item.status == TurnStatus.PROCESSING and (
                item.locked_until is None or item.locked_until < now
            ):
                item.attempts += 1
                item.locked_until = now + timedelta(seconds=lease_seconds)
                return item
            if item.status == TurnStatus.QUEUED:
                state = self._store.states.get(item.user_id)
                if (
                    state is not None
                    and state.active_turn_id is not None
                    and state.active_turn_locked_until is not None
                    and state.active_turn_locked_until >= now
                ):
                    continue
                has_live_processing = any(
                    other.user_id == item.user_id
                    and other.status == TurnStatus.PROCESSING
                    and other.locked_until is not None
                    and other.locked_until >= now
                    for other in self._store.turn_queue.values()
                )
                if has_live_processing:
                    continue
                item.status = TurnStatus.PROCESSING
                item.attempts += 1
                item.locked_until = now + timedelta(seconds=lease_seconds)
                return item
        return None

    async def save(self, item: TurnQueueItem) -> TurnQueueItem:
        self._store.turn_queue[item.turn_id] = item
        return item

    async def renew_lease(
        self,
        turn_id: str,
        *,
        locked_until: datetime,
    ) -> None:
        item = self._store.turn_queue.get(turn_id)
        if item is not None:
            item.locked_until = locked_until
            state = self._store.states.get(item.user_id)
            if state is not None and state.active_turn_id == turn_id:
                state.active_turn_locked_until = locked_until

    async def release_lease(self, turn_id: str) -> None:
        item = self._store.turn_queue.get(turn_id)
        if item is None:
            return
        if item.status == TurnStatus.PROCESSING:
            item.status = TurnStatus.QUEUED
            item.locked_until = None
        state = self._store.states.get(item.user_id)
        if state is not None and state.active_turn_id == turn_id:
            state.active_turn_id = None
            state.active_turn_locked_until = None
            state.active_turn_is_paid = False

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self._store.turn_queue.values():
            key = item.status.value
            counts[key] = counts.get(key, 0) + 1
        return counts


class _InMemoryChatMessageRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, message: ChatMessage) -> ChatMessage:
        self._store.chat_messages.append(message)
        return message

    async def get_by_gateway_message_id(
        self,
        gateway_message_id: str,
    ) -> ChatMessage | None:
        for msg in reversed(self._store.chat_messages):
            if msg.gateway_message_id == gateway_message_id:
                return msg
        return None

    async def save(self, message: ChatMessage) -> ChatMessage:
        for idx, existing in enumerate(self._store.chat_messages):
            if existing.id == message.id:
                self._store.chat_messages[idx] = message
                return message
        self._store.chat_messages.append(message)
        return message

    async def list_for_user(self, user_id: str) -> list[ChatMessage]:
        return [m for m in self._store.chat_messages if m.user_id == user_id]

    async def list_uncompacted_for_user(self, user_id: str) -> list[ChatMessage]:
        return [
            m
            for m in self._store.chat_messages
            if m.user_id == user_id and not m.is_compacted
        ]

    async def mark_compacted(self, message_ids: list[str]) -> int:
        id_set = set(message_ids)
        count = 0
        for msg in self._store.chat_messages:
            if msg.id in id_set and not msg.is_compacted:
                msg.is_compacted = True
                count += 1
        return count

    async def list_private_audio_media_ids(self, user_id: str) -> list[str]:
        seen: dict[str, None] = {}
        for msg in self._store.chat_messages:
            if msg.user_id == user_id and msg.audio_media_id is not None:
                seen[msg.audio_media_id] = None
        return list(seen.keys())


class _InMemoryCrisisJobRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        self._store.crisis_jobs[job.job_id] = job
        return job

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[CrisisCheckInJob]:
        claimed: list[CrisisCheckInJob] = []
        for job in self._store.crisis_jobs.values():
            if len(claimed) >= limit:
                break
            if job.status == CrisisJobStatus.PENDING and job.run_at <= now:
                job.status = CrisisJobStatus.PROCESSING
                job.attempts += 1
                job.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(job)
        return claimed

    async def save(self, job: CrisisCheckInJob) -> CrisisCheckInJob:
        self._store.crisis_jobs[job.job_id] = job
        return job

    async def list_for_user(self, user_id: str) -> list[CrisisCheckInJob]:
        return [j for j in self._store.crisis_jobs.values() if j.user_id == user_id]

    async def count_by_status(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for job in self._store.crisis_jobs.values():
            key = job.status.value
            counts[key] = counts.get(key, 0) + 1
        return counts


class _InMemoryDelayedJobRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, job: DelayedFlowJob) -> DelayedFlowJob:
        self._store.delayed_jobs[job.job_id] = job
        return job

    async def claim_due_jobs(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[DelayedFlowJob]:
        claimed: list[DelayedFlowJob] = []
        candidates = sorted(
            self._store.delayed_jobs.values(),
            key=lambda x: x.run_at,
        )
        for job in candidates:
            if len(claimed) >= limit:
                break
            is_pending_due = (
                job.status == DelayedJobStatus.PENDING and job.run_at <= now
            )
            is_stale_processing = job.status == DelayedJobStatus.PROCESSING and (
                job.locked_until is None or job.locked_until < now
            )
            if is_pending_due or is_stale_processing:
                job.status = DelayedJobStatus.PROCESSING
                job.attempts += 1
                job.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(job)
        return claimed

    async def save(self, job: DelayedFlowJob) -> DelayedFlowJob:
        self._store.delayed_jobs[job.job_id] = job
        return job

    async def cancel_pending_for_user(self, user_id: str) -> int:
        count = 0
        for job in self._store.delayed_jobs.values():
            if job.user_id == user_id and job.status == DelayedJobStatus.PENDING:
                job.status = DelayedJobStatus.CANCELLED
                count += 1
        return count

    async def list_for_user(self, user_id: str) -> list[DelayedFlowJob]:
        return [j for j in self._store.delayed_jobs.values() if j.user_id == user_id]


class _InMemoryOutboxRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def enqueue(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        for existing in self._store.hold_settlement_outbox.values():
            if existing.idempotency_key == item.idempotency_key:
                return existing
        self._store.hold_settlement_outbox[item.id] = item
        return item

    async def claim_due_items(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[HoldSettlementOutboxItem]:
        claimed: list[HoldSettlementOutboxItem] = []
        for item in self._store.hold_settlement_outbox.values():
            if len(claimed) >= limit:
                break
            due = item.run_at is None or item.run_at <= now
            unlocked = item.locked_until is None or item.locked_until < now
            if item.status == OutboxStatus.PENDING and due and unlocked:
                item.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(item)
        return claimed

    async def save(
        self,
        item: HoldSettlementOutboxItem,
    ) -> HoldSettlementOutboxItem:
        self._store.hold_settlement_outbox[item.id] = item
        return item

    async def list_all(self) -> list[HoldSettlementOutboxItem]:
        return list(self._store.hold_settlement_outbox.values())


class _InMemoryNotifiedReleasedHoldRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def record(self, hold_id: str) -> None:
        self._store.notified_released_holds.add(hold_id)

    async def exists(self, hold_id: str) -> bool:
        return hold_id in self._store.notified_released_holds


class _InMemoryOutboundNotificationRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def enqueue(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification:
        for existing in self._store.outbound_notifications.values():
            if existing.idempotency_key == notification.idempotency_key:
                return existing
        self._store.outbound_notifications[notification.id] = notification
        return notification

    async def claim_due(
        self,
        *,
        now: datetime,
        lease_seconds: int,
        limit: int = 20,
    ) -> list[OutboundNotification]:
        claimed: list[OutboundNotification] = []
        candidates = sorted(
            self._store.outbound_notifications.values(),
            key=lambda x: x.run_at or now,
        )
        for row in candidates:
            if len(claimed) >= limit:
                break
            due = row.run_at is None or row.run_at <= now
            unlocked = row.locked_until is None or row.locked_until < now
            if row.status == OutboundNotificationStatus.PENDING and due and unlocked:
                row.locked_until = now + timedelta(seconds=lease_seconds)
                claimed.append(row)
        return claimed

    async def save(
        self,
        notification: OutboundNotification,
    ) -> OutboundNotification:
        self._store.outbound_notifications[notification.id] = notification
        return notification

    async def list_all(self) -> list[OutboundNotification]:
        return list(self._store.outbound_notifications.values())


class _InMemoryProcessedEventRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def exists(self, event_id: str) -> bool:
        return event_id in self._store.processed_events

    async def record(self, event_id: str, event_type: str) -> bool:
        if event_id in self._store.processed_events:
            return False
        self._store.processed_events[event_id] = event_type
        return True


class _InMemoryShadowTrialLogRepo:
    def __init__(self, store: InMemoryBrainStore) -> None:
        self._store = store

    async def create(self, entry: ShadowTrialLog) -> ShadowTrialLog:
        self._store.shadow_trial_logs.append(entry)
        return entry

    async def list_for_user(self, user_id: str) -> list[ShadowTrialLog]:
        return [e for e in self._store.shadow_trial_logs if e.user_id == user_id]

    async def count_by_mode(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self._store.shadow_trial_logs:
            counts[entry.trial_mode] = counts.get(entry.trial_mode, 0) + 1
        return counts


class InMemoryBrainUnitOfWork:
    """In-memory BrainUnitOfWork backed by InMemoryBrainStore."""

    def __init__(self, store: InMemoryBrainStore) -> None:
        self.store = store
        self.users = _InMemoryUserRepo(store)
        self.profiles = _InMemoryBirthProfileRepo(store)
        self.states = _InMemoryStateRepo(store)
        self.memories = _InMemoryMemoryRepo(store)
        self.turn_queue = _InMemoryTurnQueueRepo(store)
        self.chat_messages = _InMemoryChatMessageRepo(store)
        self.compacted_summaries = _InMemoryCompactedSummaryRepo(store)
        self.crisis_jobs = _InMemoryCrisisJobRepo(store)
        self.delayed_jobs = _InMemoryDelayedJobRepo(store)
        self.hold_settlement_outbox = _InMemoryOutboxRepo(store)
        self.notified_released_holds = _InMemoryNotifiedReleasedHoldRepo(store)
        self.outbound_notifications = _InMemoryOutboundNotificationRepo(store)
        self.processed_events = _InMemoryProcessedEventRepo(store)
        self.shadow_trial_logs = _InMemoryShadowTrialLogRepo(store)
        self.committed = False
        self.rolled_back = False
        self._snapshot: (
            tuple[
                dict[str, str],
                dict[str, OutboundNotification],
                dict[str, DelayedFlowJob],
                set[str],
            ]
            | None
        ) = None

    async def __aenter__(self) -> InMemoryBrainUnitOfWork:
        self._snapshot = (
            dict(self.store.processed_events),
            dict(self.store.outbound_notifications),
            dict(self.store.delayed_jobs),
            set(self.store.notified_released_holds),
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True
        if self._snapshot is not None:
            pe, obn, djobs, nrh = self._snapshot
            self.store.processed_events.clear()
            self.store.processed_events.update(pe)
            self.store.outbound_notifications.clear()
            self.store.outbound_notifications.update(obn)
            self.store.delayed_jobs.clear()
            self.store.delayed_jobs.update(djobs)
            self.store.notified_released_holds.clear()
            self.store.notified_released_holds.update(nrh)
