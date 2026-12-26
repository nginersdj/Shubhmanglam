"""Pure domain verification for meaning preservation after script_rewrite."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

_DIGIT_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[A-Za-z\u0900-\u097F]+")

_NEGATION_MARKERS = frozenset(
    {
        "not",
        "never",
        "no",
        "none",
        "cannot",
        "nahi",
        "nahin",
        "mat",
        "na",
        "नहीं",
        "नही",
        "मत",
        "ना",
    }
)

_UNCERTAINTY_MARKERS = frozenset(
    {
        "maybe",
        "perhaps",
        "approx",
        "approximately",
        "roughly",
        "possibly",
        "lagbhag",
        "shayad",
        "mumkin",
        "sakti",
        "sakta",
        "लगभग",
        "शायद",
        "संभव",
    }
)


@dataclass(frozen=True)
class MeaningGuardResult:
    """Outcome of meaning preservation check between source and rewritten chunk."""

    passed: bool
    reasons: list[str] = field(default_factory=list)


def _extract_markers(text: str, markers: frozenset[str]) -> Counter[str]:
    tokens = _WORD_RE.findall(text.lower())
    return Counter(tok for tok in tokens if tok in markers)


def verify(
    source: str,
    rewritten: str,
    protected_terms: list[str] | None = None,
) -> MeaningGuardResult:
    """Verify digits, negation, uncertainty, protected terms, and question intent."""
    reasons: list[str] = []

    src_digits = Counter(_DIGIT_RE.findall(source))
    dst_digits = Counter(_DIGIT_RE.findall(rewritten))
    if src_digits != dst_digits:
        reasons.append(
            f"exact digits mismatch: source={dict(src_digits)} "
            f"rewritten={dict(dst_digits)}"
        )

    src_neg = sum(_extract_markers(source, _NEGATION_MARKERS).values())
    dst_neg = sum(_extract_markers(rewritten, _NEGATION_MARKERS).values())
    if dst_neg < src_neg:
        reasons.append(
            f"negation marker lost: source_count={src_neg} rewritten_count={dst_neg}"
        )

    src_unc = sum(_extract_markers(source, _UNCERTAINTY_MARKERS).values())
    dst_unc = sum(_extract_markers(rewritten, _UNCERTAINTY_MARKERS).values())
    if dst_unc < src_unc:
        reasons.append(
            f"uncertainty marker lost: source_count={src_unc} rewritten_count={dst_unc}"
        )

    if protected_terms:
        rewritten_lower = rewritten.lower()
        for term in protected_terms:
            cleaned_term = term.strip()
            if not cleaned_term:
                continue
            if cleaned_term.lower() in source.lower() and (
                cleaned_term.lower() not in rewritten_lower
            ):
                reasons.append(f"protected term missing: {cleaned_term}")

    if source.count("?") > 0 and rewritten.count("?") == 0:
        reasons.append("question intent lost: missing '?' in rewritten text")

    return MeaningGuardResult(passed=len(reasons) == 0, reasons=reasons)
