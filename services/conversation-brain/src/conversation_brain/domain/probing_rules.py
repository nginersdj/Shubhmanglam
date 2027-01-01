"""Pure domain rules for durable probing, precautionary confirm, and repeat intent."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from conversation_brain.domain.copy import (
    MessageKey,
    precautionary_button_items,
    render_reply,
    wrap_interactive_buttons,
)

_MAX_ALLOWED_FREE_PROBES = 3

_LEGACY_HURRIED_MARKERS: tuple[str, ...] = (
    "jaldi",
    "jldi",
    "turant",
    "urgent",
    "abhi batao",
    "seedha batao",
    "time nahi",
    "quickly",
    "right now",
    "hurry",
    "fast",
    "fatafat",
    "immediately",
)

_GOAL_GUIDED_EXTRA_HURRIED_MARKERS: tuple[str, ...] = ("bata bhi do",)

_GOAL_GUIDED_HURRIED_RE = re.compile(
    r"\b(?:"
    + "|".join(
        re.escape(marker).replace(r"\ ", r"\s+")
        for marker in (*_LEGACY_HURRIED_MARKERS, *_GOAL_GUIDED_EXTRA_HURRIED_MARKERS)
    )
    + r")\b",
    re.IGNORECASE,
)

_SHORT_AFFIRMATIVES: frozenset[str] = frozenset(
    {
        "ji",
        "haan",
        "ha",
        "han",
        "ok",
        "okay",
        "yes",
        "yep",
        "yup",
        "bilkul",
        "ji haan",
        "haan ji",
        "theek hai",
        "thik hai",
        "sure",
        "go ahead",
    }
)

_REPEAT_MARKERS: tuple[str, ...] = (
    "repeat my last reading",
    "repeat last reading",
    "repeat reading",
    "last reading again",
    "resend reading",
    "resend my reading",
    "dobara sunao",
    "dobara batao",
    "phir se sunao",
    "fir se sunao",
    "phir se batao",
)

_TOPIC_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "marriage",
        ("shaadi", "shadi", "marriage", "vivah", "partner", "spouse", "rishta", "love"),
    ),
    (
        "career",
        (
            "career",
            "naukri",
            "job",
            "promotion",
            "business",
            "vyapar",
            "work",
            "office",
            "salary",
        ),
    ),
    (
        "finance",
        ("paisa", "money", "finance", "karz", "debt", "wealth", "property", "loan"),
    ),
    (
        "health",
        ("health", "swasthya", "bimari", "weight", "body", "sehat", "illness"),
    ),
    (
        "education",
        ("exam", "study", "padhai", "education", "college", "shiksha", "result"),
    ),
    (
        "family",
        (
            "family",
            "parivar",
            "ghar",
            "parents",
            "pita",
            "mata",
            "child",
            "beta",
            "beti",
        ),
    ),
)

_PROBE_QUESTIONS_BY_TOPIC: dict[str, tuple[MessageKey, ...]] = {
    "career": (
        MessageKey.PROBING_QUESTION_CAREER_1,
        MessageKey.PROBING_QUESTION_CAREER_2,
        MessageKey.PROBING_QUESTION_CAREER_3,
    ),
    "marriage": (
        MessageKey.PROBING_QUESTION_MARRIAGE_1,
        MessageKey.PROBING_QUESTION_MARRIAGE_2,
        MessageKey.PROBING_QUESTION_MARRIAGE_3,
    ),
    "general": (
        MessageKey.PROBING_QUESTION_GENERAL_1,
        MessageKey.PROBING_QUESTION_GENERAL_2,
        MessageKey.PROBING_QUESTION_GENERAL_3,
    ),
}


@dataclass(frozen=True)
class ProbingDecision:
    """Outcome of evaluating a single user turn in the PROBING stage."""

    should_stop: bool
    updated_state: dict[str, Any]
    question_to_ask: str | None
    topic: str
    worry: str


@dataclass(frozen=True)
class GoalGuidedProbingDecision:
    """Outcome of deterministic probing cap & trigger check in goal_guided."""

    should_trigger_reading: bool
    reason: str
    updated_state: dict[str, Any]
    topic: str
    worry: str


def detect_topic(text: str) -> str:
    """Best-effort keyword classification for astrology reading topic."""
    lowered = text.lower()
    for topic, keywords in _TOPIC_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return topic
    return "general"


def is_hurried_or_irritated(text: str) -> bool:
    """Return True when the user expresses hurry, impatience, or irritation."""
    return bool(_GOAL_GUIDED_HURRIED_RE.search(text.strip()))


def is_detailed_worry(text: str) -> bool:
    """Return True when the user already gave a detailed worry."""
    cleaned = text.strip()
    words = [w for w in cleaned.split() if w]
    return len(words) >= 15 or len(cleaned) >= 100


def is_hurried_or_detailed(text: str) -> bool:
    """Return True when legacy probing sees urgent markers or a detailed worry."""
    lowered = text.strip().lower()
    legacy_hurried = any(marker in lowered for marker in _LEGACY_HURRIED_MARKERS)
    return legacy_hurried or is_detailed_worry(text)


def is_short_affirmative(text: str) -> bool:
    """Return True when the user sends a short affirmative reply."""
    normalized = " ".join(text.strip().strip(".,!?।").lower().split())
    return normalized in _SHORT_AFFIRMATIVES


def _resolve_topic(text: str, existing_topic: str) -> str:
    detected = detect_topic(text)
    if detected != "general" or not existing_topic:
        return detected
    return existing_topic


def _merge_worry(existing_worry: str, cleaned_text: str) -> str:
    if existing_worry and cleaned_text:
        return f"{existing_worry}; {cleaned_text}"
    return cleaned_text or existing_worry


def evaluate_goal_guided_probing_turn(
    probing_state: dict[str, Any] | None,
    *,
    text: str,
    max_free_probes: int = 2,
) -> GoalGuidedProbingDecision:
    """Evaluate hard probing cap and deterministic overview triggers for goal_guided."""
    state = dict(probing_state or {})
    probe_count = int(state.get("probe_count") or 0)
    existing_worry = str(state.get("worry") or state.get("user_worry") or "").strip()
    existing_topic = str(state.get("topic") or "").strip()
    has_existing_worry = bool(existing_worry) or (
        bool(existing_topic) and existing_topic != "general"
    )

    cleaned_text = text.strip()
    topic = _resolve_topic(cleaned_text, existing_topic)
    has_any_worry = has_existing_worry or topic != "general"

    hurried = is_hurried_or_irritated(cleaned_text)
    affirmative = is_short_affirmative(cleaned_text)
    detailed = is_detailed_worry(cleaned_text)

    if detailed or (not hurried and not affirmative and cleaned_text):
        worry = (
            existing_worry
            if existing_worry and cleaned_text == existing_worry
            else _merge_worry(existing_worry, cleaned_text)
        )
    else:
        worry = existing_worry

    updated_state = dict(state)
    updated_state["probe_count"] = probe_count
    if topic:
        updated_state["topic"] = topic
    if worry:
        updated_state["worry"] = worry

    effective_max = max(0, min(max_free_probes, _MAX_ALLOWED_FREE_PROBES))
    reason: str | None = None
    if probe_count >= effective_max:
        reason = "probe_cap_reached"
    elif hurried and (has_any_worry or probe_count >= 1):
        reason = "hurried_or_irritated"
    elif has_existing_worry and affirmative:
        reason = "affirmative_with_worry"
    elif detailed:
        reason = "detailed_worry"

    return GoalGuidedProbingDecision(
        should_trigger_reading=reason is not None,
        reason=reason or "continue_probing",
        updated_state=updated_state,
        topic=topic or "general",
        worry=worry,
    )


def evaluate_probing_turn(
    probing_state: dict[str, Any] | None,
    *,
    text: str,
    max_free_probes: int = 2,
) -> ProbingDecision:
    """Advance durable probing state and decide whether to probe or start reading."""
    state = dict(probing_state or {})
    current_count = int(state.get("probe_count") or 0)
    asked_raw = state.get("asked_questions")
    asked: list[str] = (
        [str(q) for q in asked_raw] if isinstance(asked_raw, list) else []
    )
    answers_raw = state.get("answers")
    answers: list[str] = (
        [str(a) for a in answers_raw] if isinstance(answers_raw, list) else []
    )

    cleaned_text = text.strip()
    if cleaned_text:
        answers.append(cleaned_text)

    topic = _resolve_topic(cleaned_text, str(state.get("topic") or ""))
    worry = _merge_worry(str(state.get("worry") or "").strip(), cleaned_text)

    effective_max = max(0, min(max_free_probes, _MAX_ALLOWED_FREE_PROBES))
    next_count = current_count + 1
    should_stop = (
        current_count >= effective_max
        or next_count >= effective_max
        or is_hurried_or_detailed(cleaned_text)
    )

    if should_stop:
        updated = {
            "probe_count": max(current_count, next_count),
            "asked_questions": asked,
            "answers": answers,
            "topic": topic,
            "worry": worry,
        }
        return ProbingDecision(
            should_stop=True,
            updated_state=updated,
            question_to_ask=None,
            topic=topic,
            worry=worry,
        )

    candidates = _PROBE_QUESTIONS_BY_TOPIC.get(
        topic, _PROBE_QUESTIONS_BY_TOPIC["general"]
    )
    question = render_reply(candidates[min(len(asked), len(candidates) - 1)]).text
    asked.append(question)
    updated = {
        "probe_count": next_count,
        "asked_questions": asked,
        "answers": answers,
        "topic": topic,
        "worry": worry,
    }
    return ProbingDecision(
        should_stop=False,
        updated_state=updated,
        question_to_ask=question,
        topic=topic,
        worry=worry,
    )


def is_repeat_last_reading_request(text: str) -> bool:
    """Return True if the user asks to repeat their last reading."""
    lowered = text.strip().lower()
    return any(marker in lowered for marker in _REPEAT_MARKERS)


def build_interactive_buttons(
    body_text: str,
    buttons: list[dict[str, str]],
) -> dict[str, Any]:
    """Build an InteractiveButtonsPayload conforming to messaging-gateway.yaml."""
    return wrap_interactive_buttons(body_text, buttons)


def precautionary_buttons(body_text: str) -> dict[str, Any]:
    """Return standard Confirm/Cancel interactive button payload."""
    return build_interactive_buttons(body_text, precautionary_button_items())


def parse_precautionary_choice(
    text: str,
    interactive_reply: dict[str, Any] | None,
) -> str | None:
    """Parse Confirm / Cancel choice from interactive button or plain text."""
    rid = (
        str(interactive_reply.get("id") or "").strip().lower()
        if isinstance(interactive_reply, dict)
        else ""
    )
    lowered = text.strip().lower()

    if rid == "precautionary_cancel" or lowered in ("cancel", "no", "nahi", "nahin"):
        return "cancel"
    if rid == "precautionary_confirm" or lowered in (
        "confirm",
        "yes",
        "haan",
        "ok",
        "proceed",
    ):
        return "confirm"
    return None
