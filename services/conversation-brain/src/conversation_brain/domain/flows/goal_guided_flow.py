"""Pure domain types, TurnBrief assembly & validation for opt-in goal_guided flow."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    UserLongTermMemory,
)
from conversation_brain.domain.flows.conv_v2_flow import (
    ConvV2VerificationResult,
    verify_extracted_fields,
)
from conversation_brain.domain.probing_rules import detect_topic
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
)

VALID_GOAL_SIGNALS = frozenset(
    {
        "continue",
        "ready_for_confirm",
        "escalate_deterministic",
    }
)

_ELIGIBLE_STAGES = frozenset(
    {
        FlowStage.BIRTH_COLLECTION,
        FlowStage.PROBING,
        FlowStage.POST_OVERVIEW,
    }
)

_MOOD_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "anxious",
        ("tension", "chinta", "dar", "anxious", "worried", "stress", "ghabrahat"),
    ),
    (
        "sad",
        ("dukhi", "udaas", "sad", "akela", "ro raha", "bhaari", "hurt", "heartbreak"),
    ),
    (
        "frustrated",
        ("gussa", "frustrated", "irritated", "pak gaya", "thak gaya", "naraz"),
    ),
    (
        "hopeful",
        ("khush", "happy", "excited", "umeed", "hopeful", "accha laga", "shukriya"),
    ),
)

_REQUIRED_BIRTH_SLOTS = ("display_name", "birth_date", "birth_time", "birthplace")


@dataclass(frozen=True)
class TurnBrief:
    """Typed context payload passed to the Goal-Guided Responder LLM prompt."""

    current_goal: str
    collected_slots: dict[str, Any]
    missing_slots: tuple[str, ...]
    mood: str
    language: str
    allowed_buttons: tuple[str, ...]
    compacted_summary: str
    recent_turns: tuple[dict[str, str], ...] = ()
    memory_facts: tuple[str, ...] = ()
    active_topic: str = "general"
    current_step: str = ""
    must_ask_for: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """Serialize TurnBrief to a JSON-safe dictionary for LLM inputs."""
        return {
            "current_goal": self.current_goal,
            "active_topic": self.active_topic,
            "current_step": self.current_step,
            "must_ask_for": self.must_ask_for,
            "collected_slots": dict(self.collected_slots),
            "missing_slots": list(self.missing_slots),
            "mood": self.mood,
            "language": self.language,
            "allowed_buttons": list(self.allowed_buttons),
            "compacted_summary": self.compacted_summary,
            "recent_turns": [dict(t) for t in self.recent_turns],
            "memory_facts": list(self.memory_facts),
        }


@dataclass(frozen=True)
class GoalGuidedOutput:
    """Validated structured output returned by the goal_guided_responder prompt."""

    reply_text: str
    extracted_slots: dict[str, Any] = field(default_factory=dict)
    detour_handled: bool = False
    selected_buttons: tuple[str, ...] = ()
    goal_signal: str = "continue"


def has_complete_guided_birth_slots(profile: BirthProfile | None) -> bool:
    """Return True when all required birth slots and geocoded coords are saved."""
    if profile is None:
        return False
    return (
        bool((profile.display_name or "").strip())
        and profile.birth_date is not None
        and profile.birth_time is not None
        and bool((profile.raw_birthplace or "").strip())
        and profile.latitude is not None
        and profile.longitude is not None
    )


def will_guided_readback_fire(
    *,
    profile: BirthProfile | None,
    verified_slots: dict[str, Any],
    location_match_type: str | None,
) -> bool:
    """Return True when verified slots plus profile satisfy guided read-back."""
    effective_name = (
        str(verified_slots.get("display_name") or "").strip()
        or (profile.display_name or "").strip()
        if profile is not None
        else str(verified_slots.get("display_name") or "").strip()
    )
    effective_dob = verified_slots.get("birth_date") or (
        profile.birth_date if profile is not None else None
    )
    effective_time = verified_slots.get("birth_time") or (
        profile.birth_time if profile is not None else None
    )
    slot_place = str(
        verified_slots.get("birthplace") or verified_slots.get("raw_birthplace") or ""
    ).strip()
    effective_place = (
        slot_place or (profile.raw_birthplace or "").strip()
        if profile is not None
        else slot_place
    )
    has_coords = location_match_type == "exact" or (
        profile is not None
        and profile.latitude is not None
        and profile.longitude is not None
    )
    return (
        bool(effective_name)
        and effective_dob is not None
        and effective_time is not None
        and bool(effective_place)
        and has_coords
    )


def is_substantive_worry_text(text: str) -> bool:
    """Return True if a non-confirm/non-fix message looks like a real worry."""
    stripped = (text or "").strip()
    return len(stripped.split()) >= 3 or len(stripped) >= 12


def is_goal_guided_eligible(
    *,
    consent_status: ConsentStatus,
    state: ConversationState,
) -> bool:
    """Return True when the turn is eligible for GoalGuidedResponder.

    Hard gates, payment/UTR side-flows, precautionary confirmation,
    city disambiguation, and paid probing always stay deterministic.
    """
    if consent_status != ConsentStatus.ACCEPTED:
        return False
    if state.pending_utr_claim and state.pending_payment_order_id:
        return False
    if state.pending_precautionary_json is not None:
        return False
    return state.stage in _ELIGIBLE_STAGES


def resolve_current_goal(
    *,
    state: ConversationState,
    profile: BirthProfile | None,
) -> str:
    """Map current FlowStage and profile confirmation status to a TurnBrief goal."""
    if state.stage == FlowStage.BIRTH_COLLECTION:
        if (
            profile is not None
            and profile.confirmation_status
            == ProfileConfirmStatus.PENDING_CONFIRM.value
        ):
            return "confirm_birth_details"
        return "collect_birth_details"
    if state.stage == FlowStage.PROBING:
        return "probe_worry"
    return "post_overview_chat"


def _clean_non_general_topic(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    if not cleaned or cleaned == "general":
        return None
    return cleaned


def collect_known_slots(
    *,
    profile: BirthProfile | None,
    state: ConversationState,
) -> dict[str, Any]:
    """Collect already-persisted birth and worry slots into a plain dict."""
    slots: dict[str, Any] = {}
    if profile is not None:
        if profile.display_name:
            slots["display_name"] = profile.display_name
        if profile.relationship:
            slots["relationship"] = profile.relationship
        if profile.birth_date is not None:
            slots["birth_date"] = profile.birth_date.isoformat()
        if profile.birth_time is not None:
            slots["birth_time"] = profile.birth_time.strftime("%H:%M")
        if profile.raw_birthplace:
            slots["birthplace"] = profile.raw_birthplace
    probing = state.probing_state_json or {}
    probing_worry = probing.get("worry")
    if isinstance(probing_worry, str) and probing_worry.strip():
        slots["worry"] = probing_worry.strip()
    probing_topic = _clean_non_general_topic(probing.get("topic"))
    if probing_topic is not None:
        slots["topic"] = probing_topic
    return slots


def resolve_active_topic(
    *,
    state: ConversationState,
    text: str,
) -> str:
    """Resolve active topic from saved probing state, text keywords, or 'general'."""
    saved_topic = _clean_non_general_topic(
        (state.probing_state_json or {}).get("topic")
    )
    if saved_topic is not None:
        return saved_topic
    detected = detect_topic(text or "")
    if detected and detected != "general":
        return detected
    return "general"


def compute_must_ask_for(
    *,
    current_goal: str,
    missing_slots: tuple[str, ...],
    collected_slots: dict[str, Any],
) -> str | None:
    """Return the single next slot/action the responder must ask for."""
    if current_goal == "collect_birth_details":
        return missing_slots[0] if missing_slots else None
    if current_goal == "confirm_birth_details":
        return "confirm_birth_details"
    if current_goal == "probe_worry":
        has_worry = bool(str(collected_slots.get("worry") or "").strip())
        return None if has_worry else "worry"
    return None


def compute_missing_slots(
    *,
    current_goal: str,
    collected_slots: dict[str, Any],
) -> tuple[str, ...]:
    """Return missing slots required to complete the current conversational goal."""
    if current_goal == "collect_birth_details":
        return tuple(
            slot for slot in _REQUIRED_BIRTH_SLOTS if not collected_slots.get(slot)
        )
    if current_goal == "probe_worry":
        return () if collected_slots.get("worry") else ("worry",)
    return ()


def derive_user_mood(
    *,
    text: str,
    memory: UserLongTermMemory | None,
) -> str:
    """Derive user mood deterministically from current_mood or text (0 LLM calls)."""
    if memory is not None and memory.current_mood and memory.current_mood.strip():
        return memory.current_mood.strip().lower()
    lowered = (text or "").lower()
    for mood, keywords in _MOOD_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return mood
    return "neutral"


def allowed_buttons_for_goal(current_goal: str) -> tuple[str, ...]:
    """Return the exact interactive button IDs allowed for a given TurnBrief goal."""
    if current_goal == "confirm_birth_details":
        return ("birth_confirm", "birth_fix")
    return ()


def build_turn_brief(
    *,
    state: ConversationState,
    profile: BirthProfile | None,
    memory: UserLongTermMemory | None,
    language: str,
    text: str,
    compacted_summary: str = "",
    recent_turns: tuple[dict[str, str], ...] = (),
) -> TurnBrief:
    """Assemble a typed TurnBrief with zero extra LLM calls."""
    current_goal = resolve_current_goal(state=state, profile=profile)
    collected = collect_known_slots(profile=profile, state=state)
    missing = compute_missing_slots(
        current_goal=current_goal,
        collected_slots=collected,
    )
    mood = derive_user_mood(text=text, memory=memory)
    buttons = allowed_buttons_for_goal(current_goal)
    active_topic = resolve_active_topic(state=state, text=text)
    must_ask_for = compute_must_ask_for(
        current_goal=current_goal,
        missing_slots=missing,
        collected_slots=collected,
    )
    facts: tuple[str, ...] = ()
    if memory is not None and isinstance(memory.facts_json, list):
        facts = tuple(str(f) for f in memory.facts_json if f)
    return TurnBrief(
        current_goal=current_goal,
        collected_slots=collected,
        missing_slots=missing,
        mood=mood,
        language=language or "hinglish",
        allowed_buttons=buttons,
        compacted_summary=compacted_summary,
        recent_turns=recent_turns,
        memory_facts=facts,
        active_topic=active_topic,
        current_step=current_goal,
        must_ask_for=must_ask_for,
    )


def parse_goal_guided_output(raw: Any) -> GoalGuidedOutput | None:
    """Validate and parse structured JSON returned by goal_guided_responder."""
    if not isinstance(raw, dict):
        return None
    reply_text = raw.get("reply_text")
    extracted_slots = raw.get("extracted_slots")
    detour_handled = raw.get("detour_handled")
    selected_buttons = raw.get("selected_buttons")
    goal_signal = raw.get("goal_signal")

    if not isinstance(reply_text, str) or not reply_text.strip():
        return None
    if not isinstance(extracted_slots, dict):
        return None
    if not isinstance(detour_handled, bool):
        return None
    if not isinstance(selected_buttons, list) or not all(
        isinstance(b, str) for b in selected_buttons
    ):
        return None
    if not isinstance(goal_signal, str) or goal_signal not in VALID_GOAL_SIGNALS:
        return None

    return GoalGuidedOutput(
        reply_text=reply_text.strip(),
        extracted_slots=dict(extracted_slots),
        detour_handled=detour_handled,
        selected_buttons=tuple(selected_buttons),
        goal_signal=goal_signal,
    )


def validate_goal_guided_slots(
    *,
    user_text: str,
    extracted_slots: dict[str, Any],
) -> ConvV2VerificationResult:
    """Reuse conv_v2 anti-hallucination grounding for goal_guided slots."""
    return verify_extracted_fields(user_text=user_text, extracted=extracted_slots)


def validate_selected_buttons(
    *,
    selected_buttons: tuple[str, ...],
    allowed_buttons: tuple[str, ...],
) -> bool:
    """Return True only if every selected button ID is explicitly permitted."""
    if not selected_buttons:
        return True
    allowed_set = set(allowed_buttons)
    return all(btn in allowed_set for btn in selected_buttons)
