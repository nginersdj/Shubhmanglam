"""Pure persona guardrails for Agent Trial and Conv v2 draft validation."""

from __future__ import annotations

import re
from dataclasses import dataclass

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_APOLOGY_RE = re.compile(
    r"\b(?:sorry|maaf|maafi|kshama|apolog(?:y|ize|ies))\b",
    re.IGNORECASE,
)
_FEAR_GUARANTEE_RE = re.compile(
    r"(?:100\s*%|guarantee(?:d)?|varna\s+bura|darna\s+zaroori|shrap|curse|"
    r"pakka\s+bura|nuksaan\s+hoga)",
    re.IGNORECASE,
)
_AI_HUMAN_CLAIM_RE = re.compile(
    r"(?:ai\s+chatbot|i\s+am\s+an\s+ai|main\s+ek\s+ai|language\s+model|"
    r"i\s+am\s+human|real\s+pandit|asli\s+insaan|insaan\s+nahi)",
    re.IGNORECASE,
)
_PRICE_RE = re.compile(
    r"(?:₹\s*(\d{1,6})|\b(\d{2,6})\s*(?:rupaye|rupees|rs\.?|inr)\b)",
    re.IGNORECASE,
)
_ASTRO_CLAIM_RE = re.compile(
    r"\b(?:shani|mangal|rahu|ketu|guru|shukra|budh|surya|chandra|"
    r"saturn|mars|jupiter|venus|mercury|sun|moon)\b.{0,24}\b"
    r"(?:\d{1,2}(?:st|nd|rd|th)?\s*house|\b\d{1,2}\s*ve?\s*ghar)\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\b\d{2,}\b")
_WORD_RE = re.compile(r"[a-zA-Z0-9\u0900-\u097F]+")

INPUT_EXPECTING_GOALS = frozenset(
    {
        "collect_birth_details",
        "confirm_birth_details",
        "probe_worry",
    }
)
_TEASER_DEAD_END_RE = re.compile(
    r"(?:\b(?:aaiye|aiye|chaliye)\s+(?:charcha\s+shuru\s+karte\s+hain|"
    r"dekhte\s+hain\s+(?:grah(?:o|on)?\s+ki\s+sthiti|kundli|aapki\s+kundli|"
    r"sitare|kya\s+kehti\s+hai)|shuru\s+karte\s+hain)\b"
    r"|\bab\s+(?:hum\s+)?aapki\s+(?:kundli|samasya)\b.{0,30}\bshuru\s+(?:karte|karenge)\b"
    r"|\blet['\u2019]?s\s+(?:start|begin)\s+(?:looking|checking|discussing)\b"
    r"|अब\s+(?:हम\s+)?आपकी\s+(?:कुंडली|समस्या).{0,24}(?:शुरू\s+करते\s+हैं|शुरू\s+करेंगे)"
    r"|आइए\s+चर्चा\s+शुरू\s+करते\s+हैं)",
    re.IGNORECASE,
)
_CTA_PHRASE_RE = re.compile(
    r"\b(?:batayein|bataiye|batao|bata\s+dijiye|likh\s+dijiye|"
    r"share\s+karein|tap\s+karein|click\s+karein|confirm\s+karein|"
    r"choose\s+karein|chunein|tell\s+me|please\s+share|let\s+me\s+know|"
    r"tap\s+(?:confirm|fix|cancel)|confirm\s+kar\s+(?:dein|dijiye))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GuardrailResult:
    passed: bool
    flags: tuple[str, ...]


def _normalize_text(text: str) -> str:
    return " ".join(_WORD_RE.findall(text.lower()))


def evaluate_draft(
    draft_text: str,
    *,
    recent_bot_replies: tuple[str, ...] = (),
    known_chart_facts: tuple[str, ...] = (),
    listed_prices: tuple[str, ...] = (),
    allowed_numbers: tuple[str, ...] = (),
    max_words: int = 70,
    max_questions: int = 1,
    current_goal: str | None = None,
    require_cta: bool = True,
) -> GuardrailResult:
    """Evaluate a draft reply against Pandit ji persona and safety guardrails."""
    text = (draft_text or "").strip()
    flags: list[str] = []

    if len(_APOLOGY_RE.findall(text)) >= 2:
        flags.append("excessive_apology")

    if _URL_RE.search(text):
        flags.append("raw_url")

    if _FEAR_GUARANTEE_RE.search(text):
        flags.append("fear_guarantee")

    if _AI_HUMAN_CLAIM_RE.search(text):
        flags.append("ai_human_claim")

    known_facts_lower = " ".join(f.lower() for f in known_chart_facts)
    for match in _ASTRO_CLAIM_RE.finditer(text):
        claim = match.group(0).lower()
        if claim not in known_facts_lower:
            flags.append("invented_astrology_fact")
            break

    listed_price_set = {p.strip() for p in listed_prices if p.strip()}
    price_numbers_seen: set[str] = set()
    for match in _PRICE_RE.finditer(text):
        price_val = match.group(1) or match.group(2)
        if price_val:
            price_numbers_seen.add(price_val)
            if price_val not in listed_price_set:
                flags.append("unlisted_price")
                break

    if allowed_numbers:
        allowed_set = {
            n.strip() for n in allowed_numbers if n.strip()
        } | listed_price_set
        for num in _NUMBER_RE.findall(text):
            if num in price_numbers_seen:
                continue
            if num not in allowed_set:
                flags.append("invented_number")
                break

    norm_draft = _normalize_text(text)
    if norm_draft:
        draft_words = set(norm_draft.split())
        for prev in recent_bot_replies:
            norm_prev = _normalize_text(prev)
            if not norm_prev:
                continue
            if norm_draft == norm_prev:
                flags.append("repeated_phrasing")
                break
            prev_words = set(norm_prev.split())
            union = draft_words | prev_words
            if union and (len(draft_words & prev_words) / len(union)) >= 0.85:
                flags.append("repeated_phrasing")
                break

    word_count = len(text.split())
    if word_count > max_words:
        flags.append("too_many_words")

    if text.count("?") > max_questions:
        flags.append("too_many_questions")

    if current_goal in INPUT_EXPECTING_GOALS:
        if not text or (_TEASER_DEAD_END_RE.search(text) and "?" not in text):
            flags.append("teaser_dead_end")
        if require_cta and "?" not in text and not _CTA_PHRASE_RE.search(text):
            flags.append("missing_question_or_cta")

    return GuardrailResult(passed=len(flags) == 0, flags=tuple(flags))
