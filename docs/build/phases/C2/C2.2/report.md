# Build Report — C2.2: Centralized Copy & Interactive Buttons (`domain/copy/`)

**Task:** `C2.2` — Centralize static replies & interactive buttons into `domain/copy/` (Hinglish-first with fallback)
**Phase:** `C2` (`CHG-002`)
**Base commit:** `2e1ff4446ca806b7f5aad23f98fdd0c8887d9a9d`

---

## Round 1 — FAIL (Blocked pending locked test fix approval & Postgres 18)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 168 locked test file(s) unchanged`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Unit & contract tests + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80` | FAIL (178 passed, 2 failed out of 180; coverage `88.65%` >= 80% passed) |
| Lint (`ruff check .`) | `make lint` | FAIL (1 `E501` in `catalog.py:1` — **fixed**; 17 in locked `test_copy_catalog_unit.py`) |
| Format (`ruff format --check .`) | `uv run ruff format --check .` | FAIL (2 files: `process_turn_use_case.py` — **fixed**; locked `test_copy_catalog_unit.py`) |
| Type check (`mypy .`) | `uv run mypy .` | FAIL (1 error in locked `test_copy_catalog_unit.py:403`) |
| Integration tests (Postgres 18) | `uv run pytest services/conversation-brain/tests/integration -v` | ERROR (43 setup errors: Postgres 18 on `localhost:5433` unavailable) |

### Root Causes
1. `services/conversation-brain/tests/unit/test_copy_catalog_unit.py:403` (locked): uses `gateway.sent_messages[0]["text"]` on `SentMessageCall` dataclass instead of `.text` (causes both `TypeError` in `test_c2_2_06` and the single `mypy` error).
2. `services/conversation-brain/tests/unit/test_copy_catalog_unit.py:425-429` (locked): `test_c2_2_07` calls bare `render_reply(key, ...)` with no kwargs across all `MessageKey`s, failing with `KeyError: 'self_harm'` on parameterized templates (`gates.crisis.*` use `{self_harm}`, `{emergency}`, `{women}` with defaults `14416`/`112`/`181` in `domain/crisis_gate.py`).
3. `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` (locked): 17 `ruff check` (`E501`/`I001`) and `ruff format` violations; also `test_c2_2_04` skips `language_switch_buttons` because it requires `target_lang`.
4. `services/conversation-brain/src/conversation_brain/domain/copy/catalog.py:1` & `application/process_turn_use_case.py`: **fixed** (wrapped docstring <=88 chars and ran `ruff format`).
5. Postgres 18 on `localhost:5433` is not running, so the 43 integration tests could not execute past fixture setup.

---

## Round 2 — FAIL (1 remaining test bug in `test_c2_2_06` + `mypy` narrowing)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 168 locked test file(s) unchanged`) |
| Ruff check | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`807 files already formatted`) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| Mypy | `uv run mypy .` | FAIL (2 `[union-attr]` errors in `test_copy_catalog_unit.py:456-457`) |
| Unit & contract tests + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80` | FAIL (179 passed, 1 failed: `test_c2_2_06`; coverage `88.65%` >= 80%) |
| Integration tests (Postgres 18) | `uv run pytest services/conversation-brain/tests/integration -v` | 42 passed, 1 failed without `.env` (`test_3_3_fix3_08` passed `1 passed in 0.53s` when `.env` sourced) |

### Root Causes
1. `test_copy_catalog_unit.py:451` (`test_c2_2_06`): `sent_text` is `str | None` — add `assert isinstance(sent_text, str)` to narrow for `mypy`.
2. `test_copy_catalog_unit.py:460` (`test_c2_2_06`): loops over all `MessageKey`s calling bare `render_reply(key, "hinglish")` with no kwargs, raising `KeyError: 'self_harm'`. Fix: assert `sent_text == render_reply(MessageKey.PROBING_PAID_PROBE, "hinglish").text`.

---

## Round 3 — PASS

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 168 locked test file(s) unchanged`) |
| Lint / format / typecheck / import-linter | `make lint` | PASS (`All checks passed!`, `807 files already formatted`, `mypy: no issues found in 564 source files`, `import-linter: 15 kept, 0 broken`) |
| Unit & contract tests + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80` | PASS (`180 passed, 1 warning in 4.81s`; coverage `88.65%` >= `80%`) |
| Integration tests (Postgres 18, `.env` sourced) | `set -a && . ./.env && set +a && uv run pytest services/conversation-brain/tests/integration -v` | PASS (`43 passed in 32.65s`; ran outside sandbox to reach host Postgres 18 on `localhost:5433` and live stack) |

---

## Quality Review & Cleanups Applied

Applied findings #1–#4 (all behaviour-preserving):
1. Updated `services/conversation-brain/README.md` lines 10 & 25 to accurately describe button limit enforcement (`messaging-gateway` + unit tests) and reference `domain/copy/buttons.py`.
2. Changed `list_all_templates()` in `domain/copy/catalog.py` to return `copy.deepcopy(_load_catalog())`.
3. Deduplicated 3 identical Hinglish template keys (`birth.age.underage_blocked` → `gates.underage_blocked`, `birth.edit.credits_check_failed` → `payments.entitlement.check_error`, `birth.precautionary.insufficient_credits` → `payments.paywall.hold_insufficient`).
4. Renamed `domain/copy/buttons.py`'s list helper to `precautionary_button_items` to remove the name collision with `probing_rules.precautionary_buttons`.
5. Formatted `birth_collection_service.py` with `ruff format`.

### Post-Cleanup Verification
- `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80` — **PASS** (`180 passed in 4.73s`; coverage **88.65%**)
- `set -a && . ./.env && set +a && uv run pytest services/conversation-brain/tests/integration -q` — **PASS** (`43 passed in 31.26s`)
- `uv run ruff check .` — **PASS** (`All checks passed!`)
- `uv run ruff format --check .` — **PASS** (`807 files already formatted`)
- `uv run mypy .` — **PASS** (`Success: no issues found in 564 source files`)
- `uv run lint-imports` — **PASS** (`Contracts: 15 kept, 0 broken.`)
- `python3 .agents/scripts/tests_lock.py check` — **PASS** (`OK: 168 locked test file(s) unchanged`)

---

## Final Summary

- **Task:** `C2.2` — Centralize static replies & interactive buttons into `domain/copy/` (Hinglish-first with fallback)
- **Status:** `awaiting_commit`
- **Commit message:** `refactor(conversation-brain): centralize static copy and interactive buttons into domain/copy`
