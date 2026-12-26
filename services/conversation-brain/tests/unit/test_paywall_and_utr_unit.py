"""Unit tests for Task 3.2c: paywall anti-spam rules & Manual UPI UTR (3.2c#06-#10)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import OrdersPermanentError
from conversation_brain.domain.paywall_rules import evaluate_paywall_pitch
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import EntitlementCheckResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

# 2026-06-15 10:00 IST == 2026-06-15 04:30 UTC
IST_MORNING_UTC = datetime(2026, 6, 15, 4, 30, 0, tzinfo=UTC)


class _PaywallOrdersClient(FakeOrdersClient):
    """FakeOrdersClient extended with catalog, payments/start, and manual-claims."""

    def __init__(self) -> None:
        super().__init__()
        self.catalog_calls: int = 0
        self.start_payment_calls: list[dict[str, Any]] = []
        self.manual_claim_calls: list[dict[str, Any]] = []
        self.manual_claim_error: Exception | None = None
        self.manual_claim_status: str = "Success"
        self.default_offers: list[dict[str, Any]] = [
            {
                "pack_id": "pack_3_questions",
                "title": "3 Questions Pack",
                "amount_minor": 9900,
                "currency": "INR",
            }
        ]
        self.payment_start_result: dict[str, Any] = {
            "order_id": "ord_upi_1",
            "payment_url": "https://pay.example.com/ord_upi_1",
            "mode": "manual_upi",
        }

    async def get_catalog_offers(
        self,
        *,
        user_id: str | None = None,
        trace_id: str | None = None,
    ) -> list[dict[str, Any]]:
        self.catalog_calls += 1
        return list(self.default_offers)

    async def start_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        idempotency_key: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        self.start_payment_calls.append(
            {
                "user_id": user_id,
                "pack_id": pack_id,
                "idempotency_key": idempotency_key,
                "trace_id": trace_id,
            }
        )
        return dict(self.payment_start_result)

    async def submit_manual_claim(
        self,
        *,
        order_id: str,
        user_id: str,
        utr: str,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        self.manual_claim_calls.append(
            {
                "order_id": order_id,
                "user_id": user_id,
                "utr": utr,
                "trace_id": trace_id,
            }
        )
        if self.manual_claim_error is not None:
            raise self.manual_claim_error
        return {"status": self.manual_claim_status, "order_id": order_id}


def _make_process_use_case(
    store: InMemoryBrainStore,
    gateway: FakeMessagingGatewayClient,
    orders: _PaywallOrdersClient,
    *,
    now: datetime = IST_MORNING_UTC,
) -> ProcessTurnUseCase:
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        voice_client=FakeVoiceSpeechClient(),
        llm_client=FakeLlmClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        alert_sink=FakeAlertSink(),
        config_store=config_store,
        clock=lambda: now,
    )


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.POST_OVERVIEW,
    pending_utr_claim: bool = False,
    pending_payment_order_id: str | None = None,
    last_paywall_pitch_at: datetime | None = None,
    paywall_pitches_today: int = 0,
    paywall_pitch_date_ist: date | None = None,
    non_ack_turns_since_pitch: int = 2,
) -> str:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode="text",
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Rohan",
        birth_date=date(1993, 5, 10),
        birth_time=time(10, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=True,
        pending_utr_claim=pending_utr_claim,
        pending_payment_order_id=pending_payment_order_id,
        last_paywall_pitch_at=last_paywall_pitch_at,
        paywall_pitches_today=paywall_pitches_today,
        paywall_pitch_date_ist=paywall_pitch_date_ist,
        non_ack_turns_since_pitch=non_ack_turns_since_pitch,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid


def _enqueue_turn(store: InMemoryBrainStore, uid: str, text: str) -> str:
    tid = generate_id("trn_")
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={
            "turn_id": tid,
            "items": [{"item_index": 0, "original_modality": "text", "text": text}],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )
    return tid


def test_3_2c_06_paywall_daily_cap_6h_gap_and_ist_reset() -> None:
    """Case 3.2c#06: Daily cap 3, 6h min gap, and 00:00 IST date reset."""
    ist_today = date(2026, 6, 15)

    # (a) 0 pitches today -> allowed
    d_a = evaluate_paywall_pitch(
        text="Meri shaadi kab hogi?",
        now=IST_MORNING_UTC,
        paywall_pitches_today=0,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=None,
        non_ack_turns_since_pitch=3,
        paywall_daily_cap=3,
        paywall_min_gap_hours=6,
    )
    assert d_a.allow_pitch is True
    assert d_a.updated_pitches_today == 1

    # (b) <6h since last_paywall_pitch_at -> suppressed
    d_b = evaluate_paywall_pitch(
        text="Mera career kaisa hoga?",
        now=IST_MORNING_UTC,
        paywall_pitches_today=1,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=IST_MORNING_UTC - timedelta(hours=5, minutes=59),
        non_ack_turns_since_pitch=3,
        paywall_daily_cap=3,
        paywall_min_gap_hours=6,
    )
    assert d_b.allow_pitch is False

    # (c) paywall_pitches_today == 3 on same IST day -> suppressed
    d_c = evaluate_paywall_pitch(
        text="Mujhe upay bataiye",
        now=IST_MORNING_UTC,
        paywall_pitches_today=3,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=IST_MORNING_UTC - timedelta(hours=7),
        non_ack_turns_since_pitch=3,
        paywall_daily_cap=3,
        paywall_min_gap_hours=6,
    )
    assert d_c.allow_pitch is False

    # (d) Next IST day after 00:00 IST (18:31 UTC previous day) -> resets & allowed
    next_ist_morning = datetime(
        2026, 6, 15, 18, 31, 0, tzinfo=UTC
    )  # 2026-06-16 00:01 IST
    d_d = evaluate_paywall_pitch(
        text="Mujhe vistar se bataiye",
        now=next_ist_morning,
        paywall_pitches_today=3,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=next_ist_morning - timedelta(hours=7),
        non_ack_turns_since_pitch=3,
        paywall_daily_cap=3,
        paywall_min_gap_hours=6,
    )
    assert d_d.allow_pitch is True
    assert d_d.updated_pitch_date_ist == date(2026, 6, 16)
    assert d_d.updated_pitches_today == 1


def test_3_2c_07_paywall_simple_ack_cadence_and_explicit_bypass() -> None:
    """Case 3.2c#07: Simple acks suppressed; 3rd non-ack allowed; explicit bypass."""
    ist_today = date(2026, 6, 15)
    old_pitch = IST_MORNING_UTC - timedelta(hours=8)

    # (a) Simple acknowledgements do not increment non_ack_turns_since_pitch
    for ack in ("ok", "hmm", "ji"):
        dec = evaluate_paywall_pitch(
            text=ack,
            now=IST_MORNING_UTC,
            paywall_pitches_today=1,
            paywall_pitch_date_ist=ist_today,
            last_paywall_pitch_at=old_pitch,
            non_ack_turns_since_pitch=1,
        )
        assert dec.allow_pitch is False
        assert dec.updated_non_ack_turns == 1

    # (b) 3rd non-ack message allows pitch
    dec_3rd = evaluate_paywall_pitch(
        text="Aur mere business ke baare mein bhi bataiye",
        now=IST_MORNING_UTC,
        paywall_pitches_today=1,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=old_pitch,
        non_ack_turns_since_pitch=2,
    )
    assert dec_3rd.allow_pitch is True
    assert dec_3rd.updated_non_ack_turns == 0

    # (c) Explicit request to pay bypasses anti-spam suppression
    dec_explicit = evaluate_paywall_pitch(
        text="Mujhe payment link bhejo, credits kharidne hain",
        now=IST_MORNING_UTC,
        paywall_pitches_today=3,
        paywall_pitch_date_ist=ist_today,
        last_paywall_pitch_at=IST_MORNING_UTC - timedelta(minutes=10),
        non_ack_turns_since_pitch=0,
    )
    assert dec_explicit.allow_pitch is True


async def test_3_2c_08_insufficient_credits_paywall_pitch_vs_suppressed() -> None:
    """Case 3.2c#08: eligible=False pitches link when allowed, no link suppressed."""
    # (a) Anti-spam allows pitch
    store_a = InMemoryBrainStore()
    uid_a = _seed_user(store_a, paywall_pitches_today=0, non_ack_turns_since_pitch=2)
    gw_a = FakeMessagingGatewayClient()
    orders_a = _PaywallOrdersClient()
    orders_a.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=1,
        available_credits=0,
        held_credits=0,
        shortfall_credits=1,
        resolved_action_type="deep_question",
    )
    _enqueue_turn(store_a, uid_a, "Meri shaadi kab hogi?")
    await _make_process_use_case(store_a, gw_a, orders_a).claim_and_process_next()

    assert orders_a.catalog_calls >= 1
    assert any(
        "https://" in (m.text or "") or m.interactive for m in gw_a.sent_messages
    )

    # (b) Anti-spam suppresses pitch
    store_b = InMemoryBrainStore()
    uid_b = _seed_user(
        store_b,
        paywall_pitches_today=3,
        paywall_pitch_date_ist=date(2026, 6, 15),
        last_paywall_pitch_at=IST_MORNING_UTC - timedelta(hours=1),
        non_ack_turns_since_pitch=0,
    )
    gw_b = FakeMessagingGatewayClient()
    orders_b = _PaywallOrdersClient()
    orders_b.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=1,
        available_credits=0,
        held_credits=0,
        shortfall_credits=1,
        resolved_action_type="deep_question",
    )
    _enqueue_turn(store_b, uid_b, "Mera career kaisa hoga?")
    await _make_process_use_case(store_b, gw_b, orders_b).claim_and_process_next()

    assert orders_b.catalog_calls == 0
    assert orders_b.start_payment_calls == []
    assert all("https://" not in (m.text or "") for m in gw_b.sent_messages)


async def test_3_2c_09_manual_upi_valid_utr_clears_flags() -> None:
    """Case 3.2c#09: Valid 12-char UTR calls manual-claims and clears pending flags."""
    store = InMemoryBrainStore()
    uid = _seed_user(
        store,
        pending_utr_claim=True,
        pending_payment_order_id="ord_manual_1",
    )
    gw = FakeMessagingGatewayClient()
    orders = _PaywallOrdersClient()
    _enqueue_turn(store, uid, "412345678901")

    await _make_process_use_case(store, gw, orders).claim_and_process_next()

    assert len(orders.manual_claim_calls) == 1
    assert orders.manual_claim_calls[0]["order_id"] == "ord_manual_1"
    assert orders.manual_claim_calls[0]["user_id"] == uid
    assert orders.manual_claim_calls[0]["utr"] == "412345678901"
    assert store.states[uid].pending_utr_claim is False
    assert store.states[uid].pending_payment_order_id is None
    assert len(gw.sent_messages) == 1


async def test_3_2c_10_manual_upi_duplicate_invalid_and_cancel() -> None:
    """Case 3.2c#10: Duplicate/Invalid keep flags; cancel clears without API call."""
    # (a) Duplicate Claim / UTR
    store_a = InMemoryBrainStore()
    uid_a = _seed_user(
        store_a,
        pending_utr_claim=True,
        pending_payment_order_id="ord_manual_dup",
    )
    orders_a = _PaywallOrdersClient()
    orders_a.manual_claim_error = OrdersPermanentError(
        "Duplicate Claim / UTR",
        http_status=409,
    )
    gw_a = FakeMessagingGatewayClient()
    _enqueue_turn(store_a, uid_a, "412345678901")
    await _make_process_use_case(store_a, gw_a, orders_a).claim_and_process_next()
    assert store_a.states[uid_a].pending_utr_claim is True
    assert store_a.states[uid_a].pending_payment_order_id == "ord_manual_dup"
    assert len(gw_a.sent_messages) == 1

    # (b) Invalid Input
    store_b = InMemoryBrainStore()
    uid_b = _seed_user(
        store_b,
        pending_utr_claim=True,
        pending_payment_order_id="ord_manual_inv",
    )
    orders_b = _PaywallOrdersClient()
    orders_b.manual_claim_error = OrdersPermanentError(
        "Invalid Input",
        http_status=400,
    )
    gw_b = FakeMessagingGatewayClient()
    _enqueue_turn(store_b, uid_b, "412345678902")
    await _make_process_use_case(store_b, gw_b, orders_b).claim_and_process_next()
    assert store_b.states[uid_b].pending_utr_claim is True
    assert store_b.states[uid_b].pending_payment_order_id == "ord_manual_inv"
    assert len(gw_b.sent_messages) == 1

    # (c) User sends "cancel"
    store_c = InMemoryBrainStore()
    uid_c = _seed_user(
        store_c,
        pending_utr_claim=True,
        pending_payment_order_id="ord_manual_cancel",
    )
    orders_c = _PaywallOrdersClient()
    gw_c = FakeMessagingGatewayClient()
    _enqueue_turn(store_c, uid_c, "cancel")
    await _make_process_use_case(store_c, gw_c, orders_c).claim_and_process_next()
    assert orders_c.manual_claim_calls == []
    assert store_c.states[uid_c].pending_utr_claim is False
    assert store_c.states[uid_c].pending_payment_order_id is None
