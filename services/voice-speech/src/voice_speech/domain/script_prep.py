"""Pure domain functions for TTS script cleanup, verbalization, and pauses."""

from __future__ import annotations

import re

from voice_speech.domain.entities import PersonaProfile

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMOJI_RE = re.compile(
    "["
    "\U0001f600-\U0001f64f"  # emoticons
    "\U0001f300-\U0001f5ff"  # symbols & pictographs
    "\U0001f680-\U0001f6ff"  # transport & map
    "\U0001f700-\U0001f77f"  # alchemical
    "\U0001f780-\U0001f7ff"  # geometric extended
    "\U0001f800-\U0001f8ff"  # supplemental arrows
    "\U0001f900-\U0001f9ff"  # supplemental symbols
    "\U0001fa00-\U0001fa6f"  # chess symbols
    "\U0001fa70-\U0001faff"  # symbols & pictographs extended-A
    "\u2600-\u26ff"  # misc symbols
    "\u2700-\u27bf"  # dingbats
    "\ufe0f"  # variation selector
    "\u200d"  # zero-width joiner
    "]+",
    flags=re.UNICODE,
)
_SYSTEM_NOTE_RE = re.compile(r"\[(?:system|internal|note|debug)[^\]]*\]", re.IGNORECASE)
_MARKDOWN_BULLET_RE = re.compile(r"^\s*[-*•]\s+", re.MULTILINE)
_MARKDOWN_SYMBOL_RE = re.compile(r"[*_`~#>]+")
_PAREN_RE = re.compile(r"\(([^()]{1,120})\)")
_MULTISPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

_ROMAN_WORD_RE = re.compile(r"[A-Za-z]+")
_COMMON_HINGLISH_MARKERS = frozenset(
    {
        "aap",
        "aapka",
        "aapki",
        "aapke",
        "aur",
        "bahut",
        "dekh",
        "dekhte",
        "hain",
        "hai",
        "hoga",
        "hogi",
        "ji",
        "ka",
        "ke",
        "ki",
        "kundli",
        "kya",
        "lagbhag",
        "liye",
        "mein",
        "nahi",
        "namaste",
        "par",
        "samay",
        "shaadi",
        "shubh",
        "vivah",
        "yeh",
        "zaroori",
    }
)

_ORDINAL_WORDS: dict[str, str] = {
    "1st": "first",
    "2nd": "second",
    "3rd": "third",
    "4th": "fourth",
    "5th": "fifth",
    "6th": "sixth",
    "7th": "seventh",
    "8th": "eighth",
    "9th": "ninth",
    "10th": "tenth",
    "11th": "eleventh",
    "12th": "twelfth",
}
_ORDINAL_RE = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)

_MONTH_NAMES: dict[int, str] = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}

_DATE_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")
_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", re.IGNORECASE)
_CURRENCY_RUPEE_RE = re.compile(
    r"(?:₹|Rs\.?\s*)(\d+(?:,\d+)*(?:\.\d+)?)", re.IGNORECASE
)
_PERCENT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*%")

_ASTRO_TERMS: dict[str, str] = {
    "ROI": "R O I",
    "DOB": "date of birth",
    "IST": "I S T",
    "AI": "A I",
    "UPI": "U P I",
    "PDF": "P D F",
    "D1": "D one",
    "D9": "D nine",
    "D10": "D ten",
}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.।?!])\s+")
_ELLIPSIS_TOKEN = "\x00ELLIPSIS\x00"


def needs_script_rewrite(text: str, language: str) -> bool:
    """Return True when text requires Hinglish->Devanagari LLM script_rewrite."""
    lang = language.strip().lower()
    if lang == "english":
        return False
    if lang == "hinglish":
        return True
    if lang == "hindi":
        words = [w.lower() for w in _ROMAN_WORD_RE.findall(text)]
        return any(w in _COMMON_HINGLISH_MARKERS for w in words)
    return False


def clean_script(text: str) -> str:
    """Strip URLs, emojis, markdown symbols, and normalize parenthetical notes."""
    cleaned = _SYSTEM_NOTE_RE.sub("", text)
    cleaned = _URL_RE.sub("", cleaned)
    cleaned = _EMOJI_RE.sub("", cleaned)
    cleaned = _MARKDOWN_BULLET_RE.sub("", cleaned)
    cleaned = _MARKDOWN_SYMBOL_RE.sub("", cleaned)

    def _replace_paren(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if not inner:
            return ""
        return f", yaani {inner}, "

    cleaned = _PAREN_RE.sub(_replace_paren, cleaned)
    # Normalize per-line whitespace while preserving paragraph breaks.
    lines = [_MULTISPACE_RE.sub(" ", line).strip() for line in cleaned.splitlines()]
    joined = "\n".join(lines)
    joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
    return joined.strip()


def _replace_date(match: re.Match[str]) -> str:
    day = int(match.group(1))
    month = int(match.group(2))
    year = match.group(3)
    month_name = _MONTH_NAMES.get(month)
    if month_name is None or not (1 <= day <= 31):
        return match.group(0)
    return f"{day} {month_name} {year}"


def _replace_time(match: re.Match[str]) -> str:
    hour = int(match.group(1))
    minute = int(match.group(2))
    period = match.group(3).upper()
    if period == "AM":
        day_part = "at night" if (hour == 12 or hour < 5) else "in the morning"
    else:
        if hour == 12 or hour < 4:
            day_part = "in the afternoon"
        elif hour < 8:
            day_part = "in the evening"
        else:
            day_part = "at night"
    if minute == 0:
        return f"{hour} o'clock {day_part}"
    return f"{hour} {minute:02d} {day_part}"


def _replace_ordinal(match: re.Match[str]) -> str:
    full = match.group(0).lower()
    if full in _ORDINAL_WORDS:
        return _ORDINAL_WORDS[full]
    return f"number {match.group(1)}"


def verbalize_script(text: str, language: str = "hinglish") -> str:
    """Verbalize currency, ordinals, dates, times, percentages, and acronyms."""
    out = _CURRENCY_RUPEE_RE.sub(
        lambda m: f"{m.group(1).replace(',', '')} rupees",
        text,
    )
    out = _DATE_RE.sub(_replace_date, out)
    out = _TIME_RE.sub(_replace_time, out)
    out = _PERCENT_RE.sub(lambda m: f"{m.group(1)} percent", out)
    out = _ORDINAL_RE.sub(_replace_ordinal, out)
    for term, spoken in _ASTRO_TERMS.items():
        out = re.sub(rf"\b{re.escape(term)}\b", spoken, out)
    if language.strip().lower() == "hinglish":
        out = re.sub(r"\brupees\b", "rupaye", out)
    lines = [_MULTISPACE_RE.sub(" ", line).strip() for line in out.splitlines()]
    return _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(lines)).strip()


def apply_pronunciation(text: str, pronunciation_dict: dict[str, str]) -> str:
    """Apply persona pronunciation dictionary substitutions."""
    out = text
    for source, target in pronunciation_dict.items():
        key = source.strip()
        if not key:
            continue
        pattern = re.compile(rf"\b{re.escape(key)}\b", re.IGNORECASE)
        out = pattern.sub(target, out)
    return out


def split_into_sentences(text: str) -> list[str]:
    """Split text into sentences keeping terminal punctuation."""
    stripped = text.strip()
    if not stripped:
        return []
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(stripped) if p.strip()]
    return parts if parts else [stripped]


def split_paragraph_chunks(text: str, *, max_chars: int = 1200) -> list[str]:
    """Split text into paragraph chunks up to max_chars for script_rewrite."""
    stripped = text.strip()
    if not stripped:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", stripped) if p.strip()]
    chunks: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            chunks.append(para)
            continue
        # Oversized single paragraph: pack sentences greedily within max_chars.
        sentences = split_into_sentences(para)
        current = ""
        for sent in sentences:
            if len(sent) > max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                # Word-boundary fallback for a single sentence > max_chars.
                words = sent.split()
                part = ""
                for word in words:
                    if not part:
                        part = word
                    elif len(part) + 1 + len(word) <= max_chars:
                        part = f"{part} {word}"
                    else:
                        chunks.append(part)
                        part = word
                if part:
                    chunks.append(part)
                continue
            if not current:
                current = sent
            elif len(current) + 1 + len(sent) <= max_chars:
                current = f"{current} {sent}"
            else:
                chunks.append(current)
                current = sent
        if current:
            chunks.append(current)
    return chunks


def segment_with_pauses(
    text: str,
    persona: PersonaProfile,
) -> list[tuple[str, float]]:
    """Split prepared script into ordered (segment_text, trailing_pause_sec) tuples."""
    timings = persona.pause_timings_json
    para_pause = float(timings.get("paragraph_sec", 1.3))
    question_pause = float(timings.get("question_sec", 1.0))
    sentence_pause = float(timings.get("sentence_sec", 0.8))
    ellipsis_pause = float(timings.get("ellipsis_sec", 0.65))
    comma_pause = float(timings.get("comma_sec", 0.28))

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    if not paragraphs:
        return []

    segments: list[tuple[str, float]] = []
    for p_idx, para in enumerate(paragraphs):
        is_last_para = p_idx == len(paragraphs) - 1
        # Protect "..." from being split as three single-period sentences,
        # and avoid splitting decimal numbers like "10.5".
        protected = para.replace("...", _ELLIPSIS_TOKEN)
        raw_parts = re.split(
            rf"({_ELLIPSIS_TOKEN}|(?<!\d)\.(?!\d)|[?।!])",
            protected,
        )

        units: list[tuple[str, str]] = []
        i = 0
        while i < len(raw_parts):
            body = raw_parts[i].strip()
            punct = raw_parts[i + 1] if i + 1 < len(raw_parts) else ""
            if body:
                units.append((body, punct))
            i += 2

        for u_idx, (body, punct) in enumerate(units):
            is_last_unit = u_idx == len(units) - 1
            if punct == _ELLIPSIS_TOKEN:
                display_punct = "..."
                unit_pause = ellipsis_pause
            elif punct == "?":
                display_punct = "?"
                unit_pause = question_pause
            elif punct in (".", "।", "!"):
                display_punct = punct
                unit_pause = sentence_pause
            else:
                display_punct = ""
                unit_pause = sentence_pause

            if is_last_unit and not is_last_para:
                final_pause = para_pause
            else:
                final_pause = unit_pause

            # Split long comma-separated clauses so breathing pauses are emitted.
            if "," in body and len(body) >= 35:
                clauses = [c.strip() for c in body.split(",") if c.strip()]
                if len(clauses) > 1:
                    for c_idx, clause in enumerate(clauses):
                        if c_idx < len(clauses) - 1:
                            segments.append((f"{clause},", comma_pause))
                        else:
                            segments.append((f"{clause}{display_punct}", final_pause))
                    continue

            segments.append((f"{body}{display_punct}", final_pause))

    return segments
