"""Unit tests for Task 3.2a: Birth collection, disambiguation & profiles."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

import pytest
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
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import AstrologyError, AstrologyLocationError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    LocationCandidate,
    LocationResolveResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_consented_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.BIRTH_COLLECTION,
    active_profile_id: str | None = None,
) -> tuple[str, UserAccount, ConversationState]:
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=active_profile_id,
    )
    state = ConversationState(user_id=uid, stage=stage)
    store.users[uid] = user
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, user, state


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str = "",
    interactive_reply: dict[str, Any] | None = None,
    turn_id: str | None = None,
) -> str:
    tid = turn_id or generate_id("trn_")
    item: dict[str, Any] = {
        "item_type": "interactive" if interactive_reply else "text",
        "text": text,
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"items": [item]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
        created_at=FIXED_NOW,
    )
    return tid


def _make_use_case(
    store: InMemoryBrainStore,
    *,
    gateway: FakeMessagingGatewayClient,
    astrology: FakeAstrologyClient,
    orders: FakeOrdersClient,
    media: FakeMediaClient | None = None,
    llm: FakeLlmClient | None = None,
    alert_sink: FakeAlertSink | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alert_sink or FakeAlertSink(),
        config_store=_make_config_store(config_overrides),
        llm_client=llm or FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astrology,
        orders_client=orders,
        media_client=media or FakeMediaClient(),
        clock=lambda: FIXED_NOW,
    )


@pytest.mark.parametrize(
    ("daypart_word", "expected_time"),
    [
        ("morning", time(9, 0, 0)),
        ("afternoon", time(14, 0, 0)),
        ("evening", time(19, 0, 0)),
        ("night", time(22, 0, 0)),
    ],
)
async def test_3_2a_1a_daypart_uncertainty_defaults(
    daypart_word: str,
    expected_time: time,
) -> None:
    """Case 3.2a#1(a): Daypart-only time maps to configured midpoints + Approximate."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_consented_user(store)
    gateway = FakeMessagingGatewayClient()
    astrology = FakeAstrologyClient()
    orders = FakeOrdersClient()
    uc = _make_use_case(store, gateway=gateway, astrology=astrology, orders=orders)

    _enqueue_turn(
        store,
        user_id=uid,
        text=f"My DOB is 15-08-1992, {daypart_word}, Jaipur",
    )
    await uc.claim_and_process_next()

    profiles = [p for p in store.profiles.values() if p.user_id == uid]
    assert len(profiles) == 1
    assert profiles[0].birth_date == date(1992, 8, 15)
    assert profiles[0].birth_time == expected_time
    assert profiles[0].time_accuracy == "Approximate"


async def test_3_2a_1_unknown_month_year_partial_and_custom_defaults() -> None:
    """Case 3.2a#1(b)-(e): Unknown time, month/year, partial DOB & overrides."""
    # (b) Unknown time -> 12:00:00 Approximate
    store_b = InMemoryBrainStore()
    uid_b, _, _ = _seed_consented_user(store_b)
    uc_b = _make_use_case(
        store_b,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=FakeOrdersClient(),
    )
    _enqueue_turn(store_b, user_id=uid_b, text="10-03-1991, time unknown, Jaipur")
    await uc_b.claim_and_process_next()
    prof_b = next(p for p in store_b.profiles.values() if p.user_id == uid_b)
    assert prof_b.birth_time == time(12, 0, 0)
    assert prof_b.time_accuracy == "Approximate"

    # (c) Month + year only -> day 15, birth_date_is_estimated=True
    store_c = InMemoryBrainStore()
    uid_c, _, _ = _seed_consented_user(store_c)
    uc_c = _make_use_case(
        store_c,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=FakeOrdersClient(),
    )
    _enqueue_turn(store_c, user_id=uid_c, text="Born in March 1990, 10:30 AM, Jaipur")
    await uc_c.claim_and_process_next()
    prof_c = next(p for p in store_c.profiles.values() if p.user_id == uid_c)
    assert prof_c.birth_date == date(1990, 3, 15)
    assert prof_c.birth_date_is_estimated is True

    # (d) Year only -> 07-01, birth_date_is_estimated=True
    store_d = InMemoryBrainStore()
    uid_d, _, _ = _seed_consented_user(store_d)
    uc_d = _make_use_case(
        store_d,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=FakeOrdersClient(),
    )
    _enqueue_turn(store_d, user_id=uid_d, text="Born in 1988, morning, Jaipur")
    await uc_d.claim_and_process_next()
    prof_d = next(p for p in store_d.profiles.values() if p.user_id == uid_d)
    assert prof_d.birth_date == date(1988, 7, 1)
    assert prof_d.birth_date_is_estimated is True

    # (e) Partial DOB stitched across 2 turns (year in turn 1, day+month in turn 2)
    store_e = InMemoryBrainStore()
    uid_e, _, _ = _seed_consented_user(store_e)
    uc_e = _make_use_case(
        store_e,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=FakeOrdersClient(),
    )
    _enqueue_turn(store_e, user_id=uid_e, text="Mera janam 1993 mein hua tha")
    await uc_e.claim_and_process_next()
    prof_e = next(p for p in store_e.profiles.values() if p.user_id == uid_e)
    assert prof_e.partial_dob_json is not None
    assert prof_e.partial_dob_json.get("year") == 1993

    _enqueue_turn(store_e, user_id=uid_e, text="14 November, 08:15 AM, Jaipur")
    await uc_e.claim_and_process_next()
    prof_e = next(p for p in store_e.profiles.values() if p.user_id == uid_e)
    assert prof_e.birth_date == date(1993, 11, 14)
    assert prof_e.birth_date_is_estimated is False

    # Custom service_config.birth_uncertainty_defaults override
    store_custom = InMemoryBrainStore()
    uid_custom, _, _ = _seed_consented_user(store_custom)
    uc_custom = _make_use_case(
        store_custom,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=FakeOrdersClient(),
        config_overrides={
            "birth_uncertainty_defaults": {
                "morning": "08:30:00",
                "afternoon": "13:30:00",
                "evening": "18:30:00",
                "night": "21:30:00",
                "unknown": "11:45:00",
                "month_only_day": 10,
                "year_only_month_day": "06-15",
            }
        },
    )
    _enqueue_turn(
        store_custom,
        user_id=uid_custom,
        text="Born in 1989, morning, Jaipur",
    )
    await uc_custom.claim_and_process_next()
    prof_custom = next(
        p for p in store_custom.profiles.values() if p.user_id == uid_custom
    )
    assert prof_custom.birth_date == date(1989, 6, 15)
    assert prof_custom.birth_time == time(8, 30, 0)
    assert prof_custom.time_accuracy == "Approximate"


async def test_3_2a_2_interactive_birth_form_and_invalid_date_rejection() -> None:
    """Case 3.2a#2: In-chat interactive birth form & invalid date rejection."""
    # (a) WhatsApp in-chat interactive form (flow_response)
    store = InMemoryBrainStore()
    uid, _, _ = _seed_consented_user(store)
    gateway = FakeMessagingGatewayClient()
    astrology = FakeAstrologyClient()
    orders = FakeOrdersClient()
    uc = _make_use_case(store, gateway=gateway, astrology=astrology, orders=orders)

    _enqueue_turn(
        store,
        user_id=uid,
        interactive_reply={
            "reply_type": "flow_response",
            "flow_token": "birth_form_v1",
            "response_json": {
                "name": "Ananya Verma",
                "gender": "female",
                "birth_date": "1994-05-20",
                "birth_time": "14:30",
                "birthplace": "Jaipur",
            },
        },
    )
    await uc.claim_and_process_next()

    prof = next(p for p in store.profiles.values() if p.user_id == uid)
    assert prof.display_name == "Ananya Verma"
    assert prof.gender == "female"
    assert prof.birth_date == date(1994, 5, 20)
    assert prof.birth_time == time(14, 30, 0)
    assert prof.resolved_city == "Jaipur"
    assert prof.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value
    assert len(astrology.resolve_calls) == 1

    # (b) Invalid birth date (< 1900 or future) rejected without external calls
    for bad_date_text in (
        "15-08-1899, 10:00 AM, Jaipur",
        "15-08-2035, 10:00 AM, Jaipur",
    ):
        store_bad = InMemoryBrainStore()
        uid_bad, _, _ = _seed_consented_user(store_bad)
        gw_bad = FakeMessagingGatewayClient()
        astro_bad = FakeAstrologyClient()
        ord_bad = FakeOrdersClient()
        uc_bad = _make_use_case(
            store_bad, gateway=gw_bad, astrology=astro_bad, orders=ord_bad
        )

        _enqueue_turn(store_bad, user_id=uid_bad, text=bad_date_text)
        await uc_bad.claim_and_process_next()

        assert len(astro_bad.chart_calls) == 0
        assert len(ord_bad.spend_calls) == 0
        assert len(ord_bad.reserve_hold_calls) == 0
        assert len(gw_bad.sent_messages) >= 1


async def test_3_2a_3_city_disambiguation_attempts_and_422_handling() -> None:
    """Case 3.2a#3: Ambiguous city pick, max 2 attempts & 422 rejection."""
    cand_mh = LocationCandidate(
        city="Aurangabad",
        district="Aurangabad",
        state="Maharashtra",
        latitude=19.8762,
        longitude=75.3433,
    )
    cand_br = LocationCandidate(
        city="Aurangabad",
        district="Aurangabad",
        state="Bihar",
        latitude=24.7520,
        longitude=84.3742,
    )

    # (a) Ambiguous city -> city_disambiguation -> user picks candidate 2 (Bihar)
    store_a = InMemoryBrainStore()
    uid_a, _, _ = _seed_consented_user(store_a)
    gw_a = FakeMessagingGatewayClient()
    astro_a = FakeAstrologyClient()
    astro_a.location_responses["aurangabad"] = LocationResolveResult(
        match_type="ambiguous",
        resolved=None,
        candidates=(cand_mh, cand_br),
    )
    uc_a = _make_use_case(
        store_a, gateway=gw_a, astrology=astro_a, orders=FakeOrdersClient()
    )

    _enqueue_turn(store_a, user_id=uid_a, text="15-08-1992, 10:00 AM, Aurangabad")
    await uc_a.claim_and_process_next()
    assert store_a.states[uid_a].stage == FlowStage.CITY_DISAMBIGUATION
    assert store_a.states[uid_a].pending_city_candidates_json is not None

    _enqueue_turn(store_a, user_id=uid_a, text="2")
    await uc_a.claim_and_process_next()
    assert store_a.states[uid_a].stage == FlowStage.BIRTH_COLLECTION
    prof_a = next(p for p in store_a.profiles.values() if p.user_id == uid_a)
    assert prof_a.resolved_city == "Aurangabad"
    assert prof_a.resolved_state == "Bihar"

    # (b) 2 failed disambiguation attempts -> auto-selects top candidate (Maharashtra)
    store_b = InMemoryBrainStore()
    uid_b, _, _ = _seed_consented_user(store_b)
    astro_b = FakeAstrologyClient()
    astro_b.location_responses["aurangabad"] = LocationResolveResult(
        match_type="ambiguous",
        resolved=None,
        candidates=(cand_mh, cand_br),
    )
    uc_b = _make_use_case(
        store_b,
        gateway=FakeMessagingGatewayClient(),
        astrology=astro_b,
        orders=FakeOrdersClient(),
    )

    _enqueue_turn(store_b, user_id=uid_b, text="15-08-1992, 10:00 AM, Aurangabad")
    await uc_b.claim_and_process_next()
    _enqueue_turn(store_b, user_id=uid_b, text="pata nahi")
    await uc_b.claim_and_process_next()
    assert store_b.states[uid_b].stage == FlowStage.CITY_DISAMBIGUATION
    _enqueue_turn(store_b, user_id=uid_b, text="still unsure")
    await uc_b.claim_and_process_next()

    assert store_b.states[uid_b].stage == FlowStage.BIRTH_COLLECTION
    prof_b = next(p for p in store_b.profiles.values() if p.user_id == uid_b)
    assert prof_b.resolved_state == "Maharashtra"

    # (c) 422 Needs Location / Boundary Review -> asks for city, 0 credits
    store_c = InMemoryBrainStore()
    uid_c, _, _ = _seed_consented_user(store_c)
    gw_c = FakeMessagingGatewayClient()
    astro_c = FakeAstrologyClient()
    astro_c.location_responses["rajasthan"] = AstrologyLocationError(
        "State only provided",
        code="state_only",
    )
    ord_c = FakeOrdersClient()
    uc_c = _make_use_case(store_c, gateway=gw_c, astrology=astro_c, orders=ord_c)

    _enqueue_turn(store_c, user_id=uid_c, text="15-08-1992, 10:00 AM, Rajasthan")
    await uc_c.claim_and_process_next()

    assert len(astro_c.chart_calls) == 0
    assert len(ord_c.spend_calls) == 0
    assert len(ord_c.reserve_hold_calls) == 0
    assert len(gw_c.sent_messages) >= 1


async def test_3_2a_4_readback_fix_autoconfirm_and_hidden_boundary_caution() -> None:
    """Case 3.2a#4: Read-back Fix, auto-confirm & hidden boundary_caution."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_consented_user(store)
    gw = FakeMessagingGatewayClient()
    astro = FakeAstrologyClient()
    astro.boundary_caution = True
    orders = FakeOrdersClient()
    uc = _make_use_case(store, gateway=gw, astrology=astro, orders=orders)

    # Turn 1: Provide all fields -> read-back 1 (pending_confirm)
    _enqueue_turn(store, user_id=uid, text="15-08-1992, 10:00 AM, Jaipur")
    await uc.claim_and_process_next()
    prof = next(p for p in store.profiles.values() if p.user_id == uid)
    assert prof.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value
    assert prof.readback_count == 1

    # (a) User taps Fix / corrects birth time -> resets read-back and updates birth time
    _enqueue_turn(
        store,
        user_id=uid,
        text="Fix time to 11:15 AM",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "birth_fix",
            "title": "Fix",
        },
    )
    await uc.claim_and_process_next()
    prof = next(p for p in store.profiles.values() if p.user_id == uid)
    assert prof.birth_time == time(11, 15, 0)
    assert prof.readback_count <= 1

    # (b) Read-back 2 without fix -> auto-confirms, creates Kundli & chart
    if prof.readback_count == 0:
        _enqueue_turn(store, user_id=uid, text="11:15 AM")
        await uc.claim_and_process_next()
    _enqueue_turn(store, user_id=uid, text="aage badho")
    await uc.claim_and_process_next()

    prof = next(p for p in store.profiles.values() if p.user_id == uid)
    assert prof.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert prof.kundli_id is not None and prof.kundli_id.startswith("knd_")
    assert prof.chart_media_id is not None and prof.chart_media_id.startswith("med_")
    assert store.states[uid].stage == FlowStage.PROBING
    assert len(astro.chart_calls) == 1
    assert len(astro.chart_image_calls) == 1

    # (c) boundary_caution persisted internally and NEVER mentioned in user-facing text
    assert prof.boundary_caution is True
    all_outbound_text = " ".join((m.text or "").lower() for m in gw.sent_messages)
    assert "boundary" not in all_outbound_text
    assert "cusp" not in all_outbound_text


async def test_3_2a_5_post_confirm_edit_free_paid_confirm_and_cancel() -> None:
    """Case 3.2a#5: Post-confirm edit: 1st free, 2nd paid & cancel."""
    # (a) 1st edit: credits_required=0 -> calls POST /v1/kundlis, 0 spend_credits
    store_a = InMemoryBrainStore()
    uid_a, user_a, _ = _seed_consented_user(store_a, stage=FlowStage.POST_OVERVIEW)
    prof_a = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_a,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_old",
        chart_media_id="med_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_a.profiles[prof_a.profile_id] = prof_a
    user_a.active_profile_id = prof_a.profile_id

    astro_a = FakeAstrologyClient()
    orders_a = FakeOrdersClient()
    orders_a.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=0,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="post_confirm_edit",
        is_free_allowance=True,
    )
    uc_a = _make_use_case(
        store_a,
        gateway=FakeMessagingGatewayClient(),
        astrology=astro_a,
        orders=orders_a,
    )
    _enqueue_turn(store_a, user_id=uid_a, text="Edit my birth time to 11:30 AM")
    await uc_a.claim_and_process_next()

    assert len(astro_a.chart_calls) == 1
    assert len(orders_a.spend_calls) == 0
    assert store_a.profiles[prof_a.profile_id].kundli_id != "knd_old"
    assert store_a.profiles[prof_a.profile_id].birth_time == time(11, 30, 0)

    # (b) 2nd+ edit: precautionary -> Confirm -> kundli BEFORE spend
    store_b = InMemoryBrainStore()
    uid_b, user_b, _ = _seed_consented_user(store_b, stage=FlowStage.POST_OVERVIEW)
    prof_b = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_b,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_b.profiles[prof_b.profile_id] = prof_b
    user_b.active_profile_id = prof_b.profile_id

    call_order: list[str] = []

    class _OrderedAstrology(FakeAstrologyClient):
        async def get_or_create_chart(self, **kwargs: Any) -> Any:
            call_order.append("kundli")
            return await super().get_or_create_chart(**kwargs)

    class _OrderedOrders(FakeOrdersClient):
        async def spend_credits(self, **kwargs: Any) -> Any:
            call_order.append("spend")
            return await super().spend_credits(**kwargs)

    astro_b = _OrderedAstrology()
    orders_b = _OrderedOrders()
    orders_b.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="post_confirm_edit",
        is_free_allowance=False,
    )
    uc_b = _make_use_case(
        store_b,
        gateway=FakeMessagingGatewayClient(),
        astrology=astro_b,
        orders=orders_b,
    )

    _enqueue_turn(store_b, user_id=uid_b, text="Change my birth time to 16:45")
    await uc_b.claim_and_process_next()
    assert store_b.states[uid_b].pending_precautionary_json is not None
    assert len(orders_b.spend_calls) == 0
    assert len(astro_b.chart_calls) == 0

    confirm_tid = _enqueue_turn(
        store_b,
        user_id=uid_b,
        text="Confirm",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "precautionary_confirm",
            "title": "Confirm",
        },
    )
    await uc_b.claim_and_process_next()

    assert call_order == ["kundli", "spend"]
    assert len(orders_b.spend_calls) == 1
    assert orders_b.spend_calls[0]["idempotency_key"] == f"spend:edit:{confirm_tid}"
    assert store_b.profiles[prof_b.profile_id].kundli_id != "knd_old"
    assert store_b.states[uid_b].pending_precautionary_json is None

    # (c) 2nd+ edit cancelled -> clears pending, keeps knd_old, 0 spend
    store_c = InMemoryBrainStore()
    uid_c, user_c, _ = _seed_consented_user(store_c, stage=FlowStage.POST_OVERVIEW)
    prof_c = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_c,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_c.profiles[prof_c.profile_id] = prof_c
    user_c.active_profile_id = prof_c.profile_id
    orders_c = FakeOrdersClient()
    orders_c.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="post_confirm_edit",
    )
    uc_c = _make_use_case(
        store_c,
        gateway=FakeMessagingGatewayClient(),
        astrology=FakeAstrologyClient(),
        orders=orders_c,
    )

    _enqueue_turn(store_c, user_id=uid_c, text="Change my birth time to 17:00")
    await uc_c.claim_and_process_next()
    assert store_c.states[uid_c].pending_precautionary_json is not None

    _enqueue_turn(
        store_c,
        user_id=uid_c,
        text="Cancel",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "precautionary_cancel",
            "title": "Cancel",
        },
    )
    await uc_c.claim_and_process_next()
    assert store_c.states[uid_c].pending_precautionary_json is None
    assert store_c.profiles[prof_c.profile_id].kundli_id == "knd_old"
    assert len(orders_c.spend_calls) == 0


async def test_3_2a_6_paid_edit_astrology_failure_and_insufficient_credits() -> None:
    """Case 3.2a#6: Astrology 503/429 never spends; eligible=False -> paywall."""
    # (a) Astrology fails on confirm -> 0 spend, kundli unchanged, Ops alert
    store_a = InMemoryBrainStore()
    uid_a, user_a, state_a = _seed_consented_user(
        store_a, stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    )
    prof_a = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_a,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_a.profiles[prof_a.profile_id] = prof_a
    user_a.active_profile_id = prof_a.profile_id
    state_a.pending_precautionary_json = {
        "action_type": "post_confirm_edit",
        "credits_required": 1,
        "profile_id": prof_a.profile_id,
        "birth_date": "1992-08-15",
        "birth_time": "16:45:00",
        "time_accuracy": "Exact",
        "latitude": 26.9124,
        "longitude": 75.7873,
        "timezone": "Asia/Kolkata",
    }

    astro_a = FakeAstrologyClient()
    astro_a.chart_error = AstrologyError(
        "All providers failed",
        status_code=503,
        domain_status="All Providers Failed",
    )
    orders_a = FakeOrdersClient()
    gw_a = FakeMessagingGatewayClient()
    alerts_a = FakeAlertSink()
    uc_a = _make_use_case(
        store_a,
        gateway=gw_a,
        astrology=astro_a,
        orders=orders_a,
        alert_sink=alerts_a,
    )

    _enqueue_turn(
        store_a,
        user_id=uid_a,
        text="Confirm",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "precautionary_confirm",
            "title": "Confirm",
        },
    )
    await uc_a.claim_and_process_next()

    assert len(orders_a.spend_calls) == 0
    assert store_a.profiles[prof_a.profile_id].kundli_id == "knd_old"
    assert len(alerts_a.emitted) >= 1
    assert len(gw_a.sent_messages) >= 1

    # (b) check_entitlement returns eligible=False -> paywall, 0 kundli & 0 spend
    store_b = InMemoryBrainStore()
    uid_b, user_b, _ = _seed_consented_user(store_b, stage=FlowStage.POST_OVERVIEW)
    prof_b = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_b,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_b.profiles[prof_b.profile_id] = prof_b
    user_b.active_profile_id = prof_b.profile_id

    astro_b = FakeAstrologyClient()
    orders_b = FakeOrdersClient()
    orders_b.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=1,
        available_credits=0,
        held_credits=0,
        shortfall_credits=1,
        resolved_action_type="post_confirm_edit",
    )
    gw_b = FakeMessagingGatewayClient()
    uc_b = _make_use_case(store_b, gateway=gw_b, astrology=astro_b, orders=orders_b)

    _enqueue_turn(store_b, user_id=uid_b, text="Edit my birth time to 18:00")
    await uc_b.claim_and_process_next()

    assert len(astro_b.chart_calls) == 0
    assert len(orders_b.spend_calls) == 0
    assert len(gw_b.sent_messages) >= 1


async def test_3_2a_7_family_profile_free_creation_and_atomic_unlock_hold() -> None:
    """Case 3.2a#7: Daughter (<12) free profile, unlock hold & deep_question."""
    store = InMemoryBrainStore()
    uid, user, _ = _seed_consented_user(store, stage=FlowStage.POST_OVERVIEW)
    self_prof = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid,
        relationship="self",
        birth_date=date(1990, 4, 10),
        birth_time=time(9, 0, 0),
        resolved_city="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_self",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.profiles[self_prof.profile_id] = self_prof
    user.active_profile_id = self_prof.profile_id

    gw = FakeMessagingGatewayClient()
    astro = FakeAstrologyClient()
    orders = FakeOrdersClient()
    uc = _make_use_case(store, gateway=gw, astrology=astro, orders=orders)

    # (a) Provide daughter's birth details (age 8 -> <12) -> 0 credits charged/held
    _enqueue_turn(
        store,
        user_id=uid,
        text="Meri beti ke baare mein jaanna hai, DOB 10-05-2018, 09:30 AM, Jaipur",
    )
    await uc.claim_and_process_next()

    daughter_profiles = [
        p
        for p in store.profiles.values()
        if p.user_id == uid and p.relationship in ("daughter", "child")
    ]
    assert len(daughter_profiles) == 1
    daughter = daughter_profiles[0]
    assert daughter.is_under_12 is True
    assert store.users[uid].active_profile_id == daughter.profile_id
    assert len(orders.spend_calls) == 0
    assert len(orders.reserve_hold_calls) == 0

    # Confirm daughter profile if pending_confirm
    if daughter.confirmation_status != ProfileConfirmStatus.CONFIRMED.value:
        daughter.confirmation_status = ProfileConfirmStatus.CONFIRMED.value
        daughter.kundli_id = "knd_daughter"
    store.states[uid].stage = FlowStage.POST_OVERVIEW

    # (b) First reading when not unlocked -> precautionary confirm, then atomic hold
    orders.entitlement_responses.append(
        EntitlementCheckResult(
            eligible=True,
            credits_required=2,
            available_credits=5,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="profile_unlock_and_reading",
            profile_already_unlocked=False,
        )
    )
    _enqueue_turn(
        store,
        user_id=uid,
        text="Please give my daughter's education reading now",
    )
    await uc.claim_and_process_next()
    assert store.states[uid].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert len(orders.reserve_hold_calls) == 0

    tid_first_confirm = _enqueue_turn(
        store,
        user_id=uid,
        text="confirm",
    )
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "profile_unlock_and_reading"
    assert orders.reserve_hold_calls[0]["profile_id"] == daughter.profile_id
    assert (
        orders.reserve_hold_calls[0]["idempotency_key"] == f"hold:{tid_first_confirm}"
    )

    # (c) Later reading when already unlocked -> deep_question (no double-unlock)
    orders.entitlement_responses.append(
        EntitlementCheckResult(
            eligible=True,
            credits_required=1,
            available_credits=3,
            held_credits=0,
            shortfall_credits=0,
            resolved_action_type="deep_question",
            profile_already_unlocked=True,
        )
    )
    _enqueue_turn(
        store,
        user_id=uid,
        text="Tell me about my daughter's health this year",
    )
    await uc.claim_and_process_next()
    assert store.states[uid].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert len(orders.reserve_hold_calls) == 1

    tid_second_confirm = _enqueue_turn(
        store,
        user_id=uid,
        text="confirm",
    )
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 2
    assert orders.reserve_hold_calls[1]["action_type"] == "deep_question"
    assert (
        orders.reserve_hold_calls[1]["idempotency_key"] == f"hold:{tid_second_confirm}"
    )
