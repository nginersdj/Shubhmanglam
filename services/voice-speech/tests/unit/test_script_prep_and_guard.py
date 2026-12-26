"""Unit tests for script_prep & meaning_guard (2.3b#3, 2.3b#5)."""

from __future__ import annotations

import pytest
from voice_speech.domain import meaning_guard, script_prep
from voice_speech.domain.entities import DEFAULT_PANDIT_JI_PERSONA


def test_2_3b_3_script_prep_cleanup_verbalization_pronunciation_and_pauses() -> None:
    """2.3b#3: Cleanup, verbalization, pronunciation dict, and exact pause timings."""
    raw = (
        "🙏 Namaste Ramesh ji! Visit https://example.com/chart for details.\n"
        "- **Dharm** aur karm ka samay (bahut shubh) ₹99 mein!\n"
        "5th house 15/08/1995 07:30 AM par 10% ROI dikhta hai...\n\n"
        "Kya aap vivah ke liye taiyaar hain? Janm kundli dekhte hain."
    )

    cleaned = script_prep.clean_script(raw)
    assert "https://example.com" not in cleaned
    assert "🙏" not in cleaned
    assert "**" not in cleaned
    assert "\n- " not in cleaned
    assert "(" not in cleaned and ")" not in cleaned
    assert "bahut shubh" in cleaned

    verbalized = script_prep.verbalize_script(cleaned, language="hinglish")
    assert "₹" not in verbalized
    assert "15/08/1995" not in verbalized
    assert "07:30 AM" not in verbalized
    assert "10%" not in verbalized
    assert "5th" not in verbalized

    pronounced = script_prep.apply_pronunciation(
        verbalized,
        DEFAULT_PANDIT_JI_PERSONA.pronunciation_dict_json,
    )
    assert "dharam" in pronounced.lower()
    assert "karam" in pronounced.lower()
    assert "biyah" in pronounced.lower()
    assert "samai" in pronounced.lower()
    assert "janam" in pronounced.lower()

    # Dedicated pause-timing segmentation check covering all 5 pause types
    pause_sample = (
        "Pehla vichaar, jo bahut gambhir aur vistar mein samjhana zaroori hai, "
        "suniye.\n\n"
        "Kya yeh samay shubh hai? Ruk kar sochiye... phir jawab dijiye."
    )
    segments = script_prep.segment_with_pauses(pause_sample, DEFAULT_PANDIT_JI_PERSONA)
    assert len(segments) >= 5
    pauses = [pause for _, pause in segments]
    assert 1.3 in pauses  # paragraph
    assert 1.0 in pauses  # question
    assert 0.8 in pauses  # sentence
    assert 0.65 in pauses  # ellipsis
    assert 0.28 in pauses  # long comma


@pytest.mark.parametrize(
    ("mutated", "expected_reason_hint"),
    [
        (
            "Aapki shaadi 2028 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
            "kya aap samjhe Ramesh ji?",
            "digit",
        ),
        (
            "Aapki shaadi 2027 mein hogi, lagbhag 2028 mein ho sakti hai, "
            "kya aap samjhe Ramesh ji?",
            "negat",
        ),
        (
            "Aapki shaadi 2027 mein nahi hogi, 2028 mein hogi, "
            "kya aap samjhe Ramesh ji?",
            "uncert",
        ),
        (
            "Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
            "kya aap samjhe Suresh ji?",
            "term",
        ),
        (
            "Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
            "aap samjhe Ramesh ji.",
            "question",
        ),
    ],
)
def test_2_3b_5_meaning_guard_catches_single_element_mutations(
    mutated: str,
    expected_reason_hint: str,
) -> None:
    """2.3b#5: meaning_guard detects missing digits/negation/uncertainty/terms/'?'."""
    source = (
        "Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, "
        "kya aap samjhe Ramesh ji?"
    )
    res_ok = meaning_guard.verify(source, source, protected_terms=["Ramesh"])
    assert res_ok.passed is True
    assert res_ok.reasons == []

    res_fail = meaning_guard.verify(source, mutated, protected_terms=["Ramesh"])
    assert res_fail.passed is False
    assert len(res_fail.reasons) >= 1
    assert any(expected_reason_hint in r.lower() for r in res_fail.reasons)
