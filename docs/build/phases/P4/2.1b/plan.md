# Implementation Plan — Task 2.1b (`astrology-kundli` D1/D9, Vimshottari Dasha, 24 Yogas/Doshas & Parity Validation)

**Status:** Approved
**Phase:** `P4`
**Requirements:** `REQ-ASTRO-014`, `REQ-ASTRO-015`, `REQ-ASTRO-016`, `REQ-ASTRO-017`, `REQ-ASTRO-018`
**Acceptance Tests:** `AT-ASTRO-05`, `AT-ASTRO-06`, `AT-ASTRO-10`

---

## 1. Files to Create or Change (by Layer)

Follows `docs/tech/01-code-architecture.md` and `docs/tech/services/astrology-kundli.md` §3a (strict inward dependency direction; zero I/O in `domain/`):

### `domain/` (pure Python, zero I/O)
- **Create `services/astrology-kundli/src/astrology_kundli/domain/vedic_rules.py`**
  - Constants: `SIGNS`, `SIGN_LORDS`, `NAKSHATRAS`, `PLANET_ORDER`, `CLASSICAL_PLANETS`, `EXALTED_SIGNS`, `DEBILITATED_SIGNS`, `OWN_SIGNS`, `COMBUSTION_ORBS`, `ASPECT_OFFSETS`, `NAVAMSA_START_SIGNS`.
  - Pure functions:
    - `sign_number(longitude)` / `degree_in_sign(longitude)` / `whole_sign_house(sign_num, lagna_sign_num)`
    - `nakshatra_and_pada(longitude)` (`27` lunar mansions of `13°20′`, `pada` `1..4`)
    - `motion_flags(name, speed)` (`Sun`/`Moon` never retrograde; `Rahu`/`Ketu` always retrograde; classical planets `speed < 0` retrograde, `abs(speed) < 0.001` stationary)
    - `dignity(name, sign_num)` (`Exalted` / `Debilitated` / `Own` / `Neutral`; nodes always `Neutral`)
    - `vedic_aspects(name, house)` (Sun/Moon/Mercury/Venus: 7th; Mars: 4,7,8; Jupiter/Rahu/Ketu: 5,7,9; Saturn: 3,7,10)
    - `is_combust(name, longitude, sun_longitude)` (shortest angular distance wrap-around across 0°/360°; Moon `≤12°`, Mars `≤17°`, Mercury `≤14°`, Jupiter `≤11°`, Venus `≤10°`, Saturn `≤15°`; Sun/Rahu/Ketu never combust)
    - `darakaraka(planets)` (lowest `degree_in_sign` among 7 classical planets)
    - `compute_d1_chart(snapshot)` → `dict[str, Any]` matching `D1Chart`
    - `compute_d9_chart(snapshot, d1)` → `dict[str, Any]` matching `D9Chart` (Parashara Fire→Aries, Earth→Capricorn, Air→Libra, Water→Cancer; `lagna_vargottama`, `chandra_vargottama`)
- **Create `services/astrology-kundli/src/astrology_kundli/domain/dasha.py`**
  - Constants: `VIMSHOTTARI_LORDS` (`Ketu 7, Venus 20, Sun 6, Moon 10, Mars 7, Rahu 18, Jupiter 16, Saturn 19, Mercury 17`), `TROPICAL_YEAR_DAYS = 365.2425`.
  - Pure functions:
    - `compute_vimshottari_dasha(moon_longitude, birth_date, reference_date)` → `dict[str, Any]` matching `DashaData`:
      - `birth_balance_lord`, `birth_balance_years` (remaining fraction of birth Nakshatra × Mahadasha years)
      - Full 120-year Mahadasha/Antardasha timeline builder (wrapping cleanly across 120-year cycles if needed)
      - `active_mahadasha`, `active_antardasha` bracketing `reference_date`
      - `next_antardashas` (exactly 8 contiguous upcoming Antardashas across Mahadasha boundaries)
- **Create `services/astrology-kundli/src/astrology_kundli/domain/yogas.py`**
  - Pure functions:
    - `evaluate_static_yogas_and_doshas(d1, d9)` → 22 static `YogaDoshaItem` dicts (#1–#18, #21–#24 from `prds/05` §4.3D):
      - Gajakesari, Budhaditya, Ruchaka, Bhadra, Hamsa, Malavya, Shasha
      - Raja Yoga (Kendra `{4,7,10}` lord + Trikona `{5,9}` lord conjunct; 1st house excluded from both)
      - Dhana Yoga (2nd & 11th distinct lords conjunct or exchanging houses)
      - Viparita Raja Yoga (6/8/12 lord in 6/8/12 AND every house owned is in 6/8/12)
      - Kemadruma (isolated Moon with all 3 cancellation rules; Sun/Moon ignored for adjacency)
      - Vish, Guru Chandal, Chandra-Mangal, Kaal Sarp (all 7 classical planets on same 180° arc from Rahu–Ketu)
      - Manglik, Manglik Cancelled (all 4 rules + `cancellation_reasons`), Manglik Strong (7th/8th with 0 cancellations)
      - Chandra Vargottama, Lagna Vargottama, Shukra Combust, Lagna Lord in Dusthana
    - `evaluate_dynamic_saturn_doshas(moon_sign_number, saturn_transit_sign_number)` → 2 dynamic `YogaDoshaItem` dicts (#19 Sade Sati with `phase` `rising`/`peak`/`setting`, #20 Shani Dhaiya in 4th/8th)
    - `evaluate_all_yogas_and_doshas(d1, d9, saturn_transit_sign_number)` → exactly 24 ordered `YogaDoshaItem` dicts
- **Update `services/astrology-kundli/src/astrology_kundli/domain/chart_assembly.py`**
  - Keep `serialize_raw_positions` / `deserialize_raw_positions` intact.
  - Add `assemble_static_chart_data(snapshot, birth_date)` (D1, D9, birth Dasha balance, 22 static yogas/doshas) for persistence in `kundli_snapshots.chart_data_json`.
  - Add `assemble_chart_data(snapshot, birth_date, reference_date, *, saturn_transit_sign_number)` (or update `assemble_baseline_chart_data` to delegate to `vedic_rules`, `dasha`, `yogas`) returning complete contract-valid `{d1, d9, dasha, yogas_and_doshas}` with all 24 items.

### `application/`
- **Update `services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py`**
  - On cache miss: persist `assemble_static_chart_data(...)` in `chart_data_json` (excluding dynamic Sade Sati / Shani Dhaiya per `astrology-kundli.md` §4 Table 1).
  - Helper `_get_saturn_sign_for_date(target_date)` reads `daily_transit_cache` for `today_ist` (falling back to local `backup_engine.calculate_transit_positions(...)` with zero external Prokerala calls if `daily_transit_cache` is not yet populated in `2.1b`).
  - Return full 24-item `yogas_and_doshas` + active Dasha for `today_ist`.
- **Update `services/astrology-kundli/src/astrology_kundli/application/get_kundli_use_case.py`**
  - On `ref_date == today_ist`: read Saturn sign from `daily_transit_cache` (or fallback to `self._local_engine.calculate_transit_positions(...)`).
  - On `ref_date != today_ist`: compute Saturn sign at `ref_date 00:00 IST` via `self._local_engine.calculate_transit_positions(...)` (zero external calls).
  - Recompute active Mahadasha/Antardasha + next 8 Antardashas + Sade Sati / Shani Dhaiya for `ref_date` and return full 24-item `KundliData`.

### Tests (written after approval in Step 2)
- `services/astrology-kundli/tests/unit/test_vedic_rules.py` (`2.1b#1`–`#8`, `#15`)
- `services/astrology-kundli/tests/unit/test_dasha_and_yogas.py` (`2.1b#9`–`#14`)
- `services/astrology-kundli/tests/unit/test_engine_parity.py` (`2.1b#16`)
- `services/astrology-kundli/tests/contract/test_kundli_chart_contract.py` (`2.1b#17`)
- `services/astrology-kundli/tests/integration/test_vedic_lifecycle_integration.py` (`2.1b#18`–`#20`)

---

## 2. Contracts, Tables & Migrations Involved

- **OpenAPI Contract:** `docs/tech/contracts/api/astrology-kundli.yaml` (`KundliData`, `D1Chart`, `PlanetDetail`, `D9Chart`, `DashaData`, `DashaPeriod`, `YogaDoshaItem`). **No breaking changes.**
- **Tables:** `kundli_snapshots` (stores `raw_positions_json` + `chart_data_json` with 22 static yogas/doshas), `daily_transit_cache` (read-only lookup for today's Saturn sign), `api_quota_counters` (existing fallback/cache increments).
- **Migrations:** **None.** `0001_initial_astrology_schema.py` from `2.1a` already has all required columns.
- **Dependencies:** **None.** `pyswisseph`, `sepl_18.se1`, and `semo_18.se1` are already bundled (`D-005`, `D-042`).

---

## 3. Order of Work

1. Implement `domain/vedic_rules.py` (D1, dignities, aspects, combustion, Darakaraka, Navamsa D9, Vargottama).
2. Implement `domain/dasha.py` (120-year Vimshottari Dasha, birth balance, active MD/AD, next 8 Antardashas).
3. Implement `domain/yogas.py` (all 22 static + 2 dynamic Saturn-transit Yogas/Doshas = 24 items).
4. Wire `domain/chart_assembly.py` to compose `vedic_rules`, `dasha`, and `yogas`.
5. Update `application/get_or_create_kundli_use_case.py` and `application/get_kundli_use_case.py` to persist static chart data and dynamically compute Dasha + Sade Sati/Dhaiya for `reference_date`.
6. Run `test-runner` on all `2.1b` tests + existing `2.1a` regression tests + `ruff`, `mypy --strict`, `import-linter`, and coverage check (`>=80%` on `domain/` and `application/`).

---

## 4. Open Questions

*None — all rules are fully specified in `prds/05-astrology-and-kundli-service.md` §4.2–§4.3, `docs/tech/services/astrology-kundli.md` §6, `docs/tech/contracts/api/astrology-kundli.yaml`, and `D-042`.*

---

## 5. Deliberately Not Being Done in `2.1b`

- `GET /v1/kundlis/{id}/transits`, 30-month Jupiter/Saturn windows, and 48-month marriage windows (Task `2.2`).
- `Pillow` `1080×1350` parchment North Indian PNG renderer and `media-storage` upload (`POST /v1/kundlis/{id}/chart-image`, Task `2.2`).
- Daily `00:05 IST` transit cache warm worker and `/v1/admin/*` endpoints (Task `2.2`).
- Any schema migrations or new third-party dependencies.
- Editing any locked `2.1a` test files.
