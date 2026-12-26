"""Unit tests for all 24 classical Vedic Yogas & Doshas.

Covers approved cases: 2.1b#10, 2.1b#11, 2.1b#12, 2.1b#13, 2.1b#14.
"""

from __future__ import annotations

from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawPlanetPosition
from astrology_kundli.domain.vedic_rules import build_d1_chart, build_d9_chart
from astrology_kundli.domain.yogas import (
    evaluate_all_yogas_and_doshas,
    evaluate_dynamic_doshas,
    evaluate_static_yogas,
)


def _eval(
    lagna_lon: float,
    planets: dict[str, tuple[float, float]],
    saturn_transit_sign: int = 12,
) -> dict[str, dict[str, object]]:
    snap = RawPlanetarySnapshot(
        provider_name="pyswisseph",
        lagna_longitude=lagna_lon,
        planets={
            n: RawPlanetPosition(name=n, longitude=lon, speed=spd)
            for n, (lon, spd) in planets.items()
        },
    )
    d1 = build_d1_chart(snap)
    d9 = build_d9_chart(d1)
    items = evaluate_all_yogas_and_doshas(d1, d9, saturn_transit_sign)
    return {str(it["name"]): it for it in items}


def _default_planets() -> dict[str, tuple[float, float]]:
    # Neutral Aries Lagna layout with no accidental yogas/combustions
    return {
        "Sun": (75.0, 1.0),  # Gemini (H3)
        "Moon": (45.0, 13.0),  # Taurus (H2)
        "Mars": (75.0, 0.5),  # Gemini (H3)
        "Mercury": (135.0, 1.2),  # Leo (H5)
        "Jupiter": (165.0, 0.1),  # Virgo (H6)
        "Venus": (225.0, 1.1),  # Scorpio (H8)
        "Saturn": (195.0, 0.05),  # Libra (H7)
        "Rahu": (255.0, -0.05),  # Sagittarius (H9)
        "Ketu": (75.0, -0.05),  # Gemini (H3)
    }


def test_2_1b_10_yogas_1_to_7_gajakesari_budhaditya_and_pancha_mahapurusha() -> None:
    """Case 2.1b#10: Yogas #1-#7 positive & negative (debilitated/combust/kendra)."""
    # Positive: Gajakesari (Moon+Jup Cancer H4), Budhaditya (Sun+Merc Leo H5),
    # Ruchaka (Mars Aries H1), Hamsa (Jup Cancer H4), Shasha (Sat Libra H7)
    p1 = _default_planets()
    p1["Moon"] = (105.0, 13.0)  # Cancer (H4)
    p1["Jupiter"] = (110.0, 0.1)  # Cancer (H4, exalted)
    p1["Sun"] = (130.0, 1.0)  # Leo (H5)
    p1["Mercury"] = (148.0, 1.2)  # Leo (H5, dist=18° not combust)
    p1["Mars"] = (15.0, 0.5)  # Aries (H1, own)
    p1["Saturn"] = (195.0, 0.05)  # Libra (H7, exalted)
    res1 = _eval(5.0, p1)

    assert res1["Gajakesari Yoga"]["present"] is True
    assert res1["Budhaditya Yoga"]["present"] is True
    assert res1["Ruchaka Yoga"]["present"] is True
    assert res1["Hamsa Yoga"]["present"] is True
    assert res1["Shasha Yoga"]["present"] is True

    # Negative: Gajakesari debilitated Jupiter (Capricorn); Budhaditya combust Mercury
    p2 = _default_planets()
    p2["Moon"] = (105.0, 13.0)  # Cancer (H4)
    p2["Jupiter"] = (285.0, 0.1)  # Capricorn (H10, 7th from Moon BUT debilitated)
    p2["Sun"] = (130.0, 1.0)
    p2["Mercury"] = (135.0, 1.2)  # dist=5° -> combust!
    res2 = _eval(5.0, p2)
    assert res2["Gajakesari Yoga"]["present"] is False
    assert res2["Budhaditya Yoga"]["present"] is False

    # Bhadra & Malavya positive (Gemini Lagna: Merc Gemini H1, Venus Pisces H10)
    p3 = _default_planets()
    p3["Sun"] = (110.0, 1.0)  # far from Merc & Venus
    p3["Mercury"] = (75.0, 1.2)  # Gemini (H1, own, not combust)
    p3["Venus"] = (345.0, 1.1)  # Pisces (H10, exalted, not combust)
    res3 = _eval(65.0, p3)
    assert res3["Bhadra Yoga"]["present"] is True
    assert res3["Malavya Yoga"]["present"] is True

    # Bhadra & Malavya negated by combustion
    p4 = _default_planets()
    p4["Sun"] = (78.0, 1.0)  # Gemini (combusts Merc)
    p4["Mercury"] = (75.0, 1.2)
    res4 = _eval(65.0, p4)
    assert res4["Bhadra Yoga"]["present"] is False

    p5 = _default_planets()
    p5["Sun"] = (348.0, 1.0)  # Pisces (combusts Venus)
    p5["Venus"] = (345.0, 1.1)
    res5 = _eval(65.0, p5)
    assert res5["Malavya Yoga"]["present"] is False


def test_2_1b_11_yogas_8_to_10_raja_dhana_and_viparita_raja() -> None:
    """Case 2.1b#11: Raja Yoga (1st excl.), Dhana Yoga (conj/exch), Viparita Raja."""
    # Aries Lagna: 4th lord Moon, 5th lord Sun, 9th lord Jupiter, 10th lord Saturn
    # 2nd lord Venus, 11th lord Saturn; 6th lord Mercury (owns 3rd -> NOT Viparita),
    # 8th lord Mars (owns 1st -> NOT Viparita), 12th lord Jup (owns 9th -> NOT Viparita)
    p_raja = _default_planets()
    p_raja["Moon"] = (15.0, 13.0)  # 4th lord in H1
    p_raja["Sun"] = (18.0, 1.0)  # 5th lord in H1 -> Raja Yoga!
    p_raja["Venus"] = (45.0, 1.1)  # 2nd lord in H2
    p_raja["Saturn"] = (48.0, 0.05)  # 11th lord in H2 -> Dhana Yoga (conjunct)
    res_raja = _eval(5.0, p_raja)
    assert res_raja["Raja Yoga"]["present"] is True
    assert res_raja["Dhana Yoga"]["present"] is True

    # Dhana Yoga via exchange: 2nd lord (Venus) in 11th & 11th lord (Saturn) in 2nd
    p_exch = _default_planets()
    p_exch["Venus"] = (315.0, 1.1)  # Aquarius (H11)
    p_exch["Saturn"] = (45.0, 0.05)  # Taurus (H2)
    res_exch = _eval(5.0, p_exch)
    assert res_exch["Dhana Yoga"]["present"] is True

    # Viparita Raja Yoga: Pisces Lagna -> 6th lord Sun (ONLY owns 6th - Leo!).
    # Put Sun in H8 (Libra) -> Viparita Raja Yoga!
    p_vip = _default_planets()
    p_vip["Sun"] = (195.0, 1.0)  # Libra (H8 from Pisces), owns ONLY H6
    res_vip = _eval(335.0, p_vip)  # Pisces Lagna
    assert res_vip["Viparita Raja Yoga"]["present"] is True

    # Negative Viparita: Aries Lagna, Mars (owns H1 & H8) in H6 -> H1 not dusthana
    p_novip = _default_planets()
    p_novip["Mars"] = (165.0, 0.5)  # H6
    p_novip["Mercury"] = (15.0, 1.2)  # H1
    p_novip["Jupiter"] = (15.0, 0.1)  # H1
    res_novip = _eval(5.0, p_novip)
    assert res_novip["Viparita Raja Yoga"]["present"] is False


def test_2_1b_12_yogas_11_to_15_kemadruma_vish_guru_chandal_kaal_sarp() -> None:
    """Case 2.1b#12: Kemadruma (+3 cancels), Vish, Guru Chandal, Kaal Sarp."""
    # Isolated Kemadruma: Aries Lagna, Moon in H3 (Gemini), no planet in H2/H3/H4
    # (except Sun). No classical planet in Kendra from Moon; Moon not in Kendra
    # from Lagna; Jup/Ven not aspecting H3.
    p_kem = {
        "Sun": (45.0, 1.0),  # H2 (Sun MUST be ignored!)
        "Moon": (75.0, 13.0),  # H3 (Gemini)
        "Mars": (135.0, 0.5),  # H5 (aspects 8,11,12)
        "Mercury": (195.0, 1.2),  # H7 (aspects 1)
        "Jupiter": (195.0, 0.1),  # H7 (aspects 11,1,3 -> move to H8!)
        "Venus": (225.0, 1.1),  # H8 (aspects 2)
        "Saturn": (285.0, 0.05),  # H10 (aspects 12,4,7)
        "Rahu": (255.0, -0.05),  # H9
        "Ketu": (75.0, -0.05),  # H3
    }
    p_kem["Jupiter"] = (225.0, 0.1)  # H8 (aspects 12,2,4 — NOT H3)
    res_kem = _eval(5.0, p_kem)
    assert res_kem["Kemadruma Yoga"]["present"] is True

    # Cancel rule 1: Moon in Kendra from Lagna (H4)
    p_k1 = dict(p_kem)
    p_k1["Moon"] = (105.0, 13.0)  # H4 (Kendra from Lagna)
    assert _eval(5.0, p_k1)["Kemadruma Yoga"]["present"] is False

    # Cancel rule 2: Classical planet (Mars) in Kendra from Moon (H3 + 3 = H6)
    p_k2 = dict(p_kem)
    p_k2["Mars"] = (165.0, 0.5)  # H6 (4th from Moon H3)
    assert _eval(5.0, p_k2)["Kemadruma Yoga"]["present"] is False

    # Cancel rule 3: Jupiter aspects Moon's house (H7 aspects 3rd house)
    p_k3 = dict(p_kem)
    p_k3["Jupiter"] = (195.0, 0.1)  # H7 -> aspects H3 (9th aspect)
    assert _eval(5.0, p_k3)["Kemadruma Yoga"]["present"] is False

    # Vish, Guru Chandal, Chandra-Mangal & Kaal Sarp (all 7 classical in 10°..190°)
    p_ks = {
        "Sun": (40.0, 1.0),
        "Moon": (70.0, 13.0),
        "Mars": (72.0, 0.5),  # conjunct Moon -> Chandra-Mangal
        "Mercury": (100.0, 1.2),
        "Jupiter": (12.0, 0.1),  # conjunct Rahu -> Guru Chandal
        "Venus": (130.0, 1.1),
        "Saturn": (74.0, 0.05),  # conjunct Moon -> Vish
        "Rahu": (10.0, -0.05),
        "Ketu": (190.0, -0.05),
    }
    res_ks = _eval(5.0, p_ks)
    assert res_ks["Vish Yoga"]["present"] is True
    assert res_ks["Guru Chandal Yoga"]["present"] is True
    assert res_ks["Chandra-Mangal Yoga"]["present"] is True
    assert res_ks["Kaal Sarp Dosha"]["present"] is True

    # Negate Kaal Sarp by moving Saturn to the other half (250°)
    p_noks = dict(p_ks)
    p_noks["Saturn"] = (250.0, 0.05)
    assert _eval(5.0, p_noks)["Kaal Sarp Dosha"]["present"] is False


def test_2_1b_13_manglik_cancellations_and_strong() -> None:
    """Case 2.1b#13: Manglik (1,2,4,7,8,12 vs 3), 4 cancellations, Manglik Strong."""
    base = _default_planets()
    base["Jupiter"] = (195.0, 0.1)  # H7 (aspects 11,1,3 — neutral wrt H8)

    # Mars in H3 (Gemini Lagna: 75° is H1; Aries Lagna: 75° is H3) -> NOT Manglik
    res_h3 = _eval(5.0, base)
    assert res_h3["Manglik (Mangal Dosha)"]["present"] is False
    assert res_h3["Manglik Strong"]["present"] is False

    # Mars in H8 (Scorpio for Aries Lagna) -> own sign cancellation
    p_own = dict(base)
    p_own["Mars"] = (225.0, 0.5)  # Scorpio H8 (own sign)
    res_own = _eval(5.0, p_own)
    assert res_own["Manglik (Mangal Dosha)"]["present"] is True
    assert res_own["Manglik Cancelled"]["present"] is True
    assert len(res_own["Manglik Cancelled"]["cancellation_reasons"]) >= 1  # type: ignore[arg-type]
    assert res_own["Manglik Strong"]["present"] is False

    # Cancer Lagna cancellation (Mars in H12 Gemini)
    p_can = dict(base)
    p_can["Mars"] = (75.0, 0.5)  # H12 from Cancer
    res_can = _eval(95.0, p_can)
    assert res_can["Manglik (Mangal Dosha)"]["present"] is True
    assert res_can["Manglik Cancelled"]["present"] is True

    # Jupiter aspecting Mars (Aries H8 from Virgo; Jup H4 Sag 5th aspect hits H8)
    p_jup = dict(base)
    p_jup["Mars"] = (285.0, 0.5)  # Capricorn H8 (exalted too -> move Lagna)
    p_jup["Mars"] = (15.0, 0.5)  # Aries H8 from Virgo Lagna
    p_jup["Jupiter"] = (255.0, 0.1)  # Sagittarius H4 -> 5th aspect hits H8 (Aries)
    res_jup = _eval(155.0, p_jup)  # Virgo Lagna
    assert res_jup["Manglik (Mangal Dosha)"]["present"] is True
    assert res_jup["Manglik Cancelled"]["present"] is True

    # Classical house-sign exception: 2nd house Gemini (Taurus Lagna, Mars in Gemini)
    p_exc = dict(base)
    p_exc["Mars"] = (75.0, 0.5)  # Gemini (H2 from Taurus)
    p_exc["Jupiter"] = (165.0, 0.1)  # Virgo H5 (no aspect on H2)
    res_exc = _eval(35.0, p_exc)  # Taurus Lagna
    assert res_exc["Manglik (Mangal Dosha)"]["present"] is True
    assert res_exc["Manglik Cancelled"]["present"] is True

    # Manglik Strong: Aquarius Lagna (305°), H7 = Leo (Mars at 135°).
    # No own/exalt, not Cancer/Leo Lagna, Jup in H2 Pisces (345°, aspects 6,8,10),
    # Leo is NOT 7th exception (Cap/Can). -> ZERO cancellations -> Manglik Strong!
    p_strong = dict(base)
    p_strong["Mars"] = (135.0, 0.5)  # Leo (H7 from Aquarius)
    p_strong["Jupiter"] = (345.0, 0.1)  # Pisces (H2 from Aquarius -> aspects 6,8,10)
    res_strong = _eval(305.0, p_strong)
    assert res_strong["Manglik (Mangal Dosha)"]["present"] is True
    assert res_strong["Manglik Cancelled"]["present"] is False
    assert res_strong["Manglik Strong"]["present"] is True


def test_2_1b_14_sade_sati_dhaiya_shukra_combust_lagna_dusthana_and_24_total() -> None:
    """Case 2.1b#14: Sade Sati phases, Shani Dhaiya, Shukra Combust, 24 items."""
    moon_sign = 12  # Pisces
    # Rising (12th from Moon = Aquarius = 11)
    d_rise = {x["name"]: x for x in evaluate_dynamic_doshas(moon_sign, 11)}
    assert d_rise["Sade Sati"]["present"] is True
    assert d_rise["Sade Sati"]["phase"] == "rising"
    assert d_rise["Shani Dhaiya"]["present"] is False

    # Peak (1st from Moon = Pisces = 12)
    d_peak = {x["name"]: x for x in evaluate_dynamic_doshas(moon_sign, 12)}
    assert d_peak["Sade Sati"]["present"] is True
    assert d_peak["Sade Sati"]["phase"] == "peak"

    # Setting (2nd from Moon = Aries = 1)
    d_set = {x["name"]: x for x in evaluate_dynamic_doshas(moon_sign, 1)}
    assert d_set["Sade Sati"]["present"] is True
    assert d_set["Sade Sati"]["phase"] == "setting"

    # Dhaiya (4th = Gemini = 3, 8th = Libra = 7)
    for sat_s in (3, 7):
        d_dh = {x["name"]: x for x in evaluate_dynamic_doshas(moon_sign, sat_s)}
        assert d_dh["Sade Sati"]["present"] is False
        assert d_dh["Shani Dhaiya"]["present"] is True

    # Absent (5th = Cancer = 4)
    d_none = {x["name"]: x for x in evaluate_dynamic_doshas(moon_sign, 4)}
    assert d_none["Sade Sati"]["present"] is False
    assert d_none["Shani Dhaiya"]["present"] is False

    # Shukra Combust & Lagna Lord in Dusthana (Aries Lagna, Mars in H6 Virgo)
    p = _default_planets()
    p["Sun"] = (100.0, 1.0)
    p["Venus"] = (105.0, 1.1)  # dist = 5° <= 10° -> combust
    p["Mars"] = (165.0, 0.5)  # H6 (Dusthana)
    snap = RawPlanetarySnapshot(
        provider_name="pyswisseph",
        lagna_longitude=5.0,
        planets={
            n: RawPlanetPosition(name=n, longitude=lon, speed=spd)
            for n, (lon, spd) in p.items()
        },
    )
    d1 = build_d1_chart(snap)
    d9 = build_d9_chart(d1)
    static_items = evaluate_static_yogas(d1, d9)
    assert len(static_items) == 22

    all_items = evaluate_all_yogas_and_doshas(d1, d9, saturn_transit_sign_number=11)
    assert len(all_items) == 24
    by_n = {str(x["name"]): x for x in all_items}
    assert by_n["Shukra Combust"]["present"] is True
    assert by_n["Lagna Lord in Dusthana"]["present"] is True
