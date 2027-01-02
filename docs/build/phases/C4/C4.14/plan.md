# Task C4.14 — Plan: Split `adapters/db/repositories.py` (+ `burst_repository.py`, `outbound_repositories.py`)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.14/cases.md` (`C4.14-01`..`C4.14-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.13` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 18 modified `src/` files + 3 new `src/` files across `C4.2`–`C4.13`, including `C4.2`'s deletions inside `adapters/db/repositories.py` and `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of the other 19 `src/` files, and preserve `C4.2`'s deletions inside `adapters/db/repositories.py` and `ports/repositories.py`.
- **New files / dependencies:** 2 approved flat sibling source files (`services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py` and `services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py`, both already listed in `docs/tech/services/messaging-gateway.md` §3a and approved in `D-095`), 0 new subfolders, 0 new test files, 0 new dependencies.
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Create / Change (by layer, per `01-code-architecture.md`)

Only files under `services/messaging-gateway/src/messaging_gateway/adapters/db/` and the 2-line duplicate protocol cleanup in `ports/repositories.py` are touched. Verified against the current working tree via `code_health.py` (`58` files, `7,577` lines, `1` big file, `1` long function, `0` complex/stub/noop/duplicate/unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.14` |
| :--- | :---: | :---: | :---: |
| `adapters/db/repositories.py` (`big_file`) | `904L` | `867L` | `~275L` (`≤400L`) |
| `adapters/db/repositories.py::SqlAlchemyBurstRepository.claim_due_bursts` | `77L` (line `398`) | `77L` (line `387`) | moved to `burst_repository.py`, `~23L` (`≤50L`), CC `2` (`≤10`) |
| `adapters/db/burst_repository.py` (new flat sibling) | — | — | `~345L` (`≤400L`) |
| `adapters/db/outbound_repositories.py` (new flat sibling) | — | — | `~270L` (`≤400L`) |

### Adapters layer (`adapters/db/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py` (new, flat sibling, `~345L`) | Create | Move `SqlAlchemyBurstRepository`, `_to_burst_buffer`, and `_to_burst_item` verbatim from `repositories.py`, and decompose `claim_due_bursts` into `_build_due_bursts_stmt`, `_load_items_by_burst`, and `_apply_burst_claim` (all 6 approved names from `CHG-004/change.md`; zero extra helpers needed). `has_pending_voice_items` stays absent (`C4.2`). |
| `services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py` (new, flat sibling, `~270L`) | Create | Move `SqlAlchemyOutboundMessageRepository`, `SqlAlchemyOutboxRepository`, `_to_outbound_message`, and `_to_outbox_event` verbatim from `repositories.py`. |
| `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py` (`867L` → `~275L`) | Modify (in-place split) | Remove the 3 moved classes and 4 moved mapper helpers; prune now-unused imports (`timedelta`, `and_`, `exists`, `func`, `or_`, `update`, `BurstBufferModel`, `BurstItemModel`, `CallbackOutboxModel`, `OutboundMessageModel`, `BurstBuffer`, `BurstItem`, `OutboundMessage`, `OutboxEvent`, `BurstStatus`, `OutboxStatus`). Keep `SqlAlchemyBlocklistRepository`, `SqlAlchemyAllowlistRepository`, `SqlAlchemySessionStateRepository`, `SqlAlchemyInboundDedupRepository`, `SqlAlchemyNoticeCooldownRepository`, `SqlAlchemyConfigRepository` (without `set_many`, deleted in `C4.2`), and `check_database_ready` (so `bootstrap.py:26` stays untouched). No re-export shims (see caller check in §2). |
| `services/messaging-gateway/src/messaging_gateway/adapters/db/uow.py` (import wiring only) | Modify | Update imports (lines 9–19) to import `SqlAlchemyBurstRepository` from `messaging_gateway.adapters.db.burst_repository`, and `SqlAlchemyOutboundMessageRepository` and `SqlAlchemyOutboxRepository` from `messaging_gateway.adapters.db.outbound_repositories`; keep the remaining 6 imports from `messaging_gateway.adapters.db.repositories`. Zero other edits in `uow.py`. |

### Ports layer (`ports/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/ports/repositories.py` (conditional cleanup from `C4.2/report.md`) | Modify | Remove the redundant duplicate `outbox` property on `WorkerGatewayUnitOfWork` (lines 227–228: `@property` + `def outbox(self) -> OutboxRepository: ...`). Confirmed clean duplicate: `WorkerGatewayUnitOfWork` inherits from `GatewayUnitOfWork`, which already declares the identical `@property def outbox(self) -> OutboxRepository: ...` at lines 206–207 with the exact same name and return type (while `bursts` legitimately narrows `BurstRepository` → `WorkerBurstRepository`). Keep `C4.2`'s deletions untouched. If `uv run mypy services/messaging-gateway/src` unexpectedly objects, revert those 2 lines and report. |

### Exact Module & Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures file length as `text.count("\n")` (`≤400L`), function length as `end_lineno - lineno + 1` (AST span, `≤50L`), and cyclomatic complexity via `ruff --select C901` (`≤10`). Every function below fits well under `50L` and `CC ≤ 5` after `ruff format` (88-char lines, `quote-style = "preserve"`).

#### `adapters/db/burst_repository.py` (new flat sibling, `~345L`)
Imports: `from __future__ import annotations`, `datetime.{UTC, datetime, timedelta}`, `typing.{Any, cast}`, `sqlalchemy.{CursorResult, Select, and_, delete, exists, func, or_, select, update}`, `sqlalchemy.ext.asyncio.AsyncSession`, `messaging_gateway.adapters.db.models.{BurstBufferModel, BurstItemModel}`, `messaging_gateway.domain.entities.{BurstBuffer, BurstItem}`, `messaging_gateway.domain.state_machine.BurstStatus`.

1. **`SqlAlchemyBurstRepository`** (methods moved verbatim except `claim_due_bursts` decomposed):
   - `__init__`, `acquire_user_lock` (`pg_advisory_xact_lock(hashtext(channel || ':' || channel_user_id))`), `get_collecting_for_user`, `create_buffer`, `update_buffer` (preserves silent upsert `if model is None: return await self.create_buffer(buffer)` — `CHG-004` Out-of-scope #6), `add_item`, `claim_pending_voice_items` (`FOR UPDATE SKIP LOCKED`), `update_item_media_fetch`, `get_buffer_with_items`, `claim_stuck_transcribing_bursts` (`FOR UPDATE SKIP LOCKED`), `update_item_transcript`, `prune_older_than`.
   - **`claim_due_bursts(self, *, now: datetime, stt_lease_until: datetime, stuck_timeout_sec: int, limit: int) -> list[tuple[BurstBuffer, list[BurstItem]]]`** (`~23L`, CC `2`):
     1. `stmt = _build_due_bursts_stmt(now=now, stuck_timeout_sec=stuck_timeout_sec, limit=limit)`
     2. `rows = (await self._session.execute(stmt)).scalars().all()`
     3. `items_by_burst = await _load_items_by_burst(self._session, [row.burst_id for row in rows])`
     4. Loop over `rows`: look up `items = items_by_burst.get(row.burst_id, [])`, call `_apply_burst_claim(row, items, now=now, stt_lease_until=stt_lease_until)`, append `(_to_burst_buffer(row), items)`.
     5. `await self._session.flush()` and return `results`.
2. **`_build_due_bursts_stmt(*, now: datetime, stuck_timeout_sec: int, limit: int) -> Select[tuple[BurstBufferModel]]`** (`~33L`, CC `1`):
   - Exact SQL from current lines 394–426: `no_pending_items` (`~exists` with `media_fetch_status == "pending"`), `collecting_due` (`status == COLLECTING`, `run_at <= now`, `locked_until IS NULL OR <= now`, `no_pending_items`), `stale_cutoff = now - timedelta(seconds=stuck_timeout_sec)`, `stale_transcribing` (`status == TRANSCRIBING`, `locked_until IS NOT NULL`, `locked_until <= now`, `stt_started_at IS NOT NULL`, `stt_started_at > stale_cutoff`), `order_by(run_at.asc()).limit(limit).with_for_update(skip_locked=True)`.
3. **`_load_items_by_burst(session: AsyncSession, burst_ids: list[str]) -> dict[str, list[BurstItem]]`** (`~18L`, CC `3`):
   - Returns `{}` immediately when `not burst_ids`.
   - Executes exact `select(BurstItemModel).where(BurstItemModel.burst_id.in_(burst_ids)).order_by(BurstItemModel.burst_id.asc(), BurstItemModel.item_index.asc())` and groups mapped `_to_burst_item(item_row)` lists by `item_row.burst_id`.
4. **`_apply_burst_claim(row: BurstBufferModel, items: list[BurstItem], *, now: datetime, stt_lease_until: datetime) -> None`** (`~18L`, CC `5`):
   - Exact branching from current lines 446–460:
     - `has_failed_fetch = any(it.media_fetch_status == "failed" for it in items)`
     - `COLLECTING` and `not has_failed_fetch`: if `row.voice_count > 0`, set `status = TRANSCRIBING` and `stt_started_at = now`; set `locked_until = stt_lease_until` and `updated_at = now`.
     - `COLLECTING` and `has_failed_fetch`: set `status = FAILED`, `failure_reason = "voice_store_error"`, `locked_until = stt_lease_until` (preserved verbatim — `CHG-004` Out-of-scope #5), `updated_at = now`.
     - `TRANSCRIBING`: set `locked_until = stt_lease_until` and `updated_at = now`.
5. **`_to_burst_buffer`** (`~19L`, CC `1`) and **`_to_burst_item`** (`~17L`, CC `1`): moved verbatim from `repositories.py`.

#### `adapters/db/outbound_repositories.py` (new flat sibling, `~270L`)
Imports: `from __future__ import annotations`, `datetime.{UTC, datetime}`, `typing.{Any, cast}`, `sqlalchemy.{CursorResult, delete, func, or_, select, update}`, `sqlalchemy.dialects.postgresql.insert as pg_insert`, `sqlalchemy.ext.asyncio.AsyncSession`, `messaging_gateway.adapters.db.models.{CallbackOutboxModel, OutboundMessageModel}`, `messaging_gateway.domain.entities.{OutboundMessage, OutboxEvent}`, `messaging_gateway.domain.state_machine.OutboxStatus`.

1. **`SqlAlchemyOutboundMessageRepository`** (`~103L`, moved verbatim): `__init__`, `try_reserve_pending` (`ON CONFLICT (idempotency_key) DO NOTHING`), `get_by_idempotency_key`, `update_outcome`, `get_by_provider_message_id`, `update_delivery_status`, `prune_older_than`.
2. **`SqlAlchemyOutboxRepository`** (`~109L`, moved verbatim): `__init__`, `enqueue`, `claim_due` (`FOR UPDATE SKIP LOCKED`), `mark_delivered`, `mark_retry`, `mark_dead_letter`, `count_by_status`, `prune_older_than`.
3. **`_to_outbound_message`** (`~18L`, CC `1`) and **`_to_outbox_event`** (`~14L`, CC `1`): moved verbatim.

#### `adapters/db/repositories.py` (`867L` → `~275L`)
Retains verbatim: `SqlAlchemyBlocklistRepository` (`~48L`), `SqlAlchemyAllowlistRepository` (`~65L`), `SqlAlchemySessionStateRepository` (`~57L`), `SqlAlchemyInboundDedupRepository` (`~21L`), `SqlAlchemyNoticeCooldownRepository` (`~35L`), `SqlAlchemyConfigRepository` (`~9L`), and `check_database_ready` (`~4L`).

### Unchanged layers & files
- `api/`, `application/`, `domain/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`, `adapters/db/models.py`, `adapters/clients/`, `adapters/providers/`.
- All 19 other `src/` files modified/added by `C4.2`–`C4.13`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).
- `docs/tech/services/messaging-gateway.md` §3a (already lists `burst_repository.py` and `outbound_repositories.py`).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`adapters/db/models.py`, `alembic/versions/`):** None touched (`CHG-004#3`).
- **Concurrency & SQL invariants (`messaging-gateway.md` §4, §6, §7, `D-011`, `D-013`, `D-015`, `D-024`, `D-025`, `D-077`, `D-095`):**
  - `burst_repository.py`: `pg_advisory_xact_lock(hashtext(channel || ':' || channel_user_id))`, ordered `burst_items` by `item_index`, `FOR UPDATE SKIP LOCKED` on pending voice fetches / `claim_due_bursts` / stuck-voice sweep, `NOT EXISTS (... media_fetch_status = 'pending')`, failed-fetch burst rejection (`failure_reason = 'voice_store_error'`), `collecting -> transcribing` lease, stale `transcribing` re-claim, out-of-scope #5 (setting `locked_until` on failed fetch) and #6 (silent upsert in `update_buffer`) preserved verbatim.
  - `outbound_repositories.py`: reserve-first `ON CONFLICT (idempotency_key) DO NOTHING`, `(channel, provider_message_id)` lookup, `FOR UPDATE SKIP LOCKED` on `callback_outbox`, verbatim `payload_json`.
  - `repositories.py`: blocklist, allowlist, session state, inbound dedup (`ON CONFLICT DO NOTHING`), notice cooldowns, config `get_all`, `check_database_ready`, retention pruning (`7d` dedup, `30d` completed/failed bursts & delivered/dead_letter outbox, `90d` outbound messages).
  - `has_pending_voice_items` and `set_many` stay absent (`C4.2`).
  - Zero `"whatsapp"` literals or imports, zero `api/`/`application/`/`worker/`/`fastapi`/`httpx` imports (`import-linter`, `test_c1_2_provider_isolation_unit.py`), zero raw message text / temp URL / media byte / secret logging.
- **Callers verified via `git grep`:**
  - `adapters/db/uow.py:9-19`: sole importer of `SqlAlchemyBurstRepository`, `SqlAlchemyOutboundMessageRepository`, `SqlAlchemyOutboxRepository`, and the other 6 repository classes.
  - `bootstrap.py:26`: imports `check_database_ready` only (stays in `repositories.py`).
  - Zero tests import `adapters.db.repositories` directly (integration tests import `SqlAlchemyGatewayUnitOfWork` from `adapters.db.uow`).
  - Therefore updating imports directly in `adapters/db/uow.py` keeps the module graph explicit with zero re-export shim in `repositories.py` (matching `C4.11`–`C4.13` conventions).

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.14/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Create `services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py` with `SqlAlchemyBurstRepository`, `_build_due_bursts_stmt`, `_load_items_by_burst`, `_apply_burst_claim`, `_to_burst_buffer`, and `_to_burst_item`.
   - Create `services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py` with `SqlAlchemyOutboundMessageRepository`, `SqlAlchemyOutboxRepository`, `_to_outbound_message`, and `_to_outbox_event`.
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py` to drop moved classes/helpers and unused imports.
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/db/uow.py` to import the 3 moved classes from their new flat sibling modules.
   - Edit `services/messaging-gateway/src/messaging_gateway/ports/repositories.py` to remove the exact duplicate `outbox` property on `WorkerGatewayUnitOfWork` (lines 227–228); if `mypy --strict` objects, revert those 2 lines and report.
3. **Verification (`test-runner`, covering `C4.14-01`..`C4.14-08`):**
   - `C4.14-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed`).
   - `C4.14-02`: **REQUIRED Postgres `:5433`:** `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset; expect `2 passed`; if Postgres is unavailable, report honestly as unrunnable — never as passed).
   - `C4.14-03`: **REQUIRED Postgres `:5433`:** `uv run pytest services/messaging-gateway/tests/integration -q` with `GATEWAY_WHATSAPP__MODE=fake` and no real providers (all 5 integration test files, 21 tests; note `C4.1/report.md` pre-existing env flags: `test_4_2_fix1_integration.py` has 2 tests hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, and `test_4_2_20_daily_pruning_worker_idempotent` needs `GATEWAY_WHATSAPP__MODE=fake`; report any stopped-DB or env-blocked test honestly as unrunnable/env-blocked — never as passed).
   - `C4.14-04`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, incl. `test_c1_2_provider_isolation_unit.py` AST check on the 2 new files).
   - `C4.14-05`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py --require services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py --require services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py` (expect exit `0`, `PASSED`; `source files: 58 -> 60`; `big_file: 1 -> 0` vs baseline `2`; `long_function: 1 -> 0` vs baseline `20`; `complex: 0`; `unused: 0`; `duplicate: 0`; `noop: 0`; `stub_class: 0`; `test_only: 1`).
   - `C4.14-06`: Inspect `git diff` on `adapters/db/repositories.py`, `adapters/db/uow.py`, and `ports/repositories.py`, new `burst_repository.py` and `outbound_repositories.py`, and `git status --short services/messaging-gateway/src/` (confirm only these 5 files change for `C4.14`, flat inside `adapters/db/`, `adapters/db/models.py` untouched, prior `C4.2`–`C4.13` edits intact, SQL/lock/idempotency/out-of-scope #5/#6 invariants preserved, zero `"whatsapp"` literals/imports, zero forbidden layer imports, zero sensitive logging).
   - `C4.14-07`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/ services/messaging-gateway/src/messaging_gateway/adapters/db/models.py`.
   - `C4.14-08`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and check `git status --short services/messaging-gateway/tests/`.

---

## 4. Questions

None. Every detail of the split (`repositories.py`, `burst_repository.py`, `outbound_repositories.py`, exact helper names from `CHG-004/change.md`), direct import wiring in `adapters/db/uow.py` (sole caller, zero re-export shim), removal of the confirmed exact duplicate `outbox` property on `WorkerGatewayUnitOfWork` (`ports/repositories.py:227-228`), zero-test-unlock scope, mandatory Postgres `:5433` verification, and strictly behaviour-preserving constraints (keeping out-of-scope #5/#6 intact) is settled by `CHG-004/change.md`, `D-095`, `docs/tech/services/messaging-gateway.md` §3a, `C4.2/report.md`, and `C4.14/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope items #5 or #6** (`CHG-004/change.md` §Out of scope): double-write of `locked_until` on failed voice fetch claim inside `_apply_burst_claim` and silent upsert fallback to `create_buffer` inside `SqlAlchemyBurstRepository.update_buffer` both stay verbatim per `D-095`.
- **No re-export shim in `adapters/db/repositories.py`** (`adapters/db/uow.py` is the sole importer across the entire repo).
- **No new behaviour tests and no new subfolders.**
- **No edits to `adapters/db/models.py`, `bootstrap.py`, or any of the other 19 `src/` files modified/added by `C4.2`–`C4.13`.**
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` files carried forward to `C4.15`).
- **No edits to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md` (already lists both new files), `README.md`, or `.codebase-kb/`.**
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
