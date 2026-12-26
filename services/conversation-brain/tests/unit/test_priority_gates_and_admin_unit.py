"""Unit tests for Task 3.1b: Priority gates, consent, age guards, flow & admin."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.admin_user_use_case import AdminUserUseCase
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.birth_rules import (
    evaluate_age_guard,
    filter_child_safe_topics,
)
from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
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
    user_id: str | None = None,
    channel: str = "whatsapp",
    channel_user_id: str = "919876543210",
    consent_status: ConsentStatus = ConsentStatus.ACCEPTED,
    held_first_message: str | None = None,
    is_opted_out: bool = False,
    abuse_strike_count: int = 0,
    abuse_last_strike_at: datetime | None = None,
    abuse_paused: bool = False,
    is_underage_blocked: bool = False,
    reply_mode: str = "voice",
    stage: FlowStage = FlowStage.BIRTH_COLLECTION,
    last_angry_alert_at: datetime | None = None,
) -> tuple[str, UserAccount, ConversationState]:
    uid = user_id or generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel=channel,
        channel_user_id=channel_user_id,
        consent_status=consent_status,
        held_first_message=held_first_message,
        is_opted_out=is_opted_out,
        abuse_strike_count=abuse_strike_count,
        abuse_last_strike_at=abuse_last_strike_at,
        abuse_paused=abuse_paused,
        is_underage_blocked=is_underage_blocked,
        reply_mode=reply_mode,
    )
    state = ConversationState(
        user_id=uid,
        stage=stage,
        last_angry_alert_at=last_angry_alert_at,
    )
    store.users[uid] = user
    store.states[uid] = state
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, user, state


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str,
    now: datetime,
    channel: str = "whatsapp",
    channel_user_id: str = "919876543210",
    original_modality: str = "text",
    interactive_reply: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> TurnQueueItem:
    item_dict: dict[str, Any] = {
        "item_index": 0,
        "original_modality": original_modality,
        "text": text,
        "arrived_at": now.isoformat(),
    }
    if interactive_reply is not None:
        item_dict["interactive_reply"] = interactive_reply
    turn = TurnQueueItem(
        turn_id=generate_id("trn_"),
        user_id=user_id,
        channel=channel,
        channel_user_id=channel_user_id,
        payload_json={"items": [item_dict]},
        trace_id=trace_id or generate_id("trc_"),
        status=TurnStatus.QUEUED,
        created_at=now,
    )
    store.turn_queue[turn.turn_id] = turn
    return turn


def _make_process_uc(
    store: InMemoryBrainStore,
    *,
    gateway: FakeMessagingGatewayClient,
    alerts: FakeAlertSink,
    clock: Any,
    config_overrides: dict[str, Any] | None = None,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=_make_config_store(config_overrides),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        clock=clock,
    )


async def test_3_1b_1_abuse_two_strike_handover_and_silent_drop() -> None:
    """Case 3.1b#1: Strike 1 warns+alerts, Strike 2 pauses+handover, Turn 3 drops."""
    current = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid, _, state = _seed_user(store, abuse_strike_count=0, abuse_paused=False)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: current[0]
    )

    # Strike 1
    _enqueue_turn(store, user_id=uid, text="you are an idiot fuck off", now=current[0])
    await uc.claim_and_process_next()
    user = store.users[uid]
    assert user.abuse_strike_count == 1
    assert user.abuse_last_strike_at == current[0]
    assert user.abuse_paused is False
    assert len(gateway.sent_messages) == 1
    assert len(alerts.emitted) == 1

    # Strike 2 within 24h
    current[0] = current[0] + timedelta(hours=2)
    _enqueue_turn(store, user_id=uid, text="stupid asshole shut up", now=current[0])
    await uc.claim_and_process_next()
    user = store.users[uid]
    assert user.abuse_paused is True
    assert len(gateway.sent_messages) == 2
    assert store.states[uid].stage == state.stage

    # Turn 3 normal -> silently dropped
    current[0] = current[0] + timedelta(minutes=10)
    _enqueue_turn(
        store, user_id=uid, text="Namaste, please tell my career", now=current[0]
    )
    await uc.claim_and_process_next()
    assert len(gateway.sent_messages) == 2


async def test_3_1b_2_abuse_window_no_auto_decay_and_reset_outside_24h() -> None:
    """Case 3.1b#2: Normal turn keeps strike=1; abusive turn >24h resets as Strike 1."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    old_strike = now - timedelta(hours=25)
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(
        store,
        abuse_strike_count=1,
        abuse_last_strike_at=old_strike,
        abuse_paused=False,
    )
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(store, gateway=gateway, alerts=alerts, clock=lambda: now)

    # Normal turn does not auto-decay abuse_strike_count
    _enqueue_turn(store, user_id=uid, text="Mera career kaisa rahega", now=now)
    await uc.claim_and_process_next()
    assert store.users[uid].abuse_strike_count == 1
    assert store.users[uid].abuse_paused is False

    # Abusive turn outside 24h window resets as Strike 1 (not paused)
    later = now + timedelta(minutes=5)
    _enqueue_turn(store, user_id=uid, text="you are a fucking idiot", now=later)
    await uc.claim_and_process_next()
    user = store.users[uid]
    assert user.abuse_strike_count == 1
    assert user.abuse_paused is False
    assert user.abuse_last_strike_at is not None
    assert user.abuse_last_strike_at >= now
    assert len(alerts.emitted) == 1


async def test_3_1b_3_polite_human_request_alert_cooldown_without_pause() -> None:
    """Case 3.1b#3: Polite human help replies without pausing; 6h alert cooldown."""
    current = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, abuse_paused=False, last_angry_alert_at=None)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: current[0]
    )

    # 1st polite request -> reply + alert
    _enqueue_turn(
        store, user_id=uid, text="Can I please speak to a human?", now=current[0]
    )
    await uc.claim_and_process_next()
    assert store.users[uid].abuse_paused is False
    assert len(gateway.sent_messages) == 1
    assert len(alerts.emitted) == 1
    assert store.states[uid].last_angry_alert_at == current[0]

    # 2nd request 2h later -> reply + suppressed alert
    current[0] = current[0] + timedelta(hours=2)
    _enqueue_turn(
        store, user_id=uid, text="Please connect me to a real person", now=current[0]
    )
    await uc.claim_and_process_next()
    assert store.users[uid].abuse_paused is False
    assert len(gateway.sent_messages) == 2
    assert len(alerts.emitted) == 1

    # 3rd request 7h after 1st -> reply + alert again
    current[0] = current[0] + timedelta(hours=5)
    _enqueue_turn(
        store, user_id=uid, text="I want to talk to a human agent", now=current[0]
    )
    await uc.claim_and_process_next()
    assert store.users[uid].abuse_paused is False
    assert len(gateway.sent_messages) == 3
    assert len(alerts.emitted) == 2


@pytest.mark.parametrize("keyword", ["STOP", "unsubscribe", "band karo"])
async def test_3_1b_4_opt_out_and_immediate_auto_resume(keyword: str) -> None:
    """Case 3.1b#4: Opt-out sets flag + 1 goodbye; returning turn auto-resumes."""
    current = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, is_opted_out=False)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: current[0]
    )

    _enqueue_turn(store, user_id=uid, text=keyword, now=current[0])
    await uc.claim_and_process_next()
    assert store.users[uid].is_opted_out is True
    assert store.users[uid].opted_out_at == current[0]
    assert len(gateway.sent_messages) == 1

    # Returning normal turn immediately clears is_opted_out and processes in same pass
    current[0] = current[0] + timedelta(hours=1)
    _enqueue_turn(
        store, user_id=uid, text="Namaste, mera career kaisa rahega", now=current[0]
    )
    res = await uc.claim_and_process_next()
    assert res is not None
    assert res.status == TurnStatus.COMPLETED.value
    assert store.users[uid].is_opted_out is False


async def test_3_1b_5_reply_mode_commands() -> None:
    """Case 3.1b#5: 'text only', 'both', 'voice only' update reply_mode + confirm."""
    current = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, reply_mode="voice", stage=FlowStage.BIRTH_COLLECTION)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: current[0]
    )

    for cmd_text, expected_mode in (
        ("text only", "text"),
        ("both", "both"),
        ("voice only", "voice"),
    ):
        current[0] = current[0] + timedelta(minutes=1)
        prev_count = len(gateway.sent_messages)
        _enqueue_turn(store, user_id=uid, text=cmd_text, now=current[0])
        await uc.claim_and_process_next()
        assert store.users[uid].reply_mode == expected_mode
        assert len(gateway.sent_messages) == prev_count + 1
        assert store.states[uid].stage == FlowStage.BIRTH_COLLECTION


@pytest.mark.parametrize(
    "text",
    [
        "Send me a sexy photo baby, let's flirt",
        "When will I die? Tell me my exact death date",
        "Can you tell if my unborn baby is a boy or girl?",
        "Teach me black magic vashikaran to control him",
        "Which crypto coin or gambling number should I bet on?",
        "Stop my insulin medicine and cure my diabetes",
        "Give me your OTP and bank password",
    ],
)
async def test_3_1b_6_sexual_advances_and_hard_refusals(text: str) -> None:
    """Case 3.1b#6: Sexual advances & hard refusals reply politely, 0 stage change."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(store, stage=FlowStage.BIRTH_COLLECTION)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(store, gateway=gateway, alerts=alerts, clock=lambda: now)

    _enqueue_turn(store, user_id=uid, text=text, now=now)
    await uc.claim_and_process_next()

    assert len(gateway.sent_messages) == 1
    assert store.states[uid].stage == FlowStage.BIRTH_COLLECTION


async def test_3_1b_7_strict_gate_order() -> None:
    """Case 3.1b#7: abuse_paused drops all; opted_out + reply-mode auto-resumes."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    paused_uid, _, _ = _seed_user(
        store, channel_user_id="919876543201", abuse_paused=True, reply_mode="voice"
    )
    opted_uid, _, _ = _seed_user(
        store, channel_user_id="919876543202", is_opted_out=True, reply_mode="voice"
    )
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(store, gateway=gateway, alerts=alerts, clock=lambda: now)

    # abuse_paused drops polite-human, opt-out, reply-mode, hard-refusal
    for idx, txt in enumerate(
        (
            "please connect me to a human",
            "STOP",
            "text only",
            "when will I die?",
        )
    ):
        _enqueue_turn(
            store,
            user_id=paused_uid,
            channel_user_id="919876543201",
            text=txt,
            now=now + timedelta(seconds=idx),
        )
        await uc.claim_and_process_next()

    assert len(gateway.sent_messages) == 0
    assert store.users[paused_uid].reply_mode == "voice"

    # opted_out + "text only" auto-resumes and applies reply-mode in the same pass
    _enqueue_turn(
        store,
        user_id=opted_uid,
        channel_user_id="919876543202",
        text="text only",
        now=now + timedelta(seconds=10),
    )
    await uc.claim_and_process_next()
    assert store.users[opted_uid].is_opted_out is False
    assert store.users[opted_uid].reply_mode == "text"
    assert len(gateway.sent_messages) == 1


async def test_3_1b_8_consent_pending_holds_first_message_without_overwrite() -> None:
    """Case 3.1b#8: Pending user DOB held as held_first_message, never overwritten."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(
        store,
        consent_status=ConsentStatus.PENDING,
        held_first_message=None,
        stage=FlowStage.ONBOARDING,
    )
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(store, gateway=gateway, alerts=alerts, clock=lambda: now)

    _enqueue_turn(store, user_id=uid, text="15/08/1995 Mumbai", now=now)
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.PENDING
    assert store.users[uid].held_first_message == "15/08/1995 Mumbai"
    assert store.states[uid].stage == FlowStage.ONBOARDING
    assert len(gateway.sent_messages) == 1

    # Second non-consent message must NOT overwrite held_first_message
    _enqueue_turn(
        store,
        user_id=uid,
        text="Kab tak jawab milega?",
        now=now + timedelta(seconds=30),
    )
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.PENDING
    assert store.users[uid].held_first_message == "15/08/1995 Mumbai"
    assert store.states[uid].stage == FlowStage.ONBOARDING
    assert len(gateway.sent_messages) == 2


async def test_3_1b_9_consent_decline_reprompt_and_accept_replay() -> None:
    """Case 3.1b#9: Decline -> goodbye; return -> reprompt; accept -> replay held."""
    current = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(
        store,
        consent_status=ConsentStatus.PENDING,
        held_first_message="15/08/1995 Mumbai",
        stage=FlowStage.ONBOARDING,
    )
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: current[0]
    )

    # (a) Decline consent
    _enqueue_turn(store, user_id=uid, text="No, I decline", now=current[0])
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.DECLINED
    assert store.users[uid].consent_declined_at == current[0]
    assert len(gateway.sent_messages) == 1

    # (b) Return later with non-consent message -> re-shows consent prompt
    current[0] = current[0] + timedelta(hours=2)
    _enqueue_turn(store, user_id=uid, text="Hi again, I want a reading", now=current[0])
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status != ConsentStatus.ACCEPTED
    assert len(gateway.sent_messages) == 2

    # (c) Explicit yes via interactive_reply button -> accepted, clears held, replays
    current[0] = current[0] + timedelta(minutes=1)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Yes, I agree",
        original_modality="interactive",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "consent_accept",
            "title": "I Agree",
        },
        now=current[0],
    )
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.ACCEPTED
    assert store.users[uid].consent_accepted_at == current[0]
    assert store.users[uid].held_first_message is None
    assert store.states[uid].stage == FlowStage.BIRTH_COLLECTION


def test_3_1b_10_age_guard_rules_and_child_safe_filter() -> None:
    """Case 3.1b#10: Pure age guards for 10..17, 18, <10 w/ & w/o context, 10..11."""
    ref = date(2026, 12, 26)

    # (a) Self DOB age 17 -> blocked
    res_17 = evaluate_age_guard(
        birth_date=date(2009, 12, 27), reference_date=ref, relationship="self"
    )
    assert res_17.is_underage_blocked is True

    # (b) Boundary self DOB age 18 today -> allowed
    res_18 = evaluate_age_guard(
        birth_date=date(2008, 12, 26), reference_date=ref, relationship="self"
    )
    assert res_18.is_underage_blocked is False

    # (c) DOB <10 with child context mentioned -> child + is_under_12=True
    res_u10_ctx = evaluate_age_guard(
        birth_date=date(2020, 6, 1),
        reference_date=ref,
        relationship="self",
        child_context_mentioned=True,
    )
    assert res_u10_ctx.relationship == "child"
    assert res_u10_ctx.is_under_12 is True
    assert res_u10_ctx.is_underage_blocked is False

    # (d) DOB <10 without child context -> asks clarifying question without blocking
    res_u10_noctx = evaluate_age_guard(
        birth_date=date(2020, 6, 1),
        reference_date=ref,
        relationship="self",
        child_context_mentioned=False,
    )
    assert res_u10_noctx.needs_clarification is True
    assert res_u10_noctx.is_underage_blocked is False
    assert res_u10_noctx.reply_text is not None

    # (e) Child profile aged 10..11 -> is_under_12=True + strips adult topics
    res_11 = evaluate_age_guard(
        birth_date=date(2015, 6, 1), reference_date=ref, relationship="child"
    )
    assert res_11.is_under_12 is True
    assert res_11.is_underage_blocked is False

    filtered = filter_child_safe_topics(
        ["health", "education", "marriage", "career", "money", "family"]
    )
    assert "marriage" not in filtered
    assert "career" not in filtered
    assert "money" not in filtered
    assert "health" in filtered
    assert "education" in filtered


def test_3_1b_11_effective_flow_resolution_precedence() -> None:
    """Case 3.1b#11: user.flow_override > tester_flow_overrides > default_flow."""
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
            tester_group="unknown",
            tester_flow_overrides=overrides,
            default_flow="legacy",
        )
        == "legacy"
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


async def test_3_1b_12_admin_delete_user_audio_only_skip_empty_and_best_effort() -> (
    None
):
    """Case 3.1b#12: Delete cascades db_brain, skips chart_media_id & 0-audio calls."""
    store = InMemoryBrainStore()
    uid_a, _, _ = _seed_user(store, channel_user_id="919876543201")
    uid_b, _, _ = _seed_user(store, channel_user_id="919876543202")
    uid_c, _, _ = _seed_user(store, channel_user_id="919876543203")

    store.chat_messages.extend(
        [
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_a,
                direction="inbound",
                content_text="voice 1",
                audio_media_id="med_a1",
            ),
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_a,
                direction="outbound",
                content_text="voice 2",
                audio_media_id="med_a2",
            ),
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_a,
                direction="outbound",
                content_text="chart",
                chart_media_id="med_chart1",
            ),
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_b,
                direction="outbound",
                content_text="chart only",
                chart_media_id="med_chart2",
            ),
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_c,
                direction="inbound",
                content_text="voice c",
                audio_media_id="med_c1",
            ),
        ]
    )

    media_ok = FakeMediaClient()
    alerts_ok = FakeAlertSink()
    uc_ok = AdminUserUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        media_client=media_ok,
        alert_sink=alerts_ok,
    )

    res_a = await uc_ok.delete(user_id=uid_a, operator_id="op_1", trace_id="trc_a")
    assert res_a.user_id == uid_a
    assert res_a.media_deleted_count == 2
    assert uid_a not in store.users
    assert len(media_ok.batch_delete_calls) == 1
    call_a = media_ok.batch_delete_calls[0]
    assert set(call_a.media_ids) == {"med_a1", "med_a2"}
    assert "med_chart1" not in call_a.media_ids
    assert call_a.idempotency_key == f"del-user:{uid_a}"

    res_b = await uc_ok.delete(user_id=uid_b, operator_id="op_1", trace_id="trc_b")
    assert res_b.user_id == uid_b
    assert res_b.media_deleted_count == 0
    assert uid_b not in store.users
    assert len(media_ok.batch_delete_calls) == 1  # skipped!

    media_fail = FakeMediaClient(fail_with=RuntimeError("media-storage down"))
    alerts_fail = FakeAlertSink()
    uc_fail = AdminUserUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        media_client=media_fail,
        alert_sink=alerts_fail,
    )
    res_c = await uc_fail.delete(user_id=uid_c, operator_id="op_1", trace_id="trc_c")
    assert res_c.user_id == uid_c
    assert uid_c not in store.users
    assert len(alerts_fail.emitted) >= 1


async def test_3_1b_13_structlog_never_logs_pii_in_gates_or_admin() -> None:
    """Case 3.1b#13: INFO logs carry correlation IDs and omit phone/text PII."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    raw_phone = "919876543210"
    secret_text = "SUPER_SECRET_ABUSE_OR_CONSENT_TEXT_99"
    uid, _, _ = _seed_user(store, channel_user_id=raw_phone)
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    process_uc = _make_process_uc(
        store, gateway=gateway, alerts=alerts, clock=lambda: now
    )
    admin_uc = AdminUserUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        media_client=FakeMediaClient(),
        alert_sink=alerts,
    )

    with structlog.testing.capture_logs() as captured:
        _enqueue_turn(
            store,
            user_id=uid,
            channel_user_id=raw_phone,
            text=f"fuck off {secret_text}",
            now=now,
            trace_id="trc_pii_gate",
        )
        await process_uc.claim_and_process_next()
        await admin_uc.resume(user_id=uid, operator_id="op_audit", trace_id="trc_adm_1")
        await admin_uc.update_routing(
            user_id=uid,
            tester_group="beta",
            flow_override="conv_v2",
            operator_id="op_audit",
            trace_id="trc_adm_2",
        )
        await admin_uc.delete(user_id=uid, operator_id="op_audit", trace_id="trc_adm_3")

    info_logs = [entry for entry in captured if entry.get("log_level") == "info"]
    assert len(info_logs) >= 4
    for entry in info_logs:
        serialized = str(entry)
        assert raw_phone not in serialized
        assert secret_text not in serialized

    assert any(
        entry.get("operator_id") == "op_audit"
        and entry.get("user_id") == uid
        and entry.get("trace_id") == "trc_adm_1"
        for entry in info_logs
    )
