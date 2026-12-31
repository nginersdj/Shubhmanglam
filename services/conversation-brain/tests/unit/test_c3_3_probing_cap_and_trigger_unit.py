"""Unit tests for C3.3: Hard probing cap & deterministic free-reading trigger.

Covers approved cases from docs/build/phases/C3/C3.3/cases.md:
- C3.3-01: Hurry/impatience/irritation with worry captured skips probing -> overview
- C3.3-02: Hurry with no worry captured: probe_count=0 allows <=1 ask or overview;
           probe_count=1 triggers overview immediately
- C3.3-03: Short affirmative with worry captured triggers overview directly
- C3.3-04: Short affirmative with no worry captured asks worry and probe_count 0 -> 1
- C3.3-05: Detailed worry saves topic/worry and triggers overview immediately
- C3.3-06: Hard cap max_free_probes=2 allows 2 probes and triggers overview on turn 3
- C3.3-07: probe_count increments deterministically with 0 credit holds while probing
- C3.3-08: ready_for_reading stays absent from schema & VALID_GOAL_SIGNALS
- C3.3-09: POST_OVERVIEW does not re-trigger overview; legacy keeps existing probing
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
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.goal_guided_flow import (
    VALID_GOAL_SIGNALS,
    parse_goal_guided_output,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.prompts.schemas import GOAL_GUIDED_OUTPUT_SCHEMA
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


def _seed_confirmed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.PROBING,
    flow_override: str | None = "goal_guided",
    active_flow: str = "goal_guided",
    has_received_free_overview: bool = False,
    probing_state_json: dict[str, Any] | None = None,
    fetched_chart_context_json: dict[str, Any] | None = None,
    language: str = "hinglish",
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        flow_override=flow_override,
        language=language,
        reply_mode="text",
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Rohan Sharma",
        birth_date=date(1995, 4, 12),
        birth_time=time(19, 30),
        time_accuracy="Exact",
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        kundli_id="knd_c3_3_1",
        chart_media_id="med_chart_c3_3_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow=active_flow,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        probing_state_json=dict(probing_state_json or {}),
        fetched_chart_context_json=fetched_chart_context_json,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])
    return uid, pid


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
        created_at=FIXED_NOW,
    )
    store.turn_queue[tid] = item
    return item


def _build_use_case(
    store: InMemoryBrainStore,
    *,
    llm: FakeLlmClient | None = None,
    gateway: FakeMessagingGatewayClient | None = None,
    orders: FakeOrdersClient | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> tuple[
    ProcessTurnUseCase,
    FakeMessagingGatewayClient,
    FakeLlmClient,
    FakeOrdersClient,
]:
    gw = gateway or FakeMessagingGatewayClient()
    llm_client = llm or FakeLlmClient()
    orders_client = orders or FakeOrdersClient()
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(config_overrides),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders_client,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: FIXED_NOW,
    )
    return uc, gw, llm_client, orders_client


def _free_reading_calls(llm: FakeLlmClient) -> list[dict[str, Any]]:
    return [c for c in llm.calls if c.get("task_type") == "free_reading"]


@pytest.mark.parametrize(
    "hurry_text",
    [
        "pandit ji jldi btayiye",
        "jaldi batao",
        "time nahi hai",
        "please hurry up",
        "ab bata bhi do",
    ],
)
async def test_c3_3_01_hurry_with_worry_triggers_initial_overview_directly(
    hurry_text: str,
) -> None:
    """Case C3.3-01 (CHG-003#7, conversation-brain#34, REQ-CONV-035, D-085)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={
            "probe_count": 0,
            "topic": "career",
            "user_worry": "career",
            "worry": "career",
        },
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {
            "status": "Success",
            "result_text": "Aapke career ke liye aane wale mahine achhe hain.",
        }
    ]
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Aaiye dekhte hain aapke career ke baare mein kya hai?",
            goal_signal="continue",
        )
    ]
    uc, gw, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=uid, text=hurry_text)

    await uc.claim_and_process_next()

    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert len(_free_reading_calls(llm)) == 1
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"
    assert gw.sent_messages


async def test_c3_3_02_hurry_without_worry_caps_at_one_ask_then_overview() -> None:
    """Case C3.3-02 (CHG-003#7, REQ-CONV-035, D-085, conversation-brain.md §6.8)."""
    # (a) probe_count = 0, no worry, hurry -> at most 1 quick ask OR overview
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_confirmed_user(
        store_a,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapki kundli ka saral overview."}
    ]
    llm_a.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Ji, aap kis vishay mein jaanna chahte hain?",
            goal_signal="continue",
        )
    ]
    uc_a, _, _, _ = _build_use_case(
        store_a, llm=llm_a, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store_a, user_id=uid_a, text="pandit ji jldi btayiye")

    await uc_a.claim_and_process_next()

    state_a = store_a.states[uid_a]
    if state_a.has_received_free_overview:
        assert state_a.stage == FlowStage.POST_OVERVIEW
        assert len(_free_reading_calls(llm_a)) == 1
    else:
        assert state_a.stage == FlowStage.PROBING
        assert state_a.probing_state_json.get("probe_count") == 1

    # (b) probe_count = 1, no worry, hurry -> triggers overview immediately
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_confirmed_user(
        store_b,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 1},
    )
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapki kundli ka mukhya sanket."}
    ]
    llm_b.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Ek aur sawaal poochhoon?",
            goal_signal="continue",
        )
    ]
    uc_b, _, _, orders_b = _build_use_case(
        store_b, llm=llm_b, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store_b, user_id=uid_b, text="jaldi batao")

    await uc_b.claim_and_process_next()

    state_b = store_b.states[uid_b]
    assert state_b.has_received_free_overview is True
    assert state_b.stage == FlowStage.POST_OVERVIEW
    assert len(_free_reading_calls(llm_b)) == 1
    assert len(orders_b.reserve_hold_calls) == 1
    assert orders_b.reserve_hold_calls[0]["action_type"] == "initial_overview"


@pytest.mark.parametrize("affirmative", ["Ji", "haan", "ok", "yes", "bilkul"])
@pytest.mark.parametrize("probe_count", [0, 1])
async def test_c3_3_03_affirmative_with_worry_triggers_overview_directly(
    affirmative: str,
    probe_count: int,
) -> None:
    """Case C3.3-03 (CHG-003#7, conversation-brain#34, REQ-CONV-035, D-085)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={
            "probe_count": probe_count,
            "topic": "marriage",
            "user_worry": "Meri shaadi kab hogi",
            "worry": "Meri shaadi kab hogi",
        },
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapke vivah ke yog ban rahe hain."}
    ]
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Aapki kya chinta hai?",
            goal_signal="continue",
        )
    ]
    uc, _, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=uid, text=affirmative)

    await uc.claim_and_process_next()

    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert len(_free_reading_calls(llm)) == 1
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"


@pytest.mark.parametrize("affirmative", ["Ji", "haan", "ok"])
async def test_c3_3_04_affirmative_without_worry_asks_worry_and_increments_probe(
    affirmative: str,
) -> None:
    """Case C3.3-04 (CHG-003#7, REQ-CONV-035, D-085, conversation-brain.md §6.8)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Ji, aap kis vishay ya chinta ke baare mein jaanna chahte hain?",
            goal_signal="continue",
        )
    ]
    uc, gw, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=uid, text=affirmative)

    await uc.claim_and_process_next()

    state = store.states[uid]
    assert state.has_received_free_overview is False
    assert state.stage == FlowStage.PROBING
    assert state.probing_state_json.get("probe_count") == 1
    assert len(_free_reading_calls(llm)) == 0
    assert len(orders.reserve_hold_calls) == 0
    assert gw.sent_messages


async def test_c3_3_05_detailed_worry_saves_worry_and_triggers_overview() -> None:
    """Case C3.3-05 (CHG-003#7, conversation-brain#34, REQ-CONV-035, D-085)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    detailed_text = (
        "Pichle 2 saal se meri job mein promotion ruka hua hai aur office mein "
        "bahut stress chal raha hai. Mujhe samajh nahi aa raha ki job switch "
        "karoon ya yahin wait karoon, kripya sahi margdarshan dein."
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {
            "status": "Success",
            "result_text": "Career mein naye avsar September ke baad milenge.",
        }
    ]
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Aur kuch bata sakte hain job ke baare mein?",
            extracted_slots={"worry": "job promotion"},
            goal_signal="continue",
        )
    ]
    uc, _, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store, user_id=uid, text=detailed_text)

    await uc.claim_and_process_next()

    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert len(_free_reading_calls(llm)) == 1
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"


async def test_c3_3_06_hard_cap_triggers_overview_on_turn_3() -> None:
    """Case C3.3-06 (CHG-003#7, conversation-brain#34, REQ-CONV-035, D-085)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Aap kis cheez ke baare mein poochhna chahte hain?",
            goal_signal="continue",
        ),
        _goal_response(
            reply_text="Thoda aur bata sakte hain ki kaunsa pahlu zyada zaroori hai?",
            goal_signal="continue",
        ),
        _goal_response(
            reply_text="Ek aur sawaal poochhna chahunga?",
            goal_signal="continue",
        ),
    ]
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Yeh rahi aapki free kundli reading."}
    ]
    uc, _, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )

    # Turn 1: probe_count 0 -> 1
    _enqueue_turn(store, user_id=uid, text="Career")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.stage == FlowStage.PROBING
    assert state.has_received_free_overview is False
    assert state.probing_state_json.get("probe_count") == 1

    # Turn 2: probe_count 1 -> 2
    _enqueue_turn(store, user_id=uid, text="Growth")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.stage == FlowStage.PROBING
    assert state.has_received_free_overview is False
    assert state.probing_state_json.get("probe_count") == 2

    # Turn 3: probe_count >= max_free_probes (2 >= 2) -> initial_overview
    _enqueue_turn(store, user_id=uid, text="Agla saal")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert len(_free_reading_calls(llm)) == 1
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"


async def test_c3_3_07_probe_count_increments_with_zero_holds_while_probing() -> None:
    """Case C3.3-07 (REQ-CONV-035, D-085, conversation-brain.md §6.8)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.PROBING,
        probing_state_json={"probe_count": 0},
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Kis vishay ke baare mein jaanna chahte hain?",
            goal_signal="continue",
        ),
        _goal_response(
            reply_text="Kaunsa badlaav sabse zyada chahiye?",
            goal_signal="continue",
        ),
    ]
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Overview reading text."}
    ]
    uc, _, _, orders = _build_use_case(
        store, llm=llm, config_overrides={"max_free_probes": 2}
    )

    _enqueue_turn(store, user_id=uid, text="Naukri")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.probing_state_json.get("probe_count") == 1
    assert state.active_hold_id is None
    assert len(orders.reserve_hold_calls) == 0

    _enqueue_turn(store, user_id=uid, text="Badlaav")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.probing_state_json.get("probe_count") == 2
    assert state.active_hold_id is None
    assert len(orders.reserve_hold_calls) == 0

    _enqueue_turn(store, user_id=uid, text="Ab bata do")
    await uc.claim_and_process_next()
    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW


def test_c3_3_08_ready_for_reading_remains_removed_from_schema_and_signals() -> None:
    """Case C3.3-08 (REQ-CONV-035, D-085, CHG-003 Stays the same)."""
    assert "ready_for_reading" not in VALID_GOAL_SIGNALS
    schema_enum = GOAL_GUIDED_OUTPUT_SCHEMA["properties"]["goal_signal"]["enum"]
    assert "ready_for_reading" not in schema_enum
    assert (
        parse_goal_guided_output(
            {
                "reply_text": "Reading ready!",
                "extracted_slots": {},
                "detour_handled": False,
                "selected_buttons": [],
                "goal_signal": "ready_for_reading",
            }
        )
        is None
    )


async def test_c3_3_09_post_overview_and_legacy_flow_unchanged() -> None:
    """Case C3.3-09 (REQ-CONV-035, CHG-003 Stays the same)."""
    # (a) POST_OVERVIEW goal_guided user sending "Ji" / "jaldi batao" must NOT
    # re-trigger initial_overview free reading.
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_confirmed_user(
        store_a,
        stage=FlowStage.POST_OVERVIEW,
        flow_override="goal_guided",
        active_flow="goal_guided",
        has_received_free_overview=True,
        fetched_chart_context_json={
            "kundli_id": "knd_c3_3_1",
            "topic": "career",
            "chart_facts_summary": "Mesh lagna",
            "reading_summary": "Career growth ahead.",
            "free_followups_used": 0,
        },
    )
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["live_agent"] = [
        _goal_response(
            reply_text="Ji bilkul, dhairya rakhein, samay shubh hai.",
            goal_signal="continue",
        )
    ]
    uc_a, _, _, orders_a = _build_use_case(store_a, llm=llm_a)
    _enqueue_turn(store_a, user_id=uid_a, text="jaldi batao")

    await uc_a.claim_and_process_next()

    assert len(_free_reading_calls(llm_a)) == 0
    assert len(orders_a.reserve_hold_calls) == 0
    assert store_a.states[uid_a].stage == FlowStage.POST_OVERVIEW

    # (b) Legacy flow user in PROBING retains existing handle_probing_turn behavior.
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_confirmed_user(
        store_b,
        stage=FlowStage.PROBING,
        flow_override="legacy",
        active_flow="legacy",
        probing_state_json={"probe_count": 0},
    )
    llm_b = FakeLlmClient()
    uc_b, _, _, orders_b = _build_use_case(
        store_b, llm=llm_b, config_overrides={"max_free_probes": 2}
    )
    _enqueue_turn(store_b, user_id=uid_b, text="Career")

    await uc_b.claim_and_process_next()

    state_b = store_b.states[uid_b]
    assert state_b.stage == FlowStage.PROBING
    assert state_b.probing_state_json.get("probe_count") == 1
    assert len(orders_b.reserve_hold_calls) == 0
    assert len(_free_reading_calls(llm_b)) == 0
