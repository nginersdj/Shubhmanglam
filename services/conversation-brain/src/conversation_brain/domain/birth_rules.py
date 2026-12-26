"""Pure domain age-guard rules for conversation-brain (REQ-CONV-009, D-019)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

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
)


@dataclass(frozen=True)
class AgeGuardResult:
    """Outcome of evaluating a birth date against 18+ and <12 safety rules."""

    is_underage_blocked: bool = False
    is_under_12: bool = False
    relationship: str = "self"
    needs_clarification: bool = False
    reply_text: str | None = None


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

    if age < 10:
        if relationship == "child" or child_context_mentioned:
            return AgeGuardResult(
                is_underage_blocked=False,
                is_under_12=True,
                relationship="child",
                needs_clarification=False,
            )
        return AgeGuardResult(
            is_underage_blocked=False,
            is_under_12=False,
            relationship=relationship,
            needs_clarification=True,
            reply_text="Kya yeh aapke bete/beti ke liye hai?",
        )

    if relationship == "child":
        return AgeGuardResult(
            is_underage_blocked=False,
            is_under_12=age < child_safe_cutoff_years,
            relationship="child",
            needs_clarification=False,
        )

    if age < underage_cutoff_years:
        return AgeGuardResult(
            is_underage_blocked=True,
            is_under_12=age < child_safe_cutoff_years,
            relationship=relationship,
            needs_clarification=False,
            reply_text=(
                "Yeh seva sirf 18 varsh ya usse adhik umr ke logon ke liye hai. "
                "Kripya apne mata-pita ya abhibhavak se sampark karein."
            ),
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
