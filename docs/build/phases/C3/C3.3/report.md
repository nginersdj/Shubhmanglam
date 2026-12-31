# C3.3 Report — Hard probing cap & deterministic free-reading trigger on hurry/affirmative

## Round 1 — FAIL (lint/format + PG unreachable)

- **Test lock integrity:** PASS (`OK: 189 locked test file(s) unchanged`)
- **C3.3 unit tests:** PASS (`24 passed in 0.69s`)
- **Full unit suite:** PASS (`307 passed in 2.76s`)
- **Contract suite:** PASS (`45 passed, 1 warning in 1.50s`)
- **Unit + contract coverage:** PASS (`352 passed, 1 warning in 6.13s`, 85% total coverage; `domain/probing_rules.py` 99%)
- **Mypy (service-wide):** PASS (`Success: no issues found in 164 source files`)
- **Import-linter:** PASS (`Contracts: 15 kept, 0 broken.`)
- **Ruff check / format:** FAIL (`E501` at `reading_orchestrator.py:192`; 2 files needed formatting: `reading_orchestrator.py`, `process_turn_use_case.py`). Fixed with `uv run ruff format`.
- **C3.3 PG integration test (`C3.3-10`):** ERROR in setup (`localhost:5433` unreachable, Docker socket unavailable inside sandbox).
- **Existing PG integration tests:** NOT RUN (Postgres unreachable inside sandbox).
- **Human check (`C3.3-11`):** NOT RUN.

## Round 2 — Unit/Contract/Static PASS; PG integration blocked on locked test seed bug

- **Test lock integrity:** PASS (`OK: 189 locked test file(s) unchanged`)
- **Ruff check:** PASS (`All checks passed!`)
- **Ruff format:** PASS (`5 files already formatted`)
- **Mypy (service-wide):** PASS (`Success: no issues found in 164 source files`)
- **Import-linter:** PASS (`Contracts: 15 kept, 0 broken.`)
- **C3.3 unit tests:** PASS (`24 passed in 0.61s`)
- **Service unit + contract:** PASS (`352 passed, 1 warning in 3.54s`)
- **Coverage (`domain/` + `application/`):** PASS (`90%` vs `80%` threshold)
- **Existing PG probing integration tests (`test_probing_reading_and_hold_lifecycle_integration.py`):** PASS (`2 passed`) on `localhost:5433`
- **C3.3 PG integration test (`C3.3-10`):** FAIL in test seed fixture (`StringDataRightTruncationError: value too long for type character varying(40)` — `kundli_id=f"knd_{uid}"` / `chart_media_id=f"med_{uid}"` are 44 chars). Awaiting user approval to unlock & fix the seed IDs to `generate_id("knd_")` / `generate_id("med_")`.
- **Human check (`C3.3-11`):** NOT RUN.

## Round 3 — PASS (all automated checks green)

- **Approved test fixture fix:** With user approval (Option 1), unlocked `test_c3_3_probing_cap_and_trigger_integration.py`, changed `kundli_id` / `chart_media_id` seed values from `f"knd_{uid}"` / `f"med_{uid}"` (44 chars) to `generate_id("knd_")` / `generate_id("med_")` (40 chars), and re-locked.
- **Test lock integrity:** PASS (`OK: 189 locked test file(s) unchanged`)
- **Ruff check / format (C3.3 integration test):** PASS (`All checks passed!`, `1 file already formatted`)
- **C3.3 PG integration test (`C3.3-10`):** PASS (`1 passed in 1.24s` on Postgres 18 `localhost:5433`)
- **Existing PG probing integration tests:** PASS (`2 passed`) on Postgres 18 `localhost:5433`
- **Unit, contract, mypy, import-linter, coverage:** PASS (from Round 2; no production code changed since Round 2).
- **Human check (`C3.3-11`):** NOT RUN.

## Quality Fixes & Final Verification (Post-Quality)

Applied behaviour-preserving cleanups (#5, #6, #7, #9, #10):
- `domain/probing_rules.py`: extracted `_MAX_ALLOWED_FREE_PROBES = 3`, `_resolve_topic`, `_merge_worry`, single return in `evaluate_goal_guided_probing_turn`, removed 3 redundant substring markers (`"ab bata bhi do"`, `"please hurry"`, `"hurry up"`).
- `application/reading_orchestrator.py`: extracted `_launch_initial_overview(...)` shared by `force_reading=True` and normal stop path.
- `application/process_turn_use_case.py`: extracted `_maybe_trigger_goal_guided_reading(profile)` inside `_continue_after_gates`.
- `services/conversation-brain/README.md`: added `C3.3` to `Implemented` heading and bullets.

Post-quality results:
- **Test lock:** PASS (`OK: 189 locked test file(s) unchanged`)
- **Ruff check:** PASS (`All checks passed!`)
- **Ruff format:** PASS (`180 files already formatted`)
- **Mypy:** PASS (`Success: no issues found in 164 source files`)
- **Import-linter:** PASS (`Contracts: 15 kept, 0 broken.`)
- **Unit & contract + coverage:** PASS (`352 passed, 1 warning in 5.96s`, `90.04%` on `domain/` + `application/`, threshold `80%`)
- **Postgres 18 integration (`C3.3-10` + probing lifecycle):** PASS (`3 passed in 2.95s` on `localhost:5433`)
- **Human check (`C3.3-11`):** NOT RUN

## Not done / Deferred
- Quality reviewer behaviour-changing risks **#1–#4** (`state.probing_state_json` mutation before fallback/non-probing exit, word-boundary regexes for `_HURRIED_MARKERS`, confirmed-profile birth-edit handoff ordering in `PROBING`, and LLM-extracted `worry` overwrite vs merge) and dead `"user_worry"` alias **#8** (used by locked C3.3 test seeds) are deferred.
- `C3.3-11` manual WhatsApp check on running stack.
- Full monorepo tests outside `services/conversation-brain/`.

## Human Check
- **`C3.3-11`:** PASS (verified by user via local chat + `goal_guided` routing; optional step 6 cap check skipped for now).
