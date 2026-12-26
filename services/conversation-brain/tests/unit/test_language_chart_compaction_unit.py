"""Unit tests for Task 3.2a: Language, chart reuse, compaction & PII logs."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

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
from conversation_brain.domain.compaction_rules import merge_long_term_memory
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import AstrologyError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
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


def _seed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.POST_OVERVIEW,
    channel_user_id: str = "919876543210",
    language: str = "hinglish",
    language_locked: bool = False,
) -> tuple[str, UserAccount, ConversationState]:
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id=channel_user_id,
        consent_status=ConsentStatus.ACCEPTED,
        language=language,
        language_locked=language_locked,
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
    channel_user_id: str = "919876543210",
) -> str:
    tid = generate_id("trn_")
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
        channel_user_id=channel_user_id,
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
    astrology: FakeAstrologyClient | None = None,
    orders: FakeOrdersClient | None = None,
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
        astrology_client=astrology or FakeAstrologyClient(),
        orders_client=orders or FakeOrdersClient(),
        media_client=media or FakeMediaClient(),
        clock=lambda: FIXED_NOW,
    )


async def test_3_2a_8_smart_language_switching_and_locking() -> None:
    """Case 3.2a#8: 2-turn language button, Hinglish reset & explicit lock."""
    # (a) 2 consecutive English messages -> switch button -> tap locks English
    store_a = InMemoryBrainStore()
    uid_a, _, _ = _seed_user(store_a)
    gw_a = FakeMessagingGatewayClient()
    uc_a = _make_use_case(store_a, gateway=gw_a)

    _enqueue_turn(
        store_a, user_id=uid_a, text="Hello, how is my career looking this year?"
    )
    await uc_a.claim_and_process_next()
    assert store_a.users[uid_a].non_hinglish_streak == 1
    assert gw_a.sent_messages[-1].interactive is None

    _enqueue_turn(
        store_a, user_id=uid_a, text="Could you please check my promotion timing?"
    )
    await uc_a.claim_and_process_next()
    assert store_a.users[uid_a].non_hinglish_streak == 2
    assert gw_a.sent_messages[-1].interactive is not None

    _enqueue_turn(
        store_a,
        user_id=uid_a,
        text="Switch to English",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "lang_switch_english",
            "title": "English",
        },
    )
    await uc_a.claim_and_process_next()
    assert store_a.users[uid_a].language == "english"
    assert store_a.users[uid_a].language_locked is True
    assert store_a.users[uid_a].non_hinglish_streak == 0

    # Subsequent turn never shows switch button again
    _enqueue_turn(store_a, user_id=uid_a, text="Thank you, what about next month?")
    await uc_a.claim_and_process_next()
    assert gw_a.sent_messages[-1].interactive is None

    # (b) English -> Hinglish -> English resets streak (no switch button)
    store_b = InMemoryBrainStore()
    uid_b, _, _ = _seed_user(store_b)
    gw_b = FakeMessagingGatewayClient()
    uc_b = _make_use_case(store_b, gateway=gw_b)

    _enqueue_turn(
        store_b, user_id=uid_b, text="Please tell me about my career prospects."
    )
    await uc_b.claim_and_process_next()
    assert store_b.users[uid_b].non_hinglish_streak == 1

    _enqueue_turn(store_b, user_id=uid_b, text="Mera kaam kab theek hoga pandit ji?")
    await uc_b.claim_and_process_next()
    assert store_b.users[uid_b].non_hinglish_streak == 0

    _enqueue_turn(store_b, user_id=uid_b, text="When will things improve at work?")
    await uc_b.claim_and_process_next()
    assert store_b.users[uid_b].non_hinglish_streak == 1
    assert gw_b.sent_messages[-1].interactive is None

    # (c) 2 consecutive Devanagari Hindi messages -> Hindi switch button
    store_c = InMemoryBrainStore()
    uid_c, _, _ = _seed_user(store_c)
    gw_c = FakeMessagingGatewayClient()
    uc_c = _make_use_case(store_c, gateway=gw_c)

    _enqueue_turn(store_c, user_id=uid_c, text="नमस्ते पंडित जी, मेरे करियर के बारे में बताइए।")
    await uc_c.claim_and_process_next()
    assert store_c.users[uid_c].non_hinglish_streak == 1

    _enqueue_turn(store_c, user_id=uid_c, text="मेरी नौकरी में तरक्की कब होगी?")
    await uc_c.claim_and_process_next()
    assert store_c.users[uid_c].non_hinglish_streak == 2
    assert gw_c.sent_messages[-1].interactive is not None

    # (d) Explicit "Please reply in English" locks immediately on turn 1
    store_d = InMemoryBrainStore()
    uid_d, _, _ = _seed_user(store_d)
    uc_d = _make_use_case(store_d, gateway=FakeMessagingGatewayClient())
    _enqueue_turn(store_d, user_id=uid_d, text="Please reply in English")
    await uc_d.claim_and_process_next()
    assert store_d.users[uid_d].language == "english"
    assert store_d.users[uid_d].language_locked is True


async def test_3_2a_9_reusable_chart_media_id_lifecycle() -> None:
    """Case 3.2a#9: Reuse chart_media_id, regen on 410/404, apologize on 502."""
    # (a) Active media -> reuses med_old directly without astrology call
    store_a = InMemoryBrainStore()
    uid_a, user_a, _ = _seed_user(store_a)
    prof_a = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_a,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        kundli_id="knd_1",
        chart_media_id="med_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_a.profiles[prof_a.profile_id] = prof_a
    user_a.active_profile_id = prof_a.profile_id

    gw_a = FakeMessagingGatewayClient()
    media_a = FakeMediaClient()
    media_a.media_status_by_id["med_old"] = "active"
    astro_a = FakeAstrologyClient()
    orders_a = FakeOrdersClient()
    uc_a = _make_use_case(
        store_a, gateway=gw_a, astrology=astro_a, orders=orders_a, media=media_a
    )

    _enqueue_turn(store_a, user_id=uid_a, text="Meri kundli chart image bhej dijiye")
    await uc_a.claim_and_process_next()

    assert len(media_a.info_calls) == 1
    assert len(astro_a.chart_image_calls) == 0
    assert len(orders_a.spend_calls) == 0
    assert any(m.media_id == "med_old" for m in gw_a.sent_messages)

    # (b) Expired media (410) -> force_regenerate=True, updates chart_media_id
    store_b = InMemoryBrainStore()
    uid_b, user_b, _ = _seed_user(store_b)
    prof_b = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_b,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        kundli_id="knd_1",
        chart_media_id="med_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_b.profiles[prof_b.profile_id] = prof_b
    user_b.active_profile_id = prof_b.profile_id

    gw_b = FakeMessagingGatewayClient()
    media_b = FakeMediaClient()
    media_b.media_status_by_id["med_old"] = "expired"
    astro_b = FakeAstrologyClient()
    uc_b = _make_use_case(store_b, gateway=gw_b, astrology=astro_b, media=media_b)

    _enqueue_turn(store_b, user_id=uid_b, text="Please send my kundli chart")
    await uc_b.claim_and_process_next()

    assert len(astro_b.chart_image_calls) == 1
    assert astro_b.chart_image_calls[0]["kundli_id"] == "knd_1"
    assert astro_b.chart_image_calls[0]["force_regenerate"] is True
    new_mid = store_b.profiles[prof_b.profile_id].chart_media_id
    assert new_mid is not None and new_mid != "med_old"
    assert any(m.media_id == new_mid for m in gw_b.sent_messages)

    # (c) 502 Image Storage Failed -> warm apology + Ops alert, 0 credits
    store_c = InMemoryBrainStore()
    uid_c, user_c, _ = _seed_user(store_c)
    prof_c = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid_c,
        relationship="self",
        birth_date=date(1992, 8, 15),
        birth_time=time(10, 0, 0),
        kundli_id="knd_1",
        chart_media_id="med_old",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store_c.profiles[prof_c.profile_id] = prof_c
    user_c.active_profile_id = prof_c.profile_id

    gw_c = FakeMessagingGatewayClient()
    media_c = FakeMediaClient()
    media_c.media_status_by_id["med_old"] = "not_found"
    astro_c = FakeAstrologyClient()
    astro_c.chart_image_error = AstrologyError(
        "Image storage failed",
        status_code=502,
        domain_status="Image Storage Failed",
    )
    alerts_c = FakeAlertSink()
    orders_c = FakeOrdersClient()
    uc_c = _make_use_case(
        store_c,
        gateway=gw_c,
        astrology=astro_c,
        orders=orders_c,
        media=media_c,
        alert_sink=alerts_c,
    )

    _enqueue_turn(store_c, user_id=uid_c, text="Send my kundli chart")
    await uc_c.claim_and_process_next()

    assert len(alerts_c.emitted) >= 1
    assert len(orders_c.spend_calls) == 0
    assert len(gw_c.sent_messages) >= 1


async def test_3_2a_10_context_compaction_threshold_and_llm_failure() -> None:
    """Case 3.2a#10: <60% skip; >=60% compacts oldest; LLM failure degrades."""
    # (a) Below 60% threshold -> 0 compaction LLM calls
    store_a = InMemoryBrainStore()
    uid_a, _, _ = _seed_user(store_a)
    for i in range(4):
        store_a.chat_messages.append(
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_a,
                direction="inbound",
                content_text=f"Short message {i}",
                token_estimate=50,
            )
        )
    llm_a = FakeLlmClient()
    uc_a = _make_use_case(
        store_a,
        gateway=FakeMessagingGatewayClient(),
        llm=llm_a,
    )
    _enqueue_turn(store_a, user_id=uid_a, text="Namaste")
    await uc_a.claim_and_process_next()

    assert not any(c["task_type"] == "context_empathy" for c in llm_a.calls)
    assert len(store_a.compacted_summaries) == 0

    # (b) >= 60% threshold -> compacts oldest, keeps recent uncompacted, writes csum_*
    store_b = InMemoryBrainStore()
    uid_b, _, _ = _seed_user(store_b)
    seeded_ids: list[str] = []
    for i in range(8):
        cid = generate_id("cmsg_")
        seeded_ids.append(cid)
        store_b.chat_messages.append(
            ChatMessage(
                id=cid,
                user_id=uid_b,
                direction="inbound" if i % 2 == 0 else "outbound",
                content_text=f"Historical conversation message {i}",
                token_estimate=1500,
            )
        )
    llm_b = FakeLlmClient()
    uc_b = _make_use_case(
        store_b,
        gateway=FakeMessagingGatewayClient(),
        llm=llm_b,
    )
    _enqueue_turn(store_b, user_id=uid_b, text="Aage kya karna chahiye?")
    await uc_b.claim_and_process_next()

    compaction_calls = [
        c
        for c in llm_b.calls
        if c["task_type"] == "context_empathy"
        and c["expected_output_format"] == "plain_text"
    ]
    assert len(compaction_calls) == 1
    assert len(store_b.compacted_summaries) == 1
    summary = store_b.compacted_summaries[0]
    assert summary.id.startswith("csum_")
    assert summary.compacted_through_message_id.startswith("cmsg_")
    compacted_flags = [
        m.is_compacted for m in store_b.chat_messages if m.id in seeded_ids
    ]
    assert compacted_flags[0] is True
    assert compacted_flags[-1] is False

    # (c) LLM failure during compaction -> uncompacted, alert, turn continues
    store_c = InMemoryBrainStore()
    uid_c, _, _ = _seed_user(store_c)
    for i in range(8):
        store_c.chat_messages.append(
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_c,
                direction="inbound",
                content_text=f"Long message {i}",
                token_estimate=1500,
            )
        )
    llm_c = FakeLlmClient(fail_with=RuntimeError("LLM unavailable"))
    alerts_c = FakeAlertSink()
    gw_c = FakeMessagingGatewayClient()
    uc_c = _make_use_case(store_c, gateway=gw_c, llm=llm_c, alert_sink=alerts_c)

    tid_c = _enqueue_turn(store_c, user_id=uid_c, text="Mera sawaal suno")
    result_c = await uc_c.claim_and_process_next()

    assert result_c is not None
    assert store_c.turn_queue[tid_c].status == TurnStatus.COMPLETED
    assert len(store_c.compacted_summaries) == 0
    assert all(not m.is_compacted for m in store_c.chat_messages)
    assert len(alerts_c.emitted) >= 1


def test_3_2a_11_long_term_memory_dedup_and_14_fact_cap() -> None:
    """Case 3.2a#11: UserLongTermMemory deduplicates & caps facts_json at <= 14."""
    existing_facts = [f"Fact {i}" for i in range(1, 15)]
    memory = UserLongTermMemory(
        user_id="usr_mem_1",
        facts_json=list(existing_facts),
        core_worry="Old worry",
        current_mood="neutral",
    )

    updated = merge_long_term_memory(
        memory,
        new_facts=["Fact 14", "Fact 15", "Fact 16", "Fact 15"],
        core_worry="Career stability",
        current_mood="anxious",
    )

    assert len(updated.facts_json) <= 14
    assert len(set(updated.facts_json)) == len(updated.facts_json)
    assert "Fact 15" in updated.facts_json
    assert "Fact 16" in updated.facts_json
    assert updated.core_worry == "Career stability"
    assert updated.current_mood == "anxious"


async def test_3_2a_12_structlog_pii_hygiene_across_3_2a_flows() -> None:
    """Case 3.2a#12: INFO logs contain trace/user/turn/stage and NEVER leak PII."""
    store = InMemoryBrainStore()
    uid, _, _ = _seed_user(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        channel_user_id="919876543210",
    )
    gw = FakeMessagingGatewayClient()
    astro = FakeAstrologyClient()
    orders = FakeOrdersClient()
    media = FakeMediaClient()
    uc = _make_use_case(store, gateway=gw, astrology=astro, orders=orders, media=media)

    raw_msg = "Mera naam Ramesh Sharma hai, 15-08-1992, 10:00 AM, Jaipur"
    with structlog.testing.capture_logs() as captured:
        _enqueue_turn(
            store,
            user_id=uid,
            text=raw_msg,
            channel_user_id="919876543210",
        )
        await uc.claim_and_process_next()

    assert len(captured) >= 1
    assert len(store.profiles) == 1
    info_logs = [entry for entry in captured if entry.get("log_level") == "info"]
    assert any(
        "user_id" in entry
        and "turn_id" in entry
        and "trace_id" in entry
        and "stage" in entry
        for entry in info_logs
    )
    serialized = " ".join(str(entry) for entry in info_logs)
    assert "919876543210" not in serialized
    assert "Ramesh Sharma" not in serialized
    assert raw_msg not in serialized
