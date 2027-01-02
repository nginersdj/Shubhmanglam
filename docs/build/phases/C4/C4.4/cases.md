# Task C4.4 — Cases: Decompose `bootstrap.py::build_container`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/bootstrap.py` only (in-place decomposition of `build_container`). Zero changes to test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`, `C4.2`, and `C4.3` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 5 unique `src/` files modified across `C4.2`–`C4.3`: `media_storage_client.py`, `repositories.py`, `rules.py`, `state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.4`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` target passes, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` (do not read `bootstrap.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target function:** `services/messaging-gateway/src/messaging_gateway/bootstrap.py::build_container`
  - Baseline: line `111`, length **`126`** lines, cyclomatic complexity `≤10`
  - Target: length **`≤50`** lines (design target `~45`), cyclomatic complexity **`≤10`**
  - File status: not in `big_file` (`≤400` lines), not in `complex`, `unused`, `noop`, `stub_class`, `duplicate`, or `test_only`
- **Approved private helpers (in-place in `bootstrap.py`, no new files or subfolders):**
  - `_resolve_registry_and_default_channel`
  - `_build_clients`
  - `_build_worker_stack`
- **Unchanged public contract (`messaging-gateway.md` §3a, §5, §12, §13 #19, `D-077`, `D-080`):**
  - Composition root wiring DB, clients, `ChannelAdapterRegistry`, use cases, and worker stack.
  - `GatewaySettings.default_channel` empty value (`""`) resolves to `"whatsapp"` inside `bootstrap.py` (`D-080`) and fails fast with `ValueError` if unregistered in `ChannelAdapterRegistry`.
  - `GATEWAY_WHATSAPP__MODE=real` fails fast if required secrets are empty (`REQ-MSG-028`, `C4.1-37(c)`).
  - `bootstrap.py` remains the only file outside `adapters/providers/whatsapp/` permitted to import/reference `"whatsapp"` (`D-077`, `D-080`).

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.4-01` | `CHG-004#1`, `D-095`, `D-077`, `D-080`, `REQ-MSG-028`, `C4.1` locked golden contract suite (`C4.1-29`, `C4.1-32`, `C4.1-37`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; external providers on fakes/`MockTransport` | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-29` (`/healthz`, `/readyz`), `C4.1-32` (admin config/blocklist/allowlist/metrics incl. default-channel fallback), and `C4.1-37` (`create_app` / `bootstrap.build_container` OpenAPI snapshot, `structlog` PII hygiene, and fail-fast `ValueError` on unknown `DEFAULT_CHANNEL` and `GATEWAY_WHATSAPP__MODE=real` with empty secrets) match verbatim |
| `C4.4-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`), `C4.1/cases.md` §Unproven (`bootstrap.py:157`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots (note: `C4.1-33b` exercises `bootstrap.py:157`'s `uow_factory()` body on real Postgres). If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.4-03` | `CHG-004#2`, `D-077`, `D-080`, `D-095`, `REQ-MSG-028`, `01-code-architecture.md` (`D-011`, `D-012`) | unit / contract | `build_container` decomposed in `bootstrap.py`; no test files modified; external providers on fakes | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests and `test_c1_2_provider_isolation_unit.py` AST boundary check confirming `"whatsapp"` isolation outside `adapters/providers/whatsapp/` and `bootstrap.py`) |
| `C4.4-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.4`), `D-095`, `baseline.json` | unit | `build_container` decomposed into the 3 approved private helpers | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/bootstrap.py::build_container` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `build_container` is absent from `long_function` (drops `126` → `≤50`, design target `~45`) and stays complexity `≤10`; `bootstrap.py` stays `≤400` lines; none of `_resolve_registry_and_default_channel`, `_build_clients`, or `_build_worker_stack` triggers `long_function` or `complex`; `unused` stays `0` and `test_only` stays `1` (`WebhookChallengeUnsupportedError`) |
| `C4.4-05` | `CHG-004` §Design & §Stays the same, `01-code-architecture.md` (`D-011`, `D-012`), `REQ-MSG-028`, `D-077`, `D-080`, `D-095` | unit | `C4.4` edits applied on top of the `C4.2`–`C4.3` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/bootstrap.py` and `git status --short services/messaging-gateway/src/` | Only `bootstrap.py` changes for `C4.4` (the 5 files from `C4.2`–`C4.3` remain intact, no other `src/` file touched); `build_container` delegates to `_resolve_registry_and_default_channel`, `_build_clients`, and `_build_worker_stack`; no new files or subfolders added; `DEFAULT_CHANNEL` empty→`"whatsapp"` resolution, registry validation, and WhatsApp registration remain strictly inside `bootstrap.py` |
| `C4.4-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-095` | contract | `C4.4` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. `allow_indirect_imports` WhatsApp isolation contract from `D-080`), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md` and `C4.3/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.4` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.4-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.4` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.4-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.4`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.4` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.4`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total per `C4.3/report.md`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-29`, `C4.1-32`, `C4.1-37` golden contract recordings, `test_c1_2_provider_isolation_unit.py`, and `C4.1-33b` golden integration recording for `uow_factory()`) already cover `bootstrap.py::build_container`; after approval, proceed directly to decomposing `bootstrap.py::build_container` and running `C4.4-01`..`C4.4-08`.

---

## Unproven / Deferred Beyond `C4.4`
- `bootstrap.py:157` (`uow_factory()` body) is exercised only during DB requests (covered by `C4.4-02` / `C4.1-33b` when Postgres `:5433` is available; not covered by unit+contract alone).
- Remaining structural hotspots (`adapters/clients/`, `whatsapp/*`, `application/*`, `adapters/db/repositories.py`) are deferred to `C4.5`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md` and `C4.3/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Deferred docs notes from `C4.2/report.md` & `C4.3/report.md` (`README.md` `FAKE_MEDIA_BASE_URL` default `"" -> None`) are bundled for `C4.15`.
- Pre-existing out-of-scope potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope (incl. unused `GatewaySettings.admin_api_key` / `internal_api_key` and ignored `LOG_LEVEL`) are untouched per `D-095`.

---

## Human Checks
None for `C4.4` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
