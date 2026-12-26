# Task 3.3 Report (`P8`): `conversation-brain` Multi-Flow Engines (Legacy, Conv v2, Agent Trial / Shadow)

## Round 1 — FAIL (Source Fixed, Blocked on Locked Test Fixes & Postgres/Docker)

| Check | Command | Round 1 Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 126 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | FAIL (44 errors: source + locked `3.3` tests) |
| Format (`ruff format`) | `uv run ruff format --check .` | FAIL (`7 files would be reformatted`: 5 source + 2 locked `3.3` tests) |
| Type check (`mypy`) | `uv run mypy .` | FAIL (`15 errors in 3 files`: `shadow_trial_runner.py`, locked `test_3_3_multi_flow_unit.py`, locked `test_3_3_multi_flow_integration.py`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 12 kept, 0 broken.`) |
| Task 3.3 unit + contract | `uv run pytest services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py services/conversation-brain/tests/contract/test_3_3_multi_flow_contract.py -v` | FAIL (`1 failed, 17 passed`: `stl_` vs `shd_` ID prefix) |
| Task 3.3 integration | `uv run pytest services/conversation-brain/tests/integration/test_3_3_multi_flow_integration.py -v` | ERROR (`3 errors`: Postgres not running on `localhost:5433`) |
| `conversation-brain` unit+contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | FAIL (`1 failed, 141 passed`; `90%` coverage vs `>=80%` threshold) |

### Source Fixes Applied After Round 1
- `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py`: changed `generate_id("stl_")` → `generate_id("shd_")` (fixes `test_3_3_18_structlog_contains_context_and_no_pii`) and wrapped long comments.
- `services/conversation-brain/src/conversation_brain/application/shadow_trial_runner.py`: narrowed `result_json` and `j_json` types for `mypy --strict`, wrapped long docstring/string.
- `services/conversation-brain/src/conversation_brain/domain/flows/conv_v2_flow.py`: simplified nested `if` (`SIM102`/`SIM103`).
- `services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py`: wrapped docstring.
- `services/conversation-brain/src/conversation_brain/domain/flows/legacy_flow.py`: wrapped long strings.

### Post-Fix Source Verification
- `uv run ruff check services/conversation-brain/src/` → **All checks passed!**
- `uv run mypy services/conversation-brain/src/` → **Success: no issues found in 68 source files**
- `uv run pytest services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py services/conversation-brain/tests/contract/test_3_3_multi_flow_contract.py -v` → **18 passed in 0.69s**

### Remaining Blockers (Need User Decision / Environment)
1. **Locked test files need edits & re-lock:**
   - [test_3_3_multi_flow_unit.py](file:///media/jaindev/Extreme%20SSD2/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/unit/test_3_3_multi_flow_unit.py): `bad_cases` annotation (`list[tuple[str, dict[str, Any]]]`) for `mypy`, plus `ruff format` / line-length wrap.
   - [test_3_3_multi_flow_integration.py](file:///media/jaindev/Extreme%20SSD2/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/integration/test_3_3_multi_flow_integration.py): runtime bugs `PostgresConfigRepository(async_sf)` → `PostgresConfigRepository(engine)`, `config_store.seed_defaults(...)` → `config_store.startup_seed()`, missing return type on `uuid_digits() -> str`, plus `ruff format`.
2. **Environment:** PostgreSQL on `localhost:5433` and Docker daemon (`/var/run/docker.sock`) are unavailable in this sandbox/session, so integration tests `3.3#19`–`3.3#22` cannot run yet.

## Round 2 — FAIL (1 Remaining Locked-Test Docstring `E501`)

| Check | Command | Round 2 Result |
| :--- | :--- | :--- |
| Test Lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 126 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | FAIL (1 error: `E501` at `test_3_3_multi_flow_contract.py:134:89`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`628 files already formatted`) |
| Type Check (`mypy`) | `uv run mypy .` | PASS (`Success: no issues found in 464 source files`) |
| Layering (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 12 kept, 0 broken.`) |
| Task 3.3 Suite | `uv run pytest ...test_3_3_multi_flow_{unit,contract,integration}.py -v` | PASS (`21 passed in 1.86s`) |
| Service Suite & Coverage | `uv run pytest services/conversation-brain/tests --cov=...` | PASS (`164 passed, 1 warning in 17.77s`; `91%` coverage) |
| Full Monorepo Suite | `uv run pytest` | FAIL (`511 passed, 3 failed` — all 3 are `make lint` failing on the same `E501`) |

### Only Remaining Failure
- [test_3_3_multi_flow_contract.py](file:///media/jaindev/Extreme%20SSD2/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/contract/test_3_3_multi_flow_contract.py#L134): `E501 Line too long (114 > 88)` on the docstring of `test_3_3_18_structlog_contains_context_and_no_pii`. Needs user approval to unlock, wrap, and re-lock.

## Round 3 — PASS

| Check | Command | Round 3 Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 126 locked test file(s) unchanged`) |
| `make lint` | `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run lint-imports` | PASS (`All checks passed!`, `628 files already formatted`, `464` mypy files clean, `12 kept, 0 broken`) |
| `conversation-brain` suite & coverage | `uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing` | PASS (`164 passed, 1 warning in 17.73s`; `91%` coverage) |
| Round 2 make-lint & CI Postgres tests | `uv run pytest -v ...test_infra_2_make_lint_passes ...test_shared_9_make_lint_passes_with_libs_shared ...test_infra_6b_ci_postgres_startup_runs_shared_integration_standalone` | PASS (`3 passed in 10.62s`) |
| Full monorepo test suite | `uv run pytest` | PASS (`514 passed, 1 warning in 103.00s`) |

## Quality Review Fixes & Final Verification

Applied approved findings **#1, #3, #6, #7, #8, #9, #10**:
- **#1** `docker-compose.yml`: renamed upstream URL env vars to match `BrainSettings` (`MEDIA_STORAGE_URL`, `LLM_SERVICE_URL`, `ORDERS_PAYMENTS_URL`, `ASTROLOGY_KUNDLI_URL`, `VOICE_SPEECH_URL`, `MESSAGING_GATEWAY_URL`) and added `ENABLE_WORKERS: ${ENABLE_WORKERS:-true}`.
- **#3** `llm_client.py` & `shadow_trial_runner.py`: forwarded `estimated_cost_usd_micros` and `latency_ms` from `llm` response; read `estimated_cost_usd_micros` (with `cost_usd_micros` fallback for fake fixtures).
- **#6** `legacy_flow.py`: reused `ANGRY_ALERT_COOLDOWN_HOURS` (`priority_gates.py`) and `MAX_LONG_TERM_MEMORY_FACTS` (`compaction_rules.py`).
- **#7** `shadow_trial_runner.py` & `process_turn_use_case.py`: added `ShadowTrialLogRecord.to_entity()` and `_extract_result_json()`.
- **#8** `persona_guardrails.py`: removed unused `is_clean_draft`.
- **#9** `repositories.py`: extracted `_to_shadow_trial_log()` mapper.
- **#10** `services/conversation-brain/README.md`: documented Task `3.3` (`P8`) multi-flow engines and Docker Compose wiring.

### Post-Quality Verification
- `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run lint-imports` → PASS (`All checks passed!`, `628 files already formatted`, `464` mypy files clean, `12 kept, 0 broken`)
- `python3 .agents/scripts/tests_lock.py check` → PASS (`OK: 126 locked test file(s) unchanged`)
- `uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` → PASS (`164 passed, 1 warning in 18.78s`; `91%` coverage)

### Deferred (From Quality Review)
- **#2**: Moving `shadow` LLM calls outside the `FOR UPDATE` turn transaction and adding `AlertSink` alerts on `shadow`/`conv_v2` errors.
- **#4**: Persisting additional verified `conv_v2` birth fields (`birth_date`, `birth_time`, `raw_birthplace`), fallback stickiness, and `conv_v2` vs `agent_trial` gating.
- **#5**: Wiring `evaluate_legacy_prechecks`, `should_skip_readback_on_estimate`, `evaluate_conv_v2_stop_condition`, guardrail allowlists, `lead` actions, and unifying angry/human-help alert category names.
