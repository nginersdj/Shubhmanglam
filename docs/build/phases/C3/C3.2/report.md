# C3.2 Report — Deterministic `goal_guided` birth read-back & `PENDING_CONFIRM` interception

## Round 1 — FAIL
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 187 locked test file(s) unchanged`)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- Locked `goal_guided` & copy catalog tests: PASS (`45 passed`)
- `services/conversation-brain/tests/unit` + `contract` + coverage: 321 passed, 7 failed (`test_c3_2_goal_guided_readback_unit.py`), coverage `90%` (≥80%)
- `uv run mypy services/conversation-brain`: 1 error (`process_turn_use_case.py:1824` reassigning `interactive_payload` to `None`)
- `uv run ruff check .`: 32 errors (`E501` / `F841` in source files + locked `test_c3_2_*` files)
- `uv run ruff format --check .`: 2 source files (`birth_rules.py`, `process_turn_use_case.py`)
- Integration tests (`test_c3_2_goal_guided_readback_integration.py`, `test_goal_guided_integration.py`): ERROR (Postgres 18 unreachable on `localhost:5433`)

### Fixes applied after Round 1 (code-only, locked tests untouched)
1. `process_turn_use_case.py`: renamed `interactive_payload` -> `btn_interactive: dict[str, Any] | None = None`, wrapped long lines, added `except Exception:` guard around `_create_chart_safely` inside `PENDING_CONFIRM` confirm path.
2. `goal_guided_responder.py`: on `parsed.goal_signal == "ready_for_confirm"`, strip LLM `selected_buttons` instead of falling back so orchestrator deterministically attaches `[birth_confirm, birth_fix]`.
3. `birth.json`: updated `birth.collect.fix_prompt` trailing `.` -> `?`.
4. `adapters/clients/fakes.py`: made `FakeAstrologyClient.resolve_location` lookup `location_responses` case-insensitively.
5. `birth_rules.py`: wrapped long line (`ruff format`).

### Blocked / Needs user approval
- Unlocking `services/conversation-brain/tests/unit/test_c3_2_goal_guided_readback_unit.py` and `services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py`:
  1. `test_c3_2_06` part (b) overrides `async def create_kundli(...)` instead of `async def get_or_create_chart(...)` (the real `AstrologyClient` port method).
  2. `ruff check .` reports `E501` and `F841` (unused `turn =` / `turn_a =` / `turn_b =`) inside both locked `test_c3_2_*` files.

## Round 2 — PASS (unit/contract/lint/types/lock); integration blocked on sandbox Postgres 18
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 187 locked test file(s) unchanged`)
- `uv run ruff check .`: PASS (`All checks passed!`)
- `uv run ruff format --check .`: PASS (`886 files already formatted`)
- `uv run mypy services/conversation-brain`: PASS (`Success: no issues found in 162 source files`)
- `uv run mypy libs services tools`: PASS (`Success: no issues found in 597 source files`)
- `uv run mypy .`: FAIL (13 errors in git-excluded `local-terminal-chat/app/`, outside `C3.2` scope)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- `test_c3_2_goal_guided_readback_unit.py`: PASS (`30 passed in 0.62s`)
- Locked `goal_guided` + copy catalog tests: PASS (`42 passed in 0.63s`)
- `conversation-brain` unit + contract + coverage: PASS (`328 passed`; `domain`+`application` coverage `90%` ≥ `80%`)
- `libs/shared/tests/unit`: PASS (`28 passed in 1.21s`)
- `services/conversation-brain/tests/integration/` (incl. `C3.2-13`): ERROR (`54 errors` — Postgres 18 unreachable on `localhost:5433` in sandbox)
- `C3.2-14`: NOT RUN (manual WhatsApp check on live stack)

## Quality Review
- Invoked `quality-reviewer` after Round 2.
- No production code edits applied (user chose fastest path to commit).
- Deferred follow-up notes for `C3.3`/`C3.4`:
  - `#1` Anchor `is_birth_confirm_intent` regex to standalone affirmations (avoid false positive on e.g. `"Pandit ji, meri job ki problem chal rahi hai"`) and add `\b` to `is_birth_fix_intent`.
  - `#2` Tighten `is_substantive_worry_text` so meta-questions aren't persisted as `worry`.
  - `#3` Replace `contextlib.suppress(Exception)` on chart-image errors with logged warning + include `error_type`/alert on unexpected Kundli errors.
  - `#4` Require `resolved_city` in `has_complete_guided_birth_slots`, clear stale coords on birthplace change, copy `loc.resolved.state`.
  - `#5-#7, #9, #10` Extract `BirthCollectionService.confirm_profile(...)`, shrink `_node_goal_guided`, dedup helpers/formatters, log stripped read-back buttons, update `services/conversation-brain/README.md`.
  - `#8` `birth.guided_confirm.confirmed_with_worry` teaser wording (resolved by `C3.3` reading auto-trigger / `C3.4` dead-end guardrail).

## Quality Review Fixes Applied
- `#1`: Anchored `_RE_CONFIRM_INTENT` in `domain/birth_rules.py` to standalone affirmations (excluding vocative `pandit ji`/`guru ji` and `badalna`/`se pehle`) and added `\b` boundaries + `badal`/`badalna` to `is_birth_fix_intent`.
- `#3`: Logged `error_type` + emitted `_emit_astrology_alert` on unexpected Kundli creation errors and replaced silent `contextlib.suppress(Exception)` on chart-image errors with `best_effort_chart_image_failed` warning log.
- `#4` (additive): Copied `active_profile.resolved_state = loc.resolved.state` on exact location match in `process_turn_use_case.py`.
- `#5`: Extracted public `BirthCollectionService.confirm_profile(...)` and reused it from both `_handle_readback_response` and `_node_goal_guided`, removing private `_apply_kundli_to_profile` / `_create_chart_safely` coupling.
- `#6`: Extracted `_handle_goal_guided_pending_confirm` helper from `_node_goal_guided` in `process_turn_use_case.py`.
- `#7`: Extracted `_load_goal_guided_context()` helper, collapsed duplicate fallback rendering, and shared `_format_readback_place(profile)` in `domain/birth_rules.py`.
- `#9`: Scoped `selected_buttons` stripping on `ready_for_confirm` to birth goals and logged `goal_guided_buttons_ignored_for_readback`.
- `#10`: Updated `services/conversation-brain/README.md` with Endpoints table and `C3.2` scope.

## Round 3 (post-quality verification) — PASS (unit/contract/lint/types/lock); integration not run
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 187 locked test file(s) unchanged`)
- `uv run ruff check .`: PASS (`All checks passed!`)
- `uv run ruff format --check .`: PASS (`886 files already formatted`)
- `uv run mypy services/conversation-brain`: PASS (`Success: no issues found in 162 source files`)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- `test_c3_2_goal_guided_readback_unit.py`: PASS (`30 passed in 0.66s`)
- `conversation-brain` unit + contract + coverage: PASS (`328 passed, 1 warning in 5.78s`; `domain/` + `application/` coverage `90%` ≥ `80%`)
- `services/conversation-brain/tests/integration/` (incl. `C3.2-13`): NOT RUN (Postgres 18 unreachable on `localhost:5433` in sandbox)
- `C3.2-14`: NOT RUN (human live-stack WhatsApp check)
