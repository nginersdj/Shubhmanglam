"""Integration tests for Task C3.1: interactive consent prompt flow."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMessagingGatewayClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.copy.catalog import MessageKey, render_reply
from conversation_brain.domain.entities import (
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id


def _make_uc(
    store: InMemoryBrainStore,
    gateway: FakeMessagingGatewayClient,
    clock: Any,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
        llm_client=FakeLlmClient(),
        voice_client=FakeVoiceSpeechClient(),
        clock=clock,
    )


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str,
    now: datetime,
    original_modality: str = "text",
    interactive_reply: dict[str, Any] | None = None,
) -> None:
    item: dict[str, Any] = {
        "item_index": 0,
        "original_modality": original_modality,
        "text": text,
        "arrived_at": now.isoformat(),
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    turn = TurnQueueItem(
        turn_id=generate_id("trn_"),
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"items": [item]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
        created_at=now,
    )
    store.turn_queue[turn.turn_id] = turn


async def test_c3_1_03_pending_user_gets_interactive_consent_and_accept_replays() -> (
    None
):
    """Case C3.1-03 (CHG-003#1, REQ-CONV-033, D-085): Interactive prompt + accept."""
    current = [datetime(2026, 12, 31, 8, 30, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.PENDING,
        held_first_message="15/08/1995 Mumbai",
    )
    store.states[uid] = ConversationState(user_id=uid, stage=FlowStage.ONBOARDING)
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    gateway = FakeMessagingGatewayClient()
    uc = _make_uc(store, gateway, lambda: current[0])

    # Turn 1 -> outbound interactive Hinglish consent prompt
    _enqueue_turn(store, user_id=uid, text="Namaste", now=current[0])
    await uc.claim_and_process_next()
    assert len(gateway.sent_messages) == 1
    msg = gateway.sent_messages[0]
    assert msg.message_type == "interactive"
    assert isinstance(msg.interactive, dict)
    assert msg.interactive.get("subtype") == "buttons"
    assert (
        msg.interactive.get("body_text")
        == render_reply(MessageKey.GATES_CONSENT_PROMPT).text
    )
    assert [(b["id"], b["title"]) for b in msg.interactive["buttons"]] == [
        ("consent_accept", "Haan, sahmat hoon"),
        ("consent_decline", "Nahi"),
    ]

    # Turn 2 -> tap consent_accept button -> ACCEPTED, held cleared, replayed
    current[0] = current[0] + timedelta(seconds=30)
    _enqueue_turn(
        store,
        user_id=uid,
        text="Haan, sahmat hoon",
        now=current[0],
        original_modality="interactive",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "consent_accept",
            "title": "Haan, sahmat hoon",
        },
    )
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.ACCEPTED
    assert store.users[uid].held_first_message is None
    assert store.states[uid].stage == FlowStage.BIRTH_COLLECTION


async def test_c3_1_04_decline_then_return_resends_interactive_consent_prompt() -> None:
    """Case C3.1-04 (CHG-003#1, REQ-CONV-033, D-019, D-085): Decline & reprompt."""
    current = [datetime(2026, 12, 31, 8, 30, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.PENDING,
        held_first_message=None,
    )
    store.states[uid] = ConversationState(user_id=uid, stage=FlowStage.ONBOARDING)
    store.memories[uid] = UserLongTermMemory(user_id=uid)

    gateway = FakeMessagingGatewayClient()
    uc = _make_uc(store, gateway, lambda: current[0])

    # Tap consent_decline
    _enqueue_turn(
        store,
        user_id=uid,
        text="Nahi",
        now=current[0],
        original_modality="interactive",
        interactive_reply={
            "reply_type": "button_reply",
            "id": "consent_decline",
            "title": "Nahi",
        },
    )
    await uc.claim_and_process_next()
    assert store.users[uid].consent_status == ConsentStatus.DECLINED
    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].message_type == "text"
    assert (
        gateway.sent_messages[0].text
        == render_reply(MessageKey.GATES_CONSENT_DECLINED).text
    )

    # Return later with non-consent message -> re-sends interactive prompt
    current[0] = current[0] + timedelta(hours=1)
    _enqueue_turn(store, user_id=uid, text="Phir se baat karni hai", now=current[0])
    await uc.claim_and_process_next()
    assert len(gateway.sent_messages) == 2
    reprompt = gateway.sent_messages[1]
    assert reprompt.message_type == "interactive"
    assert isinstance(reprompt.interactive, dict)
    assert [(b["id"], b["title"]) for b in reprompt.interactive["buttons"]] == [
        ("consent_accept", "Haan, sahmat hoon"),
        ("consent_decline", "Nahi"),
    ]
