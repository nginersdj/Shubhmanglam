"""Unit tests for Task 3.3-fix1 (P8 verification fixes).

Covers cases 3.3-fix1#06, 3.3-fix1#11, 3.3-fix1#13, and 3.3-fix1#16.
"""

from __future__ import annotations

from datetime import date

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
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage, TurnStatus
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id


async def test_3_3_fix1_06_conv_v2_estimate_skips_readback_and_stop_condition() -> None:
    """Case 3.3-fix1#06: conv_v2 skips read-back on estimate and honors stop rules."""
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876500006",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="conv_v2",
        reply_mode="text",
        active_profile_id=pid,
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Meera",
        birth_date=date(1992, 5, 10),
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        active_flow="conv_v2",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
        live_sheet_json={"probe_count": 2, "exchange_count": 4},
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    t1 = generate_id("trn_")
    store.turn_queue[t1] = TurnQueueItem(
        turn_id=t1,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876500006",
        payload_json={
            "turn_id": t1,
            "channel": "whatsapp",
            "channel_user_id": "919876500006",
            "items": [{"type": "text", "text": "Subah lagbhag 7 baje, andaza hai"}],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Samajh gaya Meera ji, main aapki kundli dekh raha hoon.",
                "extracted": {"birth_time": "07:00"},
                "live_sheet": {
                    "estimate_applied": True,
                    "probe_count": 2,
                    "exchange_count": 4,
                    "should_stop": True,
                },
            },
        }
    ]
    cfg = dict(DEFAULT_RUNTIME_CONFIG)
    cfg["agent_trial_mode"] = "off"
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(cfg),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
    )

    await uc.claim_and_process_next()

    updated_state = store.states[uid]
    live_sheet = updated_state.live_sheet_json or {}
    assert live_sheet.get("skip_readback") is True
    assert live_sheet.get("stop_reason") is not None


async def test_3_3_fix1_11_shadow_runner_passes_guardrail_context_and_fallback() -> (
    None
):
    """Case 3.3-fix1#11: catches invented number & uses mind_pass_fallback."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Aapke 99 din mein shubh samay aayega.",
                "actions": [],
                "reasoning_summary": "invented number draft",
            },
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]
    runner = ShadowTrialRunner(llm_client=llm)

    res = await runner.run(
        trial_mode="live",
        user_id="usr_fix1_11",
        turn_id="trn_fix1_11",
        user_text="Kab achha samay aayega?",
        live_reply_text="Legacy generic reply",
        recent_bot_replies=("Earlier reply",),
        known_chart_facts=("Saturn in 10th house",),
        listed_prices=("199", "499"),
        allowed_numbers=("10", "2026"),
        mind_pass_fallback_text="Mind Pass warm fallback ji.",
    )

    assert "invented_number" in res.guardrail_flags
    assert res.fell_back is True
    assert res.final_reply_text == "Mind Pass warm fallback ji."


async def test_3_3_fix1_13_shadow_runner_surfaces_safe_actions_only() -> None:
    """Case 3.3-fix1#13: live/lead returns safe actions and drops unknown ones."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Ji, main samajh gaya hoon.",
                "actions": [
                    {"type": "save_memory_fact", "fact": "user prefers morning calls"},
                    {"type": "drop_database", "target": "all"},
                ],
                "reasoning_summary": "safe + unknown action",
            },
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]
    runner = ShadowTrialRunner(llm_client=llm)

    res = await runner.run(
        trial_mode="live",
        user_id="usr_fix1_13",
        turn_id="trn_fix1_13",
        user_text="Subah call karna",
        live_reply_text="Legacy reply",
    )

    assert res.fell_back is False
    action_types = [a.get("type") for a in res.actions]
    assert "save_memory_fact" in action_types
    assert "drop_database" not in action_types


async def test_3_3_fix1_16_shadow_runner_records_estimated_cost_usd_micros() -> None:
    """Case 3.3-fix1#16: reads estimated_cost_usd_micros (exact 4200)."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "estimated_cost_usd_micros": 4200,
            "latency_ms": 310,
            "result_json": {
                "reply_text": "Namaste ji, sab theek hoga.",
                "actions": [],
                "reasoning_summary": "cost check",
            },
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]
    runner = ShadowTrialRunner(llm_client=llm)

    res = await runner.run(
        trial_mode="shadow",
        user_id="usr_fix1_16",
        turn_id="trn_fix1_16",
        user_text="Namaste",
        live_reply_text="Namaste ji!",
    )

    assert res.log_record is not None
    assert res.log_record.cost_usd_micros == 4200
    assert res.log_record.latency_ms == 310
