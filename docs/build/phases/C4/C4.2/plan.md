# Task C4.2 — Plan: Delete Approved Unused Code in `messaging-gateway` (Groups A & B)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.2/cases.md` (`C4.2-01`..`C4.2-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1` is `awaiting_commit` with 24 locked golden files (21 contract + 3 integration). All 24 stay locked and untouched.
- **New files / dependencies:** None (0 new source files, 0 new test files, 0 new dependencies).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

All edits are inside `services/messaging-gateway/`. Exact line numbers verified against current workspace files before planning.

### `domain/` (pure domain — Group B)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/domain/state_machine.py` | Delete dead helper + lookup table | Remove `_BURST_TRANSITIONS` (`31-43`) and `can_transition_burst` (`52-54`); keep `BurstStatus`, `DeliveryStatus`, `OutboxStatus`, `_DELIVERY_RANK`, `should_advance_delivery_status` and all imports (`StrEnum` still used). Normalize blank lines for `ruff format`. |
| `services/messaging-gateway/src/messaging_gateway/domain/rules.py` | Remove alias shim & inline 3 internal calls | Remove `_format_utc_iso = format_utc_iso` (`248`). Replace `_format_utc_iso(...)` with `format_utc_iso(...)` at `260` (`occurred_iso`), `274` (`"arrived_at"`), and `338` (`updated_iso`). Leave all other code untouched. |

### `ports/` (repository protocols — Group A)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/ports/repositories.py` | Delete 2 unused protocol methods | Remove `WorkerBurstRepository.has_pending_voice_items` (`81`) and `ConfigRepository.set_many` (`192-194`). All imports and remaining protocol methods (including `OutboxEventLike`, `claim_due_bursts`, `get_all`) stay intact. |

### `adapters/` (concrete SQLAlchemy & HTTP client adapters — Groups A & B)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py` | Delete 2 unused SQL repo methods | Remove `SqlAlchemyBurstRepository.has_pending_voice_items` (`387-396`) and `SqlAlchemyConfigRepository.set_many` (`797-821`). All imports remain used (`UTC` is used at `62, 124, 188, 270, 305, 539, 644`; `pg_insert` is used at `775` and elsewhere; `select`, `BurstItemModel`, `ServiceConfigModel`, `datetime` remain used). |
| `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py` | Delete unreachable trailing `return` while keeping `mypy --strict` green | Inside `HttpMediaStorageClient.download_temp_bytes`, delete the unreachable trailing `return MediaDownloadResult(...)` (`187-191`) and its preceding blank line. **Type-checker note:** `mypy --strict` rejects `for attempt in range(2):` without a trailing return (`error: Missing return statement [return]`). Replace `for attempt in range(2):` (`150`) with `attempt = 0` + `while True:` and set `attempt = 1` before each of the two `continue` statements (`155`, `172`). Verified read-only: passes `mypy --strict` and `ruff` (`E,F,I,UP,B,SIM,RUF,C901`), keeps mccabe complexity at `7` (unchanged), preserves exact 2-attempt control flow and `finally: await client.aclose()`, and shrinks `download_temp_bytes` from `57` to `~54` lines (does not worsen `baseline.json`; full decomposition to `≤50` lines stays in `C4.5`). Keep `last_error = "download_failed"` (`148`) as-is for minimal diff. |

### `tests/unit/` (3 approved locked files — protocol parity only, per `D-095`)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py` | Unlock → remove 1 dead fake method → re-lock | Remove `_FakeConfigRepo.set_many` (`261-266`). Keep all other methods, tests, and assertions intact. |
| `services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py` | Unlock → remove 2 dead fake methods → re-lock | Remove `_FakeBurstRepo.has_pending_voice_items` (`385-389`) and `_FakeConfigRepo.set_many` (`643-648`). Keep all other methods, tests, and assertions intact. |
| `services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py` | Unlock → remove 1 dead fake method → re-lock | Remove `_FakeConfigRepo.set_many` (`385-389`). Keep all other methods, tests, and assertions intact. |

*(Naming note: `CHG-004/change.md` refers to these fake classes as `FakeConfigRepository` and `FakeBurstRepository`; the actual class names in the test files are `_FakeConfigRepo` and `_FakeBurstRepo`.)*

### Unchanged layers
- `api/`, `application/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`, `adapters/providers/`, `adapters/db/models.py`, `adapters/db/uow.py`, `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/voice_speech_client.py` — no edits in `C4.2`.

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Provider isolation (`D-077`, `REQ-MSG-028`):** None of the 5 edited source files introduce any `"whatsapp"` literal or provider import; `test_c1_2_provider_isolation_unit.py` and `import-linter` contracts stay satisfied.
- **Cross-repo grep confirmation:** `git grep` across non-`docs/` files confirmed zero callers of `has_pending_voice_items`, `set_many`, `can_transition_burst`, `_BURST_TRANSITIONS`, or `_format_utc_iso` outside the 5 source files and 3 unit test files above (`.codebase-kb/` has stale prose references; excluded from `C4.2` scope below).

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`, per `C4.2/cases.md`):**
   - Do **not** add new test files or new behaviour tests.
   - Run `python3 .agents/scripts/tests_lock.py unlock` on only the 3 approved unit test files above (never unlock any of the 24 `C4.1` golden files or `test_4_2_outbound_receipts_pruning_integration.py`).
   - Delete only the 4 dead fake methods listed in §1.
   - Re-lock those 3 files with `python3 .agents/scripts/tests_lock.py lock <3 files>`.
   - *(Note: `mypy --strict` may transiently report missing protocol methods on those fakes until step 2 deletes `has_pending_voice_items` and `set_many` from `ports/repositories.py`; `pytest` is unaffected because nothing calls them.)*
2. **Source deletions (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Apply Group B edits:
     1. `domain/state_machine.py` (delete `_BURST_TRANSITIONS` and `can_transition_burst`).
     2. `domain/rules.py` (delete `_format_utc_iso` alias; replace 3 call sites with `format_utc_iso`).
     3. `adapters/clients/media_storage_client.py` (delete trailing `return` `187-191`; convert `for attempt in range(2):` to `attempt = 0` + `while True:` with `attempt = 1` before both `continue` statements).
   - Apply Group A edits:
     4. `ports/repositories.py` (delete `WorkerBurstRepository.has_pending_voice_items` and `ConfigRepository.set_many`).
     5. `adapters/db/repositories.py` (delete `SqlAlchemyBurstRepository.has_pending_voice_items` and `SqlAlchemyConfigRepository.set_many`).
3. **Verification (`test-runner`):**
   - `C4.2-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (19 passed, `RECORD_GOLDEN` unset).
   - `C4.2-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (isolated Postgres `:5433`, `GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset; if Postgres `:5433` is unavailable, report honestly as unrunnable — never as passed).
   - `C4.2-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (baseline: 118 passed including golden + `test_c1_2_provider_isolation_unit.py`).
   - `C4.2-04` *(optional in `C4.2`; mandatory in `C4.14`/`C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if available; report any stopped-DB or pre-existing env-mismatch tests from `C4.1/report.md` honestly.
   - `C4.2-05`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/ports/repositories.py --require services/messaging-gateway/src/messaging_gateway/domain/state_machine.py` — expect exit `0`, `PASSED`, no worsening vs baseline, `unused` drops `5 -> 0` (verify explicitly in output since `--require` excludes `unused`), `test_only` remains `1` (`WebhookChallengeUnsupportedError`).
   - `C4.2-06`: `git grep -n -E 'has_pending_voice_items|\bset_many\b|can_transition_burst|_BURST_TRANSITIONS|_format_utc_iso' services/messaging-gateway/` returns zero matches; verify `domain/rules.py` calls `format_utc_iso` directly and `media_storage_client.py` has no unreachable trailing `return`.
   - `C4.2-07`: Confirm `WebhookChallengeUnsupportedError` and `DispatchOutboxUseCase.execute()` remain intact; run `make lint` (`ruff check`, `ruff format --check`, `mypy --strict`, `import-linter`); confirm `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` is empty.
   - `C4.2-08`: Confirm `git diff` on the 3 unit test files removes only the 4 approved dead fake methods; confirm all 24 `C4.1` golden files and all other locked tests are untouched; run `python3 .agents/scripts/tests_lock.py check` (exit `0`).

---

## 4. Questions

None. Every deletion, kept symbol, and locked-test unlock is settled by `D-095` and `CHG-004/change.md`. The `attempt = 0` + `while True:` adjustment in `media_storage_client.py` is a strictly local, behaviour-preserving consequence of removing the unreachable trailing return under `mypy --strict` (`D-012`), called out explicitly in §1 for review transparency.

---

## 5. Deliberately Not Being Done

- **No edits to any of the 24 `C4.1` locked golden test/snapshot files** (or `test_4_2_outbound_receipts_pruning_integration.py`).
- **No deletion of `DispatchOutboxUseCase.execute()` or `WebhookChallengeUnsupportedError`** (kept per `D-095`).
- **No structural decompositions or file splits** (`validate_config_patch` → `C4.3`, `bootstrap.py` → `C4.4`, `media_storage_client.py` `store_media_from_url`/`download_temp_bytes` → `C4.5`, `repositories.py` split & `claim_due_bursts` → `C4.14`, etc.).
- **No edits to `docs/tech/services/messaging-gateway.md`** (no new files are added in `C4.2`; §3a lists files only and does not mention any deleted symbol).
- **No edits to `libs/shared/`** (`upsert_many` stays intact) or any other service.
- **No edits to `.codebase-kb/`** (outside `services/messaging-gateway/` task scope; stale KB notes for removed symbols can be refreshed separately via `codebase-kb`).
- **No bug fixes from `CHG-004/change.md` §Out of scope** (strictly behaviour-preserving per `D-095`).
- **No git commits, pushes, or resets.**
