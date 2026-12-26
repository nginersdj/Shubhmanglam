"""Pure domain language detection & 2-turn auto-switch rules (REQ-CONV-022)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[a-zA-Z]+")

_HINGLISH_MARKERS: frozenset[str] = frozenset(
    {
        "mera",
        "meri",
        "mere",
        "hai",
        "hain",
        "hoga",
        "hogi",
        "honge",
        "kab",
        "kya",
        "kaise",
        "kaisa",
        "kaisi",
        "pandit",
        "ji",
        "kaam",
        "theek",
        "thik",
        "nahi",
        "nahin",
        "pata",
        "aage",
        "badho",
        "namaste",
        "namaskar",
        "suno",
        "sawaal",
        "sawal",
        "chahiye",
        "janam",
        "mein",
        "hua",
        "hui",
        "tha",
        "thi",
        "beti",
        "beta",
        "bete",
        "bhej",
        "dijiye",
        "ke",
        "ka",
        "ki",
        "ko",
        "se",
        "liye",
        "karna",
        "baare",
        "jaanna",
        "naam",
        "shaadi",
        "naukri",
        "aap",
        "aapka",
        "aapki",
        "hum",
        "batao",
        "bataiye",
        "kripya",
        "shukriya",
        "dhanyawad",
        "accha",
        "acha",
        "haan",
        "han",
        "paisa",
        "parivar",
        "ghar",
        "din",
        "saal",
        "mahine",
    }
)

_ENGLISH_COMMON_WORDS: frozenset[str] = frozenset(
    {
        "hello",
        "hi",
        "please",
        "tell",
        "about",
        "career",
        "looking",
        "this",
        "year",
        "could",
        "you",
        "check",
        "promotion",
        "timing",
        "thank",
        "what",
        "next",
        "month",
        "prospects",
        "when",
        "will",
        "things",
        "improve",
        "work",
        "job",
        "growth",
        "marriage",
        "health",
        "education",
        "reading",
        "send",
        "how",
        "is",
        "my",
        "the",
        "and",
        "for",
        "with",
        "give",
        "want",
        "know",
        "would",
        "should",
        "reply",
        "english",
        "hindi",
    }
)

_EXPLICIT_SWITCH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "english",
        re.compile(
            r"\b(?:reply|respond|talk|speak|switch|chat|write)\s+(?:to\s+me\s+)?(?:in|to)\s+english\b|\benglish\s+please\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hindi",
        re.compile(
            r"\b(?:reply|respond|talk|speak|switch|chat|write)\s+(?:to\s+me\s+)?(?:in|to)\s+hindi\b|\bhindi\s+mein\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hinglish",
        re.compile(
            r"\b(?:reply|respond|talk|speak|switch|chat|write)\s+(?:to\s+me\s+)?(?:in|to)\s+hinglish\b",
            re.IGNORECASE,
        ),
    ),
)

_BUTTON_TO_LANG: dict[str, str] = {
    "lang_switch_english": "english",
    "lang_switch_hindi": "hindi",
    "lang_switch_hinglish": "hinglish",
}


@dataclass(frozen=True)
class LanguageTurnDecision:
    """Outcome of evaluating a user turn for language auto-switch / lock."""

    language: str
    language_locked: bool
    non_hinglish_streak: int
    last_detected_non_hinglish: str | None = None
    offer_switch_to: str | None = None  # "english" | "hindi" | None
    interactive_buttons: tuple[dict[str, str], ...] = ()


def detect_language(text: str) -> str:
    """Detect 'hindi' (Devanagari), 'english', or 'hinglish' from user text."""
    stripped = text.strip()
    if not stripped:
        return "hinglish"

    if _DEVANAGARI_RE.search(stripped):
        return "hindi"

    words = [w.lower() for w in _LATIN_WORD_RE.findall(stripped)]
    if not words:
        return "hinglish"

    hinglish_hits = sum(1 for w in words if w in _HINGLISH_MARKERS)
    if hinglish_hits > 0:
        return "hinglish"

    english_hits = sum(1 for w in words if w in _ENGLISH_COMMON_WORDS)
    if english_hits >= 2 or (len(words) >= 3 and english_hits >= 1):
        return "english"

    return "hinglish"


def detect_explicit_language_request(text: str) -> str | None:
    """Return requested language if the user explicitly asked to switch."""
    for lang, pattern in _EXPLICIT_SWITCH_PATTERNS:
        if pattern.search(text):
            return lang
    return None


def evaluate_language_turn(
    *,
    text: str,
    current_language: str = "hinglish",
    language_locked: bool = False,
    non_hinglish_streak: int = 0,
    last_detected_non_hinglish: str | None = None,
    interactive_reply_id: str | None = None,
    auto_switch_streak: int = 2,
) -> LanguageTurnDecision:
    """Evaluate language detection, explicit switch, button tap, and 2-turn streak."""
    # 1. Interactive switch button tap immediately locks the chosen language.
    if interactive_reply_id is not None:
        chosen = _BUTTON_TO_LANG.get(interactive_reply_id.strip().lower())
        if chosen is not None:
            return LanguageTurnDecision(
                language=chosen,
                language_locked=True,
                non_hinglish_streak=0,
                last_detected_non_hinglish=None,
                offer_switch_to=None,
                interactive_buttons=(),
            )

    # 2. Explicit switch request immediately locks the requested language.
    explicit = detect_explicit_language_request(text)
    if explicit is not None:
        return LanguageTurnDecision(
            language=explicit,
            language_locked=True,
            non_hinglish_streak=0,
            last_detected_non_hinglish=None,
            offer_switch_to=None,
            interactive_buttons=(),
        )

    # 3. Once locked, never auto-switch or show the switch button again.
    if language_locked:
        return LanguageTurnDecision(
            language=current_language,
            language_locked=True,
            non_hinglish_streak=0,
            last_detected_non_hinglish=None,
            offer_switch_to=None,
            interactive_buttons=(),
        )

    # 4. Track consecutive non-Hinglish streak (reset on Hinglish).
    detected = detect_language(text)
    if detected == "hinglish" or detected == current_language:
        return LanguageTurnDecision(
            language=current_language,
            language_locked=False,
            non_hinglish_streak=0,
            last_detected_non_hinglish=None,
            offer_switch_to=None,
            interactive_buttons=(),
        )

    if last_detected_non_hinglish == detected:
        new_streak = non_hinglish_streak + 1
    else:
        new_streak = 1

    if new_streak >= auto_switch_streak:
        switch_title = "English" if detected == "english" else "हिन्दी"
        buttons = (
            {"id": f"lang_switch_{detected}", "title": switch_title},
            {"id": "lang_switch_hinglish", "title": "Hinglish"},
        )
        return LanguageTurnDecision(
            language=current_language,
            language_locked=False,
            non_hinglish_streak=new_streak,
            last_detected_non_hinglish=detected,
            offer_switch_to=detected,
            interactive_buttons=buttons,
        )

    return LanguageTurnDecision(
        language=current_language,
        language_locked=False,
        non_hinglish_streak=new_streak,
        last_detected_non_hinglish=detected,
        offer_switch_to=None,
        interactive_buttons=(),
    )
