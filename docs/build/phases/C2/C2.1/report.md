# Task Report — C2.1

## Round 1 — FAIL (`test-runner`)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 166 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check services/conversation-brain` | FAIL (3 errors — fixed in `src/` after round 1) |
| Ruff format | `uv run ruff format --check services/conversation-brain` | FAIL (2 files — `registry.py` fixed; `test_prompt_registry_unit.py` awaiting approval) |
| Mypy strict | `uv run mypy --strict services/conversation-brain` | FAIL (4 errors in locked `test_prompt_registry_unit.py`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken`) |
| C2.1 task tests | `uv run pytest services/conversation-brain/tests/unit/test_prompt_registry_unit.py services/conversation-brain/tests/contract/test_prompt_registry_contract.py -v` | FAIL (`7 passed, 1 failed`) |
| Full unit + contract suite | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -q` | FAIL (`171 passed, 1 failed`) |
| Domain + application coverage | `--cov=conversation_brain.domain --cov=conversation_brain.application` | `88%` total (`domain/prompts/__init__.py` 100%, `schemas.py` 100%, `registry.py` 91%) |
| Integration suite | `uv run pytest services/conversation-brain/tests/integration -q --maxfail=1` | ERROR / NOT RUN (Postgres unavailable on `127.0.0.1:5433`; 43 tests collected) |

### Failures
1. `test_c2_1_5_callers_use_prompt_registry_and_log_version` (`test_prompt_registry_unit.py:386`): fake `LlmClient` responses used `{"status": "Success", "data": {"result": {"draft_reply": ...}}}` instead of the real `LlmClient.generate` contract `{"result_json": {"reply_text": ..., "actions": [], "reasoning_summary": ...}}` and `{"result_json": {"passed": True, "flags": []}}`. As a result `candidate_reply` was `None` and `SHADOW_QUALITY_JUDGE` was never called (`1 == 2`).
2. `ruff check`: `I001` in `process_turn_use_case.py:3`, `RUF022` in `domain/prompts/__init__.py:21`, `E501` in `domain/prompts/registry.py:143` (fixed in `src/`).
3. `ruff format`: `domain/prompts/registry.py` (fixed) and `tests/unit/test_prompt_registry_unit.py` (locked).
4. `mypy --strict`: 4 errors in locked `test_prompt_registry_unit.py` (line 225 `DomainError` not re-exported by `conversation_brain.domain.errors`; lines 311, 376, 402 unused `# type: ignore[arg-type]`).

### Blocked
Stopped after Round 1 and set `status: "blocked"` because fixing the remaining failure, `mypy --strict` errors, and formatting requires editing locked test file `services/conversation-brain/tests/unit/test_prompt_registry_unit.py`.

## Round 2 — PASS (`test-runner`)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 166 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check services/conversation-brain` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/conversation-brain` | PASS (`128 files already formatted`) |
| Mypy strict | `uv run mypy --strict services/conversation-brain` | PASS (`0 issues in 113 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken`) |
| C2.1 task tests | `uv run pytest services/conversation-brain/tests/unit/test_prompt_registry_unit.py services/conversation-brain/tests/contract/test_prompt_registry_contract.py -v` | PASS (`8 passed`) |
| Unit & contract suite + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`172 passed`, `88%` coverage on `domain/` + `application/`) |
| Integration suite (`C2.1#9`) | `services/conversation-brain/tests/integration` | NOT RUN (Postgres unavailable; Docker daemon inaccessible) |

## Quality Review Fixes Applied
Applied safe, behaviour-preserving fixes (#2, #3, #4, #7, #9):
- **#2:** `copy.deepcopy` for `PromptSpec.output_schema` in `domain/prompts/registry.py`.
- **#3:** Passed `prompt.task_type` instead of local hardcoded `task_type` in `reading_orchestrator.py`.
- **#4:** Added pure `PromptSpec.log_fields()` and replaced all 10 duplicated `logger.info("llm_prompt_invoked", ...)` blocks with `**prompt.log_fields()`.
- **#7:** Added space before `{override_clauses}` in `free_reading.md` and `paid_reading.md`; dropped manual leading space in `reading_rules.py`.
- **#9:** Updated `services/conversation-brain/README.md` to document `C2.1` / `domain/prompts/` and remove references to deleted private constants.

Skipped (not applied):
- **#1, #5:** Change runtime error behaviour.
- **#6, #8:** Require editing the locked test file `test_prompt_registry_unit.py`.

## Round 3 (Post-Quality) — PASS (`test-runner`)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 166 locked test file(s) unchanged`) |
| Lint | `uv run ruff check services/conversation-brain` | PASS (`All checks passed!`) |
| Format | `uv run ruff format --check services/conversation-brain` | PASS (`128 files already formatted`) |
| Type check | `uv run mypy --strict services/conversation-brain` | PASS (`0 issues in 113 source files`) |
| Architecture | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken`) |
| Unit & Contract + Cov | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | PASS (`172 passed`, `88%` coverage on `domain/` + `application/`) |
| Integration (`C2.1#9`) | `services/conversation-brain/tests/integration` | NOT RUN (Postgres/Docker unavailable) |

## Final Status
`awaiting_commit`
