# Task 4.2-fix1 — Report

## Round 1 — FAIL (Blocked pending locked test updates)

- **Locked tests check:** PASS (`OK: 147 locked test file(s) unchanged`)
- **`ruff check .`:** PASS (`All checks passed!`)
- **`ruff format --check .`:** FAIL (1 file: `domain/rules.py:436-438,477-479` — fixed after Round 1)
- **`mypy .`:** FAIL (2 unused `type: ignore[call-arg]` errors in locked `test_4_2_fix1_unit.py:202,282`)
- **`importlinter`:** PASS (`Contracts: 14 kept, 0 broken.`)
- **`messaging-gateway` unit + contract:**
  - Standard `PYTHONPATH`: collection error in `test_4_2_fix1_unit.py:41` (`ModuleNotFoundError: No module named 'test_4_1b_inbound_burst_stt_unit'` under `--import-mode=importlib`).
  - With `tests/unit` on `PYTHONPATH`: `8 failed, 56 passed` (`75%` domain+application coverage).
    - `test_4_2_fix1_07`: locked test sets `state.config["inbound_paused"]` instead of `"global_pause_enabled"`.
    - 7 tests in `test_4_2_outbound_reachability_receipts_unit.py` and `test_4_2_outbound_admin_contract.py` return `401` because `shared.auth.verify_internal_api_key` / `verify_admin_api_key` read `os.environ` directly and those tests only pass keys via `GatewaySettings` (confirmed all 59 tests pass when `INTERNAL_API_KEY=internal-secret ADMIN_API_KEY=admin-secret` are set).
- **Note on `test_4_2_fix1_08`:** uses `"items"` instead of contract field `"list_items"` and `"cta_display_text"` instead of `"flow_cta"` on `flow_form` (in `messaging-gateway.yaml`).
- **Integration (`services/messaging-gateway/tests/integration/`):** Not run in sandbox (Docker socket, Postgres `:5433`, `:8001`, `:8004`, `:8007` unreachable).
- **Regressions:** `conversation-brain` unit+contract `164 passed`; `libs/shared` unit `28 passed` (4 Postgres integration tests unreachable, 1 offline `make lint`).
- **Human check `4.2-fix1#13`:** Workspace mounted at `Extreme SSD4`, `.venv` references `Extreme SSD2`/`Extreme SSD3` (`uv sync` needed).

## Round 2 — FAIL (2 minor test fixes)

- **`tests_lock.py check`:** PASS (`OK: 147 locked test file(s) unchanged`)
- **`ruff check .`:** PASS (`All checks passed!`)
- **`ruff format --check .`:** FAIL (1 blank line missing before `@pytest.fixture(autouse=True)` in `test_4_2_outbound_receipts_pruning_integration.py:36`)
- **`mypy .`:** PASS (`Success: no issues found in 532 source files`)
- **`importlinter`:** PASS (`14 kept, 0 broken`)
- **`messaging-gateway` unit + contract:** `63 passed, 1 failed` (`test_4_2_fix1_07`: seeded only a failing voice burst, so `bursts_flushed` stayed `0`); coverage **86%** (above `80%` threshold).
- **Workspace unit + contract sweep:** `464 passed` (only `test_4_2_fix1_07` non-env failure; integration/offline `uv` tests unrunnable in sandbox).

## Round 3 — PASS (unit/contract/lint/type/importlinter/test-lock)

- **`tests_lock.py check`:** PASS (`OK: 147 locked test file(s) unchanged`)
- **`ruff check .`:** PASS (`All checks passed!`)
- **`ruff format --check .`:** PASS (`723 files already formatted`)
- **`mypy .`:** PASS (`Success: no issues found in 532 source files`)
- **`importlinter`:** PASS (`14 kept, 0 broken`)
- **`messaging-gateway` unit + contract:** PASS (`64 passed in 1.52s`; **86%** coverage on `domain` + `application`)
- **Workspace unit + contract sweep:** `465 passed` (no non-env failures).
- **Not run (sandbox environment):** `services/messaging-gateway/tests/integration/` (Docker socket, Postgres `:5433`, `:8001`, `:8004`, `:8007` unreachable), `4.2-fix1#13` (`uv sync && make lint` on `Extreme SSD4` mount).

## Quality Review & Final Verification

- **Applied:**
  - `#1` `.env.example:68` — fixed `VOICE_SPEECH_URL=http://voice-speech:8005` → `http://voice-speech:8002`.
  - `#6` `services/messaging-gateway/README.md` — updated scope, `flow_response`, `shared.auth` (`403`), `mypy .`, and run commands.
  - `#7` `docs/tech/contracts/api/messaging-gateway.yaml` — added `"Forbidden"` to `ErrorEnvelope.status` and `"403"` responses on all 8 authenticated endpoints.
- **Deferred (logged for follow-up):** `#2` text-only burst `locked_until` filter in `get_collecting_for_user`, `#3` `test_4_2_fix1_integration.py` `INTERNAL_API_KEY` env & `200..299` assertion, `#4` extracting `flow_token` in `WhatsAppAdapter._parse_interactive_payload`, `#5` `inbound_received` counter semantics doc/split, `#8` helper extraction in `rules.py`/`whatsapp_adapter.py`, `#9` shared test fakes consolidation, `#10` optional `alert_sink` param on `create_app()`.
- **Post-quality re-run:** PASS (`tests_lock.py check` 147 unchanged, `ruff check .`, `ruff format --check .`, `mypy .` 0 errors, `messaging-gateway` unit+contract `64 passed`).
