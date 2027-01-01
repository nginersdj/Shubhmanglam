"""Unit tests for C3.2: goal_guided birth read-back & PENDING_CONFIRM interception.

Covers approved cases from docs/build/phases/C3/C3.2/cases.md:
- C3.2-01: Guided read-back format (hinglish/hindi/english, AM/PM, approx, privacy)
- C3.2-02: Final slot sets PENDING_CONFIRM, readback_count=1, summary + both buttons
- C3.2-03: LLM selected_buttons never drops birth_confirm or birth_fix
- C3.2-04: Incomplete/ungeocoded profile cannot enter PENDING_CONFIRM
- C3.2-05: Confirm button/text intercepted before GoalGuidedNode (0 LLM calls)
- C3.2-06: <18 age guard and astrology-kundli failure during confirm
- C3.2-07: Confirm enters PROBING asking worry only when none saved
- C3.2-08: Fix button/text intercepted before GoalGuidedNode (readback_count=0)
- C3.2-09: Worry in PENDING_CONFIRM persists + 1-line ack + read-back + buttons
- C3.2-10: Worry in PENDING_CONFIRM falls back on LLM error or guardrail rejection
- C3.2-11: Explicit confirm precedence wins when confirm + worry arrive together
- C3.2-12: Legacy flow keeps auto_confirm_readback_count=2 & 24h %H:%M format
"""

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
from conversation_brain.domain.birth_rules import format_readback_summary
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import AstrologyError
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import LocationCandidate, LocationResolveResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _goal_response(
    *,
    reply_text: str,
    extracted_slots: dict[str, Any] | None = None,
    detour_handled: bool = False,
    selected_buttons: list[str] | None = None,
    goal_signal: str = "continue",
) -> dict[str, Any]:
    return {
        "status": "Success",
        "result_json": {
            "reply_text": reply_text,
            "extracted_slots": extracted_slots or {},
            "detour_handled": detour_handled,
            "selected_buttons": list(selected_buttons or []),
            "goal_signal": goal_signal,
        },
    }


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.BIRTH_COLLECTION,
    flow_override: str | None = "goal_guided",
    active_flow: str = "goal_guided",
    language: str = "hinglish",
    reply_mode: str = "text",
    probing_state_json: dict[str, Any] | None = None,
    profile: BirthProfile | None = None,
) -> tuple[str, UserAccount, ConversationState]:
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override=flow_override,
        language=language,
        reply_mode=reply_mode,
    )
    state = ConversationState(
        user_id=uid,
        active_flow=active_flow,
        stage=stage,
        probing_state_json=dict(probing_state_json or {}),
    )
    store.users[uid] = user
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])
    if profile is not None:
        store.profiles[profile.profile_id] = profile
        user.active_profile_id = profile.profile_id
    return uid, user, state


def _make_profile(
    user_id: str,
    *,
    display_name: str | None = "Rohan",
    birth_date: date | None = date(1995, 4, 12),
    birth_time: time | None = time(19, 30),
    time_accuracy: str = "Exact",
    raw_birthplace: str | None = "Jaipur",
    resolved_city: str | None = "Jaipur",
    resolved_state: str | None = "Rajasthan",
    latitude: float | None = 26.9124,
    longitude: float | None = 75.7873,
    timezone: str | None = "Asia/Kolkata",
    boundary_caution: bool = False,
    confirmation_status: ProfileConfirmStatus = ProfileConfirmStatus.COLLECTING,
    readback_count: int = 0,
) -> BirthProfile:
    return BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=user_id,
        relationship="self",
        display_name=display_name,
        birth_date=birth_date,
        birth_time=birth_time,
        time_accuracy=time_accuracy,
        raw_birthplace=raw_birthplace,
        resolved_city=resolved_city,
        resolved_state=resolved_state,
        latitude=latitude,
        longitude=longitude,
        timezone=timezone or "Asia/Kolkata",
        boundary_caution=boundary_caution,
        confirmation_status=confirmation_status,
        readback_count=readback_count,
    )


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str,
    interactive_reply: dict[str, Any] | None = None,
) -> TurnQueueItem:
    tid = generate_id("trn_")
    item_payload: dict[str, Any] = {"type": "text", "text": text}
    if interactive_reply is not None:
        item_payload = {"type": "interactive", "interactive_reply": interactive_reply}
    item = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "items": [item_payload],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )
    store.turn_queue[tid] = item
    return item


def _build_use_case(
    store: InMemoryBrainStore,
    *,
    llm: FakeLlmClient | None = None,
    gateway: FakeMessagingGatewayClient | None = None,
    astrology: FakeAstrologyClient | None = None,
    orders: FakeOrdersClient | None = None,
    alerts: FakeAlertSink | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> tuple[
    ProcessTurnUseCase,
    FakeMessagingGatewayClient,
    FakeLlmClient,
    FakeAstrologyClient,
    FakeAlertSink,
]:
    gw = gateway or FakeMessagingGatewayClient()
    llm_client = llm or FakeLlmClient()
    astro = astrology or FakeAstrologyClient()
    alert_sink = alerts or FakeAlertSink()
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alert_sink,
        config_store=_make_config_store(config_overrides),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astro,
        orders_client=orders or FakeOrdersClient(),
        media_client=FakeMediaClient(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: FIXED_NOW,
    )
    return uc, gw, llm_client, astro, alert_sink


def _live_agent_calls(llm: FakeLlmClient) -> list[dict[str, Any]]:
    return [c for c in llm.calls if c.get("task_type") == "live_agent"]


def _button_ids(sent_msg: Any) -> list[str]:
    assert sent_msg.interactive is not None
    return [b["id"] for b in sent_msg.interactive["buttons"]]


@pytest.mark.parametrize("language", ["hinglish", "hindi", "english"])
@pytest.mark.parametrize(
    ("btime", "expected_ampm", "time_accuracy", "expect_approx"),
    [
        (time(19, 30), "07:30 PM", "Exact", False),
        (time(7, 30), "07:30 AM", "Exact", False),
        (time(19, 30), "07:30 PM", "Approximate", True),
    ],
)
async def test_c3_2_01_readback_format_languages_ampm_approx_and_privacy(
    language: str,
    btime: time,
    expected_ampm: str,
    time_accuracy: str,
    expect_approx: bool,
) -> None:
    """Case C3.2-01 (CHG-003#3, REQ-CONV-034, D-085, conversation-brain.md §6.8)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, language=language)
    profile = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=btime,
        time_accuracy=time_accuracy,
        raw_birthplace=None,
        resolved_city=None,
        resolved_state=None,
        latitude=None,
        longitude=None,
        boundary_caution=True,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Jaipur save kar liya hai, details confirm kar dein?",
            extracted_slots={"birthplace": "Jaipur"},
            goal_signal="ready_for_confirm",
        )
    ]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="Jaipur")

    await uc.claim_and_process_next()

    assert gw.sent_messages
    sent = gw.sent_messages[-1]
    body = sent.text or (sent.interactive or {}).get("body_text", "")
    assert "Rohan" in body
    assert "12/04/1995" in body or ("12" in body and "04" in body and "1995" in body)
    assert expected_ampm in body.upper()
    assert "Jaipur" in body
    if expect_approx:
        lowered = body.lower()
        assert "approx" in lowered or "lagbhag" in lowered or "लगभग" in body
    assert "boundary_caution" not in body.lower()
    assert "boundary" not in body.lower()


async def test_c3_2_02_final_slot_triggers_deterministic_pending_confirm_readback() -> (
    None
):
    """Case C3.2-02 (CHG-003#3, conversation-brain#33, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store)
    profile = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(19, 30),
        raw_birthplace=None,
        resolved_city=None,
        resolved_state=None,
        latitude=None,
        longitude=None,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    astro = FakeAstrologyClient()
    astro.location_responses["Delhi"] = LocationResolveResult(
        match_type="exact",
        resolved=LocationCandidate(
            city="Delhi",
            district="New Delhi",
            state="Delhi",
            latitude=28.6139,
            longitude=77.2090,
            timezone="Asia/Kolkata",
        ),
        candidates=(),
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Dhanyawad Rohan ji! Kya yeh details sahi hain?",
            extracted_slots={"birthplace": "Delhi"},
            goal_signal="ready_for_confirm",
            selected_buttons=[],
        )
    ]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm, astrology=astro)
    _enqueue_turn(store, user_id=uid, text="Delhi")

    await uc.claim_and_process_next()

    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM
    assert saved.readback_count == 1

    sent = gw.sent_messages[-1]
    assert sent.message_type == "interactive"
    body = (sent.interactive or {}).get("body_text", "")
    assert "Rohan" in body
    assert "07:30 PM" in body.upper()
    assert "Delhi" in body
    assert _button_ids(sent) == ["birth_confirm", "birth_fix"]


@pytest.mark.parametrize(
    "selected_buttons",
    [
        [],
        ["birth_confirm"],
        ["disallowed_btn"],
    ],
)
async def test_c3_2_03_llm_selected_buttons_never_drop_readback_button_pair(
    selected_buttons: list[str],
) -> None:
    """Case C3.2-03 (CHG-003#3, conversation-brain#33, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store)
    profile = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(19, 30),
        raw_birthplace=None,
        resolved_city=None,
        resolved_state=None,
        latitude=None,
        longitude=None,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Details note kar li hain, confirm karein?",
            extracted_slots={"birthplace": "Jaipur"},
            goal_signal="ready_for_confirm",
            selected_buttons=selected_buttons,
        )
    ]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="Jaipur")

    await uc.claim_and_process_next()

    sent = gw.sent_messages[-1]
    assert sent.message_type == "interactive"
    ids = _button_ids(sent)
    assert "birth_confirm" in ids
    assert "birth_fix" in ids


@pytest.mark.parametrize("missing", ["birth_time", "coords"])
async def test_c3_2_04_incomplete_or_ungeocoded_profile_cannot_enter_pending_confirm(
    missing: str,
) -> None:
    """Case C3.2-04 (CHG-003#3, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store)
    profile = _make_profile(
        uid,
        birth_time=None if missing == "birth_time" else time(19, 30),
        latitude=None if missing == "coords" else 26.9124,
        longitude=None if missing == "coords" else 75.7873,
        resolved_city=None if missing == "coords" else "Jaipur",
        raw_birthplace=None if missing == "coords" else "Jaipur",
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Kripya baki jankari batayein?",
            extracted_slots={},
            goal_signal="ready_for_confirm",
        )
    ]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="thodi der mein batata hoon")

    await uc.claim_and_process_next()

    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status != ProfileConfirmStatus.PENDING_CONFIRM
    assert saved.readback_count == 0
    if gw.sent_messages and gw.sent_messages[-1].interactive:
        ids = _button_ids(gw.sent_messages[-1])
        assert "birth_confirm" not in ids
        assert "birth_fix" not in ids


@pytest.mark.parametrize(
    ("text", "interactive_reply"),
    [
        ("", {"id": "birth_confirm", "title": "Confirm"}),
        ("Confirm", None),
        ("Haan", None),
        ("Ji theek hai", None),
    ],
)
async def test_c3_2_05_pending_confirm_confirm_intercepted_same_turn(
    text: str,
    interactive_reply: dict[str, Any] | None,
) -> None:
    """Case C3.2-05 (CHG-003#4, conversation-brain#33, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, state = _seed_user(store)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    astro = FakeAstrologyClient()
    uc, gw, _, _, _ = _build_use_case(store, llm=llm, astrology=astro)
    _enqueue_turn(
        store,
        user_id=uid,
        text=text,
        interactive_reply=interactive_reply,
    )

    await uc.claim_and_process_next()

    assert len(_live_agent_calls(llm)) == 0
    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.CONFIRMED
    assert state.stage == FlowStage.PROBING
    assert astro.chart_calls
    assert saved.kundli_id is not None

    # Must NOT repeat the birth read-back with confirm/fix buttons.
    for msg in gw.sent_messages:
        if msg.interactive:
            assert "birth_confirm" not in _button_ids(msg)
        assert "07:30 PM" not in (msg.text or "").upper()


async def test_c3_2_06_pending_confirm_underage_guard_and_kundli_failure() -> None:
    """Case C3.2-06 (CHG-003#4, D-019, conversation-brain.md §6.8)."""
    # (a) Self DOB < 18 -> blocked with polite refusal, 0 Kundli calls
    store_a = InMemoryBrainStore()
    uid_a, user_a, _ = _seed_user(store_a)
    profile_a = _make_profile(
        uid_a,
        birth_date=date(2012, 1, 1),
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store_a.profiles[profile_a.profile_id] = profile_a
    user_a.active_profile_id = profile_a.profile_id
    astro_a = FakeAstrologyClient()
    llm_a = FakeLlmClient()
    uc_a, gw_a, _, _, _ = _build_use_case(store_a, llm=llm_a, astrology=astro_a)
    _enqueue_turn(
        store_a,
        user_id=uid_a,
        text="",
        interactive_reply={"id": "birth_confirm", "title": "Confirm"},
    )

    await uc_a.claim_and_process_next()

    assert user_a.is_underage_blocked is True
    assert store_a.profiles[profile_a.profile_id].confirmation_status != (
        ProfileConfirmStatus.CONFIRMED
    )
    assert len(astro_a.chart_calls) == 0
    assert gw_a.sent_messages

    # (b) astrology-kundli error during confirm -> graceful fallback
    store_b = InMemoryBrainStore()
    uid_b, user_b, _ = _seed_user(store_b)
    profile_b = _make_profile(
        uid_b,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store_b.profiles[profile_b.profile_id] = profile_b
    user_b.active_profile_id = profile_b.profile_id

    class _FailingKundliAstrology(FakeAstrologyClient):
        async def get_or_create_chart(self, **kwargs: Any) -> Any:
            raise AstrologyError("astrology-kundli unavailable")

    uc_b, gw_b, _, _, _ = _build_use_case(
        store_b,
        llm=FakeLlmClient(),
        astrology=_FailingKundliAstrology(),
    )
    _enqueue_turn(
        store_b,
        user_id=uid_b,
        text="",
        interactive_reply={"id": "birth_confirm", "title": "Confirm"},
    )

    await uc_b.claim_and_process_next()

    assert gw_b.sent_messages
    assert store_b.profiles[profile_b.profile_id].kundli_id is None


@pytest.mark.parametrize("has_saved_worry", [False, True])
async def test_c3_2_07_pending_confirm_probing_asks_worry_only_when_missing(
    has_saved_worry: bool,
) -> None:
    """Case C3.2-07 (CHG-003#4, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    probing = {"worry": "career", "topic": "career"} if has_saved_worry else {}
    uid, _, state = _seed_user(store, probing_state_json=probing)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    uc, gw, _, _, _ = _build_use_case(store, llm=FakeLlmClient())
    _enqueue_turn(
        store,
        user_id=uid,
        text="",
        interactive_reply={"id": "birth_confirm", "title": "Confirm"},
    )

    await uc.claim_and_process_next()

    assert state.stage == FlowStage.PROBING
    assert gw.sent_messages
    reply = gw.sent_messages[-1].text or (
        (gw.sent_messages[-1].interactive or {}).get("body_text", "")
    )
    if not has_saved_worry:
        assert "?" in reply
    else:
        lowered = reply.lower()
        assert "kis vishay" not in lowered
        assert "kya chinta hai" not in lowered
        assert "what would you like to ask" not in lowered


@pytest.mark.parametrize(
    ("text", "interactive_reply"),
    [
        ("", {"id": "birth_fix", "title": "Fix"}),
        ("fix", None),
        ("time galat hai", None),
    ],
)
async def test_c3_2_08_pending_confirm_fix_intercepted_resets_to_collecting(
    text: str,
    interactive_reply: dict[str, Any] | None,
) -> None:
    """Case C3.2-08 (CHG-003#5, conversation-brain#33, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(
        store,
        user_id=uid,
        text=text,
        interactive_reply=interactive_reply,
    )

    await uc.claim_and_process_next()

    assert len(_live_agent_calls(llm)) == 0
    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.COLLECTING
    assert saved.readback_count == 0
    assert gw.sent_messages
    reply = gw.sent_messages[-1].text or ""
    assert "?" in reply


async def test_c3_2_09_pending_confirm_worry_persists_with_readback_buttons() -> None:
    """Case C3.2-09 (CHG-003#6, conversation-brain#33, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, state = _seed_user(store)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text=(
                "Job ki chinta samajh sakta hoon, bas ek baar details confirm kar dein?"
            ),
            extracted_slots={"worry": "job ki problem"},
            detour_handled=True,
            goal_signal="continue",
        )
    ]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Meri job ki problem chal rahi hai",
    )

    await uc.claim_and_process_next()

    assert len(_live_agent_calls(llm)) == 1
    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM
    assert state.probing_state_json.get("worry") or state.probing_state_json.get(
        "topic"
    )

    sent = gw.sent_messages[-1]
    assert sent.message_type == "interactive"
    body = (sent.interactive or {}).get("body_text", "")
    assert "Job ki chinta" in body
    assert "Rohan" in body
    assert "07:30 PM" in body.upper()
    assert "Jaipur" in body
    assert _button_ids(sent) == ["birth_confirm", "birth_fix"]


@pytest.mark.parametrize(
    "llm_outcome",
    [
        RuntimeError("llm timeout"),
        _goal_response(
            reply_text="100% guarantee aapko job milegi!",
            extracted_slots={"worry": "job ki problem"},
            detour_handled=True,
            goal_signal="continue",
        ),
    ],
)
async def test_c3_2_10_pending_confirm_worry_fallback_on_llm_error_or_guardrail(
    llm_outcome: Any,
) -> None:
    """Case C3.2-10 (CHG-003#6, REQ-CONV-034, D-085)."""
    store = InMemoryBrainStore()
    uid, _, state = _seed_user(store)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [llm_outcome]
    uc, gw, _, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Meri job ki problem chal rahi hai",
    )

    await uc.claim_and_process_next()

    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM
    assert state.probing_state_json.get("worry") or state.probing_state_json.get(
        "topic"
    )

    sent = gw.sent_messages[-1]
    assert sent.message_type == "interactive"
    body = (sent.interactive or {}).get("body_text", "")
    assert "100% guarantee" not in body.lower()
    assert "Rohan" in body
    assert "07:30 PM" in body.upper()
    assert "Jaipur" in body
    assert _button_ids(sent) == ["birth_confirm", "birth_fix"]


async def test_c3_2_11_pending_confirm_explicit_confirm_wins_over_worry() -> None:
    """Case C3.2-11 (CHG-003#6, conversation-brain.md §6.8)."""
    store = InMemoryBrainStore()
    uid, _, state = _seed_user(store)
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    llm = FakeLlmClient()
    astro = FakeAstrologyClient()
    uc, gw, _, _, _ = _build_use_case(store, llm=llm, astrology=astro)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm, aur meri job ki chinta hai",
    )

    await uc.claim_and_process_next()

    assert len(_live_agent_calls(llm)) == 0
    saved = store.profiles[profile.profile_id]
    assert saved.confirmation_status == ProfileConfirmStatus.CONFIRMED
    assert state.stage == FlowStage.PROBING
    assert astro.chart_calls
    for msg in gw.sent_messages:
        if msg.interactive:
            assert "birth_confirm" not in _button_ids(msg)


async def test_c3_2_12_legacy_flow_keeps_two_readback_autoconfirm_and_24h_format() -> (
    None
):
    """Case C3.2-12 (CHG-003#10, REQ-CONV-034, CHG-003 Stays the same)."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, flow_override=None, active_flow="legacy")
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=0,
    )
    store.profiles[profile.profile_id] = profile
    store.users[uid].active_profile_id = profile.profile_id

    # Legacy read-back format stays 24h %H:%M without AM/PM.
    legacy_summary = format_readback_summary(profile)
    assert "19:30" in legacy_summary
    assert "PM" not in legacy_summary.upper()

    uc, _, _, _, _ = _build_use_case(store, llm=FakeLlmClient())

    # Turn 1 non-confirm text: stays PENDING_CONFIRM with readback_count == 1
    _enqueue_turn(store, user_id=uid, text="theek lag raha hai shayad")
    await uc.claim_and_process_next()
    assert (
        store.profiles[profile.profile_id].confirmation_status
        == ProfileConfirmStatus.PENDING_CONFIRM
    )
    assert store.profiles[profile.profile_id].readback_count == 1

    # Turn 2 non-confirm text: auto-confirms at readback_count >= 2
    _enqueue_turn(store, user_id=uid, text="haan okay")
    await uc.claim_and_process_next()
    assert (
        store.profiles[profile.profile_id].confirmation_status
        == ProfileConfirmStatus.CONFIRMED
    )
