"""Unit tests for C2.3b: Opt-in Goal-Guided Responder (`goal_guided`).

Covers approved cases:
- C2.3b#1: Flow resolution precedence & default legacy
- C2.3b#4: TurnBrief assembly across conversational goals (0 extra LLM calls)
- C2.3b#5: Multi-slot extraction in a single turn
- C2.3b#6: Natural detour handling preserving goal & collected slots
- C2.3b#7: Deterministic hard gates (0 goal_guided LLM calls)
- C2.3b#8: Deterministic side-flows (0 goal_guided LLM calls)
- C2.3b#9: <18 self underage block & <12 child-safe restriction
- C2.3b#10: Out-of-lock city resolution (unambiguous vs ambiguous)
- C2.3b#11: Anti-hallucination slot check & fallback
- C2.3b#12: evaluate_draft failure / disallowed selected_buttons fallback
- C2.3b#13: LLM error, malformed JSON & escalate_deterministic fallback
- C2.3b#14: Skip post-commit shadow overlay on goal_guided turns
- C2.3b#15: Existing legacy, conv_v2 & agent_trial flows unchanged
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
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
from conversation_brain.domain.config_rules import (
    VALID_FLOWS,
    validate_admin_config_patch,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    CompactedSummary,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.priority_gates import resolve_effective_flow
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


class _SpyLockState:
    def __init__(self) -> None:
        self.in_lock = False
        self.violations: list[str] = []

    def assert_not_locked(self, op_name: str) -> None:
        if self.in_lock:
            self.violations.append(f"{op_name} executed while FOR UPDATE lock held")


class _SpyUoW(InMemoryBrainUnitOfWork):
    def __init__(self, store: InMemoryBrainStore, spy: _SpyLockState) -> None:
        super().__init__(store)
        self._spy = spy
        orig_get_for_update = self.states.get_for_update

        async def _tracked_get_for_update(user_id: str) -> Any:
            self._spy.in_lock = True
            return await orig_get_for_update(user_id)

        self.states.get_for_update = _tracked_get_for_update  # type: ignore[method-assign]

    async def commit(self) -> None:
        await super().commit()
        self._spy.in_lock = False

    async def rollback(self) -> None:
        await super().rollback()
        self._spy.in_lock = False


class _LockTrackingAstrologyClient(FakeAstrologyClient):
    def __init__(self, spy: _SpyLockState) -> None:
        super().__init__()
        self._spy = spy

    async def resolve_location(
        self,
        *,
        query: str,
        state_hint: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> LocationResolveResult:
        self._spy.assert_not_locked("astrology.resolve_location")
        return await super().resolve_location(
            query=query,
            state_hint=state_hint,
            trace_id=trace_id,
            turn_id=turn_id,
        )


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.BIRTH_COLLECTION,
    consent_status: ConsentStatus = ConsentStatus.ACCEPTED,
    flow_override: str | None = "goal_guided",
    active_flow: str = "goal_guided",
    tester_group: str | None = None,
    language: str = "hinglish",
    reply_mode: str = "text",
    has_received_free_overview: bool = False,
    current_mood: str | None = None,
    memory_facts: list[str] | None = None,
    pending_payment_order_id: str | None = None,
    pending_utr_claim: bool = False,
    pending_precautionary_json: dict[str, Any] | None = None,
    probing_state_json: dict[str, Any] | None = None,
    profile: BirthProfile | None = None,
) -> tuple[str, UserAccount, ConversationState]:
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=consent_status,
        flow_override=flow_override,
        tester_group=tester_group,
        language=language,
        reply_mode=reply_mode,
    )
    state = ConversationState(
        user_id=uid,
        active_flow=active_flow,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        pending_payment_order_id=pending_payment_order_id,
        pending_utr_claim=pending_utr_claim,
        pending_precautionary_json=pending_precautionary_json,
        probing_state_json=dict(probing_state_json or {}),
    )
    facts = list(memory_facts or [])
    memory = UserLongTermMemory(
        user_id=uid, facts_json=facts, current_mood=current_mood
    )
    store.users[uid] = user
    store.states[uid] = state
    store.memories[uid] = memory
    if profile is not None:
        store.profiles[profile.profile_id] = profile
        user.active_profile_id = profile.profile_id
    return uid, user, state


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str,
    turn_id: str | None = None,
    interactive_reply: dict[str, Any] | None = None,
) -> TurnQueueItem:
    tid = turn_id or generate_id("trn_")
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
    uow_factory: Any = None,
    now: datetime | None = None,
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
    clock_now = now or FIXED_NOW
    uc = ProcessTurnUseCase(
        uow_factory=uow_factory or (lambda: InMemoryBrainUnitOfWork(store)),
        gateway_client=gw,
        alert_sink=alert_sink,
        config_store=_make_config_store(config_overrides),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astro,
        orders_client=orders or FakeOrdersClient(),
        media_client=FakeMediaClient(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: clock_now,
    )
    return uc, gw, llm_client, astro, alert_sink


def _extract_turn_brief(llm_call: dict[str, Any]) -> dict[str, Any]:
    inputs = llm_call["inputs"]
    if isinstance(inputs, dict):
        return inputs
    if isinstance(inputs, list):
        for msg in inputs:
            if isinstance(msg, dict) and msg.get("role") == "system":
                try:
                    parsed = json.loads(msg.get("content", ""))
                except (TypeError, ValueError):
                    continue
                if isinstance(parsed, dict) and "current_goal" in parsed:
                    return parsed
        for msg in inputs:
            if isinstance(msg, dict):
                try:
                    parsed = json.loads(msg.get("content", ""))
                except (TypeError, ValueError):
                    continue
                if isinstance(parsed, dict) and "current_goal" in parsed:
                    return parsed
    raise AssertionError(f"Could not find TurnBrief JSON in LLM inputs: {inputs!r}")


def _goal_response(
    *,
    reply_text: str = "Namaste, main aapki madad karta hoon.",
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


def test_c2_3b_01_flow_resolution_precedence_and_default_legacy() -> None:
    """Case C2.3b#1: Default stays legacy; precedence user > tester_group > default."""
    assert DEFAULT_RUNTIME_CONFIG["default_flow"] == "legacy"
    assert "goal_guided" in VALID_FLOWS
    validate_admin_config_patch({"default_flow": "goal_guided"}, DEFAULT_RUNTIME_CONFIG)
    validate_admin_config_patch(
        {"tester_flow_overrides": {"pilot": "goal_guided"}},
        DEFAULT_RUNTIME_CONFIG,
    )

    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group=None,
            tester_flow_overrides={"pilot": "goal_guided"},
            default_flow="legacy",
        )
        == "legacy"
    )
    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group="pilot",
            tester_flow_overrides={"pilot": "goal_guided"},
            default_flow="legacy",
        )
        == "goal_guided"
    )
    assert (
        resolve_effective_flow(
            user_flow_override="goal_guided",
            tester_group="pilot",
            tester_flow_overrides={"pilot": "conv_v2"},
            default_flow="legacy",
        )
        == "goal_guided"
    )
    assert (
        resolve_effective_flow(
            user_flow_override="legacy",
            tester_group="pilot",
            tester_flow_overrides={"pilot": "goal_guided"},
            default_flow="goal_guided",
        )
        == "legacy"
    )


async def test_c2_3b_04_turn_brief_assembled_across_goals_without_extra_llm_call() -> (
    None
):
    """Case C2.3b#4: TurnBrief fields & 0 extra LLM calls for mood."""
    scenarios: list[tuple[FlowStage, ProfileConfirmStatus | None, bool, str]] = [
        (
            FlowStage.BIRTH_COLLECTION,
            ProfileConfirmStatus.COLLECTING,
            False,
            "collect_birth_details",
        ),
        (
            FlowStage.BIRTH_COLLECTION,
            ProfileConfirmStatus.PENDING_CONFIRM,
            False,
            "confirm_birth_details",
        ),
        (FlowStage.PROBING, ProfileConfirmStatus.CONFIRMED, False, "probe_worry"),
        (
            FlowStage.POST_OVERVIEW,
            ProfileConfirmStatus.CONFIRMED,
            True,
            "post_overview_chat",
        ),
    ]

    for stage, confirm_status, has_overview, expected_goal in scenarios:
        store = InMemoryBrainStore()
        profile = BirthProfile(
            profile_id=generate_id("prf_"),
            user_id="placeholder",
            display_name="Aarav",
            confirmation_status=(
                confirm_status or ProfileConfirmStatus.COLLECTING
            ).value,
            birth_date=date(1995, 4, 12)
            if confirm_status != ProfileConfirmStatus.COLLECTING
            else None,
            birth_time=time(10, 30)
            if confirm_status != ProfileConfirmStatus.COLLECTING
            else None,
            raw_birthplace="Jaipur"
            if confirm_status != ProfileConfirmStatus.COLLECTING
            else None,
        )
        uid, _user, _state = _seed_user(
            store,
            stage=stage,
            language="hinglish",
            has_received_free_overview=has_overview,
            current_mood="anxious",
            memory_facts=["career_focus: promotion"],
            profile=profile,
        )
        profile.user_id = uid
        store.compacted_summaries.append(
            CompactedSummary(
                id=generate_id("csum_"),
                user_id=uid,
                summary_text="User earlier asked about job change.",
                compacted_through_message_id=generate_id("msg_"),
                token_estimate=12,
            )
        )
        store.chat_messages.append(
            ChatMessage(
                id=generate_id("msg_"),
                user_id=uid,
                direction="inbound",
                original_modality="text",
                content_text="Thoda tension ho raha hai",
            )
        )
        _enqueue_turn(store, user_id=uid, text="Thoda tension ho raha hai")
        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [
            _goal_response(reply_text="Chinta mat kijiye, main hoon na.")
        ]
        uc, _gw, llm_client, _astro, _alerts = _build_use_case(store, llm=llm)
        await uc.claim_and_process_next()

        assert len(llm_client.calls) == 1, (
            f"Expected 1 LLM call for {expected_goal}, got {llm_client.calls}"
        )
        call = llm_client.calls[0]
        assert call["task_type"] == "live_agent"
        brief = _extract_turn_brief(call)
        assert brief["current_goal"] == expected_goal
        assert "collected_slots" in brief
        assert "missing_slots" in brief
        assert brief["mood"] == "anxious"
        assert brief["language"] == "hinglish"
        assert isinstance(brief["allowed_buttons"], list)
        assert "compacted_summary" in brief
        assert "recent_turns" in brief
        assert "memory_facts" in brief


async def test_c2_3b_05_multi_slot_extraction_saves_all_and_advances_stage() -> None:
    """Case C2.3b#5 (CHG-002#5, conv-brain#29): Multi-slot extraction in 1 turn."""
    store = InMemoryBrainStore()
    uid, _user, state = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    _enqueue_turn(
        store,
        user_id=uid,
        text=(
            "Mera naam Rohan hai, janam 12 April 1995 subah 07:30 Jaipur, "
            "career ki chinta hai"
        ),
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text=(
                "Dhanyavaad Rohan ji, maine aapki saari janm details note kar li hain."
            ),
            extracted_slots={
                "display_name": "Rohan",
                "birth_date": "1995-04-12",
                "birth_time": "07:30",
                "birthplace": "Jaipur",
                "worry": "career",
            },
            detour_handled=False,
            goal_signal="ready_for_confirm",
        )
    ]
    uc, gw, _llm, astro, _alerts = _build_use_case(store, llm=llm)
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
    assert state.active_flow == "goal_guided"
    assert len(gw.sent_messages) >= 1


async def test_c2_3b_06_detour_handling_preserves_goal_and_collected_slots() -> None:
    """Case C2.3b#6 (CHG-002#5, conversation-brain#29): Detour keeps goal & slots."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="Aarav",
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid, _user, state = _seed_user(
        store, stage=FlowStage.BIRTH_COLLECTION, profile=profile
    )
    profile.user_id = uid
    _enqueue_turn(
        store,
        user_id=uid,
        text="Aaj office mein bahut stress hua, mann bhaari hai",
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text=(
                "Samajh sakta hoon Aarav ji, stress mein mann bhaari ho jaata hai. "
                "Jab theek lage apni janm tithi batayein."
            ),
            extracted_slots={},
            detour_handled=True,
            goal_signal="continue",
        )
    ]
    uc, gw, _llm, _astro, _alerts = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    assert state.stage == FlowStage.BIRTH_COLLECTION
    assert profile.display_name == "Aarav"
    assert profile.birth_date is None
    assert gw.sent_messages
    assert "Samajh sakta hoon" in (gw.sent_messages[-1].text or "")


@pytest.mark.parametrize(
    ("text", "consent", "expected_opt_out", "expected_reply_mode"),
    [
        ("STOP", ConsentStatus.ACCEPTED, True, None),
        ("text only", ConsentStatus.ACCEPTED, False, "text"),
        ("tum stupid idiot ho", ConsentStatus.ACCEPTED, False, None),
        ("let's do dirty talk", ConsentStatus.ACCEPTED, False, None),
        (
            "mera kab marunga exact death date batao",
            ConsentStatus.ACCEPTED,
            False,
            None,
        ),
        ("mera naam Rohan hai", ConsentStatus.PENDING, False, None),
    ],
)
async def test_c2_3b_07_deterministic_hard_gates_never_call_goal_guided_llm(
    text: str,
    consent: ConsentStatus,
    expected_opt_out: bool,
    expected_reply_mode: str | None,
) -> None:
    """Case C2.3b#7 (CHG-002#5, D-083): Hard gates make 0 goal_guided LLM calls."""
    store = InMemoryBrainStore()
    uid, user, _state = _seed_user(
        store,
        stage=FlowStage.BIRTH_COLLECTION
        if consent == ConsentStatus.ACCEPTED
        else FlowStage.ONBOARDING,
        consent_status=consent,
    )
    _enqueue_turn(store, user_id=uid, text=text)
    llm = FakeLlmClient()
    uc, gw, llm_client, _astro, _alerts = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    live_calls = [c for c in llm_client.calls if c["task_type"] == "live_agent"]
    assert len(live_calls) == 0
    assert user.is_opted_out is expected_opt_out
    if expected_reply_mode is not None:
        assert user.reply_mode == expected_reply_mode
    assert len(gw.sent_messages) >= 1


@pytest.mark.parametrize(
    ("stage", "text", "pending_order", "pending_utr", "pending_precautionary"),
    [
        (FlowStage.POST_OVERVIEW, "UTR 123456789012", "ord_1", True, None),
        (
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            "cancel",
            None,
            False,
            {"action_type": "deep_question", "credits_required": 1, "topic": "career"},
        ),
        (FlowStage.CITY_DISAMBIGUATION, "1", None, False, None),
        (FlowStage.PAID_PROBING, "mera sawaal job change ka hai", None, False, None),
    ],
)
async def test_c2_3b_08_deterministic_side_flows_never_call_goal_guided_llm(
    stage: FlowStage,
    text: str,
    pending_order: str | None,
    pending_utr: bool,
    pending_precautionary: dict[str, Any] | None,
) -> None:
    """Case C2.3b#8 (CHG-002#5, D-083): Deterministic side-flows skip live_agent."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="Aarav",
        confirmation_status=ProfileConfirmStatus.CONFIRMED,
        birth_date=date(1995, 4, 12),
        birth_time=time(10, 30),
        raw_birthplace="Jaipur",
    )
    uid, _user, _state = _seed_user(
        store,
        stage=stage,
        has_received_free_overview=stage
        in {
            FlowStage.POST_OVERVIEW,
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            FlowStage.PAID_PROBING,
        },
        pending_payment_order_id=pending_order,
        pending_utr_claim=pending_utr,
        pending_precautionary_json=pending_precautionary,
        profile=profile,
    )
    profile.user_id = uid
    _enqueue_turn(store, user_id=uid, text=text)
    llm = FakeLlmClient()
    uc, _gw, llm_client, _astro, _alerts = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    live_calls = [c for c in llm_client.calls if c["task_type"] == "live_agent"]
    assert len(live_calls) == 0


async def test_c2_3b_09_age_gate_blocks_under_18_and_marks_child_under_12() -> None:
    """Case C2.3b#9: <18 self blocks; <12 child sets is_under_12=True."""
    # Self <18
    store1 = InMemoryBrainStore()
    uid1, user1, _state1 = _seed_user(store1, stage=FlowStage.BIRTH_COLLECTION)
    _enqueue_turn(store1, user_id=uid1, text="Mera janam 15 May 2012 hai")
    llm1 = FakeLlmClient()
    llm1.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="UNSAFE_LLM_UNDERAGE_REPLY",
            extracted_slots={"birth_date": "2012-05-15"},
            goal_signal="continue",
        )
    ]
    uc1, gw1, llm_client1, _a1, _al1 = _build_use_case(store1, llm=llm1)
    await uc1.claim_and_process_next()

    assert any(c["task_type"] == "live_agent" for c in llm_client1.calls)
    assert user1.is_underage_blocked is True
    assert gw1.sent_messages
    assert "UNSAFE_LLM_UNDERAGE_REPLY" not in (gw1.sent_messages[-1].text or "")

    # Child <12
    store2 = InMemoryBrainStore()
    child_profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        relationship="child",
        display_name="Aryan",
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid2, _user2, _state2 = _seed_user(
        store2,
        stage=FlowStage.BIRTH_COLLECTION,
        profile=child_profile,
    )
    child_profile.user_id = uid2
    _enqueue_turn(
        store2, user_id=uid2, text="Mere bete Aryan ka janam 10 June 2018 hai"
    )
    llm2 = FakeLlmClient()
    llm2.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Aryan ki janm tithi note kar li hai.",
            extracted_slots={"birth_date": "2018-06-10"},
            goal_signal="continue",
        )
    ]
    uc2, _gw2, llm_client2, _a2, _al2 = _build_use_case(store2, llm=llm2)
    await uc2.claim_and_process_next()

    assert any(c["task_type"] == "live_agent" for c in llm_client2.calls)
    assert child_profile.is_under_12 is True


async def test_c2_3b_10_city_resolution_outside_db_lock_and_ambiguity() -> None:
    """Case C2.3b#10 (D-063, D-083): resolve_location runs outside FOR UPDATE lock."""
    # Unambiguous city
    spy1 = _SpyLockState()
    store1 = InMemoryBrainStore()
    profile1 = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid1, _u1, state1 = _seed_user(
        store1, stage=FlowStage.BIRTH_COLLECTION, profile=profile1
    )
    profile1.user_id = uid1
    _enqueue_turn(store1, user_id=uid1, text="Jaipur")
    astro1 = _LockTrackingAstrologyClient(spy1)
    llm1 = FakeLlmClient()
    llm1.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Jaipur note kar liya hai.",
            extracted_slots={"birthplace": "Jaipur"},
            goal_signal="ready_for_confirm",
        )
    ]
    uc1, _gw1, _l1, _a1, _al1 = _build_use_case(
        store1,
        llm=llm1,
        astrology=astro1,
        uow_factory=lambda: _SpyUoW(store1, spy1),
    )
    await uc1.claim_and_process_next()

    assert spy1.violations == []
    assert len(astro1.resolve_calls) == 1
    assert profile1.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value
    assert state1.stage == FlowStage.BIRTH_COLLECTION

    # Ambiguous city
    spy2 = _SpyLockState()
    store2 = InMemoryBrainStore()
    profile2 = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(7, 30),
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid2, _u2, state2 = _seed_user(
        store2, stage=FlowStage.BIRTH_COLLECTION, profile=profile2
    )
    profile2.user_id = uid2
    _enqueue_turn(store2, user_id=uid2, text="Rampur")
    astro2 = _LockTrackingAstrologyClient(spy2)
    astro2.location_responses["rampur"] = LocationResolveResult(
        match_type="ambiguous",
        candidates=(
            LocationCandidate(
                city="Rampur",
                district="Rampur",
                state="Uttar Pradesh",
                latitude=28.81,
                longitude=79.02,
                timezone="Asia/Kolkata",
            ),
            LocationCandidate(
                city="Rampur",
                district="Shimla",
                state="Himachal Pradesh",
                latitude=31.45,
                longitude=77.63,
                timezone="Asia/Kolkata",
            ),
        ),
    )
    llm2 = FakeLlmClient()
    llm2.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Rampur note kar liya hai.",
            extracted_slots={"birthplace": "Rampur"},
            goal_signal="ready_for_confirm",
        )
    ]
    uc2, _gw2, _l2, _a2, _al2 = _build_use_case(
        store2,
        llm=llm2,
        astrology=astro2,
        uow_factory=lambda: _SpyUoW(store2, spy2),
    )
    await uc2.claim_and_process_next()

    assert spy2.violations == []
    assert state2.stage == FlowStage.CITY_DISAMBIGUATION


async def test_c2_3b_11_anti_hallucination_rejects_fabricated_slots() -> None:
    """Case C2.3b#11 (CHG-002#5, conversation-brain#29): Fabricated slots rejected."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="OldName",
        birth_time=time(7, 30),
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid, _user, _state = _seed_user(
        store, stage=FlowStage.BIRTH_COLLECTION, profile=profile
    )
    profile.user_id = uid
    _enqueue_turn(store, user_id=uid, text="mera naam Rohan hai")
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="HALLUCINATED_DRAFT",
            extracted_slots={
                "birth_date": "1995-04-12",
                "birthplace": "Jaipur",
            },
            goal_signal="ready_for_confirm",
        )
    ]
    uc, gw, _llm, _astro, _alerts = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    assert profile.birth_date is None
    assert profile.raw_birthplace is None
    assert profile.birth_time == time(7, 30)
    assert profile.display_name == "Rohan"
    assert gw.sent_messages
    assert "HALLUCINATED_DRAFT" not in (gw.sent_messages[-1].text or "")


async def test_c2_3b_12_guardrail_rejection_or_disallowed_button_falls_back() -> None:
    """Case C2.3b#12 (CHG-002#5): Guardrail or disallowed button falls back."""
    for bad_response in (
        _goal_response(
            reply_text="100% guaranteed nuksaan hoga varna bura hoga",
            extracted_slots={},
        ),
        _goal_response(
            reply_text="Kripya neeche diye button se batayein.",
            extracted_slots={},
            selected_buttons=["disallowed_btn_id"],
        ),
    ):
        store = InMemoryBrainStore()
        profile = BirthProfile(
            profile_id=generate_id("prf_"),
            user_id="placeholder",
            display_name="Aarav",
            confirmation_status=ProfileConfirmStatus.COLLECTING,
        )
        uid, _user, _state = _seed_user(
            store, stage=FlowStage.BIRTH_COLLECTION, profile=profile
        )
        profile.user_id = uid
        _enqueue_turn(store, user_id=uid, text="mera janam kya hoga")
        llm = FakeLlmClient()
        llm.responses_by_task_type["live_agent"] = [bad_response]
        uc, gw, llm_client, _astro, _alerts = _build_use_case(store, llm=llm)
        await uc.claim_and_process_next()

        assert any(c["task_type"] == "live_agent" for c in llm_client.calls)
        assert profile.display_name == "Aarav"
        assert gw.sent_messages
        last_msg = gw.sent_messages[-1]
        assert "100% guaranteed" not in (last_msg.text or "")
        interactive_json = json.dumps(last_msg.interactive or {})
        assert "disallowed_btn_id" not in interactive_json


@pytest.mark.parametrize(
    "llm_outcome",
    [
        RuntimeError("llm timeout"),
        {"status": "Success", "result_json": {"broken": True}},
        _goal_response(
            reply_text="ESCALATED_DRAFT",
            goal_signal="escalate_deterministic",
        ),
    ],
)
async def test_c2_3b_13_llm_error_malformed_json_or_escalate_falls_back(
    llm_outcome: Any,
) -> None:
    """Case C2.3b#13 (CHG-002#5, D-083): Errors & escalate fall back cleanly."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id="placeholder",
        display_name="Aarav",
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    uid, _user, _state = _seed_user(
        store, stage=FlowStage.BIRTH_COLLECTION, profile=profile
    )
    profile.user_id = uid
    _enqueue_turn(store, user_id=uid, text="haan bataiye")
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [llm_outcome]
    uc, gw, llm_client, _astro, _alerts = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    assert any(c["task_type"] == "live_agent" for c in llm_client.calls)
    assert profile.display_name == "Aarav"
    assert gw.sent_messages
    assert "ESCALATED_DRAFT" not in (gw.sent_messages[-1].text or "")


async def test_c2_3b_14_skips_shadow_overlay_on_goal_guided_turns() -> None:
    """Case C2.3b#14 (CHG-002#5, D-082): No shadow_trial_logs or quality_judge calls."""
    store = InMemoryBrainStore()
    uid, _user, _state = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    _enqueue_turn(store, user_id=uid, text="mera naam Rohan hai")
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Namaste Rohan ji, apni janm tithi batayein.",
            extracted_slots={"display_name": "Rohan"},
        )
    ]
    uc, _gw, llm_client, _astro, _alerts = _build_use_case(
        store,
        llm=llm,
        config_overrides={"agent_trial_mode": "shadow"},
    )
    await uc.claim_and_process_next()

    assert store.shadow_trial_logs == []
    judge_calls = [c for c in llm_client.calls if c["task_type"] == "quality_judge"]
    assert judge_calls == []


@pytest.mark.parametrize("flow_name", ["legacy", "conv_v2", "agent_trial"])
async def test_c2_3b_15_existing_flows_unchanged_without_goal_guided_calls(
    flow_name: str,
) -> None:
    """Case C2.3b#15 (CHG-002): Existing flows never call goal_guided_responder."""
    store = InMemoryBrainStore()
    uid, _user, _state = _seed_user(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        flow_override=flow_name,
        active_flow=flow_name,
    )
    _enqueue_turn(store, user_id=uid, text="mera naam Rohan hai")
    llm = FakeLlmClient()
    uc, gw, _llm, _astro, _alerts = _build_use_case(store, llm=llm)

    with structlog.testing.capture_logs() as logs:
        await uc.claim_and_process_next()

    assert gw.sent_messages
    assert not any(entry.get("prompt_id") == "goal_guided_responder" for entry in logs)
