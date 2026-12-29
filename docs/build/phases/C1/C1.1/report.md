# Task `C1.1` — Report

## Round 1 — FAIL (locked test lint/format/mypy nits only; all tests & src checks PASS)

| Check | Command | Result |
|---|---|---|
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 161 locked test file(s) unchanged`) |
| Ruff check (C1.1 src) | `uv run ruff check services/messaging-gateway/src/` | PASS (`All checks passed!`) |
| Ruff check (repo / gateway) | `uv run ruff check .` | FAIL (5 `E501` errors in locked `test_c1_1_provider_isolation_unit.py`) |
| Ruff format (C1.1 src) | `uv run ruff format --check services/messaging-gateway/src/` | PASS (`57 files already formatted`) |
| Ruff format (repo) | `uv run ruff format --check .` | FAIL (1 file: locked `test_c1_1_provider_isolation_unit.py`) |
| Mypy --strict (C1.1 src only) | `uv run mypy --strict ...` (10 src files) | PASS (`Success: no issues found in 10 source files`) |
| Mypy --strict (C1.1 src + test) | `uv run mypy --strict ... test_c1_1_provider_isolation_unit.py` | FAIL (`func-returns-value` on line 165 of locked test) |
| Mypy (repo-wide) | `uv run mypy .` | FAIL (same 1 error in locked test) |
| Import-linter | `uv run lint-imports` | PASS (`Contracts: 14 kept, 0 broken.`) |
| C1.1 unit tests | `uv run pytest services/messaging-gateway/tests/unit/test_c1_1_provider_isolation_unit.py -v` | PASS (`20 passed in 0.59s`) |
| Gateway unit suite | `uv run pytest services/messaging-gateway/tests/unit/ -v` | PASS (`66 passed in 1.70s`) |
| Gateway contract suite | `uv run pytest services/messaging-gateway/tests/contract/ -v` | PASS (`20 passed in 1.03s`) |
| Coverage (`domain` + `application`) | `uv run pytest services/messaging-gateway/tests/unit/ -q --cov=messaging_gateway.domain --cov=messaging_gateway.application --cov-report=term-missing` | PASS (`85%` total; threshold `>=80%`) |
| Gateway integration suite | `uv run pytest services/messaging-gateway/tests/integration/ -v` | NOT RUN / SETUP ERROR (`19 errors`: Postgres unreachable on `127.0.0.1:5433`) |

### Failures (all in locked test `services/messaging-gateway/tests/unit/test_c1_1_provider_isolation_unit.py`)
1. `ruff check`: 5 `E501` line-too-long errors on lines 1, 133, 348, 447, 576.
2. `ruff format --check`: file needs `ruff format`.
3. `mypy`: line 165 `assert adapter.validate_outbound(...) is None` triggers `[func-returns-value]` because `validate_outbound` returns `-> None`.

## Round 2 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 161 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`768 files already formatted`) |
| Mypy strict (C1.1 files) | `uv run mypy --strict ...` (11 files) | PASS (`Success: no issues found in 11 source files`) |
| Mypy (repo-wide) | `uv run mypy .` | PASS (`Success: no issues found in 553 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 14 kept, 0 broken`) |
| C1.1 unit tests | `uv run pytest services/messaging-gateway/tests/unit/test_c1_1_provider_isolation_unit.py -v` | PASS (`20 passed in 0.77s`) |
| Messaging-gateway unit tests | `uv run pytest services/messaging-gateway/tests/unit/ -v` | PASS (`66 passed in 1.20s`) |
| Messaging-gateway contract tests | `uv run pytest services/messaging-gateway/tests/contract/ -v` | PASS (`20 passed in 1.02s`) |
| Domain + Application coverage | `uv run pytest ... --cov=...domain --cov=...application` | PASS (`86%` total; threshold `>=80%`) |
| Gateway integration suite | `uv run pytest services/messaging-gateway/tests/integration/ -v` | NOT RUN (Postgres unreachable on `127.0.0.1:5433`) |

Fixed in Round 2 (user-approved): wrapped 5 `E501` lines, ran `ruff format`, replaced `assert adapter.validate_outbound(...) is None` with direct call in `test_c1_1_provider_isolation_unit.py`, and re-locked via `tests_lock.py lock`.

## Quality review fixes applied
Applied `quality-reviewer` findings #1, #2 (`graph_*` → `api_*`, `mode` default `"real"`, reject unknown mode; empty-secret fail-fast deferred to `C1.2`), #3, #4, #5, #6, #8, and #9. Deferred #7 (`SendMessageCommand` rename) to `C1.2`.

## Round 3 (post-quality) — PASS (after `ruff format` on 3 files)
- `uv run pytest services/messaging-gateway/tests/unit/test_c1_1_provider_isolation_unit.py -v`: `20 passed in 1.66s`
- `uv run pytest services/messaging-gateway/tests/unit/ -v`: `66 passed in 2.31s`
- `uv run pytest services/messaging-gateway/tests/contract/ -v`: `20 passed in 2.06s`
- Coverage (`domain` + `application`): `85%` total (threshold `>=80%`); C1.1 files `83%`
- `uv run mypy --strict` (11 C1.1 files) & `uv run mypy .` (553 files): PASS
- `uv run lint-imports`: `Contracts: 14 kept, 0 broken.`
- `uv run ruff format` applied to `adapter.py`, `payloads.py`, `webhook.py`; re-verified `ruff format --check .` (`768 files already formatted`) and `ruff check .` (`All checks passed!`)
- `python3 .agents/scripts/tests_lock.py check`: `OK: 161 locked test file(s) unchanged`
- Not run: `services/messaging-gateway/tests/integration/` (Postgres unreachable on `127.0.0.1:5433`)
