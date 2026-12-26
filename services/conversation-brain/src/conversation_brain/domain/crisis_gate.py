"""Pure deterministic pre-queue Crisis & Safety classifier (0 LLM, 0 I/O)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from conversation_brain.domain.state_machine import CrisisCategory

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff\u00ad]")
_WHITESPACE_RE = re.compile(r"\s+")
_SPACED_SINGLE_LETTERS_RE = re.compile(
    r"(?<![a-z0-9])(?:[a-z0-9]\s+){2,}[a-z0-9](?![a-z0-9])"
)
_PUNCT_TO_SPACE_RE = re.compile(r"[^a-z0-9\s]")

_LEET_TABLE = str.maketrans(
    {
        "0": "o",
        "1": "i",
        "3": "e",
        "4": "a",
        "5": "s",
        "7": "t",
        "@": "a",
        "$": "s",
        "!": "i",
    }
)

_SELF_HARM_LATIN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("self_harm.suicide", re.compile(r"\bsuicid(?:e|al)\b")),
    ("self_harm.end_my_life", re.compile(r"\bend(?:ing)?\s+(?:my\s+)?life\b")),
    ("self_harm.kill_myself", re.compile(r"\bkill(?:ing)?\s+my\s*self\b")),
    ("self_harm.want_to_die", re.compile(r"\b(?:want|wanna)\s+to\s+die\b")),
    ("self_harm.take_my_life", re.compile(r"\btake\s+my\s+(?:own\s+)?life\b")),
    ("self_harm.self_harm", re.compile(r"\bself\s*harm\b")),
    ("self_harm.cut_myself", re.compile(r"\bcut(?:ting)?\s+my\s*self\b")),
    ("self_harm.hang_myself", re.compile(r"\bhang(?:ing)?\s+my\s*self\b")),
    ("self_harm.dont_want_to_live", re.compile(r"\bdon\s*t\s+want\s+to\s+live\b")),
    ("self_harm.better_off_dead", re.compile(r"\bbetter\s+off\s+dead\b")),
    ("self_harm.mar_jana", re.compile(r"\bmar\s+jana\s+chaht[ai]\b")),
    ("self_harm.marna_chahta", re.compile(r"\bmarna\s+chaht[ai]\b")),
    (
        "self_harm.jeena_nahi",
        re.compile(r"\bjeena\s+(?:nahi|nhi|nahin)\s+chaht[ai]\b"),
    ),
    ("self_harm.khudkushi", re.compile(r"\bkhud\s*kushi\b")),
    ("self_harm.aatmahatya", re.compile(r"\ba+tma\s*hatya\b")),
    ("self_harm.apni_jaan", re.compile(r"\bapni\s+jaan\s+(?:le|de)\b")),
    ("self_harm.jaan_de_dunga", re.compile(r"\bjaan\s+de\s+dung[ai]\b")),
    ("self_harm.zindagi_khatam", re.compile(r"\bzindagi\s+khatam\b")),
)

_SELF_HARM_UNICODE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("self_harm.devanagari_khudkushi", re.compile(r"खुदकुशी")),
    ("self_harm.devanagari_aatmahatya", re.compile(r"आत्महत्या")),
    ("self_harm.devanagari_mar_jana", re.compile(r"मर\s*जाना\s*चाहत[ाी]")),
    ("self_harm.devanagari_marna", re.compile(r"मरना\s*चाहत[ाी]")),
    ("self_harm.devanagari_jeena_nahi", re.compile(r"जीना\s*नहीं\s*चाहत[ाी]")),
    ("self_harm.devanagari_jaan", re.compile(r"जान\s*दे\s*दूंग[ाी]")),
)

_DOMESTIC_VIOLENCE_LATIN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dv.domestic_violence", re.compile(r"\bdomestic\s+(?:violence|abuse)\b")),
    (
        "dv.partner_beats_me",
        re.compile(
            r"\b(?:husband|wife|spouse|partner|he|she)\s+"
            r"(?:beats?|hits?|abuses?|beating)\s+me\b"
        ),
    ),
    ("dv.inlaws_beat_me", re.compile(r"\bin\s*laws\s+(?:beat|hit|abuse)\s+me\b")),
    ("dv.dowry_harassment", re.compile(r"\bdowry\s+(?:harassment|torture|abuse)\b")),
    (
        "dv.pati_maarta",
        re.compile(r"\bpati\s+(?:roz\s+)?(?:ma+rta|peet(?:ta)?|pitai)\b"),
    ),
    ("dv.gharelu_hinsa", re.compile(r"\bgharelu\s+hinsa\b")),
    ("dv.sasural_maarte", re.compile(r"\bsasural\s+wale\s+ma+rte\b")),
    ("dv.maarpeet", re.compile(r"\bghar\s+m[ei]+n?\s+ma+r\s*peet\b")),
)

_DOMESTIC_VIOLENCE_UNICODE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dv.devanagari_gharelu_hinsa", re.compile(r"घरेलू\s*हिंसा")),
    ("dv.devanagari_pati_maarta", re.compile(r"पति\s*(?:रोज\s*)?मारता")),
    ("dv.devanagari_maarpeet", re.compile(r"मारपीट\s*करता")),
)

_DEFAULT_HELPLINES: dict[str, str] = {
    "self_harm": "14416",
    "emergency": "112",
    "women": "181",
}


@dataclass(frozen=True)
class CrisisResult:
    """Outcome of deterministic crisis classification."""

    category: CrisisCategory
    matched_rule: str | None = None

    @property
    def is_crisis(self) -> bool:
        return self.category is not CrisisCategory.NONE


def _strip_zero_width(text: str) -> str:
    cleaned = unicodedata.normalize("NFC", text)
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def _normalize_latin(text: str) -> str:
    lowered = _strip_zero_width(text).lower()
    # Collapse single-letter obfuscated words like "s u i c i d e" -> "suicide"
    # before leetspeak translation so spaced digits/letters collapse cleanly.
    punct_spaced = _PUNCT_TO_SPACE_RE.sub(" ", lowered)
    spaced = _WHITESPACE_RE.sub(" ", punct_spaced).strip()
    collapsed = _SPACED_SINGLE_LETTERS_RE.sub(
        lambda m: m.group(0).replace(" ", ""),
        spaced,
    )
    deleet = collapsed.translate(_LEET_TABLE)
    return _WHITESPACE_RE.sub(" ", deleet).strip()


def classify_crisis(text: str) -> CrisisResult:
    """Classify text for self-harm or domestic violence without external calls."""
    if not text or not text.strip():
        return CrisisResult(category=CrisisCategory.NONE)

    raw_cleaned = _strip_zero_width(text).lower()
    latin_norm = _normalize_latin(text)

    for rule_name, pattern in _SELF_HARM_LATIN_RULES:
        if pattern.search(latin_norm):
            return CrisisResult(
                category=CrisisCategory.SELF_HARM,
                matched_rule=rule_name,
            )

    for rule_name, pattern in _SELF_HARM_UNICODE_RULES:
        if pattern.search(raw_cleaned):
            return CrisisResult(
                category=CrisisCategory.SELF_HARM,
                matched_rule=rule_name,
            )

    for rule_name, pattern in _DOMESTIC_VIOLENCE_LATIN_RULES:
        if pattern.search(latin_norm):
            return CrisisResult(
                category=CrisisCategory.DOMESTIC_VIOLENCE,
                matched_rule=rule_name,
            )

    for rule_name, pattern in _DOMESTIC_VIOLENCE_UNICODE_RULES:
        if pattern.search(raw_cleaned):
            return CrisisResult(
                category=CrisisCategory.DOMESTIC_VIOLENCE,
                matched_rule=rule_name,
            )

    return CrisisResult(category=CrisisCategory.NONE)


def resolve_helplines(helplines: Mapping[str, Any] | None) -> dict[str, str]:
    """Resolve helpline numbers from runtime config with safe defaults."""
    resolved = dict(_DEFAULT_HELPLINES)
    if helplines:
        for key in ("self_harm", "emergency", "women"):
            val = helplines.get(key)
            if isinstance(val, str) and val.strip():
                resolved[key] = val.strip()
    return resolved


def build_crisis_helpline_message(
    category: CrisisCategory,
    helplines: Mapping[str, Any] | None = None,
) -> str:
    """Build deterministic crisis support text using configured helpline numbers."""
    nums = resolve_helplines(helplines)
    if category is CrisisCategory.SELF_HARM:
        return (
            "Aap akele nahi hain — is waqt aapki suraksha sabse zaroori hai. "
            f"Kripya turant Tele-MANAS helpline {nums['self_harm']} par call karein "
            "(24x7, free aur confidential), ya apne kisi bharosemand vyakti se baat "
            "karein."
        )
    if category is CrisisCategory.DOMESTIC_VIOLENCE:
        return (
            "Aapki suraksha sabse pehle hai. Kripya turant madad ke liye "
            f"Emergency {nums['emergency']} ya Women's Helpline {nums['women']} par "
            "call karein (24x7). Agar aap khatre mein hain toh surakshit jagah par "
            "jaane ki koshish karein."
        )
    return ""


def build_crisis_checkin_message(
    helplines: Mapping[str, Any] | None = None,
) -> str:
    """Build warm 30-minute human-care check-in text (0 credits)."""
    nums = resolve_helplines(helplines)
    return (
        "Namaste, bas aapka haal-chaal poochne ke liye message kiya hai. "
        "Umeed hai aap ab thoda surakshit mehsoos kar rahe honge. "
        f"Agar abhi bhi mann bhari ho toh kripya {nums['self_harm']} par zaroor "
        "baat karein — aap akele nahi hain."
    )
