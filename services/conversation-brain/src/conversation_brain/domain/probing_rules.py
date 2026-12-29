"""Pure domain rules for durable probing, precautionary confirm, and repeat intent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from conversation_brain.domain.copy import (
    MessageKey,
    precautionary_button_items,
    render_reply,
    wrap_interactive_buttons,
)

_HURRIED_MARKERS: tuple[str, ...] = (
    "jaldi",
    "turant",
    "urgent",
    "abhi batao",
    "quickly",
    "right now",
    "hurry",
    "fast",
    "fatafat",
    "immediately",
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


def detect_topic(text: str) -> str:
    """Best-effort keyword classification for astrology reading topic."""
    lowered = text.lower()
    for topic, keywords in _TOPIC_KEYWORDS:
        if any(kw in lowered for kw in keywords):
            return topic
    return "general"


def is_hurried_or_detailed(text: str) -> bool:
    """Return True when the user asks urgently or already gave a detailed worry."""
    cleaned = text.strip()
    lowered = cleaned.lower()
    if any(marker in lowered for marker in _HURRIED_MARKERS):
        return True
    words = [w for w in cleaned.split() if w]
    return len(words) >= 15 or len(cleaned) >= 100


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

    detected_topic = detect_topic(cleaned_text)
    existing_topic = state.get("topic")
    topic = (
        detected_topic
        if detected_topic != "general" or not existing_topic
        else str(existing_topic)
    )

    existing_worry = str(state.get("worry") or "").strip()
    if existing_worry and cleaned_text:
        worry = f"{existing_worry}; {cleaned_text}"
    else:
        worry = cleaned_text or existing_worry

    effective_max = max(0, min(max_free_probes, 3))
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
