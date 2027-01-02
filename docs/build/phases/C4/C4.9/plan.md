# Task C4.9 — Plan: Decompose `application/dispatch_outbox_use_case.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.9/cases.md` (`C4.9-01`..`C4.9-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.8` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 13 unique `src/` files modified across `C4.2`–`C4.8`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 13 modified `src/` files.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies; only stdlib `typing.Any` plus existing local types `BrainDeliveryResult` and `OutboxEventLike`).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only 1 existing application module under `services/messaging-gateway/src/messaging_gateway/application/` changes. Verified against the current working tree (`code_health.py`: `55` files, `7262` lines, `2` big files, `10` long functions, `4` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.9` |
| :--- | :---: | :---: | :---: |
| `application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once` | `98L` (line `42`), CC `≤10` | `98L` (line `42`), CC `≤10` | `~23L`, CC `2` |

### Application layer (`application/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` (`139L`) | In-place flat decomposition of `DispatchOutboxUseCase.execute_once` into 2 approved private methods on `DispatchOutboxUseCase` | Add `from typing import Any`, extend `from messaging_gateway.ports.clients import BrainDeliveryResult, ConversationBrainClient`, and extend `from messaging_gateway.ports.repositories import OutboxEventLike, WorkerGatewayUnitOfWork`. Keep `_OUTBOX_LEASE_SEC`, `__init__`, and `execute()` alias untouched. Extract `_settle_event` and `_record_delivery_outcome` as flat private async methods on `DispatchOutboxUseCase`. Projected file length: `~170L` (well under `400L`). |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures function length as `end_lineno - lineno + 1` (AST span, ≤50 lines) and cyclomatic complexity via McCabe (`ruff --select C901`, ≤10). Putting the entire log + alert block (50 lines verbatim) inside `_settle_event` alongside `_record_delivery_outcome(...)` would exceed `50L` (`~65L`). Sharing the 4 common log/context fields via `log_fields: dict[str, Any]` and keeping `bind_log_context(...)` + `deliver_signal(...)` inside `execute_once` keeps **every** function comfortably under `50L` with **only** the 2 approved helpers (`_settle_event`, `_record_delivery_outcome`) and zero extra helpers.

1. **`DispatchOutboxUseCase.execute_once(self, *, batch_size: int = 10) -> int`** (`23L`, CC `2`):
   - Computes `now = self._clock()` and `lease_until = now + timedelta(seconds=_OUTBOX_LEASE_SEC)`.
   - Opens `async with self._uow_factory() as uow:`, calls `await uow.outbox.claim_due(now=now, lease_until=lease_until, limit=batch_size)`, and commits.
   - For each `event` in `claimed`:
     - Calls `bind_log_context(trace_id=event.trace_id, turn_id=event.turn_id)` verbatim (unentered, matching current behaviour — see §5).
     - Calls `result = await self._brain_client.deliver_signal(target_path=event.target_path, payload_json=event.payload_json, event_id=event.event_id, trace_id=event.trace_id, turn_id=event.turn_id)`.
     - Calls `await self._settle_event(event, result)`.
   - Returns `len(claimed)`.

2. **`DispatchOutboxUseCase._record_delivery_outcome(self, event: OutboxEventLike, result: BrainDeliveryResult) -> tuple[bool, int, str]`** (`30L`, CC `3`):
   - Computes `dead_lettered = False`, `error_msg = result.error_message or f"http_{result.status_code}"`, `next_attempts = event.attempts + 1`, and `after_now = self._clock()` (exact same order: after `deliver_signal`, before the persistence transaction).
   - Opens `async with self._uow_factory() as uow:`:
     - `if result.ok:` → `await uow.outbox.mark_delivered(event.event_id)`
     - `elif result.permanent_error or next_attempts >= self._max_attempts:` → `await uow.outbox.mark_dead_letter(event.event_id, attempts=next_attempts, last_error=error_msg)` and `dead_lettered = True`
     - `else:` → `backoff = compute_outbox_backoff_sec(next_attempts)` and `await uow.outbox.mark_retry(event.event_id, attempts=next_attempts, run_at=after_now + timedelta(seconds=backoff), last_error=error_msg)`
     - Calls `await uow.commit()`.
   - Returns `dead_lettered, next_attempts, error_msg`.

3. **`DispatchOutboxUseCase._settle_event(self, event: OutboxEventLike, result: BrainDeliveryResult) -> None`** (`44L`, CC `4`):
   - Calls `dead_lettered, next_attempts, error_msg = await self._record_delivery_outcome(event, result)`.
   - Defines `log_fields: dict[str, Any]` preserving the exact original structured-log field order (`"trace_id"`, `"turn_id"`, `"event_id"`, `"event_type"`).
   - `if result.ok:` → `logger.info("outbox_delivered", **log_fields, status="delivered")`.
   - `elif dead_lettered:` → `logger.error("outbox_dead_letter", **log_fields, attempts=next_attempts, error=error_msg, status="dead_letter")`; then if `self._alert_sink is not None`, awaits `self._alert_sink.emit(AlertPayload(service="messaging-gateway", severity="critical", category="brain_callback_dead_letter", message=f"Callback outbox dead-lettered for {event.event_type}: {error_msg}", context={**log_fields, "attempts": next_attempts}))` — **unguarded** (no `try/except`, per `CHG-004` §Out of scope #4 and `D-095`).
     - *Note on `AlertPayload.context`:* contains the exact same 5 keys and values (`event_id`, `event_type`, `trace_id`, `turn_id`, `attempts`); `c4_1_22_23_outbox_dispatch.json` serializes keys sorted.
     - *Note on `structlog` typing:* `shared.logging.get_logger` returns `structlog.typing.FilteringBoundLogger`, whose `info`/`error`/`warning` methods accept `**kw: Any`, so `**log_fields` with `dict[str, Any]` is `mypy --strict` clean and preserves `JSONRenderer` insertion order (`sort_keys=False`).
   - `else:` → `logger.warning("outbox_retry_scheduled", **log_fields, attempts=next_attempts, error=error_msg, status="pending")`.

### Unchanged layers & files
- `api/`, `domain/`, `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All other files in `application/` (including `fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py`, deferred to `C4.10`–`C4.13`).
- All 13 `src/` files modified by `C4.2`–`C4.8`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & layer contracts (`00-baseline.md` §4/§6/§7, `01-code-architecture.md` §3, `02-orchestration.md` §4/§6, `messaging-gateway.md` §3a/§3b/§4.10/§6.4/§7.3/§8/§9/§10/§11, `REQ-MSG-004`, `REQ-MSG-009`, `D-006`, `D-009`, `D-011`, `D-012`, `D-014`, `D-015`, `D-095`):**
  - Constructor signature, `execute()` alias, `execute_once(*, batch_size: int = 10) -> int` signature, lease duration (`_OUTBOX_LEASE_SEC = 30`), `max_attempts = 10`, backoff calculation via `compute_outbox_backoff_sec`, permanent `4xx` vs `429`/`5xx`/exception handling, verbatim `payload_json` + header forwarding, `AlertPayload` fields, and `structlog` event names/levels/fields/order stay unchanged.
  - Zero `fastapi`, SQLAlchemy ORM, or `httpx` imports; only stdlib `typing.Any` added plus existing `ports/` protocols/dataclasses (`BrainDeliveryResult`, `OutboxEventLike`). `import-linter` and `test_c1_2_provider_isolation_unit.py` are unaffected.
  - Zero raw payload or secret logging added.
- **Callers verified via `git grep`:**
  - `bootstrap.py:40-41, 94, 125, 215, 223, 230, 304`: imports, instantiates, and exposes `DispatchOutboxUseCase`.
  - `worker/runner.py:13-14, 53, 62, 128, 130`: injects and runs `run_dispatch_outbox(self._dispatch_outbox)`.
  - `worker/tasks.py:5-6, 31`: calls `dispatch_outbox.execute_once()`.
  - `tests/unit/test_4_1b_inbound_burst_stt_unit.py:21-22, 1696`: tests `DispatchOutboxUseCase`.
  - `tests/integration/test_4_1b_workers_postgres_integration.py:22-23, 261`: tests `DispatchOutboxUseCase`.
  - `tests/integration/test_4_2_outbound_receipts_pruning_integration.py:940`: calls `app.state.container.dispatch_outbox.execute()` (alias kept per `D-095`).
  - `_settle_event`, `_record_delivery_outcome`: private to `DispatchOutboxUseCase`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.9/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` to add `Any`, `BrainDeliveryResult`, and `OutboxEventLike` imports, extract `_record_delivery_outcome` and `_settle_event`, and simplify `execute_once` exactly as specified in §1.
3. **Verification (`test-runner`, covering `C4.9-01`..`C4.9-08`):**
   - `C4.9-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_22_23_outbox_dispatch.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`).
   - `C4.9-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.9-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`).
   - `C4.9-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once` (expect exit `0`, `PASSED`, `long_function` drops `10 -> 9` vs baseline `20`, `complex` stays `4` vs baseline `10`, `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`, zero findings on `execute_once`, `_settle_event`, or `_record_delivery_outcome`).
   - `C4.9-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` and `git status --short services/messaging-gateway/src/` (confirm only `dispatch_outbox_use_case.py` changes for `C4.9`, all 13 prior `C4.2`–`C4.8` `src/` edits remain intact, no new files/subfolders, `execute_once` delegates to flat `_settle_event` and `_record_delivery_outcome`, `execute()` alias intact, alert sink call remains unguarded, unentered `bind_log_context(...)` preserved verbatim, backoff/`max_attempts=10`/status/header semantics unchanged, zero `fastapi`/ORM/`httpx` imports, zero raw payload or secret logging).
   - `C4.9-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.9-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.9-08` *(optional in `C4.9`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. The target (`DispatchOutboxUseCase.execute_once`), both approved flat helpers (`_settle_event`, `_record_delivery_outcome`), zero-test-unlock scope, and strictly behaviour-preserving constraints (`execute()` alias kept, unguarded `alert_sink.emit`, unentered `bind_log_context` preserved) are settled by `CHG-004/change.md`, `D-095`, `dispatch_outbox_use_case.py`, and `C4.9/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope bug #4** (`CHG-004/change.md` §Out of scope #4): `self._alert_sink.emit(...)` stays unguarded (no `try/except`), strictly behaviour-preserving per `D-095`.
- **No fix to pre-existing unentered `bind_log_context(...)` call** (`dispatch_outbox_use_case.py:54`, a `@contextmanager` called without `with`): converting it to `with bind_log_context(...):` would change runtime log context injection; leave verbatim per `D-095` and note for separate follow-up outside `CHG-004`.
- **No removal of `DispatchOutboxUseCase.execute()` alias** (kept per `D-095`; used by `test_4_2_outbound_receipts_pruning_integration.py:940`).
- **No new test for the unexercised `alert_sink=None` dead-letter branch** (`dispatch_outbox_use_case.py:108->53`), carried forward per `C4.9/cases.md` and `D-095`.
- **No extra helper beyond `_settle_event` and `_record_delivery_outcome`** (e.g., no separate `_emit_dead_letter_alert` helper), since sharing `log_fields` keeps `_settle_event` at `44L` (`6L` below `50L`).
- **No edits to any of the 13 `src/` files modified by `C4.2`–`C4.8` or any other `src/` file** (`fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py`, `adapters/db/repositories.py` deferred to `C4.10`–`C4.14`).
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No new files, subfolders, or third-party dependencies**, and no changes to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
