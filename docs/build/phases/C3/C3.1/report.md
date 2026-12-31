# C3.1 Build & Test Report

## Round 1 - FAIL (Task C3.1)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 185 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | FAIL (exit 2 — 11 errors) |
| Format (`ruff format`) | `uv run ruff format --check .` | FAIL (exit 1 — 4 files would be reformatted, 876 already formatted) |
| Type check (`mypy`) | `uv run mypy .` | PASS (`Success: no issues found in 606 source files`) |
| Import contracts | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| C3.1 tests | `uv run pytest -v --tb=short services/conversation-brain/tests/unit/test_c3_1_json_buttons_and_consent_unit.py services/conversation-brain/tests/contract/test_c3_1_consent_interactive_contract.py services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py services/conversation-brain/tests/unit/test_copy_catalog_unit.py` | FAIL (36 passed, 1 failed, 2 errors in 0.99s) |
| `conversation-brain` unit+contract + cov | `uv run pytest -v --tb=short --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing services/conversation-brain/tests/unit services/conversation-brain/tests/contract` | FAIL (297 passed, 1 failed, 1 warning in 5.86s; `domain`+`application` total coverage `90%` vs `>=80%` threshold) |
| Full monorepo unit+contract | `uv run pytest --tb=short -q --ignore-glob='*integration*' --ignore=tests/e2e` | FAIL/ERROR (650 passed, 1 failed, 16 errors in 13.22s; 16 errors are `astrology-kundli` Postgres fixture setup) |
| Integration & E2E suites | `services/*/tests/integration/` & `tests/e2e/` | NOT RUN / ERRORED (no Postgres on `localhost:5433`; `/var/run/docker.sock` missing) |

Note on coverage: Combined `conversation_brain.domain` + `conversation_brain.application` coverage is `90%` (5327 stmts, 545 missed): `domain/copy/__init__.py` 100%, `domain/copy/buttons.py` 100%, `domain/copy/catalog.py` 96%, `domain/priority_gates.py` 99%, `application/process_turn_use_case.py` 79% (with integration tests unrun).

Failures:
- `test_c3_1_14_crisis_bypass_while_pending_sends_text_not_consent_buttons`: expected `gateway.sent_messages[0].message_type == "text"`, got `"interactive"`.
  - Likely cause: `services/conversation-brain/tests/unit/test_c3_1_json_buttons_and_consent_unit.py:375-429`. Crisis bypass executes pre-queue in `ReceiveTurnUseCase.execute()` (`services/conversation-brain/src/conversation_brain/application/receive_turn_use_case.py:91-160`), whereas the test inserts a `TurnStatus.QUEUED` item directly into `store.turn_queue` and calls `ProcessTurnUseCase.claim_and_process_next()`, bypassing `ReceiveTurnUseCase` and hitting `evaluate_priority_gates` (`consent_prompt`).
  - Kind: `test` (requires unlocking and updating the locked test).
- `uv run ruff check .`: 11 errors (`process_turn_use_case.py:956` E501 — fixed in source; 10 errors in locked test files `test_c3_1_json_buttons_and_consent_unit.py` and `test_copy_catalog_unit.py`: E501 + RUF043).
- `uv run ruff format --check .`: 4 files would be reformatted (`process_turn_use_case.py` — fixed; 3 locked test files: `test_c3_1_consent_interactive_integration.py`, `test_c3_1_json_buttons_and_consent_unit.py`, `test_copy_catalog_unit.py`).
- `test_c3_1_03` & `test_c3_1_04`: errored at Postgres fixture setup (`localhost:5433` unreachable; `/var/run/docker.sock` missing inside sandbox). Kind: `environment`.

## Round 2 - PASS (all C3.1 cases + unit/contract/lint/types/arch); Postgres-backed integration suite not run (env)

| Check | Command | Result |
|---|---|---|
| `tests_lock.py check` | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 185 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | PASS (`All checks passed!`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`881 files already formatted`) |
| Type check (`mypy`) | `uv run mypy .` | PASS (`Success: no issues found in 606 source files`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| C3.1 unit + contract + copy catalog | `uv run pytest services/conversation-brain/tests/unit/test_c3_1_json_buttons_and_consent_unit.py services/conversation-brain/tests/contract/test_c3_1_consent_interactive_contract.py services/conversation-brain/tests/unit/test_copy_catalog_unit.py -v` | PASS (`37 passed`) |
| C3.1 integration (`InMemoryBrainStore`, `--noconftest`) | `uv run pytest --noconftest -v services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py` | PASS (`2 passed in 0.57s`) |
| `conversation-brain` unit + contract & coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`298 passed, 1 warning; 90% coverage >= 80%`) |
| `conversation-brain` Postgres-backed integration tests | `uv run pytest services/conversation-brain/tests -q` | NOT RUN (53 fixture errors: `localhost:5433` unreachable, `/var/run/docker.sock` missing in sandbox) |

Notes:
- Round 1 failures resolved: fixed `E501` in `process_turn_use_case.py`; unlocked/updated `test_c3_1_14_crisis_bypass_while_pending_sends_text_not_consent_buttons` to call `ReceiveTurnUseCase.execute()` and fixed `ruff`/`RUF043`/`E501` issues in the 3 locked test files; re-locked all 3 files.
- `test_c3_1_consent_interactive_integration.py` uses `InMemoryBrainStore` only (no DB), and passed 2/2 with `--noconftest`; with default `tests/integration/conftest.py`, the session-scoped `autouse=True` Postgres fixture fails inside the sandbox because Postgres/Docker is unavailable.

## Quality Review & Round 3 - PASS (post-quality verification)

Applied `quality-reviewer` findings **#1, #2, #3, #4, #6** (skipped #5 to avoid unnecessary locked-test churn):
- `priority_gates.py`: `_CONSENT_ACCEPT_TEXT_RE` now also matches typed `"Haan, sahmat hoon"`.
- `catalog.py`: added `_MAX_BUTTON_ID_LEN = 256`, extracted `_validate_button_titles(...)` and `_lookup_entry_and_lang(...)`.
- `README.md`: updated scope lines for `C3.1` (`REQ-CONV-033`, `D-085`).

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 185 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | PASS (`All checks passed!`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`881 files already formatted`) |
| Type check (`mypy`) | `uv run mypy .` | PASS (`Success: no issues found in 606 source files`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| C3.1 unit + contract + copy catalog | `uv run pytest -v services/conversation-brain/tests/unit/test_c3_1_json_buttons_and_consent_unit.py services/conversation-brain/tests/contract/test_c3_1_consent_interactive_contract.py services/conversation-brain/tests/unit/test_copy_catalog_unit.py` | PASS (`37 passed in 0.83s`) |
| C3.1 integration (`InMemoryBrainStore`, `--noconftest`) | `uv run pytest --noconftest -v services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py` | PASS (`2 passed in 0.75s`) |
| `conversation-brain` unit + contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`298 passed, 1 warning; 90% coverage >= 80%`) |
| Monorepo unit + contract | `uv run pytest --tb=short -q --ignore-glob='*integration*' --ignore=tests/e2e` | PARTIAL (`651 passed, 16 errors` — `astrology-kundli` Postgres fixture unreachable on `localhost:5433`) |
| Postgres-backed integration & E2E | `services/*/tests/integration/`, `tests/e2e/` | NOT RUN (Postgres `localhost:5433` / Docker unavailable in sandbox) |

## Final Status
`awaiting_commit` — ready for user commit and push.
- Human check `C3.1-16`: PASSED (verified by user on live WhatsApp after rebuilding `conversation-brain` and `conversation-brain-worker` containers).


