"""Unit tests for Task 3.2c: script_splitter & TTS fallback (3.2c#01-#05)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time
from typing import Any

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
    SentMessageCall,
)
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.compaction_service import CompactionService
from conversation_brain.application.reading_orchestrator import (
    ReadingExecutionRequest,
    ReadingOrchestrator,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.script_splitter import (
    split_text_chunks,
    split_voice_script,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import SendMessageResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


class _ScriptedVoiceClient:
    """Fake VoiceSpeechClient recording parallel calls and per-part outcomes."""

    def __init__(
        self,
        outcomes_by_part: dict[int, dict[str, Any] | Exception] | None = None,
        delay_sec: float = 0.0,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.outcomes_by_part = outcomes_by_part or {}
        self.delay_sec = delay_sec
        self.in_flight = 0
        self.max_in_flight = 0

    async def generate_tts(
        self,
        *,
        text: str,
        language: str,
        priority: str,
        turn_id: str,
        part_index: int,
        protected_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "text": text,
                "language": language,
                "priority": priority,
                "turn_id": turn_id,
                "part_index": part_index,
                "protected_terms": protected_terms,
            }
        )
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay_sec > 0:
                await asyncio.sleep(self.delay_sec)
            outcome = self.outcomes_by_part.get(part_index)
            if isinstance(outcome, Exception):
                raise outcome
            if outcome is not None:
                return outcome
            return {
                "status": "Success",
                "audio_media_id": f"med_tts_p{part_index}",
                "audio_duration_sec": 35.0,
            }
        finally:
            self.in_flight -= 1


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_paid_request(
    store: InMemoryBrainStore,
    *,
    reply_mode: str = "voice",
    language: str = "hinglish",
    display_name: str = "Ananya Verma",
    question: str = "Meri naukri aur promotion ka samay bataiye",
) -> ReadingExecutionRequest:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    tid = generate_id("trn_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode=reply_mode,
        language=language,
    )
    profile = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name=display_name,
        birth_date=date(1992, 8, 15),
        birth_time=time(14, 30),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_1",
        chart_media_id="med_chart_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.users[uid] = user
    store.profiles[pid] = profile
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.GENERATING_READING,
        has_received_free_overview=True,
    )
    item = TurnQueueItem(
        turn_id=tid,
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"turn_id": tid, "items": [{"item_index": 0, "text": question}]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.PROCESSING,
    )
    store.turn_queue[tid] = item
    return ReadingExecutionRequest(
        user=user,
        profile=profile,
        item=item,
        action_type="deep_question",
        question=question,
        topic="career",
    )


def _make_orchestrator(
    *,
    store: InMemoryBrainStore,
    gateway: FakeMessagingGatewayClient,
    orders: FakeOrdersClient,
    llm: FakeLlmClient,
    voice: _ScriptedVoiceClient,
    alerts: FakeAlertSink,
    config_overrides: dict[str, Any] | None = None,
) -> ReadingOrchestrator:
    config_store = _make_config_store(config_overrides)

    def uow_factory() -> InMemoryBrainUnitOfWork:
        return InMemoryBrainUnitOfWork(store)

    compaction = CompactionService(
        llm_client=llm,
        alert_sink=alerts,
    )
    return ReadingOrchestrator(
        uow_factory=uow_factory,
        gateway_client=gateway,
        orders_client=orders,
        astrology_client=FakeAstrologyClient(),
        llm_client=llm,
        scripture_port=FakeScriptureAdapter(),
        compaction_service=compaction,
        alert_sink=alerts,
        config_store=config_store,
        voice_client=voice,
        clock=lambda: FIXED_NOW,
    )


async def test_3_2c_01_parallel_tts_split_and_part2_text_fallback() -> None:
    """Case 3.2c#01: 5,200-char script splits into 2 parallel TTS calls; P2 fallback."""
    store = InMemoryBrainStore()
    req = _seed_paid_request(store, reply_mode="voice", language="hinglish")
    part1_text = ("Aapki kundli mein Guru ki dasha shubh hai. " * 70).strip()
    part2_text = (
        "Shani ka gochar aapko dhairya rakhne ki salah deta hai. " * 50
    ).strip()
    full_script = f"{part1_text}\n\n{part2_text}"
    assert len(full_script) > 5000

    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": full_script},
        {"status": "Success", "result_text": "• SAAR: Patience & steady progress"},
    ]
    voice = _ScriptedVoiceClient(
        outcomes_by_part={
            1: {
                "status": "Success",
                "audio_media_id": "med_tts_p1",
                "audio_duration_sec": 62.0,
            },
            2: {
                "status": "Provider Failed / Retry Exhausted",
                "error": {"code": "PROVIDER_FAILED", "message": "TTS down"},
            },
        },
        delay_sec=0.02,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    alerts = FakeAlertSink()

    orchestrator = _make_orchestrator(
        store=store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        voice=voice,
        alerts=alerts,
    )
    await orchestrator.execute_reading(req)

    # Verify split into 2 segments each <= 4000 chars, called in parallel
    assert len(voice.calls) == 2
    assert voice.max_in_flight == 2
    for call in voice.calls:
        assert len(call["text"]) <= 4000
        assert call["priority"] == "paid"
        assert call["protected_terms"] == ["Ananya Verma"]
        assert call["turn_id"] == req.item.turn_id
    assert {call["part_index"] for call in voice.calls} == {1, 2}

    # Part 1 sent as voice, Part 2 fell back to text, SAAR delivered
    p1_msgs = [m for m in gateway.sent_messages if ":p1:" in m.idempotency_key]
    p2_msgs = [m for m in gateway.sent_messages if ":p2:" in m.idempotency_key]
    saar_msgs = [m for m in gateway.sent_messages if ":saar:" in m.idempotency_key]
    assert len(p1_msgs) == 1
    assert p1_msgs[0].message_type == "voice"
    assert p1_msgs[0].media_id == "med_tts_p1"
    assert len(p2_msgs) == 1
    assert p2_msgs[0].message_type == "text"
    assert p2_msgs[0].text is not None and "Shani ka gochar" in p2_msgs[0].text
    assert len(saar_msgs) == 1
    assert "SAAR" in (saar_msgs[0].text or "")


def test_3_2c_02_script_splitter_and_text_chunks_boundaries() -> None:
    """Case 3.2c#02: Boundary checks for split_voice_script and split_text_chunks."""
    # (a) Short 250-char script
    short = "A" * 250
    assert split_voice_script(short, max_chars=4000) == [short]
    assert split_text_chunks(short, max_chars=4096) == [short]

    # (b) Exact boundary 4,000 chars
    exact_voice = "B" * 4000
    assert split_voice_script(exact_voice, max_chars=4000) == [exact_voice]
    exact_text = "C" * 4096
    assert split_text_chunks(exact_text, max_chars=4096) == [exact_text]

    # (c) 4,001+ chars with paragraph/sentence breaks
    p1 = ("Yeh pehla vichar hai. " * 120).strip()  # ~2640 chars
    p2 = ("Yeh doosra vichar hai. " * 120).strip()  # ~2760 chars
    combined = f"{p1}\n\n{p2}"
    voice_parts = split_voice_script(combined, max_chars=4000)
    assert len(voice_parts) == 2
    assert all(len(p) <= 4000 for p in voice_parts)
    assert "Yeh pehla vichar hai." in voice_parts[0]
    assert "Yeh doosra vichar hai." in voice_parts[1]

    # (d) Unbroken 8,500-char block with no newlines/punctuation
    unbroken = "x" * 8500
    unbroken_voice = split_voice_script(unbroken, max_chars=4000)
    assert len(unbroken_voice) == 3
    assert all(len(p) <= 4000 for p in unbroken_voice)
    assert "".join(unbroken_voice) == unbroken

    unbroken_text = split_text_chunks(unbroken, max_chars=4096)
    assert len(unbroken_text) == 3
    assert all(len(p) <= 4096 for p in unbroken_text)
    assert "".join(unbroken_text) == unbroken


@pytest.mark.parametrize(
    ("reply_mode", "language", "english_voice_enabled", "expect_tts", "expect_both"),
    [
        ("text", "hinglish", False, False, False),
        ("voice", "english", False, False, False),
        ("both", "hinglish", False, True, True),
    ],
)
async def test_3_2c_03_reply_mode_and_language_voice_gating(
    reply_mode: str,
    language: str,
    english_voice_enabled: bool,
    expect_tts: bool,
    expect_both: bool,
) -> None:
    """Case 3.2c#03: text/disabled-english skip TTS; both delivers voice and text."""
    store = InMemoryBrainStore()
    req = _seed_paid_request(store, reply_mode=reply_mode, language=language)
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Shubh samay aa raha hai."},
        {"status": "Success", "result_text": "• SAAR: Shubh samay"},
    ]
    voice = _ScriptedVoiceClient()
    gateway = FakeMessagingGatewayClient()
    orchestrator = _make_orchestrator(
        store=store,
        gateway=gateway,
        orders=FakeOrdersClient(),
        llm=llm,
        voice=voice,
        alerts=FakeAlertSink(),
        config_overrides={"english_voice_enabled": english_voice_enabled},
    )
    await orchestrator.execute_reading(req)

    if not expect_tts:
        assert voice.calls == []
        p1_msgs = [m for m in gateway.sent_messages if ":p1:" in m.idempotency_key]
        assert len(p1_msgs) == 1
        assert p1_msgs[0].message_type == "text"
        assert len(p1_msgs[0].text or "") <= 4096
    elif expect_both:
        assert len(voice.calls) == 1
        msg_types = [
            m.message_type for m in gateway.sent_messages if ":p1:" in m.idempotency_key
        ]
        assert "voice" in msg_types
        assert "text" in msg_types


@pytest.mark.parametrize(
    ("outcome", "expect_alert"),
    [
        ({"status": "Provider Failed / Retry Exhausted"}, False),
        ({"status": "Budget Exceeded"}, True),
        ({"status": "Service Disabled"}, True),
        (httpx.ReadTimeout("timeout >185s"), False),
    ],
)
async def test_3_2c_04_tts_failure_modes_zero_retry_and_alerts(
    outcome: dict[str, Any] | Exception,
    expect_alert: bool,
) -> None:
    """Case 3.2c#04: Zero Brain TTS retries, text fallback, budget/disabled alerts."""
    store = InMemoryBrainStore()
    req = _seed_paid_request(store, reply_mode="voice", language="hinglish")
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Kundli reading text fallback check."},
        {"status": "Success", "result_text": "• SAAR: Ok"},
    ]
    voice = _ScriptedVoiceClient(outcomes_by_part={1: outcome})
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()

    orchestrator = _make_orchestrator(
        store=store,
        gateway=gateway,
        orders=FakeOrdersClient(),
        llm=llm,
        voice=voice,
        alerts=alerts,
    )
    await orchestrator.execute_reading(req)

    # Zero Brain-side retries for voice-speech
    assert len(voice.calls) == 1
    p1_msgs = [m for m in gateway.sent_messages if ":p1:" in m.idempotency_key]
    assert len(p1_msgs) == 1
    assert p1_msgs[0].message_type == "text"
    if expect_alert:
        assert len(alerts.emitted) >= 1
    else:
        assert not [a for a in alerts.emitted if "tts" in a.category.lower()]


async def test_3_2c_05_post_commit_part2_retry_keys_fallback_alert_and_uncertain() -> (
    None
):
    """Case 3.2c#05: Part 2 retries with distinct keys, fallback/alert, no Uncertain."""
    long_script = f"{'Part1. ' * 20}\n\n{'Part2. ' * 20}"

    # (a) Failed twice then Accepted on 3rd attempt (distinct keys a1, a2, a3)
    store_a = InMemoryBrainStore()
    req_a = _seed_paid_request(store_a, reply_mode="text")
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": long_script},
        {"status": "Success", "result_text": "• SAAR"},
    ]
    gw_a = FakeMessagingGatewayClient()
    p2_attempts_a: list[str] = []

    def handler_a(call: SentMessageCall) -> SendMessageResult:
        if ":p2:" in call.idempotency_key:
            p2_attempts_a.append(call.idempotency_key)
            if len(p2_attempts_a) <= 2:
                return SendMessageResult(status="Failed", failure_reason="temp")
        return SendMessageResult(status="Accepted", message_id="msg_ok")

    gw_a.send_handler = handler_a
    await _make_orchestrator(
        store=store_a,
        gateway=gw_a,
        orders=FakeOrdersClient(),
        llm=llm_a,
        voice=_ScriptedVoiceClient(),
        alerts=FakeAlertSink(),
    ).execute_reading(req_a)

    assert len(p2_attempts_a) == 3
    assert len(set(p2_attempts_a)) == 3
    assert p2_attempts_a[0].endswith(":a1")
    assert p2_attempts_a[1].endswith(":a2")
    assert p2_attempts_a[2].endswith(":a3")

    # (b) Voice Part 2 fails 3 times, text fallback succeeds
    store_b = InMemoryBrainStore()
    req_b = _seed_paid_request(store_b, reply_mode="voice", language="hinglish")
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": f"{'A' * 2500}\n\n{'B' * 2500}"},
        {"status": "Success", "result_text": "• SAAR"},
    ]
    gw_b = FakeMessagingGatewayClient()
    p2_calls_b: list[SentMessageCall] = []

    def handler_b(call: SentMessageCall) -> SendMessageResult:
        if ":p2:" in call.idempotency_key:
            p2_calls_b.append(call)
            if call.message_type == "voice":
                return SendMessageResult(status="Failed", failure_reason="media_err")
        return SendMessageResult(status="Accepted", message_id="msg_fb")

    gw_b.send_handler = handler_b
    alerts_b = FakeAlertSink()
    await _make_orchestrator(
        store=store_b,
        gateway=gw_b,
        orders=FakeOrdersClient(),
        llm=llm_b,
        voice=_ScriptedVoiceClient(),
        alerts=alerts_b,
    ).execute_reading(req_b)
    assert any(c.message_type == "text" for c in p2_calls_b)

    # (c) Voice Part 2 fails 3 times AND text fallback also fails -> Ops alert
    store_c = InMemoryBrainStore()
    req_c = _seed_paid_request(store_c, reply_mode="voice", language="hinglish")
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": f"{'A' * 2500}\n\n{'B' * 2500}"},
        {"status": "Success", "result_text": "• SAAR"},
    ]
    gw_c = FakeMessagingGatewayClient()

    def handler_c(call: SentMessageCall) -> SendMessageResult:
        if ":p2:" in call.idempotency_key:
            return SendMessageResult(status="Failed", failure_reason="down")
        return SendMessageResult(status="Accepted", message_id="msg_ok")

    gw_c.send_handler = handler_c
    alerts_c = FakeAlertSink()
    await _make_orchestrator(
        store=store_c,
        gateway=gw_c,
        orders=FakeOrdersClient(),
        llm=llm_c,
        voice=_ScriptedVoiceClient(),
        alerts=alerts_c,
    ).execute_reading(req_c)
    assert len(alerts_c.emitted) >= 1

    # (d) Part 2 returns Uncertain -> NEVER retried
    store_d = InMemoryBrainStore()
    req_d = _seed_paid_request(store_d, reply_mode="text")
    llm_d = FakeLlmClient()
    llm_d.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": long_script},
        {"status": "Success", "result_text": "• SAAR"},
    ]
    gw_d = FakeMessagingGatewayClient()
    p2_uncertain: list[str] = []

    def handler_d(call: SentMessageCall) -> SendMessageResult:
        if ":p2:" in call.idempotency_key:
            p2_uncertain.append(call.idempotency_key)
            return SendMessageResult(status="Uncertain", message_id="msg_u2")
        return SendMessageResult(status="Accepted", message_id="msg_ok")

    gw_d.send_handler = handler_d
    await _make_orchestrator(
        store=store_d,
        gateway=gw_d,
        orders=FakeOrdersClient(),
        llm=llm_d,
        voice=_ScriptedVoiceClient(),
        alerts=FakeAlertSink(),
    ).execute_reading(req_d)
    assert len(p2_uncertain) == 1
