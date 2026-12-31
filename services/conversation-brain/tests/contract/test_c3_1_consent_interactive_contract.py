"""Contract test for Task C3.1: outbound interactive consent message payload."""

from __future__ import annotations

from datetime import UTC, datetime

from conversation_brain.domain.entities import ConversationState, UserAccount
from conversation_brain.domain.priority_gates import evaluate_priority_gates
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage
from shared.ids import generate_id

_FIXED_NOW = datetime(2026, 12, 31, 8, 30, 0, tzinfo=UTC)


def test_c3_1_12_consent_interactive_payload_matches_gateway_contract() -> None:
    """Case C3.1-12 (conversation-brain#32, REQ-CONV-033, D-077, D-085)."""
    uid = generate_id("usr_")
    user = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.PENDING,
        held_first_message=None,
    )
    state = ConversationState(user_id=uid, stage=FlowStage.ONBOARDING)

    decision = evaluate_priority_gates(
        user=user,
        state=state,
        text="Namaste",
        now=_FIXED_NOW,
    )
    interactive = getattr(decision, "interactive", None)
    assert isinstance(interactive, dict), (
        "GateDecision.interactive must be populated for consent_prompt"
    )
    assert interactive.get("subtype") == "buttons"
    body_text = interactive.get("body_text")
    assert isinstance(body_text, str) and body_text.strip()
    btns = interactive.get("buttons")
    assert isinstance(btns, list) and 1 <= len(btns) <= 3
    seen_ids: set[str] = set()
    for btn in btns:
        assert isinstance(btn, dict)
        btn_id = btn.get("id")
        title = btn.get("title")
        assert isinstance(btn_id, str) and btn_id.strip()
        assert btn_id not in seen_ids
        seen_ids.add(btn_id)
        assert isinstance(title, str) and 1 <= len(title) <= 20
