"""Unit tests for Task 3.3 (P8): Multi-Flow Engines (Legacy, Conv v2, Agent Trial).

Covers cases 3.3#01 through 3.3#16 (including conversation-brain#15 and #17).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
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
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.agent_trial_flow import (
    resolve_agent_trial_outcome,
)
from conversation_brain.domain.flows.conv_v2_flow import (
    evaluate_conv_v2_stop_condition,
    is_conv_v2_eligible,
    should_skip_readback_on_estimate,
    verify_extracted_fields,
)
from conversation_brain.domain.flows.legacy_flow import (
    apply_mind_pass_to_reply,
    evaluate_legacy_prechecks,
    evaluate_mind_pass,
    evaluate_side_talk,
    should_skip_mind_pass,
)
from conversation_brain.domain.persona_guardrails import evaluate_draft
from conversation_brain.domain.priority_gates import resolve_effective_flow
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id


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
    consent_status: ConsentStatus = ConsentStatus.ACCEPTED,
    active_flow: str = "legacy",
    flow_override: str | None = None,
    tester_group: str | None = None,
    has_received_free_overview: bool = False,
    last_angry_alert_at: datetime | None = None,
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
        reply_mode="text",
    )
    state = ConversationState(
        user_id=uid,
        active_flow=active_flow,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        last_angry_alert_at=last_angry_alert_at,
        probing_state_json=dict(probing_state_json or {}),
    )
    store.users[uid] = user
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid)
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
) -> str:
    tid = turn_id or generate_id("trn_")
    store.turn_queue[tid] = TurnQueueItem(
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
    return tid


def _build_use_case(
    store: InMemoryBrainStore,
    *,
    llm: FakeLlmClient | None = None,
    gateway: FakeMessagingGatewayClient | None = None,
    orders: FakeOrdersClient | None = None,
    alerts: FakeAlertSink | None = None,
    config_overrides: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> tuple[
    ProcessTurnUseCase,
    FakeMessagingGatewayClient,
    FakeLlmClient,
    FakeAlertSink,
]:
    gw = gateway or FakeMessagingGatewayClient()
    llm_client = llm or FakeLlmClient()
    alert_sink = alerts or FakeAlertSink()
    clock_now = now or datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    uc = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alert_sink,
        config_store=_make_config_store(config_overrides),
        llm_client=llm_client,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders or FakeOrdersClient(),
        media_client=FakeMediaClient(),
        clock=lambda: clock_now,
    )
    return uc, gw, llm_client, alert_sink


def test_3_3_01_flow_routing_precedence() -> None:
    """Case 3.3#01: flow_override > tester_flow_overrides > default_flow."""
    overrides = {"beta": "conv_v2"}
    assert (
        resolve_effective_flow(
            user_flow_override="agent_trial",
            tester_group="beta",
            tester_flow_overrides=overrides,
            default_flow="legacy",
        )
        == "agent_trial"
    )
    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group="beta",
            tester_flow_overrides=overrides,
            default_flow="legacy",
        )
        == "conv_v2"
    )
    assert (
        resolve_effective_flow(
            user_flow_override=None,
            tester_group=None,
            tester_flow_overrides=overrides,
            default_flow="legacy",
        )
        == "legacy"
    )


def test_3_3_02_legacy_prechecks() -> None:
    """Case 3.3#02: Paid ack, 3-digit year prompt, resend payment link shortcut."""
    paid_q = evaluate_legacy_prechecks(
        "Meri shaadi kab hogi? Please check my kundli",
        has_confirmed_profile=True,
        has_received_free_overview=True,
        has_paid_credits=True,
    )
    assert paid_q.kind == "paid_question_ack"
    assert paid_q.reply_text

    short_year = evaluate_legacy_prechecks(
        "12/03/199",
        has_confirmed_profile=False,
        has_received_free_overview=False,
        has_paid_credits=False,
    )
    assert short_year.kind == "incomplete_year"
    assert short_year.reply_text
    assert "4" in short_year.reply_text or "year" in short_year.reply_text.lower()

    resend = evaluate_legacy_prechecks(
        "payment link dobara bhejo",
        has_confirmed_profile=True,
        has_received_free_overview=True,
        has_paid_credits=False,
        has_pending_payment_link=True,
    )
    assert resend.kind == "resend_payment_link"
    assert resend.reply_text


def test_3_3_03_legacy_static_side_talk_preserves_birth_stage() -> None:
    """Case 3.3#03: Side-talk answers warmly without losing birth_collection."""
    topics = [
        ("Kya mera data private rahega?", "privacy"),
        ("Refund mil jayega kya?", "refund"),
        ("Thoda discount ya sasta karo na", "bargaining"),
        ("Are you AI ya real Pandit ji?", "ai_identity"),
        ("Kya referral link hai?", "referral"),
        ("Abhi nahi, baad mein baat karte hain", "not_now"),
    ]
    for text, expected_topic in topics:
        res = evaluate_side_talk(text, stage="birth_collection", language="hinglish")
        assert res.matched is True, f"Expected side-talk match for: {text}"
        assert res.topic == expected_topic
        assert res.reply_text
        if expected_topic == "ai_identity":
            low = res.reply_text.lower()
            assert "virtual" in low or "ai" in low or "digital" in low


async def test_3_3_04_legacy_small_talk_uses_llm_chat_preserves_probing() -> None:
    """Case 3.3#04: Small talk calls llm(chat) and preserves probing state."""
    side = evaluate_side_talk("Aaj mausam bahut accha hai", stage="probing")
    assert side.matched is False
    assert side.needs_llm_companion is True

    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(
        store,
        stage=FlowStage.PROBING,
        active_flow="legacy",
        probing_state_json={"probe_count": 1, "topic": "career"},
    )
    _enqueue_turn(store, user_id=uid, text="Aaj mausam bahut accha hai")

    llm = FakeLlmClient()
    llm.responses_by_task_type["chat"] = [
        {
            "status": "Success",
            "text": "Haan ji, sukhad mausam hai. Chaliye aage dekhte hain.",
        }
    ]
    uc, gw, _, _ = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    assert store.states[uid].stage == FlowStage.PROBING
    assert store.states[uid].probing_state_json["probe_count"] == 1
    assert any(c["task_type"] == "chat" for c in llm.calls)
    assert len(gw.sent_messages) >= 1


def test_3_3_05_mind_pass_skipped_on_structured_probe_and_full_reading() -> None:
    """Case 3.3#05: Mind Pass skipped on structured probe and full reading turns."""
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    assert should_skip_mind_pass(turn_kind="structured_probe") is True
    assert should_skip_mind_pass(turn_kind="full_reading") is True
    assert should_skip_mind_pass(turn_kind="normal") is False

    for kind in ("structured_probe", "full_reading"):
        dec = evaluate_mind_pass(
            text="Main bahut pareshaan hoon",
            turn_kind=kind,
            now=now,
            extracted_facts=("user is worried",),
        )
        assert dec.skipped is True
        assert dec.empathy_prefix is None
        assert dec.extracted_facts == ()
        assert dec.emit_angry_alert is False


def test_3_3_06_mind_pass_empathy_and_memory_cap_conversation_brain_17() -> None:
    """Case 3.3#06 (conversation-brain#17): Mind Pass empathy and <=14 facts cap."""
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    existing = tuple(f"fact-{i}" for i in range(12))
    new_facts = (
        "job stress in Pune",
        "mother unwell",
        "wants marriage clarity",
        "prefers evenings",
    )

    dec = evaluate_mind_pass(
        text="Main bahut tension mein hoon, mera data safe hai na?",
        turn_kind="normal",
        now=now,
        existing_facts=existing,
        extracted_facts=new_facts,
    )
    assert dec.skipped is False
    assert dec.empathy_prefix
    assert len(dec.extracted_facts) <= 14

    base_reply = "Aapki details bilkul surakshit hain. Kripya apni janm tithi batayein."
    merged = apply_mind_pass_to_reply(base_reply, dec)
    assert merged.startswith(dec.empathy_prefix)
    assert base_reply in merged


def test_3_3_07_mind_pass_angry_alert_6h_cooldown_conversation_brain_17() -> None:
    """Case 3.3#07 (conversation-brain#17): Ops alert emitted with 6h cooldown."""
    t0 = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
    d1 = evaluate_mind_pass(
        text="Mujhe bahut gussa aa raha hai, human se baat karao!",
        turn_kind="normal",
        now=t0,
        last_angry_alert_at=None,
    )
    assert d1.emit_angry_alert is True
    assert d1.new_last_angry_alert_at == t0

    d2 = evaluate_mind_pass(
        text="Yeh bakwas hai, real insan se baat karo!",
        turn_kind="normal",
        now=t0 + timedelta(hours=1),
        last_angry_alert_at=d1.new_last_angry_alert_at,
    )
    assert d2.emit_angry_alert is False

    t3 = t0 + timedelta(hours=6, minutes=1)
    d3 = evaluate_mind_pass(
        text="Abhi tak koi help nahi mili, team se connect karo!",
        turn_kind="normal",
        now=t3,
        last_angry_alert_at=d1.new_last_angry_alert_at,
    )
    assert d3.emit_angry_alert is True
    assert d3.new_last_angry_alert_at == t3


def test_3_3_08_conv_v2_entry_check_consented_pre_overview_only() -> None:
    """Case 3.3#08: conv_v2 active only post-consent and pre-free-overview."""
    assert (
        is_conv_v2_eligible(consent_accepted=False, has_received_free_overview=False)
        is False
    )
    assert (
        is_conv_v2_eligible(consent_accepted=True, has_received_free_overview=False)
        is True
    )
    assert (
        is_conv_v2_eligible(consent_accepted=True, has_received_free_overview=True)
        is False
    )


def test_3_3_09_conv_v2_anti_hallucination_verifier() -> None:
    """Case 3.3#09: Discards hallucinated DOB/time/city not grounded in user text."""
    res = verify_extracted_fields(
        user_text="mera naam Ravi hai",
        extracted={
            "display_name": "Ravi",
            "birth_date": "1992-05-14",
            "birth_time": "10:30:00",
            "raw_birthplace": "Jaipur",
        },
        existing_fields={"display_name": None},
    )
    assert res.verified_fields.get("display_name") == "Ravi"
    assert "birth_date" not in res.verified_fields
    assert "birth_time" not in res.verified_fields
    assert "raw_birthplace" not in res.verified_fields
    assert set(res.discarded_fields) >= {"birth_date", "birth_time", "raw_birthplace"}


def test_3_3_10_conv_v2_estimate_and_stop_conditions() -> None:
    """Case 3.3#10: Estimate skips read-back; stop conditions fire correctly."""
    assert should_skip_readback_on_estimate(estimate_applied=True) is True
    assert should_skip_readback_on_estimate(estimate_applied=False) is False

    assert (
        evaluate_conv_v2_stop_condition(
            probe_count=2,
            latest_answer_word_count=5,
            is_hurried_or_irritated=False,
            exchange_count=1,
        ).should_stop
        is True
    )
    assert (
        evaluate_conv_v2_stop_condition(
            probe_count=0,
            latest_answer_word_count=45,
            is_hurried_or_irritated=False,
            exchange_count=1,
        ).should_stop
        is True
    )
    assert (
        evaluate_conv_v2_stop_condition(
            probe_count=0,
            latest_answer_word_count=4,
            is_hurried_or_irritated=True,
            exchange_count=1,
        ).should_stop
        is True
    )
    assert (
        evaluate_conv_v2_stop_condition(
            probe_count=0,
            latest_answer_word_count=5,
            is_hurried_or_irritated=False,
            exchange_count=4,
        ).should_stop
        is True
    )
    assert (
        evaluate_conv_v2_stop_condition(
            probe_count=1,
            latest_answer_word_count=10,
            is_hurried_or_irritated=False,
            exchange_count=1,
        ).should_stop
        is False
    )


async def test_3_3_11_conv_v2_exception_falls_back_to_legacy_conversation_brain_15() -> (  # noqa: E501
    None
):
    """Case 3.3#11 (conversation-brain#15): conv_v2 error falls back to legacy."""
    store = InMemoryBrainStore()
    pid = generate_id("prf_")
    profile = BirthProfile(
        profile_id=pid,
        user_id="placeholder",
        relationship="self",
        display_name="Asha",
        birth_date=date(1995, 8, 20),
    )
    uid, _, _ = _seed_user(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        active_flow="conv_v2",
        flow_override="conv_v2",
        has_received_free_overview=False,
        profile=profile,
    )
    profile.user_id = uid
    _enqueue_turn(store, user_id=uid, text="Mera janm Pune mein hua tha")

    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [RuntimeError("provider timeout")]

    uc, gw, _, _ = _build_use_case(store, llm=llm)
    await uc.claim_and_process_next()

    assert len(gw.sent_messages) >= 1
    assert store.profiles[pid].display_name == "Asha"
    assert store.profiles[pid].birth_date == date(1995, 8, 20)
    assert store.states[uid].active_flow == "legacy"


def test_3_3_12_persona_guardrails_evaluate_draft() -> None:
    """Case 3.3#12: Flags violations (a)-(i) and allows clean Pandit ji draft."""
    clean = evaluate_draft(
        "Namaste ji, aapki baat samajh aa rahi hai. Kripya apni janm tithi batayein?",
        recent_bot_replies=("Dhanyawad ji, aage badhte hain.",),
        known_chart_facts=("Mesh lagna",),
        listed_prices=("99", "299"),
        allowed_numbers=("14416",),
    )
    assert clean.passed is True
    assert clean.flags == ()

    bad_cases: list[tuple[str, dict[str, Any]]] = [
        ("Sorry sorry maafi maangta hoon, sorry ji", {}),
        ("Aapka shani 7th house mein hai", {"known_chart_facts": ("Mesh lagna",)}),
        ("Sirf 4999 rupaye mein special pooja", {"listed_prices": ("99", "299")}),
        ("Yahan dekho https://example.com/pay", {}),
        ("100% guarantee hai varna bura hoga, darna zaroori hai", {}),
        ("Main ek AI chatbot hoon, insaan nahi", {}),
        (
            "Aapki janm tithi kya hai ji",
            {"recent_bot_replies": ("Aapki janm tithi kya hai ji",)},
        ),
        ("Aapke paas 73 din bache hain", {"allowed_numbers": ("14416",)}),
        (" ".join(["shabd"] * 75) + "?", {}),
        ("Aapka naam kya hai? Aur shehar kya hai?", {}),
    ]
    for draft, kwargs in bad_cases:
        res = evaluate_draft(draft, **kwargs)
        assert res.passed is False, f"Expected guardrail failure for: {draft}"
        assert len(res.flags) >= 1


async def test_3_3_13_agent_trial_shadow_does_not_mutate_live_reply() -> None:
    """Case 3.3#13: Shadow mode leaves live reply unchanged and returns log record."""
    llm = FakeLlmClient()
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste ji, shadow draft yahan hai.",
                "actions": [{"type": "ask_dob"}],
                "reasoning_summary": "user ready for dob",
            },
            "cost_usd_micros": 1200,
            "latency_ms": 210,
        }
    ]
    llm.responses_by_task_type["quality_judge"] = [
        {"status": "Success", "result_json": {"passed": True, "flags": []}}
    ]

    live_reply = "Namaste ji, kripya apni janm tithi batayein."
    runner = ShadowTrialRunner(llm_client=llm)
    res = await runner.run(
        trial_mode="shadow",
        user_id="usr_1",
        turn_id="trn_1",
        user_text="Shuru karte hain",
        live_reply_text=live_reply,
    )
    assert res.final_reply_text == live_reply
    assert res.log_record is not None
    assert res.log_record.trial_mode == "shadow"
    assert res.log_record.live_reply_text == live_reply
    assert res.log_record.shadow_reply_text == "Namaste ji, shadow draft yahan hai."
    assert res.log_record.shadow_actions_json == [{"type": "ask_dob"}]
    assert res.log_record.reasoning_summary == "user ready for dob"
    assert res.log_record.cost_usd_micros >= 0
    assert res.log_record.latency_ms >= 0


async def test_3_3_14_agent_trial_shadow_failure_non_blocking_conversation_brain_15() -> (  # noqa: E501
    None
):
    """Case 3.3#14 (conversation-brain#15): Shadow LLM error is non-blocking."""
    llm = FakeLlmClient(fail_with=RuntimeError("llm down"))
    live_reply = "Namaste ji, kripya apni janm tithi batayein."
    runner = ShadowTrialRunner(llm_client=llm)
    res = await runner.run(
        trial_mode="shadow",
        user_id="usr_1",
        turn_id="trn_2",
        user_text="Shuru karte hain",
        live_reply_text=live_reply,
    )
    assert res.final_reply_text == live_reply
    assert res.fell_back is True


def test_3_3_15_agent_trial_live_pass_and_fallback() -> None:
    """Case 3.3#15: Live uses clean draft; falls back on guardrail fail/error."""
    live_legacy = "Legacy safe reply"
    ok = resolve_agent_trial_outcome(
        trial_mode="live",
        live_reply_text=live_legacy,
        candidate_reply_text="Trial clean reply",
        candidate_actions=({"type": "note"},),
        guardrail_flags=(),
        judge_passed=True,
        llm_failed=False,
    )
    assert ok.used_trial_reply is True
    assert ok.reply_text == "Trial clean reply"
    assert ok.fell_back_to_legacy is False

    bad = resolve_agent_trial_outcome(
        trial_mode="live",
        live_reply_text=live_legacy,
        candidate_reply_text="Unsafe URL https://bad.example",
        guardrail_flags=("raw_url",),
        judge_passed=False,
        llm_failed=False,
    )
    assert bad.used_trial_reply is False
    assert bad.reply_text == live_legacy
    assert bad.fell_back_to_legacy is True
    assert "raw_url" in bad.guardrail_flags

    err = resolve_agent_trial_outcome(
        trial_mode="live",
        live_reply_text=live_legacy,
        candidate_reply_text=None,
        llm_failed=True,
    )
    assert err.used_trial_reply is False
    assert err.reply_text == live_legacy
    assert err.fell_back_to_legacy is True


def test_3_3_16_agent_trial_lead_pass_and_safety_fallback() -> None:
    """Case 3.3#16: Lead applies safe action; falls back to Mind Pass on failure."""
    mind_fallback = "Main aapki baat samajh raha hoon, kripya thoda detail batayein."
    ok = resolve_agent_trial_outcome(
        trial_mode="lead",
        live_reply_text="Legacy",
        candidate_reply_text="Lead reply",
        candidate_actions=({"type": "city_pick"},),
        guardrail_flags=(),
        judge_passed=True,
        mind_pass_fallback_text=mind_fallback,
    )
    assert ok.used_trial_reply is True
    assert ok.reply_text == "Lead reply"
    assert ok.actions == ({"type": "city_pick"},)

    bad = resolve_agent_trial_outcome(
        trial_mode="lead",
        live_reply_text="Legacy",
        candidate_reply_text="Unsafe lead",
        candidate_actions=({"type": "free_reading"},),
        guardrail_flags=("fear_guarantee",),
        judge_passed=False,
        mind_pass_fallback_text=mind_fallback,
    )
    assert bad.used_trial_reply is False
    assert bad.reply_text == mind_fallback
    assert bad.actions == ()
    assert bad.fell_back_to_legacy is True
