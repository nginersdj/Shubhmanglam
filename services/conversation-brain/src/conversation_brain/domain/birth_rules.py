"""Pure domain birth-collection, uncertainty, and age-guard rules."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, time
from typing import Any

from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.entities import BirthProfile

_CHILD_UNSAFE_TOPICS: frozenset[str] = frozenset(
    {"marriage", "career", "money", "shaadi", "job", "finance", "wealth", "business"}
)

_CHILD_CONTEXT_MARKERS: tuple[str, ...] = (
    "mera beta",
    "meri beti",
    "mere bete",
    "mere bacche",
    "mera baccha",
    "my son",
    "my daughter",
    "my child",
    "my kid",
    "my baby",
    "for my child",
    "for my son",
    "for my daughter",
    "bachche ka",
    "bachi ka",
    "bete ka",
    "beti ka",
    "beti ke",
    "bete ke",
)

_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_MONTH_PATTERN = "|".join(sorted(_MONTH_MAP.keys(), key=len, reverse=True))

_RE_ISO_DATE = re.compile(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b")
_RE_DMY_DATE = re.compile(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b")
_RE_DAY_MONTH_YEAR = re.compile(
    rf"\b(\d{{1,2}})\s+({_MONTH_PATTERN})\s*,?\s*(\d{{4}})\b", re.IGNORECASE
)
_RE_MONTH_DAY_YEAR = re.compile(
    rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}})\s*,?\s*(\d{{4}})\b", re.IGNORECASE
)
_RE_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})\s+({_MONTH_PATTERN})\b", re.IGNORECASE)
_RE_MONTH_DAY = re.compile(rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}})\b", re.IGNORECASE)
_RE_MONTH_YEAR = re.compile(rf"\b({_MONTH_PATTERN})\s*,?\s*(\d{{4}})\b", re.IGNORECASE)
_RE_YEAR_ONLY = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")

_RE_TIME_12H = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)\b", re.IGNORECASE
)
_RE_TIME_24H = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\b")
_RE_NAME = re.compile(
    r"(?:mera\s+naam|my\s+name\s+is|name\s*[:=])\s*([A-Za-z][A-Za-z\s]{1,40}?)(?:\s+hai\b|,|$)",
    re.IGNORECASE,
)

_UNKNOWN_TIME_MARKERS: tuple[str, ...] = (
    "time unknown",
    "unknown time",
    "no time",
    "samay nahi pata",
    "time nahi pata",
    "waqt nahi pata",
    "don't know time",
    "dont know time",
)

_DAYPART_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("morning", ("morning", "subah", "savere")),
    ("afternoon", ("afternoon", "dopahar")),
    ("evening", ("evening", "shaam", "sham")),
    ("night", ("night", "raat")),
)

_RELATIONSHIP_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("daughter", ("meri beti", "my daughter", "daughter", "beti ke", "beti ka")),
    ("son", ("mera beta", "my son", "mere bete", "bete ke", "bete ka")),
    ("child", ("my child", "my kid", "mera baccha", "mere bacche", "bachche ka")),
    ("spouse", ("my wife", "my husband", "meri patni", "mere pati", "spouse")),
    ("parent", ("my mother", "my father", "meri maa", "mere papa")),
    ("sibling", ("my brother", "my sister", "mera bhai", "meri behen")),
    ("partner", ("my partner", "my fiance", "fiancee")),
)

_EDIT_VERB_MARKERS: tuple[str, ...] = (
    "edit",
    "change",
    "update",
    "correct",
    "fix",
    "badal",
    "sahi kar",
)

_EDIT_FIELD_MARKERS: tuple[str, ...] = (
    "birth",
    "dob",
    "time",
    "date",
    "place",
    "city",
    "janam",
    "samay",
)

_CHART_REQUEST_MARKERS: tuple[str, ...] = (
    "kundli chart",
    "chart image",
    "my chart",
    "meri kundli",
    "send my kundli",
    "kundli bhej",
    "chart bhej",
    "janam patri",
    "lagna chart",
)

_NOISE_PLACE_PHRASES: frozenset[str] = frozenset(
    {
        "morning",
        "afternoon",
        "evening",
        "night",
        "subah",
        "dopahar",
        "shaam",
        "sham",
        "raat",
        "time unknown",
        "unknown time",
        "unknown",
        "am",
        "pm",
        "dob",
        "born",
        "my",
        "is",
        "in",
        "at",
        "fix",
        "confirm",
        "cancel",
    }
)


@dataclass(frozen=True)
class AgeGuardResult:
    """Outcome of evaluating a birth date against 18+ and <12 safety rules."""

    is_underage_blocked: bool = False
    is_under_12: bool = False
    relationship: str = "self"
    needs_clarification: bool = False
    reply_text: str | None = None


@dataclass(frozen=True)
class BirthUncertaintyDefaults:
    """Configurable uncertainty midpoints from service_config (D-023)."""

    morning: time = time(9, 0, 0)
    afternoon: time = time(14, 0, 0)
    evening: time = time(19, 0, 0)
    night: time = time(22, 0, 0)
    unknown: time = time(12, 0, 0)
    month_only_day: int = 15
    year_only_month: int = 7
    year_only_day: int = 1

    @classmethod
    def from_config(cls, raw: dict[str, Any] | None) -> BirthUncertaintyDefaults:
        if not isinstance(raw, dict):
            return cls()
        month_day_str = str(raw.get("year_only_month_day") or "07-01")
        y_month, y_day = 7, 1
        parts = month_day_str.split("-")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            y_month, y_day = int(parts[0]), int(parts[1])
        return cls(
            morning=_parse_hms(raw.get("morning"), time(9, 0, 0)),
            afternoon=_parse_hms(raw.get("afternoon"), time(14, 0, 0)),
            evening=_parse_hms(raw.get("evening"), time(19, 0, 0)),
            night=_parse_hms(raw.get("night"), time(22, 0, 0)),
            unknown=_parse_hms(raw.get("unknown"), time(12, 0, 0)),
            month_only_day=int(raw.get("month_only_day") or 15),
            year_only_month=y_month,
            year_only_day=y_day,
        )


@dataclass(frozen=True)
class ExtractedBirthDetails:
    """Normalized birth details extracted from a turn's text or interactive form."""

    display_name: str | None = None
    gender: str | None = None
    birth_date: date | None = None
    birth_date_is_estimated: bool = False
    partial_dob: dict[str, int] | None = None
    birth_time: time | None = None
    time_accuracy: str | None = None
    raw_birthplace: str | None = None
    invalid_date_reason: str | None = None


def _parse_hms(raw: Any, fallback: time) -> time:
    if isinstance(raw, time):
        return raw
    if not isinstance(raw, str):
        return fallback
    parts = raw.strip().split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        second = int(parts[2]) if len(parts) > 2 else 0
        return time(hour, minute, second)
    except (ValueError, IndexError):
        return fallback


def _completed_years(birth_date: date, reference_date: date) -> int:
    years = reference_date.year - birth_date.year
    if (reference_date.month, reference_date.day) < (
        birth_date.month,
        birth_date.day,
    ):
        years -= 1
    return years


def has_child_context(text: str) -> bool:
    """Return True if the user message mentions a child/son/daughter context."""
    lowered = text.lower()
    return any(marker in lowered for marker in _CHILD_CONTEXT_MARKERS)


def evaluate_age_guard(
    *,
    birth_date: date,
    reference_date: date,
    relationship: str = "self",
    child_context_mentioned: bool = False,
    underage_cutoff_years: int = 18,
    child_safe_cutoff_years: int = 12,
) -> AgeGuardResult:
    """Evaluate age-guard rules for a DOB against 18+ and <12 policies."""
    age = _completed_years(birth_date, reference_date)
    is_child_rel = relationship in ("child", "daughter", "son")

    if age < 10:
        if is_child_rel or child_context_mentioned:
            return AgeGuardResult(
                is_underage_blocked=False,
                is_under_12=True,
                relationship=relationship if is_child_rel else "child",
                needs_clarification=False,
            )
        return AgeGuardResult(
            is_underage_blocked=False,
            is_under_12=False,
            relationship=relationship,
            needs_clarification=True,
            reply_text=render_reply(MessageKey.BIRTH_AGE_CLARIFY_CHILD).text,
        )

    if is_child_rel:
        return AgeGuardResult(
            is_underage_blocked=False,
            is_under_12=age < child_safe_cutoff_years,
            relationship=relationship,
            needs_clarification=False,
        )

    if age < underage_cutoff_years:
        return AgeGuardResult(
            is_underage_blocked=True,
            is_under_12=age < child_safe_cutoff_years,
            relationship=relationship,
            needs_clarification=False,
            reply_text=render_reply(MessageKey.GATES_UNDERAGE_BLOCKED).text,
        )

    return AgeGuardResult(
        is_underage_blocked=False,
        is_under_12=False,
        relationship=relationship,
        needs_clarification=False,
    )


def filter_child_safe_topics(topics: list[str]) -> list[str]:
    """Remove marriage/career/money topics for child (<12) profiles."""
    return [t for t in topics if t.strip().lower() not in _CHILD_UNSAFE_TOPICS]


def validate_birth_date(birth_date: date, reference_date: date) -> str | None:
    """Validate birth_date is >= 1900-01-01 and not in the future."""
    if birth_date < date(1900, 1, 1):
        return "Birth date must be on or after 1900-01-01."
    if birth_date > reference_date:
        return "Birth date cannot be in the future."
    return None


def detect_family_relationship(text: str) -> str | None:
    """Detect whether the user is asking for a family member's profile."""
    lowered = text.lower()
    for relationship, markers in _RELATIONSHIP_KEYWORDS:
        if any(marker in lowered for marker in markers):
            return relationship
    return None


def is_post_confirm_edit_request(text: str) -> bool:
    """Return True if the user is asking to edit confirmed birth details."""
    lowered = text.lower()
    has_verb = any(
        re.search(rf"\b{re.escape(verb)}\b", lowered) for verb in _EDIT_VERB_MARKERS
    )
    has_field = any(
        re.search(rf"\b{re.escape(field)}\b", lowered) for field in _EDIT_FIELD_MARKERS
    )
    return has_verb and has_field


def is_birth_fix_intent(
    text: str,
    interactive_reply: dict[str, Any] | None = None,
) -> bool:
    """Return True if the user tapped Fix or asked to correct during read-back."""
    if isinstance(interactive_reply, dict):
        rid = str(interactive_reply.get("id") or "").strip().lower()
        if rid in ("birth_fix", "fix", "edit_birth"):
            return True
    lowered = text.lower()
    return bool(
        re.search(
            r"\b(?:fix|galat|wrong|change|edit|correct|badal|badalna)\b",
            lowered,
        )
    )


_CONFIRM_BUTTON_IDS: frozenset[str] = frozenset({"birth_confirm", "confirm"})

_RE_CONFIRM_INTENT = re.compile(
    r"^\s*(?:(?:confirm(?:ed)?|haan|ha|ji|yes|yep|yeah|sahi\s+hai|theek\s+hai|"
    r"thik\s+hai|ok(?:ay)?|done|bilkul\s+sahi)(?:\s+(?:theek|thik|sahi)\s+hai)?)"
    r"(?:\s*[,!.\-]|$)",
    re.IGNORECASE,
)

_RE_CONFIRM_NEGATION = re.compile(
    r"\b(?:nahi|nahin|no|not|galat|wrong|fix|change|edit|correct|badal|badalna|"
    r"pandit\s+ji|guru\s+ji|se\s+pehle)\b",
    re.IGNORECASE,
)


def is_birth_confirm_intent(
    text: str,
    interactive_reply: dict[str, Any] | None = None,
) -> bool:
    """Return True if the user tapped Confirm or gave explicit confirm intent."""
    if isinstance(interactive_reply, dict):
        rid = str(interactive_reply.get("id") or "").strip().lower()
        if rid in _CONFIRM_BUTTON_IDS:
            return True
        if rid in ("birth_fix", "fix", "edit_birth"):
            return False
    stripped = (text or "").strip()
    if not stripped:
        return False
    if _RE_CONFIRM_NEGATION.search(stripped):
        return False
    return bool(_RE_CONFIRM_INTENT.search(stripped))


_RE_CONFIRM_SEPARATORS = re.compile(r"[,!.\-\n]")

# D-091 filler words. "bilkul" stays in "bilkul sahi", itself a confirm phrase,
# but not in "bilkul sahi hai", where "sahi hai" is the confirm phrase.
_RE_CONFIRM_FILLER = re.compile(
    r"\b(?:ji|sab|bilkul(?!\s+sahi\b(?!\s+hai\b))|ok|thank\s+you|kar\s+dijiye)\b",
    re.IGNORECASE,
)


# Emoji symbols, skin tones, and the joiner / variation selector / keycap marks.
# Matched by code point so that Devanagari vowel signs are left alone.
_EMOJI_MARKS: frozenset[str] = frozenset("\u200d\ufe0f\u20e3")


def _strip_emoji(text: str) -> str:
    return "".join(
        " "
        if unicodedata.category(ch) == "So"
        or "\U0001f3fb" <= ch <= "\U0001f3ff"
        or ch in _EMOJI_MARKS
        else ch
        for ch in text
    )


def _is_bare_confirm_part(part: str) -> bool:
    rest = " ".join(_RE_CONFIRM_FILLER.sub(" ", _strip_emoji(part)).split())
    return not rest or bool(_RE_CONFIRM_INTENT.fullmatch(rest))


def worry_text_from_confirmation(
    text: str,
    interactive_reply: dict[str, Any] | None = None,
) -> str:
    """Return the part of a read-back reply that may be stored as a worry.

    A bare confirmation (button tap, or confirm phrases, filler words and emoji
    only) returns "", whether or not it is read as confirming (D-092).
    """
    kept = (text or "").strip()
    if isinstance(interactive_reply, dict):
        rid = str(interactive_reply.get("id") or "").strip().lower()
        if rid in _CONFIRM_BUTTON_IDS:
            # A batched turn can carry a typed worry next to the button title.
            title = str(interactive_reply.get("title") or "").strip().lower()
            kept = "\n".join(
                line for line in kept.splitlines() if line.strip().lower() != title
            ).strip()
    parts = [p.strip() for p in _RE_CONFIRM_SEPARATORS.split(kept) if p.strip()]
    if all(_is_bare_confirm_part(part) for part in parts):
        return ""
    return kept


def is_chart_request(text: str) -> bool:
    """Return True if the user is requesting their Kundli chart image."""
    lowered = text.lower()
    return any(marker in lowered for marker in _CHART_REQUEST_MARKERS)


def parse_city_choice(
    text: str,
    interactive_reply: dict[str, Any] | None,
    num_candidates: int,
) -> int | None:
    """Parse a 1-based city disambiguation choice into a 0-based index."""
    if num_candidates <= 0:
        return None
    if isinstance(interactive_reply, dict):
        rid = str(interactive_reply.get("id") or "").strip().lower()
        m_id = re.search(r"(\d+)$", rid)
        if m_id:
            idx = int(m_id.group(1)) - 1
            if 0 <= idx < num_candidates:
                return idx
    stripped = text.strip()
    if stripped.isdigit():
        idx = int(stripped) - 1
        if 0 <= idx < num_candidates:
            return idx
    m_num = re.search(r"\b([1-9])\b", stripped)
    if m_num:
        idx = int(m_num.group(1)) - 1
        if 0 <= idx < num_candidates:
            return idx
    return None


def extract_birth_details(
    *,
    text: str,
    interactive_reply: dict[str, Any] | None,
    reference_date: date,
    defaults: BirthUncertaintyDefaults,
    existing_partial_dob: dict[str, Any] | None = None,
) -> ExtractedBirthDetails:
    """Extract birth details from an interactive form or free text."""
    if (
        isinstance(interactive_reply, dict)
        and interactive_reply.get("reply_type") == "flow_response"
        and isinstance(interactive_reply.get("response_json"), dict)
    ):
        return _extract_from_flow_response(
            interactive_reply["response_json"],
            reference_date=reference_date,
            defaults=defaults,
        )

    display_name: str | None = None
    m_name = _RE_NAME.search(text)
    if m_name:
        display_name = m_name.group(1).strip()

    birth_time, time_accuracy = _extract_time(text, defaults=defaults)
    raw_birthplace = _extract_birthplace(text)

    birth_date, is_estimated, partial_dob, invalid_reason = _extract_date_with_stitch(
        text=text,
        reference_date=reference_date,
        defaults=defaults,
        existing_partial_dob=existing_partial_dob,
        has_other_fields=(birth_time is not None or raw_birthplace is not None),
    )

    return ExtractedBirthDetails(
        display_name=display_name,
        gender=None,
        birth_date=birth_date,
        birth_date_is_estimated=is_estimated,
        partial_dob=partial_dob,
        birth_time=birth_time,
        time_accuracy=time_accuracy,
        raw_birthplace=raw_birthplace,
        invalid_date_reason=invalid_reason,
    )


def _extract_from_flow_response(
    payload: dict[str, Any],
    *,
    reference_date: date,
    defaults: BirthUncertaintyDefaults,
) -> ExtractedBirthDetails:
    name_raw = payload.get("name")
    display_name = (
        str(name_raw).strip()
        if isinstance(name_raw, str) and name_raw.strip()
        else None
    )
    gender_raw = payload.get("gender")
    gender = (
        str(gender_raw).strip().lower()
        if isinstance(gender_raw, str) and gender_raw.strip()
        else None
    )
    place_raw = payload.get("birthplace") or payload.get("city")
    raw_birthplace = (
        str(place_raw).strip()
        if isinstance(place_raw, str) and place_raw.strip()
        else None
    )

    birth_date: date | None = None
    invalid_reason: str | None = None
    date_raw = payload.get("birth_date")
    if isinstance(date_raw, str) and date_raw.strip():
        parsed = _parse_exact_date(date_raw.strip())
        if parsed is None:
            invalid_reason = "Invalid birth date format."
        else:
            invalid_reason = validate_birth_date(parsed, reference_date)
            if invalid_reason is None:
                birth_date = parsed

    birth_time: time | None = None
    time_accuracy: str | None = None
    time_raw = payload.get("birth_time")
    if isinstance(time_raw, str) and time_raw.strip():
        birth_time, time_accuracy = _extract_time(time_raw.strip(), defaults=defaults)

    return ExtractedBirthDetails(
        display_name=display_name,
        gender=gender,
        birth_date=birth_date,
        birth_date_is_estimated=False,
        partial_dob=None,
        birth_time=birth_time,
        time_accuracy=time_accuracy,
        raw_birthplace=raw_birthplace,
        invalid_date_reason=invalid_reason,
    )


def _parse_exact_date(text: str) -> date | None:
    m_iso = _RE_ISO_DATE.search(text)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None

    m_dmy = _RE_DMY_DATE.search(text)
    if m_dmy:
        try:
            return date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
        except ValueError:
            return None

    m_dmy_word = _RE_DAY_MONTH_YEAR.search(text)
    if m_dmy_word:
        try:
            return date(
                int(m_dmy_word.group(3)),
                _MONTH_MAP[m_dmy_word.group(2).lower()],
                int(m_dmy_word.group(1)),
            )
        except ValueError:
            return None

    m_mdy_word = _RE_MONTH_DAY_YEAR.search(text)
    if m_mdy_word:
        try:
            return date(
                int(m_mdy_word.group(3)),
                _MONTH_MAP[m_mdy_word.group(1).lower()],
                int(m_mdy_word.group(2)),
            )
        except ValueError:
            return None

    return None


def _extract_date_with_stitch(
    *,
    text: str,
    reference_date: date,
    defaults: BirthUncertaintyDefaults,
    existing_partial_dob: dict[str, Any] | None,
    has_other_fields: bool,
) -> tuple[date | None, bool, dict[str, int] | None, str | None]:
    exact = _parse_exact_date(text)
    if exact is not None:
        invalid = validate_birth_date(exact, reference_date)
        if invalid is not None:
            return None, False, None, invalid
        return exact, False, None, None

    merged: dict[str, int] = {}
    if isinstance(existing_partial_dob, dict):
        for k in ("year", "month", "day"):
            val = existing_partial_dob.get(k)
            if isinstance(val, int):
                merged[k] = val

    found_new = False
    m_dm = _RE_DAY_MONTH.search(text)
    if m_dm:
        merged["day"] = int(m_dm.group(1))
        merged["month"] = _MONTH_MAP[m_dm.group(2).lower()]
        found_new = True
    else:
        m_md = _RE_MONTH_DAY.search(text)
        if m_md:
            merged["month"] = _MONTH_MAP[m_md.group(1).lower()]
            merged["day"] = int(m_md.group(2))
            found_new = True
        else:
            m_my = _RE_MONTH_YEAR.search(text)
            if m_my:
                merged["month"] = _MONTH_MAP[m_my.group(1).lower()]
                merged["year"] = int(m_my.group(2))
                found_new = True

    if "year" not in merged:
        m_y = _RE_YEAR_ONLY.search(text)
        if m_y:
            merged["year"] = int(m_y.group(1))
            found_new = True

    if not found_new:
        return None, False, merged or None, None

    # Complete stitched date (year + month + day)
    if "year" in merged and "month" in merged and "day" in merged:
        try:
            stitched = date(merged["year"], merged["month"], merged["day"])
        except ValueError:
            return None, False, merged, "Invalid stitched birth date."
        invalid = validate_birth_date(stitched, reference_date)
        if invalid is not None:
            return None, False, None, invalid
        return stitched, False, None, None

    # If user gave other fields in the same turn (e.g. "Born in March 1990, 10:30 AM"
    # or "Born in 1988, morning, Jaipur"), apply configured uncertainty defaults.
    if has_other_fields and "year" in merged:
        if "month" in merged:
            try:
                est = date(merged["year"], merged["month"], defaults.month_only_day)
            except ValueError:
                return None, False, merged, "Invalid estimated birth date."
        else:
            try:
                est = date(
                    merged["year"],
                    defaults.year_only_month,
                    defaults.year_only_day,
                )
            except ValueError:
                return None, False, merged, "Invalid estimated birth date."
        invalid = validate_birth_date(est, reference_date)
        if invalid is not None:
            return None, False, None, invalid
        return est, True, merged, None

    # Otherwise keep partial_dob_json for multi-turn stitching
    return None, False, merged, None


def _extract_time(
    text: str,
    *,
    defaults: BirthUncertaintyDefaults,
) -> tuple[time | None, str | None]:
    m_12 = _RE_TIME_12H.search(text)
    if m_12:
        hour = int(m_12.group(1))
        minute = int(m_12.group(2) or 0)
        second = int(m_12.group(3) or 0)
        meridiem = m_12.group(4).lower()
        if 1 <= hour <= 12 and 0 <= minute <= 59 and 0 <= second <= 59:
            if meridiem == "pm" and hour != 12:
                hour += 12
            elif meridiem == "am" and hour == 12:
                hour = 0
            return time(hour, minute, second), "Exact"

    m_24 = _RE_TIME_24H.search(text)
    if m_24:
        hour = int(m_24.group(1))
        minute = int(m_24.group(2))
        second = int(m_24.group(3) or 0)
        return time(hour, minute, second), "Exact"

    lowered = text.lower()
    if any(marker in lowered for marker in _UNKNOWN_TIME_MARKERS):
        return defaults.unknown, "Approximate"

    for daypart, keywords in _DAYPART_KEYWORDS:
        if any(re.search(rf"\b{re.escape(kw)}\b", lowered) for kw in keywords):
            return getattr(defaults, daypart), "Approximate"

    return None, None


def _extract_birthplace(text: str) -> str | None:
    """Extract a candidate birthplace from comma-separated or trailing text."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2:
        candidate = parts[-1].strip(" .!?")
        if _is_plausible_place(candidate):
            return candidate
    return None


def _is_plausible_place(candidate: str) -> bool:
    if not candidate or len(candidate) < 2 or len(candidate) > 80:
        return False
    lowered = candidate.lower()
    if lowered in _NOISE_PLACE_PHRASES:
        return False
    if any(ch.isdigit() for ch in candidate):
        return False
    if any(
        kw in lowered for kw in ("morning", "afternoon", "evening", "night", "unknown")
    ):
        return False
    return bool(re.match(r"^[A-Za-z][A-Za-z\s\-']+$", candidate))


def _format_readback_place(profile: BirthProfile) -> str:
    place_str = profile.resolved_city or profile.raw_birthplace or "unknown"
    if profile.resolved_state and profile.resolved_city:
        place_str = f"{profile.resolved_city}, {profile.resolved_state}"
    return place_str


def format_readback_summary(profile: BirthProfile) -> str:
    """Format a warm read-back summary (never exposes boundary_caution)."""
    dob_str = profile.birth_date.isoformat() if profile.birth_date else "unknown"
    time_str = profile.birth_time.strftime("%H:%M") if profile.birth_time else "unknown"
    if profile.time_accuracy == "Approximate":
        time_str = f"{time_str} (approx)"
    return render_reply(
        MessageKey.BIRTH_READBACK_SUMMARY,
        dob=dob_str,
        time=time_str,
        place=_format_readback_place(profile),
    ).text


def format_guided_readback_summary(
    profile: BirthProfile,
    language: str = "hinglish",
) -> str:
    """Format deterministic goal_guided read-back with Name, DOB, 12h AM/PM, Place.

    Never exposes boundary_caution.
    """
    name_str = (profile.display_name or "").strip() or "Friend"
    dob_str = (
        profile.birth_date.strftime("%d/%m/%Y") if profile.birth_date else "unknown"
    )
    if profile.birth_time is not None:
        time_str = profile.birth_time.strftime("%I:%M %p")
        if profile.time_accuracy == "Approximate":
            approx_label = {
                "hindi": "लगभग",
                "english": "approx",
            }.get((language or "").strip().lower(), "approx")
            time_str = f"{time_str} ({approx_label})"
    else:
        time_str = "unknown"
    return render_reply(
        MessageKey.BIRTH_GUIDED_READBACK_SUMMARY,
        lang=language,
        name=name_str,
        dob=dob_str,
        time=time_str,
        place=_format_readback_place(profile),
    ).text
