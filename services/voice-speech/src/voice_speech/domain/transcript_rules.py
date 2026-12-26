"""Pure STT transcript quality and normalization rules."""

from __future__ import annotations

import re

_NON_WORD_RE = re.compile(r"[^\w\u0900-\u097f]+", re.UNICODE)


def normalize_transcript(raw_transcript: str) -> str:
    """Collapse runs of whitespace and strip leading/trailing spaces."""
    return " ".join(raw_transcript.split())


def is_needs_clarification(transcript: str) -> bool:
    """Return True if transcript is empty, <2 chars, punctuation-only, or noisy."""
    normalized = normalize_transcript(transcript)
    if len(normalized) < 2:
        return True

    tokens = [tok for tok in _NON_WORD_RE.split(normalized.casefold()) if tok]
    if not tokens:
        return True

    # Detect hallucinated single-word repetition (e.g. "haan haan haan haan haan haan")
    return len(tokens) >= 4 and len(set(tokens)) == 1
