"""Unit tests for C3.4-fix2: close C3 re-verify gaps.

Covers approved unit cases from docs/build/phases/C3/C3.4-fix2/cases.md:
- C3.4-fix2-01: Typed "Confirm" with topic and no worry is never stored as worry
- C3.4-fix2-02: Other bare confirmations are never stored as worry either
- C3.4-fix2-03: Confirm plus a stated worry still stores the worry
- C3.4-fix2-04: probe_count 2 starts the reading without the button text
- C3.4-fix2-05: Unexpected exceptions propagate out of confirm_profile()
- C3.4-fix2-06: Astrology domain errors keep the existing fallback
- C3.4-fix2-07: Real HttpAstrologyClient failures reach the graceful fallback
- C3.4-fix2-08: Unexpected error fails the turn attempt without a success reply
- C3.4-fix2-12: Root ruff config excludes .claude
- C3.4-fix2-15: Confirm words plus filler words are never stored as worry
- C3.4-fix2-16: A worry stated alongside filler words is still stored
- C3.4-fix2-17: Filler-only replies not read as confirming are never stored
- C3.4-fix2-18: Emoji-decorated confirmations are never stored
- C3.4-fix2-19: Bare confirm with nothing saved still asks for the topic
- C3.4-fix2-20: Confirm plus worry with nothing saved keeps the worry
- C3.4-fix2-21: A worry with an emoji is still stored
"""

from __future__ import annotations

import asyncio
import tomllib
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from conversation_brain.adapters.clients.astrology_client import HttpAstrologyClient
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
from conversation_brain.application.birth_collection_service import (
    BirthCollectionService,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.copy.catalog import MessageKey, render_reply
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    AstrologyLocationError,
    AstrologyNotFoundError,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from conversation_brain.worker.runner import BrainWorkerRunner
from shared.config_store import RuntimeConfigStore
from shared.http_client import SharedHttpClient
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)
REPO_ROOT = Path(__file__).resolve().parents[4]

# D-090 Hinglish copy for a bare confirm with a topic saved and no worry.
ASK_WORRY_HINGLISH = (
    "Dhanyawad! Aapki janam kundli taiyaar ho gayi hai. "
    "Is vishay mein aapki sabse badi chinta ya sawaal kya hai?"
)
CONFIRM_TAP = {"id": "birth_confirm", "title": "Confirm"}


def _seed(
    store: InMemoryBrainStore,
    *,
    probing: dict[str, Any] | None = None,
    language: str = "hinglish",
) -> tuple[UserAccount, ConversationState, BirthProfile]:
    uid = generate_id("usr_")
    profile = BirthProfile(
        profile_id=generate_id("prf_"),
        user_id=uid,
        relationship="self",
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=time(19, 30),
        time_accuracy="Exact",
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM,
        readback_count=1,
    )
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="goal_guided",
        language=language,
        reply_mode="text",
        active_profile_id=profile.profile_id,
    )
    state = ConversationState(
        user_id=uid,
        active_flow="goal_guided",
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
        probing_state_json=dict(probing or {}),
    )
    store.users[uid] = user
    store.states[uid] = state
    store.profiles[profile.profile_id] = profile
    store.memories[uid] = UserLongTermMemory(user_id=uid, facts_json=[])
    return user, state, profile


def _enqueue(
    store: InMemoryBrainStore,
    user_id: str,
    text: str = "",
    interactive_reply: dict[str, Any] | None = None,
) -> TurnQueueItem:
    tid = generate_id("trn_")
    entry: dict[str, Any] = {"type": "text", "text": text}
    if interactive_reply is not None:
        # The gateway sends the button title as text alongside the reply object.
        entry = {
            "type": "interactive",
            "text": text or str(interactive_reply["title"]),
            "interactive_reply": interactive_reply,
        }
    item = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={
            "turn_id": tid,
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "items": [entry],
        },
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
    )
    store.turn_queue[tid] = item
    return item


def _use_case(
    store: InMemoryBrainStore,
    *,
    llm: FakeLlmClient | None = None,
    astrology: Any = None,
    uow_factory: Any = None,
) -> tuple[ProcessTurnUseCase, FakeMessagingGatewayClient]:
    gateway = FakeMessagingGatewayClient()
    use_case = ProcessTurnUseCase(
        uow_factory=uow_factory or (lambda: InMemoryBrainUnitOfWork(store)),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        llm_client=llm or FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astrology or FakeAstrologyClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        stage_guard=StageTransitionGuard(strict=True),
        clock=lambda: FIXED_NOW,
    )
    return use_case, gateway


def _llm_with_reading() -> FakeLlmClient:
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {
            "status": "Success",
            "result_text": "Aapke career mein agle mahino mein badlav ke yog hain.",
        }
    ]
    return llm


def _reading_calls(llm: FakeLlmClient) -> list[dict[str, Any]]:
    return [c for c in llm.calls if c.get("task_type") == "free_reading"]


def _bodies(gateway: FakeMessagingGatewayClient) -> list[str]:
    return [
        str(m.text or (m.interactive or {}).get("body_text", ""))
        for m in gateway.sent_messages
    ]


async def _run_bare_confirm(
    *,
    text: str = "",
    interactive_reply: dict[str, Any] | None = None,
    language: str = "hinglish",
) -> tuple[ConversationState, BirthProfile, FakeLlmClient, FakeMessagingGatewayClient]:
    store = InMemoryBrainStore()
    user, state, profile = _seed(
        store, probing={"topic": "career", "worry": ""}, language=language
    )
    llm = _llm_with_reading()
    use_case, gateway = _use_case(store, llm=llm)
    _enqueue(store, user.user_id, text, interactive_reply)
    await use_case.claim_and_process_next()
    return state, profile, llm, gateway


def _assert_asks_for_worry(
    state: ConversationState,
    profile: BirthProfile,
    llm: FakeLlmClient,
    gateway: FakeMessagingGatewayClient,
) -> None:
    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert state.stage == FlowStage.PROBING
    assert not state.probing_state_json.get("worry")
    assert state.probing_state_json.get("topic") == "career"
    assert state.has_received_free_overview is False
    assert _reading_calls(llm) == []
    assert _bodies(gateway) == [ASK_WORRY_HINGLISH]


async def test_c3_4_fix2_01_typed_confirm_is_not_stored_as_worry() -> None:
    """Case C3.4-fix2-01 (CHG-003#4, REQ-CONV-034, D-088, D-090)."""
    _assert_asks_for_worry(*await _run_bare_confirm(text="Confirm"))


@pytest.mark.parametrize("language", ["hindi", "english"])
async def test_c3_4_fix2_01_ask_worry_reply_follows_user_language(
    language: str,
) -> None:
    """Case C3.4-fix2-01 (D-090: Hindi and English versions of the new copy)."""
    state, _, _, gateway = await _run_bare_confirm(text="Confirm", language=language)

    assert not state.probing_state_json.get("worry")
    [reply] = _bodies(gateway)
    assert "?" in reply
    assert reply != ASK_WORRY_HINGLISH
    assert (
        reply
        != render_reply(MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC, language).text
    )
    assert (
        reply
        != render_reply(
            MessageKey.BIRTH_GUIDED_CONFIRM_CONFIRMED_WITH_WORRY, language
        ).text
    )
    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in reply)
    assert has_devanagari is (language == "hindi")


@pytest.mark.parametrize(
    ("text", "interactive_reply"),
    [("Ji theek hai", None), ("Haan", None), ("", CONFIRM_TAP)],
    ids=["ji_theek_hai", "haan", "tap"],
)
async def test_c3_4_fix2_02_bare_confirmations_are_not_stored_as_worry(
    text: str, interactive_reply: dict[str, Any] | None
) -> None:
    """Case C3.4-fix2-02 (CHG-003#4, D-088, D-089, D-090)."""
    _assert_asks_for_worry(
        *await _run_bare_confirm(text=text, interactive_reply=interactive_reply)
    )


@pytest.mark.parametrize(
    "text",
    [
        "Ji, sahi hai ji",
        "ok, thank you",
        "haan, sab sahi hai",
        "Ji, theek hai ji",
        "Haan, confirm kar dijiye",
        "Haan, bilkul sahi hai",
    ],
    ids=[
        "ji_sahi_hai_ji",
        "ok_thank_you",
        "haan_sab_sahi_hai",
        "ji_theek_hai_ji",
        "haan_confirm_kar_dijiye",
        "haan_bilkul_sahi_hai",
    ],
)
async def test_c3_4_fix2_15_confirm_with_filler_is_not_stored_as_worry(
    text: str,
) -> None:
    """Case C3.4-fix2-15 (D-091, D-089, D-090)."""
    _assert_asks_for_worry(*await _run_bare_confirm(text=text))


@pytest.mark.parametrize(
    ("text", "worry"),
    [
        ("Ji, sahi hai, meri job 6 mahine se atki hai", "job 6 mahine se atki"),
        ("haan, sab kaam ruk gaya hai", "kaam ruk gaya"),
        ("ok, thank you, meri job chali gayi", "job chali gayi"),
    ],
    ids=["ji_filler", "sab_filler", "ok_thank_you_filler"],
)
async def test_c3_4_fix2_16_worry_with_filler_words_is_still_stored(
    text: str, worry: str
) -> None:
    """Case C3.4-fix2-16 (D-091 "made only of", D-089 item 2)."""
    state, profile, _, gateway = await _run_bare_confirm(text=text)

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert worry in str(state.probing_state_json.get("worry"))
    assert ASK_WORRY_HINGLISH not in _bodies(gateway)


async def test_c3_4_fix2_03_confirm_with_stated_worry_stores_the_worry() -> None:
    """Case C3.4-fix2-03 (CHG-003#4, CHG-003 clarification 4, D-089)."""
    state, profile, _, gateway = await _run_bare_confirm(
        text="haan, meri job 6 mahine se atki hai"
    )

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert "job 6 mahine se atki" in str(state.probing_state_json.get("worry"))
    replies = _bodies(gateway)
    assert replies
    assert ASK_WORRY_HINGLISH not in replies
    assert (
        render_reply(MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC, "hinglish").text
        not in replies
    )


async def test_c3_4_fix2_04_probe_cap_starts_reading_without_button_text() -> None:
    """Case C3.4-fix2-04 (conversation-brain.md 6.8 cap (a), CHG-003#4, D-089)."""
    store = InMemoryBrainStore()
    user, state, profile = _seed(
        store, probing={"topic": "career", "worry": "", "probe_count": 2}
    )
    llm = _llm_with_reading()
    use_case, _ = _use_case(store, llm=llm)
    _enqueue(store, user.user_id, interactive_reply=CONFIRM_TAP)

    await use_case.claim_and_process_next()

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    [reading] = _reading_calls(llm)
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    prompt = "\n".join(str(m["content"]) for m in reading["inputs"])
    assert "Topic: career" in prompt
    # The button title must not reach the reading as the user's worry.
    assert "User question: Confirm" not in prompt
    assert "confirm" not in str(state.probing_state_json.get("worry") or "").lower()


async def _confirm_directly(
    error: Exception,
) -> tuple[
    InMemoryBrainStore,
    UserAccount,
    ConversationState,
    BirthProfile,
    TurnQueueItem,
    BirthCollectionService,
    FakeAlertSink,
]:
    store = InMemoryBrainStore()
    user, state, profile = _seed(store)
    item = _enqueue(store, user.user_id, interactive_reply=CONFIRM_TAP)
    astrology = FakeAstrologyClient()
    astrology.chart_error = error
    alerts = FakeAlertSink()
    service = BirthCollectionService(
        astrology_client=astrology,
        orders_client=FakeOrdersClient(),
        alert_sink=alerts,
        stage_guard=StageTransitionGuard(strict=True),
    )
    return store, user, state, profile, item, service, alerts


@pytest.mark.parametrize(
    "error",
    [RuntimeError("boom"), ValueError("boom")],
    ids=["runtime_error", "value_error"],
)
async def test_c3_4_fix2_05_unexpected_error_propagates_from_confirm_profile(
    error: Exception,
) -> None:
    """Case C3.4-fix2-05 (D-086 item 3, D-088)."""
    store, user, state, profile, item, service, _ = await _confirm_directly(error)

    with pytest.raises(type(error)) as caught:
        async with InMemoryBrainUnitOfWork(store) as uow:
            await service.confirm_profile(
                uow, user=user, state=state, profile=profile, item=item
            )

    assert caught.value is error
    assert profile.kundli_id is None
    assert state.stage == FlowStage.BIRTH_COLLECTION


@pytest.mark.parametrize(
    "error",
    [
        AstrologyError("down", status_code=503),
        AstrologyNotFoundError(),
        AstrologyLocationError("bad place"),
    ],
    ids=["unavailable", "not_found", "location"],
)
async def test_c3_4_fix2_06_astrology_errors_keep_graceful_fallback(
    error: Exception,
) -> None:
    """Case C3.4-fix2-06 (D-086 item 3, conversation-brain.md 6.8)."""
    store, user, state, profile, item, service, alerts = await _confirm_directly(error)

    with structlog.testing.capture_logs() as logs:
        async with InMemoryBrainUnitOfWork(store) as uow:
            confirmed, reply = await service.confirm_profile(
                uow, user=user, state=state, profile=profile, item=item
            )

    assert confirmed is False
    assert (
        reply.text
        == render_reply(MessageKey.BIRTH_COLLECT_CHART_CREATE_FAILED, "hinglish").text
    )
    assert profile.confirmation_status == (ProfileConfirmStatus.PENDING_CONFIRM.value)
    assert profile.kundli_id is None
    assert state.stage == FlowStage.BIRTH_COLLECTION
    [alert] = alerts.emitted
    assert alert.category == "astrology_error"
    assert alert.severity == "warning"
    assert "birth_confirm_kundli_unexpected_error" not in str(logs)
    recorded = f"{logs} {alert.message} {alert.context}"
    for pii in ("Rohan", "1995-04-12", "Jaipur"):
        assert pii not in recorded


@pytest.mark.parametrize("failure", ["timeout", "refused", "http_503"])
async def test_c3_4_fix2_07_real_astrology_client_failures_fall_back(
    failure: str,
) -> None:
    """Case C3.4-fix2-07 (D-088, conversation-brain.md 6.8)."""

    def _handler(request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ConnectTimeout("timed out", request=request)
        if failure == "refused":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(503, json={"status": "Service Unavailable"})

    client = HttpAstrologyClient(
        SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key="test-key",
            base_url="http://astrology-kundli:8005",
            transport=httpx.MockTransport(_handler),
        )
    )
    with pytest.raises(AstrologyError):
        await client.get_or_create_chart(
            birth_date="1995-04-12",
            birth_time="19:30:00",
            time_accuracy="Exact",
            latitude=26.9124,
            longitude=75.7873,
        )

    store = InMemoryBrainStore()
    user, state, profile = _seed(store)
    use_case, gateway = _use_case(store, astrology=client)
    item = _enqueue(store, user.user_id, interactive_reply=CONFIRM_TAP)

    await use_case.claim_and_process_next()

    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert _bodies(gateway) == [
        render_reply(MessageKey.BIRTH_COLLECT_CHART_CREATE_FAILED, "hinglish").text
    ]
    assert profile.kundli_id is None
    assert state.stage == FlowStage.BIRTH_COLLECTION


async def test_c3_4_fix2_08_unexpected_error_fails_the_turn_attempt() -> None:
    """Case C3.4-fix2-08 (D-088, D-025)."""
    store = InMemoryBrainStore()
    user, _, _ = _seed(store)
    astrology = FakeAstrologyClient()
    astrology.chart_error = RuntimeError("boom")
    open_units: set[int] = set()

    class _TrackingUow(InMemoryBrainUnitOfWork):
        async def __aenter__(self) -> InMemoryBrainUnitOfWork:
            open_units.add(id(self))
            return await super().__aenter__()

        async def __aexit__(self, *exc_info: Any) -> None:
            open_units.discard(id(self))
            await super().__aexit__(*exc_info)

    use_case, gateway = _use_case(
        store, astrology=astrology, uow_factory=lambda: _TrackingUow(store)
    )
    item = _enqueue(store, user.user_id, interactive_reply=CONFIRM_TAP)

    # Run through the worker, which owns logging of a failed turn attempt.
    idle: Any = None
    runner = BrainWorkerRunner(
        process_turn_use_case=use_case,
        outbox_use_case=idle,
        crisis_checkin_use_case=idle,
    )
    claimed = await use_case.claim_next_due()
    assert claimed is not None
    await asyncio.wait_for(runner._turn_semaphore.acquire(), timeout=1)
    with structlog.testing.capture_logs() as logs:
        await runner._run_claimed_turn(claimed, claimed.turn_id)

    assert store.turn_queue[item.turn_id].status != TurnStatus.COMPLETED
    assert gateway.sent_messages == []
    assert open_units == set()
    assert any(
        entry.get("turn_id") == item.turn_id
        and entry.get("error_type") == "RuntimeError"
        for entry in logs
    )


def test_c3_4_fix2_12_ruff_excludes_claude_directory() -> None:
    """Case C3.4-fix2-12 (D-088 item 1c)."""
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text("utf-8"))
    excluded = set(config["tool"]["ruff"]["exclude"])

    assert {
        ".agents",
        ".claude",
        ".codebase-kb",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
    } <= excluded


async def _run_pending(
    text: str, probing: dict[str, Any]
) -> tuple[ConversationState, BirthProfile, FakeLlmClient, FakeMessagingGatewayClient]:
    store = InMemoryBrainStore()
    user, state, profile = _seed(store, probing=probing)
    llm = _llm_with_reading()
    use_case, gateway = _use_case(store, llm=llm)
    _enqueue(store, user.user_id, text)
    await use_case.claim_and_process_next()
    return state, profile, llm, gateway


def _button_ids(gateway: FakeMessagingGatewayClient) -> set[str]:
    return {
        str(button.get("id") or button.get("reply", {}).get("id"))
        for message in gateway.sent_messages
        if message.interactive
        for button in message.interactive.get("buttons", [])
    }


def _ask_topic_text() -> str:
    return str(
        render_reply(MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC, "hinglish").text
    )


@pytest.mark.parametrize(
    "probing",
    [
        {"topic": "career", "worry": ""},
        {},
        {"topic": "career", "worry": "job 6 mahine se atki hai"},
    ],
    ids=["topic_only", "nothing_saved", "worry_saved"],
)
@pytest.mark.parametrize(
    "text",
    [
        "ok thank you",
        "haan ji bilkul",
        "sab sahi hai",
        "haan sahi hai \U0001f64f",
        "ok \U0001f44d",
    ],
    ids=[
        "ok_thank_you",
        "haan_ji_bilkul",
        "sab_sahi_hai",
        "haan_sahi_hai_pray",
        "ok_thumbs_up",
    ],
)
async def test_c3_4_fix2_17_filler_not_read_as_confirm_is_not_stored(
    text: str, probing: dict[str, Any]
) -> None:
    """Case C3.4-fix2-17 (D-092 item 1, D-091)."""
    state, profile, llm, gateway = await _run_pending(text, probing)

    # Confirm detection is unchanged: still pending, read-back sent again.
    assert profile.confirmation_status == ProfileConfirmStatus.PENDING_CONFIRM.value
    assert profile.kundli_id is None
    assert state.stage == FlowStage.BIRTH_COLLECTION
    assert {"birth_confirm", "birth_fix"} <= _button_ids(gateway)
    assert _reading_calls(llm) == []
    assert str(state.probing_state_json.get("worry") or "") == str(
        probing.get("worry") or ""
    )
    assert state.probing_state_json.get("topic") == probing.get("topic")


EMOJI_CONFIRMS = [
    "haan, sahi hai \U0001f64f",
    "haan, sahi hai \U0001f64f\U0001f3fd",
    "Haan, bilkul sahi hai \U0001f44d\U0001f44d",
    "haan, sab sahi hai \u2764\ufe0f",
]
EMOJI_IDS = ["pray", "pray_skin_tone", "double_thumbs_up", "heart"]


@pytest.mark.parametrize("text", EMOJI_CONFIRMS, ids=EMOJI_IDS)
async def test_c3_4_fix2_18_emoji_confirm_with_topic_is_not_stored(text: str) -> None:
    """Case C3.4-fix2-18 (D-092 item 1, D-090)."""
    _assert_asks_for_worry(*await _run_bare_confirm(text=text))


@pytest.mark.parametrize("text", EMOJI_CONFIRMS, ids=EMOJI_IDS)
async def test_c3_4_fix2_18_emoji_confirm_with_nothing_saved_is_not_stored(
    text: str,
) -> None:
    """Case C3.4-fix2-18 (D-092 item 1)."""
    state, profile, llm, gateway = await _run_pending(text, {})

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert state.stage == FlowStage.PROBING
    assert not state.probing_state_json.get("worry")
    assert _reading_calls(llm) == []
    assert _bodies(gateway) == [_ask_topic_text()]


@pytest.mark.parametrize(
    "text",
    ["Confirm", "Haan", "Ji, sahi hai ji", "haan, sab sahi hai"],
    ids=["confirm", "haan", "ji_sahi_hai_ji", "haan_sab_sahi_hai"],
)
async def test_c3_4_fix2_19_bare_confirm_with_nothing_saved_asks_topic(
    text: str,
) -> None:
    """Case C3.4-fix2-19 (D-092 item 2 boundary, D-091)."""
    state, profile, llm, gateway = await _run_pending(text, {})

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert state.stage == FlowStage.PROBING
    assert not state.probing_state_json.get("worry")
    assert _reading_calls(llm) == []
    assert _bodies(gateway) == [_ask_topic_text()]


@pytest.mark.parametrize(
    ("text", "worry"),
    [
        ("haan, meri job atki hai", "job atki"),
        ("Ji, sahi hai, meri shaadi mein deri ho rahi hai", "shaadi mein deri"),
        ("ok, thank you, meri job chali gayi", "job chali gayi"),
        ("haan, meri job chali gayi \U0001f64f", "job chali gayi"),
        ("yes, my marriage keeps getting delayed", "marriage keeps getting delayed"),
    ],
    ids=["hinglish", "ji_filler", "ok_thank_you_filler", "emoji", "english"],
)
async def test_c3_4_fix2_20_confirm_with_worry_and_nothing_saved_keeps_worry(
    text: str, worry: str
) -> None:
    """Case C3.4-fix2-20 (D-092 item 2, CHG-003 clarification 4)."""
    state, profile, llm, gateway = await _run_pending(text, {})
    with_topic, _, topic_llm, _ = await _run_pending(
        text, {"topic": "career", "worry": ""}
    )

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert worry in str(state.probing_state_json.get("worry"))
    replies = _bodies(gateway)
    assert len(replies) == 1
    assert _ask_topic_text() not in replies
    assert ASK_WORRY_HINGLISH not in replies
    # Continues the same way as when a topic is already saved.
    assert state.stage in (FlowStage.PROBING, FlowStage.POST_OVERVIEW)
    assert state.stage == with_topic.stage
    assert len(_reading_calls(llm)) == len(_reading_calls(topic_llm))


async def test_c3_4_fix2_20_probe_cap_starts_reading_with_the_worry() -> None:
    """Case C3.4-fix2-20 (D-092 item 2, D-089 item 3)."""
    state, profile, llm, gateway = await _run_pending(
        "haan, meri job atki hai", {"probe_count": 2}
    )

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    [reading] = _reading_calls(llm)
    assert "job atki" in "\n".join(str(m["content"]) for m in reading["inputs"])
    assert state.probing_state_json == {}  # D-093: delivered reading clears it
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert _ask_topic_text() not in _bodies(gateway)


async def test_c3_4_fix2_21_worry_with_emoji_and_topic_is_still_stored() -> None:
    """Case C3.4-fix2-21 (D-092 item 1 "decorated confirmations", D-089 item 2)."""
    state, profile, _, gateway = await _run_bare_confirm(
        text="haan, meri job chali gayi \U0001f64f"
    )

    assert profile.confirmation_status == ProfileConfirmStatus.CONFIRMED.value
    assert "job chali gayi" in str(state.probing_state_json.get("worry"))
    assert ASK_WORRY_HINGLISH not in _bodies(gateway)
