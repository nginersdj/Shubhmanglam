"""Unit tests for C3.4-fix1: Fix C3 verify gaps.

Covers approved unit cases from docs/build/phases/C3/C3.4-fix1/cases.md:
- C3.4-fix1-01: Confirm with detailed/hurried worry triggers reading directly
- C3.4-fix1-02: Confirm with short non-hurried worry avoids teaser dead end
- C3.4-fix1-03: Polite "bataiye"/"bata do" is not flagged as hurried
- C3.4-fix1-04: True hurry/impatience phrases still trigger hurry & reading
- C3.4-fix1-05: Legacy is_hurried_or_detailed/evaluate_probing_turn unaffected
- C3.4-fix1-06: Fallback from goal_guided responder does not duplicate worry
- C3.4-fix1-07: compute_must_ask_for and compute_missing_slots agree on worry
- C3.4-fix1-08: Editing raw_birthplace clears stale resolved_state
- C3.4-fix1-09: ready_for_confirm with incomplete profile keeps require_cta=True
- C3.4-fix1-10: confirm_birth_details rejects teaser/no-CTA & keeps buttons
- C3.4-fix1-11: gates.consent.prompt copy references buttons cleanly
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
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.copy.catalog import (
    MessageKey,
    render_buttons,
    render_reply,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.goal_guided_flow import (
    compute_missing_slots,
    compute_must_ask_for,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.probing_rules import (
    evaluate_probing_turn,
    is_hurried_or_detailed,
    is_hurried_or_irritated,
)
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
    has_received_free_overview: bool = False,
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
        reply_mode="text",
    )
    state = ConversationState(
        user_id=uid,
        active_flow=active_flow,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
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
    display_name: str | None = "Rohan Sharma",
    birth_date: date | None = date(1995, 4, 12),
    birth_time: time | None = time(19, 30),
    time_accuracy: str = "Exact",
    raw_birthplace: str | None = "Jaipur",
    resolved_city: str | None = "Jaipur",
    resolved_state: str | None = "Rajasthan",
    latitude: float | None = 26.9124,
    longitude: float | None = 75.7873,
    timezone: str | None = "Asia/Kolkata",
    kundli_id: str | None = None,
    chart_media_id: str | None = None,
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
        kundli_id=kundli_id,
        chart_media_id=chart_media_id,
        confirmation_status=confirmation_status.value,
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
        created_at=FIXED_NOW,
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
    config_overrides: dict[str, Any] | None = None,
) -> tuple[
    ProcessTurnUseCase,
    FakeMessagingGatewayClient,
    FakeLlmClient,
    FakeAstrologyClient,
]:
    gw = gateway or FakeMessagingGatewayClient()
    llm_client = llm or FakeLlmClient()
    astro = astrology or FakeAstrologyClient()
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(config_overrides),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astro,
        orders_client=orders or FakeOrdersClient(),
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: FIXED_NOW,
    )
    return uc, gw, llm_client, astro


def _sent_texts(gw: FakeMessagingGatewayClient) -> list[str]:
    return [str(call.text or "") for call in gw.sent_messages]


def _free_reading_calls(llm: FakeLlmClient) -> list[dict[str, Any]]:
    return [c for c in llm.calls if c.get("task_type") == "free_reading"]


def _button_ids(sent_msg: Any) -> list[str]:
    assert sent_msg.interactive is not None
    return [b["id"] for b in sent_msg.interactive["buttons"]]


async def test_c3_4_fix1_01_confirm_with_detailed_worry_triggers_reading_directly() -> (
    None
):
    """Case C3.4-fix1-01 (CHG-003#4, REQ-CONV-034, verify.md MEDIUM)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    detailed_worry = "Meri job 6 mahine se atki hai, kab milegi jaldi batao"
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
        probing_state_json={
            "topic": "career",
            "worry": detailed_worry,
            "user_worry": detailed_worry,
            "probe_count": 0,
        },
    )
    store.users[uid] = user
    store.profiles[profile.profile_id] = profile
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {
            "status": "Success",
            "result_text": (
                "Aapke career mein agle kuch mahino mein badlav ke yog hain."
            ),
        }
    ]
    uc, gw, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm",
        interactive_reply={"id": "birth_confirm", "title": "Confirm"},
    )
    await uc.claim_and_process_next()

    assert len(_free_reading_calls(llm)) == 1
    assert store.states[uid].has_received_free_overview is True
    assert store.states[uid].stage == FlowStage.POST_OVERVIEW
    assert store.profiles[profile.profile_id].confirmation_status == (
        ProfileConfirmStatus.CONFIRMED.value
    )
    all_text = "\n".join(_sent_texts(gw))
    assert "Ab aapki samasya par vichaar shuru karte hain." not in all_text


async def test_c3_4_fix1_02_confirm_with_short_worry_avoids_teaser_dead_end() -> None:
    """Case C3.4-fix1-02 (CHG-003#4, CHG-003#9, REQ-CONV-034, REQ-CONV-036)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
        probing_state_json={
            "topic": "career",
            "worry": "job",
            "user_worry": "job",
            "probe_count": 0,
        },
    )
    store.users[uid] = user
    store.profiles[profile.profile_id] = profile
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    uc, gw, llm, _ = _build_use_case(store)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm",
        interactive_reply={"id": "birth_confirm", "title": "Confirm"},
    )
    await uc.claim_and_process_next()

    assert store.profiles[profile.profile_id].confirmation_status == (
        ProfileConfirmStatus.CONFIRMED.value
    )
    assert store.states[uid].stage in {FlowStage.PROBING, FlowStage.POST_OVERVIEW}
    all_text = "\n".join(_sent_texts(gw))
    assert "Ab aapki samasya par vichaar shuru karte hain." not in all_text
    if not _free_reading_calls(llm):
        lowered = all_text.lower()
        has_cta = any(
            marker in lowered
            for marker in ("bataiye", "bataye", "batayein", "share", "reply", "button")
        )
        assert "?" in all_text or has_cta


@pytest.mark.parametrize(
    "polite_text",
    [
        "Mere career ke baare mein bataiye",
        "Shadi ke baare mein bata do",
        "Kripya job ke baare mein bataiye",
    ],
)
def test_c3_4_fix1_03_polite_bataiye_is_not_hurried(polite_text: str) -> None:
    """Case C3.4-fix1-03 (CHG-003#7, CHG-003#10, REQ-CONV-035)."""
    assert is_hurried_or_irritated(polite_text) is False


@pytest.mark.parametrize(
    "urgent_text",
    [
        "pandit ji jldi btayiye",
        "jaldi batao",
        "time nahi hai",
        "seedha batao",
        "bata bhi do",
    ],
)
async def test_c3_4_fix1_04_true_hurry_still_triggers_reading(
    urgent_text: str,
) -> None:
    """Case C3.4-fix1-04 (CHG-003#7, REQ-CONV-035)."""
    assert is_hurried_or_irritated(urgent_text) is True

    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        kundli_id="knd_c3_4_fix1_04",
        chart_media_id="med_c3_4_fix1_04",
        confirmation_status=ProfileConfirmStatus.CONFIRMED,
    )
    _seed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={
            "probe_count": 0,
            "topic": "career",
            "worry": "career",
            "user_worry": "career",
        },
        profile=profile,
    )
    user_id = next(iter(store.users))
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Career reading ready."}
    ]
    uc, _, _, _ = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=user_id, text=urgent_text)
    await uc.claim_and_process_next()

    assert len(_free_reading_calls(llm)) == 1
    assert store.states[user_id].has_received_free_overview is True


@pytest.mark.parametrize(
    "polite_text",
    [
        "Mere career ke baare mein bataiye",
        "Shadi ke baare mein bata do",
    ],
)
def test_c3_4_fix1_05_legacy_probing_not_affected_by_polite_bataiye(
    polite_text: str,
) -> None:
    """Case C3.4-fix1-05 (CHG-003#10, Stays the same)."""
    assert is_hurried_or_detailed(polite_text) is False

    decision = evaluate_probing_turn(
        {"probe_count": 0, "topic": "", "worry": ""},
        text=polite_text,
        max_free_probes=2,
    )
    assert decision.should_stop is False


async def test_c3_4_fix1_06_fallback_from_goal_guided_does_not_duplicate_worry() -> (
    None
):
    """Case C3.4-fix1-06 (CHG-003#7, CHG-003#8, REQ-CONV-035, REQ-CONV-036)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        kundli_id="knd_c3_4_fix1_06",
        chart_media_id="med_c3_4_fix1_06",
        confirmation_status=ProfileConfirmStatus.CONFIRMED,
    )
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    store.profiles[profile.profile_id] = profile
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
        probing_state_json={"probe_count": 0, "topic": "", "worry": ""},
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    # Force goal_guided_responder to fail and fall back (NodeOutcome.CONTINUE)
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {"status": "Error", "error_code": "LLM_TIMEOUT", "error": "timeout"}
    ]
    uc, _, _, _ = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=uid, text="job ki dikkat hai")
    await uc.claim_and_process_next()

    saved_worry = str(store.states[uid].probing_state_json.get("worry") or "")
    assert "job ki dikkat hai" in saved_worry.lower()
    assert saved_worry.lower().count("job ki dikkat hai") == 1


def test_c3_4_fix1_07_must_ask_for_and_missing_slots_agree_when_worry_empty() -> None:
    """Case C3.4-fix1-07 (CHG-003#8, REQ-CONV-036)."""
    collected = {"topic": "career", "worry": ""}
    missing = compute_missing_slots(
        current_goal="probe_worry",
        collected_slots=collected,
    )
    must_ask = compute_must_ask_for(
        current_goal="probe_worry",
        missing_slots=missing,
        collected_slots=collected,
    )
    assert missing == ("worry",)
    assert must_ask == "worry"


async def test_c3_4_fix1_08_birthplace_edit_clears_stale_resolved_state() -> None:
    """Case C3.4-fix1-08 (CHG-003#3, CHG-003#5, REQ-CONV-034)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        confirmation_status=ProfileConfirmStatus.COLLECTING,
    )
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    store.profiles[profile.profile_id] = profile
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    astro = FakeAstrologyClient()
    astro.location_responses["UnknownVille"] = LocationResolveResult(
        match_type="ambiguous",
        candidates=(
            LocationCandidate(
                city="UnknownVille A",
                district="District A",
                state="State A",
                latitude=20.0,
                longitude=78.0,
                timezone="Asia/Kolkata",
            ),
            LocationCandidate(
                city="UnknownVille B",
                district="District B",
                state="State B",
                latitude=21.0,
                longitude=79.0,
                timezone="Asia/Kolkata",
            ),
        ),
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Kaunsa UnknownVille hai? Kripya state batayein.",
            extracted_slots={"raw_birthplace": "UnknownVille"},
            goal_signal="continue",
        )
    ]
    uc, _, _, _ = _build_use_case(store, llm=llm, astrology=astro)
    _enqueue_turn(store, user_id=uid, text="Place UnknownVille hai")
    await uc.claim_and_process_next()

    updated = store.profiles[profile.profile_id]
    assert updated.raw_birthplace == "UnknownVille"
    assert updated.resolved_city is None
    assert updated.resolved_state is None
    assert updated.latitude is None
    assert updated.longitude is None


async def test_c3_4_fix1_09_ready_for_confirm_without_readback_keeps_require_cta() -> (
    None
):
    """Case C3.4-fix1-09 (CHG-003#9, REQ-CONV-036)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    # display_name is missing so ready_for_guided_readback must be False
    profile = _make_profile(
        uid,
        display_name=None,
        confirmation_status=ProfileConfirmStatus.COLLECTING,
    )
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    store.profiles[profile.profile_id] = profile
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Achha, aapki details save kar li hain.",
            goal_signal="ready_for_confirm",
        )
    ]
    uc, gw, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="ok")
    await uc.claim_and_process_next()

    sent = "\n".join(_sent_texts(gw))
    assert "Achha, aapki details save kar li hain." not in sent
    assert "?" in sent


@pytest.mark.parametrize(
    "bad_reply",
    [
        "Aapki details save ho gayi hain.",
        "Ab hum aapki kundli dekhna shuru karenge.",
        "अब आपकी समस्या पर विचार शुरू करते हैं।",
    ],
)
async def test_c3_4_fix1_10_confirm_birth_details_rejects_dead_end_keeps_buttons(
    bad_reply: str,
) -> None:
    """Case C3.4-fix1-10 (CHG-003#9, REQ-CONV-036)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(
        uid,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=profile.profile_id,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
    )
    store.profiles[profile.profile_id] = profile
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text=bad_reply,
            goal_signal="continue",
        )
    ]
    uc, gw, _, _ = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="kuch sawaal hai")
    await uc.claim_and_process_next()

    assert len(gw.sent_messages) >= 1
    last_msg = gw.sent_messages[-1]
    assert bad_reply not in str(last_msg.text or "")
    assert _button_ids(last_msg) == ["birth_confirm", "birth_fix"]


def test_c3_4_fix1_11_consent_prompt_copy_references_buttons_cleanly() -> None:
    """Case C3.4-fix1-11 (CHG-003#1, REQ-CONV-033)."""
    buttons = render_buttons(MessageKey.GATES_CONSENT_PROMPT, "hinglish")
    assert [b["id"] for b in buttons] == ["consent_accept", "consent_decline"]
    assert all(1 <= len(b["title"]) <= 20 for b in buttons)

    body = render_reply(MessageKey.GATES_CONSENT_PROMPT, "hinglish").text
    assert "Yes, I agree" not in body
    assert "No, I decline" not in body
