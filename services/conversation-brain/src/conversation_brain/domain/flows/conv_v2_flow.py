"""Pure Conversational v2 flow rules & anti-hallucination verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_DIGIT_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class ConvV2VerificationResult:
    verified_fields: dict[str, Any]
    discarded_fields: tuple[str, ...]


@dataclass(frozen=True)
class ConvV2StopDecision:
    should_stop: bool
    reason: str | None = None


def is_conv_v2_eligible(
    *,
    consent_accepted: bool,
    has_received_free_overview: bool,
) -> bool:
    """Conv v2 is active only post-consent and pre-free-overview."""
    return bool(consent_accepted and not has_received_free_overview)


def _is_date_grounded(value: str, user_text_lower: str) -> bool:
    text_digits = set(_DIGIT_RE.findall(user_text_lower))
    val_digits = _DIGIT_RE.findall(value)
    if not val_digits:
        return value.lower() in user_text_lower
    # Require year or full numeric match to appear in user text
    year_tokens = [d for d in val_digits if len(d) == 4]
    if year_tokens and all(y in text_digits for y in year_tokens):
        return True
    return value.lower() in user_text_lower


def _is_time_grounded(value: str, user_text_lower: str) -> bool:
    if value.lower() in user_text_lower:
        return True
    val_digits = [d.lstrip("0") or "0" for d in _DIGIT_RE.findall(value)]
    text_digits = {d.lstrip("0") or "0" for d in _DIGIT_RE.findall(user_text_lower)}
    return bool(
        val_digits
        and val_digits[0] in text_digits
        and any(
            marker in user_text_lower
            for marker in (":", "am", "pm", "baje", "subah", "shaam", "raat", "dopahar")
        )
    )


def verify_extracted_fields(
    *,
    user_text: str,
    extracted: dict[str, Any],
    existing_fields: dict[str, Any] | None = None,
) -> ConvV2VerificationResult:
    """Discard hallucinated DOB/time/city fields not grounded in user text."""
    del existing_fields
    user_lower = (user_text or "").lower()
    verified: dict[str, Any] = {}
    discarded: list[str] = []

    for key, raw_value in extracted.items():
        if raw_value is None:
            continue
        value_str = str(raw_value).strip()
        if not value_str:
            continue
        grounded = False
        if key == "birth_date":
            grounded = _is_date_grounded(value_str, user_lower)
        elif key == "birth_time":
            grounded = _is_time_grounded(value_str, user_lower)
        else:
            grounded = value_str.lower() in user_lower

        if grounded:
            verified[key] = raw_value
        else:
            discarded.append(key)

    return ConvV2VerificationResult(
        verified_fields=verified,
        discarded_fields=tuple(discarded),
    )


def should_skip_readback_on_estimate(*, estimate_applied: bool) -> bool:
    """Return True when Conv v2 estimate transitions directly to confirmed."""
    return bool(estimate_applied)


def evaluate_conv_v2_stop_condition(
    *,
    probe_count: int,
    latest_answer_word_count: int,
    is_hurried_or_irritated: bool,
    exchange_count: int,
) -> ConvV2StopDecision:
    """Evaluate whether Conv v2 should stop listening and move to reading delivery."""
    if probe_count >= 2:
        return ConvV2StopDecision(should_stop=True, reason="max_probes_reached")
    if latest_answer_word_count >= 40:
        return ConvV2StopDecision(should_stop=True, reason="detailed_answer")
    if is_hurried_or_irritated:
        return ConvV2StopDecision(should_stop=True, reason="hurried_or_irritated")
    if exchange_count >= 4:
        return ConvV2StopDecision(should_stop=True, reason="max_exchanges_reached")
    return ConvV2StopDecision(should_stop=False, reason=None)
