"""Pure Legacy 6-stage + Mind Pass decision logic."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from conversation_brain.domain.compaction_rules import MAX_LONG_TERM_MEMORY_FACTS
from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.priority_gates import ANGRY_ALERT_COOLDOWN_HOURS

_INCOMPLETE_YEAR_RE = re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{3}\b")
_RESEND_LINK_RE = re.compile(
    r"(?:payment\s+link|link\s+dobara|resend\s+link|dobara\s+bhejo|"
    r"link\s+nahi\s+mila|link\s+bhejo)",
    re.IGNORECASE,
)

_SIDE_TALK_RULES: tuple[tuple[str, re.Pattern[str], MessageKey], ...] = (
    (
        "privacy",
        re.compile(
            r"\b(?:private|privacy|safe|surakshit|leak|data\s+safe)\b",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_PRIVACY,
    ),
    (
        "refund",
        re.compile(
            r"(?:refund|paisa\s+wapas|paise\s+wapas|money\s+back)",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_REFUND,
    ),
    (
        "bargaining",
        re.compile(
            r"\b(?:discount|sasta|kam\s+karo|coupon|bargain)\b",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_BARGAINING,
    ),
    (
        "ai_identity",
        re.compile(
            r"(?:are\s+you\s+ai|real\s+pandit|ai\s+ya\s+real|chatbot|virtual\s+pandit|"
            r"insaan\s+ho|asli\s+insaan)",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_AI_IDENTITY,
    ),
    (
        "referral",
        re.compile(
            r"\b(?:referral|refer|invite)\b|dost\s+ko",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_REFERRAL,
    ),
    (
        "not_now",
        re.compile(
            r"(?:abhi\s+nahi|baad\s+mein|not\s+now|later|kal\s+baat)",
            re.IGNORECASE,
        ),
        MessageKey.PROBING_SIDE_TALK_NOT_NOW,
    ),
)

_ANGRY_RE = re.compile(
    r"(?:gussa|angry|bakwas|fraud|scam|human\s+se\s+baat|real\s+insan|"
    r"real\s+insaan|team\s+se\s+connect|manager|complaint|fed\s+up)",
    re.IGNORECASE,
)
_WORRY_RE = re.compile(
    r"(?:pareshaan|pareshan|tension|worr(?:y|ied)|sad|dukhi|confus(?:ed|ing)?|"
    r"samajh\s+nahi|darr|scared|stress|chinta|udaas|ghabra)",
    re.IGNORECASE,
)
_SKIP_MIND_PASS_KINDS = frozenset({"structured_probe", "full_reading"})


@dataclass(frozen=True)
class LegacyPrecheckResult:
    kind: (
        str  # "none" | "paid_question_ack" | "incomplete_year" | "resend_payment_link"
    )
    reply_text: str | None = None


@dataclass(frozen=True)
class SideTalkResult:
    matched: bool
    topic: str | None = None
    reply_text: str | None = None
    needs_llm_companion: bool = False


@dataclass(frozen=True)
class MindPassDecision:
    skipped: bool
    empathy_prefix: str | None = None
    extracted_facts: tuple[str, ...] = ()
    emit_angry_alert: bool = False
    new_last_angry_alert_at: datetime | None = None


def evaluate_legacy_prechecks(
    text: str,
    *,
    has_confirmed_profile: bool,
    has_received_free_overview: bool,
    has_paid_credits: bool,
    has_pending_payment_link: bool = False,
) -> LegacyPrecheckResult:
    """Run deterministic Legacy pre-checks for a turn."""
    stripped = (text or "").strip()
    if not stripped:
        return LegacyPrecheckResult(kind="none")

    if _INCOMPLETE_YEAR_RE.search(stripped):
        return LegacyPrecheckResult(
            kind="incomplete_year",
            reply_text=render_reply(MessageKey.BIRTH_LEGACY_INCOMPLETE_YEAR).text,
        )

    if has_pending_payment_link and _RESEND_LINK_RE.search(stripped):
        return LegacyPrecheckResult(
            kind="resend_payment_link",
            reply_text=render_reply(MessageKey.PAYMENTS_RESEND_LINK_ACK).text,
        )

    if (
        has_confirmed_profile
        and has_received_free_overview
        and has_paid_credits
        and ("?" in stripped or len(stripped.split()) >= 3)
    ):
        return LegacyPrecheckResult(
            kind="paid_question_ack",
            reply_text=render_reply(MessageKey.PROBING_PAID_QUESTION_ACK).text,
        )

    return LegacyPrecheckResult(kind="none")


def evaluate_side_talk(
    text: str,
    *,
    stage: str,
    language: str = "hinglish",
) -> SideTalkResult:
    """Match static side-talk rules or signal LLM companion reply."""
    del stage
    stripped = (text or "").strip()
    if not stripped:
        return SideTalkResult(matched=False, needs_llm_companion=False)

    for topic, pattern, reply_key in _SIDE_TALK_RULES:
        if pattern.search(stripped):
            return SideTalkResult(
                matched=True,
                topic=topic,
                reply_text=render_reply(reply_key, language).text,
                needs_llm_companion=False,
            )

    return SideTalkResult(
        matched=False,
        topic=None,
        reply_text=None,
        needs_llm_companion=True,
    )


def should_skip_mind_pass(*, turn_kind: str) -> bool:
    """Return True when Mind Pass must be skipped (structured probe / full reading)."""
    return (turn_kind or "").strip().lower() in _SKIP_MIND_PASS_KINDS


def merge_memory_facts(
    existing_facts: tuple[str, ...] | list[str],
    new_facts: tuple[str, ...] | list[str],
    *,
    max_facts: int = 14,
) -> tuple[str, ...]:
    """Deduplicate and cap long-term memory facts at max_facts (keeping newest)."""
    merged: list[str] = []
    seen: set[str] = set()
    for fact in (*existing_facts, *new_facts):
        cleaned = fact.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(cleaned)
    if max_facts <= 0:
        return ()
    return tuple(merged[-max_facts:])


def evaluate_mind_pass(
    *,
    text: str,
    turn_kind: str,
    now: datetime,
    last_angry_alert_at: datetime | None = None,
    existing_facts: tuple[str, ...] = (),
    extracted_facts: tuple[str, ...] = (),
    angry_cooldown_hours: int = ANGRY_ALERT_COOLDOWN_HOURS,
    max_facts: int = MAX_LONG_TERM_MEMORY_FACTS,
    context_empathy_json: dict[str, Any] | None = None,
) -> MindPassDecision:
    """Compute Mind Pass empathy prefix, memory cap, and 6h-cooldown anger alert."""
    del context_empathy_json
    if should_skip_mind_pass(turn_kind=turn_kind):
        return MindPassDecision(
            skipped=True,
            empathy_prefix=None,
            extracted_facts=(),
            emit_angry_alert=False,
            new_last_angry_alert_at=last_angry_alert_at,
        )

    stripped = (text or "").strip()
    is_angry = bool(_ANGRY_RE.search(stripped))
    is_worried = bool(_WORRY_RE.search(stripped))

    emit_angry_alert = False
    new_last_angry = last_angry_alert_at
    if is_angry:
        cooldown = timedelta(hours=angry_cooldown_hours)
        if last_angry_alert_at is None or (now - last_angry_alert_at) >= cooldown:
            emit_angry_alert = True
            new_last_angry = now

    empathy_prefix: str | None = None
    if is_angry:
        empathy_prefix = render_reply(MessageKey.PROBING_MIND_PASS_ANGRY_EMPATHY).text
    elif is_worried:
        empathy_prefix = render_reply(MessageKey.PROBING_MIND_PASS_WORRIED_EMPATHY).text

    merged_facts = merge_memory_facts(
        existing_facts,
        extracted_facts,
        max_facts=max_facts,
    )
    return MindPassDecision(
        skipped=False,
        empathy_prefix=empathy_prefix,
        extracted_facts=merged_facts,
        emit_angry_alert=emit_angry_alert,
        new_last_angry_alert_at=new_last_angry,
    )


def apply_mind_pass_to_reply(
    reply_text: str,
    decision: MindPassDecision,
) -> str:
    """Prepend warm empathy prefix when Mind Pass recommends it."""
    if decision.skipped or not decision.empathy_prefix:
        return reply_text
    base = (reply_text or "").strip()
    if not base:
        return decision.empathy_prefix
    if base.startswith(decision.empathy_prefix):
        return base
    return f"{decision.empathy_prefix} {base}"
