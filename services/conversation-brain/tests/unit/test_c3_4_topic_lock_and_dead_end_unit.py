"""Unit tests for C3.4: topic lock, no-repeat memory & dead-end guardrail.

Covers approved cases from docs/build/phases/C3/C3.4/cases.md:
- C3.4-01: TurnBrief includes active_topic, current_step, must_ask_for across goals
- C3.4-02: Progressive collect_birth_details sets must_ask_for = missing_slots[0]
- C3.4-03: Multi-slot extraction stays enabled and advances to PENDING_CONFIRM
- C3.4-04: probe_worry with saved worry/topic sets active_topic & no-repeat memory
- C3.4-05: Prompt template & serialized TurnBrief include topic-lock instructions
- C3.4-06: Teaser-only dead end on input-expecting goals triggers copy/ fallback
- C3.4-07: Plain statement lacking ?/CTA fails guardrail; ?/CTA reply passes
- C3.4-08: post_overview_chat is exempt from dead-end/?/CTA guardrail
- C3.4-09: Guardrail rejection preserves saved slots & logs structured reason
- C3.4-10: Legacy flow & default evaluate_draft() remain unchanged
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import pytest
import structlog.testing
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
from conversation_brain.domain.flows.goal_guided_flow import build_turn_brief
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.persona_guardrails import evaluate_draft
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)
PROMPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "src"
    / "conversation_brain"
    / "domain"
    / "prompts"
    / "templates"
    / "goal_guided_responder.md"
)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.BIRTH_COLLECTION,
    flow_override: str | None = "goal_guided",
    active_flow: str = "goal_guided",
    language: str = "hinglish",
    probing_state_json: dict[str, Any] | None = None,
    has_received_free_overview: bool = False,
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


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str,
) -> TurnQueueItem:
    tid = generate_id("trn_")
    item = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "items": [{"type": "text", "text": text}],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )
    store.turn_queue[tid] = item
    return item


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
            "selected_buttons": selected_buttons or [],
            "goal_signal": goal_signal,
        },
    }


def _build_use_case(
    store: InMemoryBrainStore,
    *,
    llm: FakeLlmClient | None = None,
    gateway: FakeMessagingGatewayClient | None = None,
    astrology: FakeAstrologyClient | None = None,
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
        config_store=_make_config_store(),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astro,
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: FIXED_NOW,
    )
    return uc, gw, llm_client, astro


def _make_profile(
    user_id: str,
    *,
    display_name: str | None = None,
    birth_date: date | None = None,
    birth_time: time | None = None,
    raw_birthplace: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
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
        raw_birthplace=raw_birthplace,
        latitude=latitude,
        longitude=longitude,
        confirmation_status=confirmation_status.value,
        readback_count=readback_count,
    )


def _sent_texts(gw: FakeMessagingGatewayClient) -> list[str]:
    return [str(call.text or "") for call in gw.sent_messages]


def _extract_turn_brief_payload(llm_call: dict[str, Any]) -> dict[str, Any]:
    raw_inputs = llm_call.get("inputs")
    if isinstance(raw_inputs, dict) and "turn_brief" in raw_inputs:
        tb = raw_inputs["turn_brief"]
        if isinstance(tb, str):
            return dict(json.loads(tb))
        if isinstance(tb, dict):
            return dict(tb)
    if isinstance(raw_inputs, list):
        for entry in raw_inputs:
            if not isinstance(entry, dict):
                continue
            content = entry.get("content")
            if isinstance(content, str) and "current_goal" in content:
                try:
                    parsed = json.loads(content)
                    if isinstance(parsed, dict) and "current_goal" in parsed:
                        return parsed
                except json.JSONDecodeError:
                    pass
    for key in ("user_prompt", "prompt"):
        val = llm_call.get(key)
        if isinstance(val, str) and "{" in val:
            start = val.find("{")
            end = val.rfind("}")
            if end > start:
                try:
                    parsed = json.loads(val[start : end + 1])
                    if isinstance(parsed, dict) and "current_goal" in parsed:
                        return parsed
                except json.JSONDecodeError:
                    pass
    return {}


def test_c3_4_01_turn_brief_topic_lock_fields_across_goals() -> None:
    """Case C3.4-01 (CHG-003#8, conversation-brain#35, REQ-CONV-036, D-085)."""
    uid = generate_id("usr_")
    memory = UserLongTermMemory(user_id=uid, facts_json=[])

    # collect_birth_details
    collect_state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    tb_collect = build_turn_brief(
        state=collect_state,
        profile=None,
        memory=memory,
        language="hinglish",
        text="Namaste pandit ji",
    )
    assert tb_collect.current_step == "collect_birth_details"
    assert tb_collect.active_topic == "general"
    assert tb_collect.must_ask_for == "display_name"
    payload_collect = tb_collect.to_payload()
    assert payload_collect["active_topic"] == "general"
    assert payload_collect["current_step"] == "collect_birth_details"
    assert payload_collect["must_ask_for"] == "display_name"

    # confirm_birth_details
    pending_profile = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
        raw_birthplace="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    tb_confirm = build_turn_brief(
        state=collect_state,
        profile=pending_profile,
        memory=memory,
        language="hinglish",
        text="Hmm",
    )
    assert tb_confirm.current_step == "confirm_birth_details"
    assert tb_confirm.must_ask_for == "confirm_birth_details"

    # probe_worry (no saved worry)
    probe_state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.PROBING,
        probing_state_json={},
    )
    tb_probe = build_turn_brief(
        state=probe_state,
        profile=pending_profile,
        memory=memory,
        language="hinglish",
        text="Kya haal hai",
    )
    assert tb_probe.current_step == "probe_worry"
    assert tb_probe.must_ask_for == "worry"
    assert tb_probe.active_topic == "general"

    # post_overview_chat with saved topic, detected topic, and no topic
    post_saved = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        probing_state_json={"topic": "career"},
    )
    tb_post_saved = build_turn_brief(
        state=post_saved,
        profile=pending_profile,
        memory=memory,
        language="hinglish",
        text="Shukriya pandit ji",
    )
    assert tb_post_saved.current_step == "post_overview_chat"
    assert tb_post_saved.active_topic == "career"
    assert tb_post_saved.must_ask_for is None

    post_detected = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        probing_state_json={},
    )
    tb_post_detected = build_turn_brief(
        state=post_detected,
        profile=pending_profile,
        memory=memory,
        language="hinglish",
        text="Meri shaadi kab hogi?",
    )
    assert tb_post_detected.active_topic == "marriage"
    assert tb_post_detected.must_ask_for is None

    tb_post_general = build_turn_brief(
        state=post_detected,
        profile=pending_profile,
        memory=memory,
        language="hinglish",
        text="Shukriya",
    )
    assert tb_post_general.active_topic == "general"
    assert tb_post_general.must_ask_for is None


def test_c3_4_02_progressive_collect_birth_details_must_ask_for() -> None:
    """Case C3.4-02 (CHG-003#8, conversation-brain#35, REQ-CONV-036, D-085)."""
    uid = generate_id("usr_")
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    memory = UserLongTermMemory(user_id=uid, facts_json=[])

    # (a) none collected
    tb_a = build_turn_brief(
        state=state,
        profile=None,
        memory=memory,
        language="hinglish",
        text="Hi",
    )
    assert tb_a.must_ask_for == tb_a.missing_slots[0] == "display_name"

    # (b) display_name collected
    p_b = _make_profile(uid, display_name="Rohan")
    tb_b = build_turn_brief(
        state=state,
        profile=p_b,
        memory=memory,
        language="hinglish",
        text="Mera naam Rohan hai",
    )
    assert tb_b.must_ask_for == tb_b.missing_slots[0] == "birth_date"
    assert tb_b.must_ask_for not in tb_b.collected_slots

    # (c) display_name + birth_date + birth_time collected
    p_c = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
    )
    tb_c = build_turn_brief(
        state=state,
        profile=p_c,
        memory=memory,
        language="hinglish",
        text="12 April 1995 subah 7:30",
    )
    assert tb_c.must_ask_for == tb_c.missing_slots[0] == "birthplace"
    assert tb_c.must_ask_for not in tb_c.collected_slots


async def test_c3_4_03_multi_slot_extraction_remains_enabled() -> None:
    """Case C3.4-03 (CHG-003#8, conversation-brain#35, REQ-CONV-036, D-085)."""
    store = InMemoryBrainStore()
    uid, _user, state = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Dhanyawad Rohan ji, kya aap apni janam details confirm karein?",
            extracted_slots={
                "display_name": "Rohan",
                "birth_date": "1995-04-12",
                "birth_time": "07:30",
                "birthplace": "Jaipur",
                "worry": "career ki chinta",
            },
            goal_signal="ready_for_confirm",
        )
    ]
    astro = FakeAstrologyClient()
    uc, gw, _llm, _astro = _build_use_case(store, llm=llm, astrology=astro)
    _enqueue_turn(
        store,
        user_id=uid,
        text=(
            "Mera naam Rohan hai, janam 12 April 1995 subah 07:30 Jaipur, "
            "career ki chinta hai"
        ),
    )

    await uc.claim_and_process_next()

    assert len(astro.resolve_calls) == 1
    profiles = [p for p in store.profiles.values() if p.user_id == uid]
    assert len(profiles) == 1
    prof = profiles[0]
    assert prof.display_name == "Rohan"
    assert prof.birth_date == date(1995, 4, 12)
    assert prof.birth_time == time(7, 30)
    assert prof.raw_birthplace == "Jaipur"
    assert prof.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value
    assert state.probing_state_json.get("worry") == "career ki chinta"
    assert len(gw.sent_messages) >= 1


def test_c3_4_04_probe_worry_saved_worry_has_no_repeat_memory() -> None:
    """Case C3.4-04 (CHG-003#8, conversation-brain#35, REQ-CONV-036, D-085)."""
    uid = generate_id("usr_")
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.PROBING,
        probing_state_json={"topic": "career", "worry": "job change"},
    )
    profile = _make_profile(
        uid,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
        raw_birthplace="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        confirmation_status=ProfileConfirmStatus.CONFIRMED,
    )
    tb = build_turn_brief(
        state=state,
        profile=profile,
        memory=UserLongTermMemory(user_id=uid, facts_json=[]),
        language="hinglish",
        text="Ab aage kya hoga?",
    )
    assert tb.active_topic == "career"
    assert tb.collected_slots.get("worry") == "job change"
    assert tb.must_ask_for != "worry"
    assert tb.must_ask_for is None


async def test_c3_4_05_prompt_and_turn_brief_payload_include_topic_lock() -> None:
    """Case C3.4-05 (CHG-003#8, REQ-CONV-036, D-085)."""
    prompt_text = PROMPT_PATH.read_text(encoding="utf-8")
    assert "active_topic" in prompt_text
    assert "current_step" in prompt_text
    assert "must_ask_for" in prompt_text
    lowered_prompt = prompt_text.lower()
    assert "re-ask" in lowered_prompt or "never ask again" in lowered_prompt
    assert "topic" in lowered_prompt

    store = InMemoryBrainStore()
    uid, _user, _state = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Namaste ji, kripya apna naam batayein?",
            extracted_slots={},
        )
    ]
    uc, _gw, llm_client, _astro = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="Namaste")

    await uc.claim_and_process_next()

    assert len(llm_client.calls) == 1
    payload = _extract_turn_brief_payload(llm_client.calls[0])
    assert payload.get("active_topic") == "general"
    assert payload.get("current_step") == "collect_birth_details"
    assert payload.get("must_ask_for") == "display_name"


@pytest.mark.parametrize(
    "dead_end_reply",
    [
        "Aaiye charcha shuru karte hain.",
        "Aaiye dekhte hain graho ki sthiti kya kehti hai.",
    ],
)
async def test_c3_4_06_teaser_dead_end_rejected_on_input_expecting_goals(
    dead_end_reply: str,
) -> None:
    """Case C3.4-06 (CHG-003#9, conversation-brain#35, REQ-CONV-036, D-085)."""
    # collect_birth_details
    store_collect = InMemoryBrainStore()
    uid_c, _user_c, _state_c = _seed_user(
        store_collect, stage=FlowStage.BIRTH_COLLECTION
    )
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["live_agent"] = [
        _goal_response(reply_text=dead_end_reply)
    ]
    uc_c, gw_c, _llm_c, _astro_c = _build_use_case(store_collect, llm=llm_c)
    _enqueue_turn(store_collect, user_id=uid_c, text="Namaste")

    await uc_c.claim_and_process_next()

    texts_c = _sent_texts(gw_c)
    assert texts_c
    assert dead_end_reply not in texts_c[-1]
    assert "janam" in texts_c[-1].lower() or "batayein" in texts_c[-1].lower()

    # probe_worry
    store_probe = InMemoryBrainStore()
    uid_p, _user_p, _state_p = _seed_user(
        store_probe,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    confirmed_profile = _make_profile(
        uid_p,
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
        raw_birthplace="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        confirmation_status=ProfileConfirmStatus.CONFIRMED,
    )
    store_probe.profiles[confirmed_profile.profile_id] = confirmed_profile
    _user_p.active_profile_id = confirmed_profile.profile_id
    llm_p = FakeLlmClient()
    llm_p.responses_by_task_type["live_agent"] = [
        _goal_response(reply_text=dead_end_reply)
    ]
    uc_p, gw_p, _llm_p, _astro_p = _build_use_case(store_probe, llm=llm_p)
    _enqueue_turn(store_probe, user_id=uid_p, text="Kuch samajh nahi aa raha")

    await uc_p.claim_and_process_next()

    texts_p = _sent_texts(gw_p)
    assert texts_p
    assert dead_end_reply not in texts_p[-1]
    assert "?" in texts_p[-1] or "batayein" in texts_p[-1].lower()


@pytest.mark.parametrize(
    "good_reply",
    [
        "Dhanyawad ji, aapki janam tithi kya hai?",
        "Dhanyawad ji, apni janam tithi batayein.",
        "Rohan ji, apna janam sthan batao.",
        "Kripya neeche diye button par tap karein.",
        "Sab sahi ho to confirm karein.",
    ],
)
async def test_c3_4_07_plain_statement_rejected_but_question_or_cta_passes(
    good_reply: str,
) -> None:
    """Case C3.4-07 (CHG-003#9, conversation-brain#35, REQ-CONV-036, D-085)."""
    # (a) plain statement lacking ? and CTA is rejected
    store_bad = InMemoryBrainStore()
    uid_b, _user_b, _state_b = _seed_user(store_bad, stage=FlowStage.BIRTH_COLLECTION)
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["live_agent"] = [
        _goal_response(reply_text="Maine aapki baat samajh li.")
    ]
    uc_b, gw_b, _llm_b, _astro_b = _build_use_case(store_bad, llm=llm_b)
    _enqueue_turn(store_bad, user_id=uid_b, text="Namaste")

    await uc_b.claim_and_process_next()

    texts_b = _sent_texts(gw_b)
    assert texts_b
    assert "Maine aapki baat samajh li." not in texts_b[-1]

    # (b) reply with ? or imperative CTA passes verbatim
    store_good = InMemoryBrainStore()
    uid_g, _user_g, _state_g = _seed_user(store_good, stage=FlowStage.BIRTH_COLLECTION)
    llm_g = FakeLlmClient()
    llm_g.responses_by_task_type["live_agent"] = [_goal_response(reply_text=good_reply)]
    uc_g, gw_g, _llm_g, _astro_g = _build_use_case(store_good, llm=llm_g)
    _enqueue_turn(store_good, user_id=uid_g, text="Namaste")

    await uc_g.claim_and_process_next()

    texts_g = _sent_texts(gw_g)
    assert texts_g
    assert texts_g[-1] == good_reply


async def test_c3_4_08_post_overview_chat_exempt_from_dead_end_guardrail() -> None:
    """Case C3.4-08 (CHG-003#9, conversation-brain#35, REQ-CONV-036, D-085)."""
    warm_closing = "Aap bilkul nishchint rahiye, samay ke saath sab achha hoga."
    store = InMemoryBrainStore()
    uid, _user, _state = _seed_user(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        probing_state_json={"topic": "career", "worry": "job stability"},
        profile=_make_profile(
            generate_id("usr_"),
            display_name="Rohan",
            birth_date=date(1995, 4, 12),
            birth_time=time(7, 30),
            raw_birthplace="Jaipur",
            latitude=26.9124,
            longitude=75.7873,
            confirmation_status=ProfileConfirmStatus.CONFIRMED,
        ),
    )
    # align profile owner
    for prof in store.profiles.values():
        prof.user_id = uid
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [_goal_response(reply_text=warm_closing)]
    uc, gw, _llm, _astro = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="Shukriya pandit ji")

    await uc.claim_and_process_next()

    texts = _sent_texts(gw)
    assert texts
    assert texts[-1] == warm_closing


async def test_c3_4_09_guardrail_rejection_preserves_slots_and_logs_reason() -> None:
    """Case C3.4-09 (CHG-003#9, REQ-CONV-036, D-085)."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    profile = _make_profile(uid, display_name="Aarav")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="goal_guided",
        language="hinglish",
        reply_mode="text",
        active_profile_id=profile.profile_id,
    )
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
    )
    store.users[uid] = user
    store.states[uid] = state
    store.profiles[profile.profile_id] = profile
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(reply_text="Aaiye charcha shuru karte hain.")
    ]
    uc, gw, _llm, _astro = _build_use_case(store, llm=llm)
    _enqueue_turn(store, user_id=uid, text="Namaste")

    with structlog.testing.capture_logs() as logs:
        await uc.claim_and_process_next()

    assert store.profiles[profile.profile_id].display_name == "Aarav"
    texts = _sent_texts(gw)
    assert texts
    assert "Aaiye charcha shuru karte hain." not in texts[-1]
    assert any(
        entry.get("event")
        in {
            "goal_guided_fallback",
            "goal_guided_guardrail_rejected",
        }
        or "dead_end" in str(entry)
        or "missing_cta" in str(entry)
        for entry in logs
    )


def test_c3_4_10_default_evaluate_draft_unchanged_without_goal() -> None:
    """Case C3.4-10 (REQ-CONV-036, CHG-003 Stays the same)."""
    result = evaluate_draft("Maine aapki baat samajh li.")
    assert result.passed is True
    assert result.flags == ()
