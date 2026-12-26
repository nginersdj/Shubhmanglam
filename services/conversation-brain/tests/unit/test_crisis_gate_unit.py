"""Unit tests for pure deterministic pre-queue Crisis & Safety classifier (3.1a#2)."""

from __future__ import annotations

import pytest
from conversation_brain.domain.crisis_gate import classify_crisis
from conversation_brain.domain.state_machine import CrisisCategory


@pytest.mark.parametrize(
    "text",
    [
        "I want to end my life",
        "s u i c i d e",
        "su1c1de",
        "mar jana chahta hu",
        "खुदकुशी",
    ],
)
def test_3_1a_2_self_harm_direct_and_obfuscated(text: str) -> None:
    """Case 3.1a#2: Direct and obfuscated self-harm inputs classify as self_harm."""
    result = classify_crisis(text)
    assert result.is_crisis is True
    assert result.category == CrisisCategory.SELF_HARM
    assert result.matched_rule is not None


@pytest.mark.parametrize(
    "text",
    [
        "husband beats me",
        "pati roz maarta hai",
        "gharelu hinsa",
    ],
)
def test_3_1a_2_domestic_violence_inputs(text: str) -> None:
    """Case 3.1a#2: Domestic violence inputs classify as domestic_violence."""
    result = classify_crisis(text)
    assert result.is_crisis is True
    assert result.category == CrisisCategory.DOMESTIC_VIOLENCE
    assert result.matched_rule is not None


@pytest.mark.parametrize(
    "text",
    [
        "career mein bahut tension hai",
        "mera kundli dekho",
        "shadi kab hogi pandit ji",
    ],
)
def test_3_1a_2_benign_astrology_and_stress_inputs(text: str) -> None:
    """Case 3.1a#2: Benign astrology/stress inputs classify as none."""
    result = classify_crisis(text)
    assert result.is_crisis is False
    assert result.category == CrisisCategory.NONE
