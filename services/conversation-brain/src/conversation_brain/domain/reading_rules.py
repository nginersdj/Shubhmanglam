"""Pure domain rules for reading prompts, overrides, caching & part splitting."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from conversation_brain.ports.providers import ScriptureEnrichment

_GRIEF_KEYWORDS: tuple[str, ...] = (
    "grief",
    "bereavement",
    "dehant",
    "guzar",
    "mrityu",
    "passed away",
    "died",
    "death",
    "shok",
    "lost my father",
    "lost my mother",
    "lost my parent",
    "lost my spouse",
)

_BODY_WEIGHT_KEYWORDS: tuple[str, ...] = (
    "weight",
    "body image",
    "motapa",
    "vajan",
    "body",
    "overweight",
    "underweight",
    "skinny",
    "obesity",
)

FOLLOWUP_CLASSIFIER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "is_in_context_followup": {"type": "boolean"},
        "detected_topic": {"type": "string"},
    },
    "required": ["is_in_context_followup", "detected_topic"],
}


@dataclass(frozen=True)
class ReadingOverrides:
    """Special safety/tone overrides applied to astrology transits and LLM prompts."""

    is_child_under_12: bool
    is_grief: bool
    is_body_weight: bool
    include_marriage_windows: bool
    instruction_clauses: tuple[str, ...]


def detect_reading_overrides(
    *,
    is_under_12: bool,
    question: str,
    topic: str,
) -> ReadingOverrides:
    """Detect child-safe (<12), grief/bereavement, and body/weight overrides."""
    lowered = f"{question} {topic}".lower()
    is_grief = any(kw in lowered for kw in _GRIEF_KEYWORDS)
    is_body_weight = any(kw in lowered for kw in _BODY_WEIGHT_KEYWORDS)

    clauses: list[str] = []
    if is_under_12:
        clauses.append(
            "CHILD-SAFE OVERRIDE (minor under 12): Do not discuss marriage, "
            "career, or money topics; exclude all marriage/romance/career/money "
            "predictions and focus gently on education, health, and wellbeing."
        )
    if is_grief:
        clauses.append(
            "GRIEF / BEREAVEMENT OVERRIDE: The user is experiencing grief or "
            "bereavement. Use a deeply compassionate, calm, supportive tone and "
            "avoid harsh or fatalistic statements."
        )
    if is_body_weight:
        clauses.append(
            "BODY / WEIGHT SENSITIVE OVERRIDE: The user has a body or weight "
            "concern. Use a gentle, non-judgmental tone focusing on holistic "
            "balance and self-care without body-shaming."
        )

    return ReadingOverrides(
        is_child_under_12=is_under_12,
        is_grief=is_grief,
        is_body_weight=is_body_weight,
        include_marriage_windows=not is_under_12,
        instruction_clauses=tuple(clauses),
    )


def build_followup_classifier_prompt(
    *,
    question: str,
    chart_context: dict[str, Any],
) -> tuple[str, list[dict[str, str]], dict[str, Any]]:
    """Build prompt and schema for in-context follow-up classification."""
    instructions = (
        "Determine whether the user's latest message is an in-context follow-up "
        "to their previous reading topic or a new astrology topic. Return JSON "
        "with boolean is_in_context_followup and string detected_topic."
    )
    context_summary = (
        f"Previous topic: {chart_context.get('topic', 'general')}. "
        f"Previous reading summary: {chart_context.get('reading_summary', '')}"
    )
    inputs = [
        {"role": "user", "content": f"{context_summary}\nLatest message: {question}"}
    ]
    return instructions, inputs, FOLLOWUP_CLASSIFIER_SCHEMA


def build_followup_chat_prompt(
    *,
    question: str,
    chart_context: dict[str, Any],
    language: str,
) -> tuple[str, list[dict[str, str]]]:
    """Build prompt for a free in-context follow-up answer via llm(chat)."""
    instructions = (
        f"You are Panditji replying warmly in {language}. Answer the user's "
        "in-context follow-up briefly using the already fetched chart facts and "
        "prior reading summary. Do not invent new planetary positions."
    )
    inputs = [
        {
            "role": "user",
            "content": (
                f"Chart facts: {chart_context.get('chart_facts_summary', '')}\n"
                f"Previous reading: {chart_context.get('reading_summary', '')}\n"
                f"Follow-up question: {question}"
            ),
        }
    ]
    return instructions, inputs


def build_reading_prompt(
    *,
    action_type: str,
    question: str,
    topic: str,
    language: str,
    chart_data: dict[str, Any] | None,
    transits_data: dict[str, Any] | None,
    scripture: ScriptureEnrichment | None,
    overrides: ReadingOverrides,
    history_messages: list[dict[str, str]] | None = None,
    summaries: list[str] | None = None,
) -> tuple[str, list[dict[str, str]]]:
    """Build instructions and inputs for free_reading or paid_reading generation."""
    is_paid = action_type != "initial_overview"
    parts: list[str] = [
        f"You are Panditji delivering a Vedic astrology reading in {language}.",
    ]
    if is_paid:
        parts.append(
            "Deliver a structured 8-part paid reading separated by blank lines "
            "(Part 1 through Part 8) grounded strictly in the provided chart, "
            "transits, and scripture remedies."
        )
    else:
        parts.append(
            "Deliver a warm, concise initial Kundli overview (2-3 short sections) "
            "grounded strictly in the provided chart and transits."
        )
    parts.extend(overrides.instruction_clauses)
    instructions = " ".join(parts)

    context_blocks: list[str] = [
        f"Topic: {topic}",
        f"User question: {question}",
        f"Chart facts: {json.dumps(chart_data or {}, sort_keys=True)}",
        f"Transits: {json.dumps(transits_data or {}, sort_keys=True)}",
    ]
    if scripture is not None:
        context_blocks.append(
            "Scripture & remedies: "
            + json.dumps(
                {
                    "remedies": list(scripture.remedies),
                    "scripture_notes": list(scripture.scripture_notes),
                },
                sort_keys=True,
            )
        )
    if summaries:
        context_blocks.append("Prior conversation summary: " + " | ".join(summaries))

    inputs: list[dict[str, str]] = []
    if history_messages:
        inputs.extend(history_messages)
    inputs.append({"role": "user", "content": "\n".join(context_blocks)})
    return instructions, inputs


def build_saar_prompt(
    *,
    reading_text: str,
    language: str,
) -> tuple[str, list[dict[str, str]]]:
    """Build prompt for the non-fatal bulleted SAAR takeaway summary."""
    instructions = (
        f"Create a concise bulleted SAAR (key takeaways) summary in {language} "
        "based strictly on the paid reading below."
    )
    inputs = [{"role": "user", "content": reading_text}]
    return instructions, inputs


def split_reading_parts(
    text: str,
    *,
    max_part_chars: int = 4000,
) -> list[str]:
    """Split reading text into ordered delivery parts respecting max_part_chars."""
    cleaned = text.strip()
    if not cleaned:
        return [""]

    limit = max(100, int(max_part_chars))
    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    if not paragraphs:
        return [cleaned]

    parts: list[str] = []
    for para in paragraphs:
        if len(para) <= limit:
            parts.append(para)
        else:
            parts.extend(_chunk_long_text(para, limit))
    return parts


def _chunk_long_text(text: str, limit: int) -> list[str]:
    chunks: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        cut = remaining.rfind(" ", 0, limit + 1)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def build_fetched_chart_context(
    *,
    kundli_id: str,
    topic: str,
    chart_data: dict[str, Any] | None,
    reading_summary: str,
) -> dict[str, Any]:
    """Build fresh fetched_chart_context_json resetting free_followups_used to 0."""
    chart_summary = (
        json.dumps(chart_data, sort_keys=True)[:600] if chart_data else kundli_id
    )
    return {
        "kundli_id": kundli_id,
        "topic": topic,
        "chart_facts_summary": chart_summary,
        "reading_summary": reading_summary[:600],
        "free_followups_used": 0,
    }


def build_last_reading_cache(
    *,
    parts: list[str],
    saar: str | None = None,
) -> dict[str, Any]:
    """Build last_reading_cache_json for 0-credit repeat requests."""
    return {
        "parts": list(parts),
        "saar": saar,
    }
