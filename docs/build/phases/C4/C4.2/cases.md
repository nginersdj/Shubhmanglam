# Task C4.2 — Cases: Delete Approved Unused Code in `messaging-gateway` (Groups A & B)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/` (source deletions in Groups A & B + removing 4 dead fake methods across 3 approved locked unit test files only). Zero changes to `docs/tech/contracts/` or `services/messaging-gateway/alembic/versions/`.
- **Dependency status note:** `C4.1` is currently `awaiting_commit` with **24 locked golden test/snapshot files** (21 contract + 3 integration). All 24 remain locked and untouched during `C4.2`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify golden recordings match, existing tests pass, the task's `code_health.py --require` targets pass, and only the approved locked unit test fakes are unlocked.

---

## Approved Deletion Scope (from `CHG-004/change.md` & `D-095`)

*Baseline file/line references are from `docs/build/changes/CHG-004/change.md` and `docs/build/changes/CHG-004/baseline.json`; the builder verifies exact lines before editing.*

### Group A: Unused repository protocol & SQL methods
1. `services/messaging-gateway/src/messaging_gateway/ports/repositories.py:81` — `WorkerBurstRepository.has_pending_voice_items`
   & `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py:387-396` — `SqlAlchemyBurstRepository.has_pending_voice_items`
2. `services/messaging-gateway/src/messaging_gateway/ports/repositories.py:192-194` — `ConfigRepository.set_many`
   & `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py:797-821` — `SqlAlchemyConfigRepository.set_many`

### Group B: Dead domain helper, alias shim, and unreachable return
3. `services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:52-54` — `can_transition_burst`
   & `services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:31-43` — `_BURST_TRANSITIONS`
4. `services/messaging-gateway/src/messaging_gateway/domain/rules.py:248` — `_format_utc_iso` alias shim (replace its 3 internal calls at baseline lines `260, 274, 338` with `format_utc_iso` directly)
5. `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py:187-191` — unreachable trailing `return` inside `download_temp_bytes`

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.2-01` | `CHG-004#1`, `D-095`, `C4.1` locked golden contract suite | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; external providers on fakes/`MockTransport` | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots |
| `C4.2-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests (`C4.1-33` prune records & `C4.1-33b` DB round-trip exercising `SqlAlchemyBurstRepository`, `SqlAlchemyConfigRepository`, and `DispatchOutboxUseCase.execute()`) pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable, report honestly as unrunnable — never as passed |
| `C4.2-03` | `CHG-004#2`, `D-077`, `D-095`, `REQ-MSG-028` | unit / contract | Groups A & B deleted; the 3 approved unit test files updated (dead fake methods removed only, all tests and assertions intact); external providers on fakes | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All unit and contract tests pass (baseline: 118 passed across unit + contract including the 19 golden tests and `test_c1_2_provider_isolation_unit.py` AST boundary check) |
| `C4.2-04` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.2`; `card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |
| `C4.2-05` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.2`), `D-095`, `baseline.json` | unit | Groups A & B deleted from `services/messaging-gateway/src/` | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/ports/repositories.py --require services/messaging-gateway/src/messaging_gateway/domain/state_machine.py` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `Names nothing refers to` (`unused`) drops `5 -> 0` (checked explicitly in output because `code_health.py`'s `--require` checks `big_file`, `long_function`, `complex`, `stub_class`, `noop`, `duplicate` only); `test_only` remains `1` (`WebhookChallengeUnsupportedError`) |
| `C4.2-06` | `CHG-004` §Deletions (Groups A & B), `D-095` | unit | Groups A & B deleted and 3 unit test fakes updated | Run `git grep` for `has_pending_voice_items`, `set_many`, `can_transition_burst`, `_BURST_TRANSITIONS`, and `_format_utc_iso` under `services/messaging-gateway/`; inspect `domain/rules.py` and `adapters/clients/media_storage_client.py` diff | Zero matches for all 5 deleted symbols in `services/messaging-gateway/` (leaving `libs/shared`'s `upsert_many` and other services untouched); `domain/rules.py` calls `format_utc_iso` directly at the 3 former alias call sites; unreachable trailing `return` in `media_storage_client.py` (baseline lines `187-191`) is removed |
| `C4.2-07` | `CHG-004` §Stays the same, `CHG-004#2`, `CHG-004#3`, `REQ-MSG-028`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `D-095` | contract | Groups A & B deleted; no contract/migration edits | Check `WebhookChallengeUnsupportedError` and `DispatchOutboxUseCase.execute()` still exist (anchored by `C4.1-04` and `C4.1-23`/`C4.1-33b`); run `make lint` (`ruff check`, `ruff format --check`, `mypy --strict`, `import-linter`); run `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | Both kept symbols remain intact; `make lint` exits `0` (including provider-isolation `import-linter` contract); `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/` |
| `C4.2-08` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Only the 3 approved unit test files unlocked, trimmed of the 4 dead fake methods, and re-locked | Inspect `git diff` on the 3 unit test files and run `python3 .agents/scripts/tests_lock.py check` | Diff on the 3 unit test files removes only the 4 approved dead fake methods (0 test functions removed, 0 assertions changed/weakened); all 24 `C4.1` golden files and all other locked tests remain untouched; `tests_lock.py check` exits `0` (`OK: ... locked test file(s) unchanged`) |

---

## Locked Tests to Unlock (exact list approved in `CHG-004/change.md` & `D-095`)

| File | Baseline line(s) | Old check → New check | Requirement |
| :--- | :--- | :--- | :--- |
| `services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py` | 261 | Remove dead `FakeConfigRepository.set_many(...)` (keep all other fake methods, tests, and assertions intact) | Inbound gating / config protocol parity |
| `services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py` | 385, 643 | Remove dead `FakeBurstRepository.has_pending_voice_items(...)` and `FakeConfigRepository.set_many(...)` (keep all other fake methods, tests, and assertions intact) | Burst / STT / config protocol parity |
| `services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py` | 385 | Remove dead `FakeConfigRepository.set_many(...)` (keep all other fake methods, tests, and assertions intact) | Outbound / reachability config protocol parity |

### Explicitly NOT unlocked in `C4.2`
- All **24 locked golden files** from `C4.1`:
  - `services/messaging-gateway/tests/contract/_golden_helpers.py`
  - `services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py`
  - `services/messaging-gateway/tests/contract/golden/*.json` (19 files)
  - `services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py`
  - `services/messaging-gateway/tests/integration/golden/c4_1_33_prune_records.json`
  - `services/messaging-gateway/tests/integration/golden/c4_1_33b_db_round_trip.json`
- `services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py` (line 940 `dispatch_outbox.execute()` stays because the `.execute()` alias is kept per `D-095`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** add new test files or new behaviour tests.
- Unlock only the 3 unit test files above, remove only the 4 approved dead fake methods, and re-lock those 3 files with `python3 .agents/scripts/tests_lock.py lock <files>`.
- **Ordering note:** If `mypy --strict` checks those fake classes against `ports/repositories.py` protocols during `tests_written` (before `builder` removes `has_pending_voice_items` and `set_many` from `ports/repositories.py`), `mypy` may report missing protocol methods transiently until `builder` applies Group A deletions in `testing`. `pytest` itself is unaffected because nothing calls those methods.

---

## Unproven / Deferred Beyond `C4.2`
- Structural hotspots (`adapters/db/repositories.py` `big_file` & `claim_due_bursts`, `domain/rules.py::validate_config_patch`, `adapters/clients/media_storage_client.py` long functions, and all other items in `baseline.json`) are intentionally left for `C4.3`–`C4.14`.
- Pre-existing out-of-scope potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope are untouched per `D-095`.
- Full Postgres integration verification across all 19 integration tests (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.

---

## Human Checks
None for `C4.2` (pure dead-code deletion with zero observable behaviour change; human checks run at `C4.15`).
