# Task C4.3 — Cases: Decompose `domain/rules.py::validate_config_patch`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/domain/rules.py` only (in-place decomposition of `validate_config_patch`). Zero changes to test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1` and `C4.2` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 5 source files and 3 re-locked unit tests modified by `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.3`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` target passes, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` (do not read `rules.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target function:** `services/messaging-gateway/src/messaging_gateway/domain/rules.py::validate_config_patch`
  - Baseline: line `169`, cyclomatic complexity **`14`**, length `≤50` lines
  - Target: cyclomatic complexity **`≤10`** (design target `≤3`), length **`≤50`** lines (design target `~8`)
- **Approved private helpers (in-place in `domain/rules.py`, no new files or subfolders):**
  - `_validate_access_mode`
  - `_validate_bool_config`
  - `_validate_int_config`
  - `_validate_str_config`
  - `_validate_config_entry`
- **Already completed in `C4.2` (must remain intact):** `_format_utc_iso` alias shim stays removed; `format_utc_iso` is called directly.
- **Unchanged public contract:** runtime config keys and validation semantics documented in `docs/tech/services/messaging-gateway.md` §12 (`access_mode`, boolean toggles, integer limits incl. `stuck_voice_timeout_sec > 180`, string notice keys, unknown key rejection).

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.3-01` | `CHG-004#1`, `D-095`, `C4.1` locked golden contract suite (incl. `C4.1-32` covering `PATCH /v1/admin/config`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; external providers on fakes/`MockTransport` | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots (specifically confirming `C4.1-32` valid `access_mode`/bool/int/str keys, invalid values, `stuck_voice_timeout_sec <= 180`, and unknown key responses match verbatim) |
| `C4.3-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable, report honestly as unrunnable — never as passed |
| `C4.3-03` | `CHG-004#2`, `D-077`, `D-095`, `REQ-MSG-028`, `messaging-gateway.md` §12 | unit / contract | `validate_config_patch` decomposed in `domain/rules.py`; no test files modified; external providers on fakes | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests and `test_c1_2_provider_isolation_unit.py` AST boundary check) |
| `C4.3-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.3`), `D-095`, `baseline.json` | unit | `validate_config_patch` decomposed into the approved private helpers | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/domain/rules.py::validate_config_patch` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `validate_config_patch` is absent from `complex` (drops `14` → `≤10`, design target `≤3`) and stays `≤50` lines; none of the extracted helpers (`_validate_access_mode`, `_validate_bool_config`, `_validate_int_config`, `_validate_str_config`, `_validate_config_entry`) triggers `long_function` or `complex`; `unused` stays `0` and `test_only` stays `1` (`WebhookChallengeUnsupportedError`) |
| `C4.3-05` | `CHG-004` §Design & §Stays the same, `01-code-architecture.md` (`D-011`, `D-012`), `REQ-MSG-028` (`D-077`), `D-095` | unit | `C4.3` edits applied on top of `C4.2` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/domain/rules.py` and verify no other `src/` file was altered beyond `C4.2`'s 5 files; check `git grep _format_utc_iso services/messaging-gateway/` | Only `domain/rules.py` changes for `C4.3`; `validate_config_patch` delegates to the approved private helpers; `_format_utc_iso` stays absent (0 matches); `domain/rules.py` remains pure Python (zero FastAPI, SQLAlchemy, `httpx`, `os.environ`, network/DB/filesystem-write I/O, or `"whatsapp"` literals); no new files or subfolders added |
| `C4.3-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-095` | contract | `C4.3` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports`, and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md` records 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.3` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.3-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.3` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.3-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.3`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.3` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.3`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total per `C4.2/report.md`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-32` golden contract recording for `PATCH /v1/admin/config`) already cover `validate_config_patch`; after approval, proceed directly to decomposing `domain/rules.py::validate_config_patch` and running `C4.3-01`..`C4.3-08`.

---

## Unproven / Deferred Beyond `C4.3`
- `domain/rules.py:210->175` (unknown config key type fallthrough) and `domain/rules.py:126, 162, 236` (`cooldown_sec <= 0`, `quiet_sec <= 0`, unknown modality fallback) remain unexercised per `C4.1/cases.md` §Unproven; no new behaviour tests are added in `C4.3` (`refactor.md` / `D-095`).
- Remaining structural hotspots (`bootstrap.py::build_container`, `adapters/clients/`, `whatsapp/*`, `application/*`, `adapters/db/repositories.py`) are deferred to `C4.4`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Pre-existing out-of-scope potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope are untouched per `D-095`.

---

## Human Checks
None for `C4.3` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
