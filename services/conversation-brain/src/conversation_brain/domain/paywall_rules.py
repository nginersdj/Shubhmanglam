"""Pure domain rules for paywall anti-spam cadence and Manual UPI UTR parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

_SIMPLE_ACKS: frozenset[str] = frozenset(
    {
        "ok",
        "okay",
        "okk",
        "k",
        "hmm",
        "hmmm",
        "hm",
        "ji",
        "haan",
        "han",
        "ha",
        "yes",
        "yeah",
        "yep",
        "no",
        "nah",
        "thanks",
        "thank you",
        "thx",
        "ty",
        "dhanyawad",
        "shukriya",
        "achha",
        "accha",
        "theek hai",
        "thik hai",
        "noted",
        "got it",
        "namaste",
        "pranam",
        "ram ram",
    }
)

_EXPLICIT_PAYMENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(pay|payment|paid|recharge|top\s*up|buy|purchase)\b", re.IGNORECASE),
    re.compile(
        r"\b(pack|plan|credits?|subscription|upi|razorpay|link\s+bhejo|bhej\s*do)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(kharid|khareed|paisa|paise|rupaye|fees?|cost|price)\b",
        re.IGNORECASE,
    ),
)

_UTR_CANDIDATE_RE = re.compile(r"\b[A-Z0-9]{12,22}\b")
_UTR_CANCEL_TERMS: frozenset[str] = frozenset(
    {
        "cancel",
        "exit",
        "stop",
        "quit",
        "back",
        "skip",
        "chodo",
        "chhodo",
        "band karo",
        "nahi",
        "no",
    }
)


@dataclass(frozen=True)
class PaywallDecision:
    """Result of evaluating paywall anti-spam cadence rules."""

    allow_pitch: bool
    reason: str
    updated_pitches_today: int
    updated_pitch_date_ist: date
    updated_non_ack_turns: int


def _to_ist_date(dt: datetime) -> date:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(IST).date()


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def is_simple_ack(text: str) -> bool:
    """Return True if the message is a simple acknowledgement (e.g. ok, hmm, ji)."""
    norm = _normalize(text)
    if not norm:
        return True
    return norm in _SIMPLE_ACKS


def is_explicit_payment_request(text: str) -> bool:
    """Return True if the user explicitly asked to pay or buy credits."""
    if not text.strip():
        return False
    return any(pattern.search(text) for pattern in _EXPLICIT_PAYMENT_PATTERNS)


def evaluate_paywall_pitch(
    *,
    text: str,
    now: datetime,
    paywall_pitches_today: int,
    paywall_pitch_date_ist: date | None,
    last_paywall_pitch_at: datetime | None,
    non_ack_turns_since_pitch: int,
    paywall_daily_cap: int = 3,
    paywall_min_gap_hours: int = 6,
) -> PaywallDecision:
    """Evaluate whether a paywall payment link may be pitched on this turn."""
    ist_today = _to_ist_date(now)
    pitches_today = paywall_pitches_today if paywall_pitch_date_ist == ist_today else 0

    if is_explicit_payment_request(text):
        return PaywallDecision(
            allow_pitch=True,
            reason="explicit_request",
            updated_pitches_today=pitches_today + 1,
            updated_pitch_date_ist=ist_today,
            updated_non_ack_turns=0,
        )

    if is_simple_ack(text):
        return PaywallDecision(
            allow_pitch=False,
            reason="simple_ack",
            updated_pitches_today=pitches_today,
            updated_pitch_date_ist=ist_today,
            updated_non_ack_turns=non_ack_turns_since_pitch,
        )

    new_non_ack = non_ack_turns_since_pitch + 1

    if pitches_today >= paywall_daily_cap:
        return PaywallDecision(
            allow_pitch=False,
            reason="daily_cap_reached",
            updated_pitches_today=pitches_today,
            updated_pitch_date_ist=ist_today,
            updated_non_ack_turns=new_non_ack,
        )

    if last_paywall_pitch_at is not None:
        ref_now = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
        ref_last = (
            last_paywall_pitch_at
            if last_paywall_pitch_at.tzinfo is not None
            else last_paywall_pitch_at.replace(tzinfo=UTC)
        )
        if ref_now - ref_last < timedelta(hours=paywall_min_gap_hours):
            return PaywallDecision(
                allow_pitch=False,
                reason="min_gap_not_elapsed",
                updated_pitches_today=pitches_today,
                updated_pitch_date_ist=ist_today,
                updated_non_ack_turns=new_non_ack,
            )

    if new_non_ack < 3:
        return PaywallDecision(
            allow_pitch=False,
            reason="cadence_not_met",
            updated_pitches_today=pitches_today,
            updated_pitch_date_ist=ist_today,
            updated_non_ack_turns=new_non_ack,
        )

    return PaywallDecision(
        allow_pitch=True,
        reason="allowed",
        updated_pitches_today=pitches_today + 1,
        updated_pitch_date_ist=ist_today,
        updated_non_ack_turns=0,
    )


def extract_utr(text: str) -> str | None:
    """Extract a 12-22 char alphanumeric UTR reference from user text."""
    if not text.strip():
        return None
    normalized = text.upper().replace("-", "").replace(" ", "")
    match = _UTR_CANDIDATE_RE.fullmatch(normalized)
    if match:
        return match.group(0)
    for token in re.split(r"[\s,:;()]+", text.upper()):
        cleaned = token.replace("-", "")
        if _UTR_CANDIDATE_RE.fullmatch(cleaned) and any(ch.isdigit() for ch in cleaned):
            return cleaned
    return None


def is_cancel_utr(text: str) -> bool:
    """Return True if the user wants to cancel the Manual UPI UTR side-flow."""
    norm = _normalize(text)
    return norm in _UTR_CANCEL_TERMS
