"""Unit tests for C2.3b-fix1: Goal-Guided verification findings (#1-#6 & schema)."""

from __future__ import annotations

import json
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
from conversation_brain.application.goal_guided_responder import GoalGuidedResponder
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.copy.buttons import birth_readback_buttons
from conversation_brain.domain.copy.catalog import MessageKey, render_reply
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.flows.goal_guided_flow import (
    VALID_GOAL_SIGNALS,
    allowed_buttons_for_goal,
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
from conversation_brain.ports.clients import LocationResolveResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore

FIXED_NOW = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


def _make_config_store() -> RuntimeConfigStore:
    return RuntimeConfigStore(
        InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _make_use_case(
    store: InMemoryBrainStore,
    *,
    llm_client: FakeLlmClient,
    astrology_client: FakeAstrologyClient | None = None,
    gateway_client: FakeMessagingGatewayClient | None = None,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        config_store=_make_config_store(),
        gateway_client=gateway_client or FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        llm_client=llm_client,
        astrology_client=astrology_client or FakeAstrologyClient(),
        orders_client=FakeOrdersClient(),
        media_client=FakeMediaClient(),
        voice_client=FakeVoiceSpeechClient(),
        stage_guard=StageTransitionGuard(strict=False),
        clock=lambda: FIXED_NOW,
    )


def _seed_user(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    stage: FlowStage,
    profile: BirthProfile | None = None,
    text: str = "hello",
    turn_id: str = "trn_fix1_1",
) -> tuple[UserAccount, ConversationState, TurnQueueItem]:
    user = UserAccount(
        user_id=user_id,
        channel="whatsapp",
        channel_user_id=f"9198{abs(hash(user_id)) % 100000000:08d}",
        language="hinglish",
        consent_status=ConsentStatus.ACCEPTED,
        flow_override="goal_guided",
        active_profile_id=profile.profile_id if profile else None,
    )
    state = ConversationState(
        user_id=user_id,
        stage=stage,
        active_flow="goal_guided",
    )
    item = TurnQueueItem(
        turn_id=turn_id,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id=user.channel_user_id,
        payload_json={
            "turn_id": turn_id,
            "channel": "whatsapp",
            "channel_user_id": user.channel_user_id,
            "items": [{"type": "text", "text": text}],
        },
        trace_id=f"trc_{turn_id}",
        status=TurnStatus.QUEUED,
    )
    store.users[user_id] = user
    store.states[user_id] = state
    store.turn_queue[turn_id] = item
    if profile is not None:
        store.profiles[profile.profile_id] = profile
    return user, state, item


class _CapturingLlmClient(FakeLlmClient):
    def __init__(self, response_json: dict[str, Any]) -> None:
        super().__init__()
        self._response_json = response_json
        self.calls: list[dict[str, Any]] = []

    async def generate(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"result_json": dict(self._response_json)}


class _CustomLocationAstrologyClient(FakeAstrologyClient):
    def __init__(
        self,
        result: LocationResolveResult | None = None,
        error: Exception | None = None,
    ) -> None:
        super().__init__()
        self._result = result
        self._error = error

    async def resolve_location(
        self,
        *,
        query: str,
        state_hint: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> LocationResolveResult:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


@pytest.mark.asyncio
async def test_c2_3b_fix1_1_post_overview_does_not_mutate_confirmed_profile() -> None:
    """C2.3b-fix1#1: confirmed BirthProfile is never overwritten in POST_OVERVIEW."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id="prf_conf_1",
        user_id="usr_fix1_1",
        relationship="self",
        display_name="Aarav",
        birth_date=date(1995, 4, 12),
        birth_time=time(8, 30),
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    _, _, item = _seed_user(
        store,
        user_id="usr_fix1_1",
        stage=FlowStage.POST_OVERVIEW,
        profile=profile,
        text="actually mera DOB 1996-05-10 hai",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "Maine aapki DOB update kar di hai.",
            "extracted_slots": {"birth_date": "1996-05-10"},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "continue",
        }
    )
    uc = _make_use_case(store, llm_client=llm)

    await uc.process_claimed(item)

    assert store.profiles["prf_conf_1"].birth_date == date(1995, 4, 12)


@pytest.mark.asyncio
async def test_c2_3b_fix1_2_ready_for_confirm_requires_complete_geocoded_fields() -> (
    None
):
    """C2.3b-fix1#2: ready_for_confirm does not set PENDING_CONFIRM without coords."""
    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id="prf_inc_1",
        user_id="usr_fix1_2",
        relationship="self",
        display_name="Rohan",
        birth_date=date(1995, 4, 12),
        birth_time=None,
        raw_birthplace="Jaipur",
        latitude=None,
        longitude=None,
        confirmation_status=ProfileConfirmStatus.COLLECTING.value,
    )
    _, _, item = _seed_user(
        store,
        user_id="usr_fix1_2",
        stage=FlowStage.BIRTH_COLLECTION,
        profile=profile,
        text="haan sab theek hai",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "Kya details confirm karein?",
            "extracted_slots": {},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "ready_for_confirm",
        }
    )
    uc = _make_use_case(store, llm_client=llm)

    await uc.process_claimed(item)

    assert (
        store.profiles["prf_inc_1"].confirmation_status
        != ProfileConfirmStatus.PENDING_CONFIRM.value
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("result", "error"),
    [
        (LocationResolveResult(match_type="not_found"), None),
        (LocationResolveResult(match_type="boundary_review"), None),
        (None, RuntimeError("astrology timeout")),
    ],
)
async def test_c2_3b_fix1_3_location_unresolved_or_error_falls_back(
    result: LocationResolveResult | None,
    error: Exception | None,
) -> None:
    """C2.3b-fix1#3: not_found/boundary_review/error triggers deterministic fallback."""
    store = InMemoryBrainStore()
    user, state, item = _seed_user(
        store,
        user_id="usr_fix1_3",
        stage=FlowStage.BIRTH_COLLECTION,
        text="mera janam Atlantis mein hua",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "Achha, Atlantis note kar liya.",
            "extracted_slots": {"birthplace": "Atlantis"},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "ready_for_confirm",
        }
    )
    astro = _CustomLocationAstrologyClient(result=result, error=error)
    responder = GoalGuidedResponder(llm_client=llm, astrology_client=astro)

    outcome = await responder.respond(
        user=user,
        state=state,
        profile=None,
        memory=None,
        text=str(item.payload_json["items"][0]["text"]),
        item=item,
        compacted_summary=None,
        history=[],
        reference_date=date(2026, 6, 15),
    )

    assert outcome.status == "fallback"
    assert outcome.fallback_reason == "location_unresolved"


@pytest.mark.asyncio
async def test_c2_3b_fix1_4_age_under_10_returns_deterministic_clarification() -> None:
    """C2.3b-fix1#4: DOB < 10 without child context returns BIRTH_AGE_CLARIFY_CHILD."""
    store = InMemoryBrainStore()
    user, state, item = _seed_user(
        store,
        user_id="usr_fix1_4",
        stage=FlowStage.BIRTH_COLLECTION,
        text="date of birth 2020-05-10 hai",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "LLM draft should be discarded.",
            "extracted_slots": {"birth_date": "2020-05-10"},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "continue",
        }
    )
    responder = GoalGuidedResponder(llm_client=llm, astrology_client=None)

    outcome = await responder.respond(
        user=user,
        state=state,
        profile=None,
        memory=None,
        text=str(item.payload_json["items"][0]["text"]),
        item=item,
        compacted_summary=None,
        history=[],
        reference_date=date(2026, 6, 15),
    )

    assert outcome.status == "age_clarification"
    assert (
        outcome.reply_text
        == render_reply(MessageKey.BIRTH_AGE_CLARIFY_CHILD, user.language).text
    )


@pytest.mark.asyncio
async def test_c2_3b_fix1_5_buttons_aligned_with_catalog_and_attached_on_reply() -> (
    None
):
    """C2.3b-fix1#5: button IDs match buttons.py and attach to TurnReply."""
    catalog_ids = {b["id"] for b in birth_readback_buttons("hinglish")}
    assert allowed_buttons_for_goal("confirm_birth_details") == (
        "birth_confirm",
        "birth_fix",
    )
    assert set(allowed_buttons_for_goal("confirm_birth_details")) == catalog_ids
    assert allowed_buttons_for_goal("post_overview_chat") == ()

    store = InMemoryBrainStore()
    profile = BirthProfile(
        profile_id="prf_btn_1",
        user_id="usr_fix1_5",
        relationship="self",
        display_name="Aarav",
        birth_date=date(1995, 4, 12),
        birth_time=time(8, 30),
        raw_birthplace="Jaipur",
        resolved_city="Jaipur",
        latitude=26.9124,
        longitude=75.7873,
        timezone="Asia/Kolkata",
        confirmation_status=ProfileConfirmStatus.PENDING_CONFIRM.value,
    )
    _, _, item = _seed_user(
        store,
        user_id="usr_fix1_5",
        stage=FlowStage.BIRTH_COLLECTION,
        profile=profile,
        text="details ek baar dikhao",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "Kya yeh details sahi hain?",
            "extracted_slots": {},
            "detour_handled": False,
            "selected_buttons": ["birth_confirm", "birth_fix"],
            "goal_signal": "continue",
        }
    )
    gw = FakeMessagingGatewayClient()
    uc = _make_use_case(store, llm_client=llm, gateway_client=gw)

    await uc.process_claimed(item)

    assert gw.sent_messages
    interactive = gw.sent_messages[-1].interactive
    assert interactive is not None
    assert [b["id"] for b in interactive["buttons"]] == ["birth_confirm", "birth_fix"]


@pytest.mark.asyncio
async def test_c2_3b_fix1_6_evaluate_draft_blocks_unlisted_price_and_number() -> None:
    """C2.3b-fix1#6: evaluate_draft receives chart facts, listed prices & numbers."""
    store = InMemoryBrainStore()
    user, state, item = _seed_user(
        store,
        user_id="usr_fix1_6",
        stage=FlowStage.POST_OVERVIEW,
        text="mujhe deep reading ke baare mein batao",
    )
    llm = _CapturingLlmClient(
        {
            "reply_text": "Is reading ki fees ₹999 hai aur 42 din lagenge.",
            "extracted_slots": {},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "continue",
        }
    )
    responder = GoalGuidedResponder(llm_client=llm, astrology_client=None)

    outcome = await responder.respond(
        user=user,
        state=state,
        profile=None,
        memory=None,
        text=str(item.payload_json["items"][0]["text"]),
        item=item,
        compacted_summary=None,
        history=[],
        reference_date=date(2026, 6, 15),
    )

    assert outcome.status == "fallback"
    assert outcome.fallback_reason == "guardrail_rejected"


@pytest.mark.asyncio
async def test_c2_3b_fix1_7_current_turn_excluded_from_recent_turns() -> None:
    """C2.3b-fix1#7: current inbound turn_id is excluded from TurnBrief.recent_turns."""
    store = InMemoryBrainStore()
    user, state, item = _seed_user(
        store,
        user_id="usr_fix1_7",
        stage=FlowStage.BIRTH_COLLECTION,
        text="mera naam Kabir hai",
        turn_id="trn_current_7",
    )
    history = [
        ChatMessage(
            id="msg_prev_1",
            user_id=user.user_id,
            turn_id="trn_prev_1",
            direction="inbound",
            content_text="namaste",
            created_at=FIXED_NOW,
        ),
        ChatMessage(
            id="msg_cur_1",
            user_id=user.user_id,
            turn_id="trn_current_7",
            direction="inbound",
            content_text="mera naam Kabir hai",
            created_at=FIXED_NOW,
        ),
    ]
    llm = _CapturingLlmClient(
        {
            "reply_text": "Namaste Kabir ji! Aapki janam tithi kya hai?",
            "extracted_slots": {"display_name": "Kabir"},
            "detour_handled": False,
            "selected_buttons": [],
            "goal_signal": "continue",
        }
    )
    responder = GoalGuidedResponder(llm_client=llm, astrology_client=None)

    outcome = await responder.respond(
        user=user,
        state=state,
        profile=None,
        memory=None,
        text=str(item.payload_json["items"][0]["text"]),
        item=item,
        compacted_summary=None,
        history=history,
        reference_date=date(2026, 6, 15),
    )

    assert outcome.status == "handled"
    assert outcome.turn_brief is not None
    assert [t["text"] for t in outcome.turn_brief.recent_turns] == ["namaste"]
    system_payload = json.loads(llm.calls[0]["inputs"][0]["content"])
    assert [t["text"] for t in system_payload["recent_turns"]] == ["namaste"]


def test_c2_3b_fix1_8_ready_for_reading_removed_from_schema_and_signals() -> None:
    """C2.3b-fix1#8: unwired ready_for_reading signal is rejected."""
    assert "ready_for_reading" not in VALID_GOAL_SIGNALS
    schema_enum = GOAL_GUIDED_OUTPUT_SCHEMA["properties"]["goal_signal"]["enum"]
    assert "ready_for_reading" not in schema_enum
    assert (
        parse_goal_guided_output(
            {
                "reply_text": "Ready!",
                "extracted_slots": {},
                "detour_handled": False,
                "selected_buttons": [],
                "goal_signal": "ready_for_reading",
            }
        )
        is None
    )
