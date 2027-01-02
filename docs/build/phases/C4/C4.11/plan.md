# Task C4.11 — Plan: Decompose `application/flush_burst_use_case.py` (+ `burst_notifications.py`)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.11/cases.md` (`C4.11-01`..`C4.11-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.10` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 15 unique `src/` files modified across `C4.2`–`C4.10`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `application/dispatch_outbox_use_case.py`, `application/fetch_voice_media_use_case.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 15 modified `src/` files.
- **New files / dependencies:** 1 approved flat sibling source file (`services/messaging-gateway/src/messaging_gateway/application/burst_notifications.py`, already listed in `docs/tech/services/messaging-gateway.md:86` and approved in `D-095`), 0 new subfolders, 0 new test files, 0 new dependencies.
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Create / Change (by layer, per `01-code-architecture.md`)

Only 2 files under `services/messaging-gateway/src/messaging_gateway/application/` are touched (1 new flat sibling + 1 in-place decomposition). Verified against the current working tree (`code_health.py`: `55` files, `7316` lines, `2` big files, `8` long functions, `3` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.11` |
| :--- | :---: | :---: | :---: |
| `application/flush_burst_use_case.py::FlushBurstUseCase._process_burst` | `156L` (line `140`), CC `12` | `156L` (line `140`), CC `12` | `~40L`, CC `4` |
| `application/flush_burst_use_case.py::FlushBurstUseCase.sweep_stuck_voice` | `59L` (line `318`), CC `≤10` | `59L` (line `318`), CC `≤10` | `~35L`, CC `3` |

### Application layer (`application/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/application/burst_notifications.py` (new, flat sibling, `~108L`) | Create | Extract notice/alert/stuck-sweep notification helpers using only the 3 approved names (`send_burst_notice_if_registered`, `emit_burst_alert`, `notify_stuck_burst`). Keeps logger name `"messaging_gateway.flush_burst"`, keeps `alert_sink.emit(...)` unguarded (no `try/except`), and obeys layer/provider-isolation rules. |
| `services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` (`376L` → `~346L`) | Modify (in-place decomposition) | Replace `AlertPayload` import with `from messaging_gateway.application.burst_notifications import emit_burst_alert, notify_stuck_burst, send_burst_notice_if_registered`; remove now-moved `UnknownChannelError` and `send_notice_best_effort` imports; delete `FlushBurstUseCase._send_notice_if_registered`; extract the 4 approved private async methods (`_handle_media_store_failure`, `_run_burst_stt`, `_handle_stt_failure`, `_complete_burst`); delegate `sweep_stuck_voice` per-burst notification loop body to `notify_stuck_burst`. Keep `_STT_LEASE_SEC`, `__init__`, `_fail_burst`, `_transcribe_item`, and `execute_once` untouched. |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures function length as `end_lineno - lineno + 1` (AST span, `≤50L`) and cyclomatic complexity via `ruff --select C901` (McCabe, `≤10`). Every function below stays comfortably under `50L` and `CC ≤ 10` after `ruff format` (88-char lines), using **only** the 3 approved functions in `burst_notifications.py` and the 4 approved private methods in `flush_burst_use_case.py`.

#### `application/burst_notifications.py` (new flat sibling)
Imports: `from __future__ import annotations`, `typing.Any`, `shared.alerts.AlertPayload`, `shared.alerts.AlertSink`, `shared.logging.get_logger`, `messaging_gateway.application._helpers.send_notice_best_effort`, `messaging_gateway.domain.entities.BurstBuffer`, `messaging_gateway.domain.errors.UnknownChannelError`, `messaging_gateway.domain.rules.mask_channel_user_id`, `messaging_gateway.ports.providers.ChannelAdapterRegistry`. Module logger: `logger = get_logger("messaging_gateway.flush_burst")` (matches original logger name).

1. **`send_burst_notice_if_registered(adapter_registry: ChannelAdapterRegistry, *, buf: BurstBuffer, masked_uid: str, notice_category: str, text: str) -> None`** (`~30L`, CC `2`):
   - Moved verbatim from `FlushBurstUseCase._send_notice_if_registered`, taking `adapter_registry` explicitly.
   - Catches `UnknownChannelError`, logs `logger.warning("burst_notice_unknown_channel", trace_id=buf.trace_id, turn_id=buf.turn_id, channel=buf.channel, notice_category=notice_category)`, and returns.
   - Else awaits `send_notice_best_effort(adapter, channel=buf.channel, user_id=buf.channel_user_id, masked_user_id=masked_uid, notice_category=notice_category, text=text, trace_id=buf.trace_id, turn_id=buf.turn_id)`.

2. **`emit_burst_alert(alert_sink: AlertSink | None, *, severity: str, category: str, message: str, context: dict[str, Any]) -> None`** (`~20L`, CC `2`):
   - If `alert_sink is None`: returns immediately.
   - Else awaits `alert_sink.emit(AlertPayload(service="messaging-gateway", severity=severity, category=category, message=message, context=context))` — **unguarded** (no `try/except`, per `CHG-004` §Out of scope #4 and `D-095`).

3. **`notify_stuck_burst(*, buf: BurstBuffer, notice: str | None, adapter_registry: ChannelAdapterRegistry, alert_sink: AlertSink | None) -> None`** (`~36L`, CC `2`):
   - Computes `masked_uid = mask_channel_user_id(buf.channel_user_id)`.
   - Awaits `emit_burst_alert(alert_sink, severity="warning", category="stuck_voice_timeout", message="Voice burst exceeded stuck_voice_timeout_sec", context={"trace_id": buf.trace_id, "turn_id": buf.turn_id, "channel_user_id": masked_uid})`.
   - If `notice is not None`: awaits `send_burst_notice_if_registered(adapter_registry, buf=buf, masked_uid=masked_uid, notice_category="voice_stt_error", text=notice)`.
   - Logs `logger.warning("burst_stuck_voice_timeout", trace_id=buf.trace_id, turn_id=buf.turn_id, channel=buf.channel, channel_user_id=masked_uid, status="failed")`.

#### `application/flush_burst_use_case.py` (in-place decomposition)

4. **`FlushBurstUseCase._handle_media_store_failure(self, buf: BurstBuffer, *, masked_uid: str, config: dict[str, Any]) -> None`** (`~31L`, CC `2`):
   - Awaits `notice = await self._fail_burst(buf, reason="voice_store_error", notice_category="voice_store_error", notice_config_key="notice_voice_store_error", config=config)`.
   - If `notice is not None`: awaits `send_burst_notice_if_registered(self._adapter_registry, buf=buf, masked_uid=masked_uid, notice_category="voice_store_error", text=notice)`.
   - Logs `logger.warning("burst_failed_voice_store", trace_id=buf.trace_id, turn_id=buf.turn_id, channel=buf.channel, channel_user_id=masked_uid, status="failed")`.

5. **`FlushBurstUseCase._run_burst_stt(self, buf: BurstBuffer, pending_stt_items: list[BurstItem]) -> list[tuple[BurstItem, SttResult]]`** (`~17L`, CC `3`):
   - Runs `stt_updates = list(await asyncio.gather(*(self._transcribe_item(it, buf) for it in pending_stt_items)))` (`0` gateway retries per `D-014`).
   - If `self._metrics is not None`: iterates `for _, res in stt_updates:` and calls `self._metrics.inc("stt_succeeded" if res.status == "Success" else "stt_failed")` in exact original order.
   - Returns `stt_updates`.

6. **`FlushBurstUseCase._handle_stt_failure(self, buf: BurstBuffer, first_err: SttResult, *, masked_uid: str, config: dict[str, Any]) -> None`** (`~46L`, CC `3`):
   - Computes `reason = first_err.error_code or first_err.status`.
   - Awaits `notice = await self._fail_burst(buf, reason=reason, notice_category="voice_stt_error", notice_config_key="notice_voice_stt_error", config=config)`.
   - If `first_err.status != "Needs Clarification"`: awaits `emit_burst_alert(self._alert_sink, severity="error", category="stt_failed", message=first_err.error_message or f"STT failed: {first_err.status}", context={"trace_id": buf.trace_id, "turn_id": buf.turn_id, "stt_status": first_err.status, "channel_user_id": masked_uid})` (single-line `message=` fits in 86 chars at 16-space indent; preserves `0` alerts on `Needs Clarification` and unguarded `alert_sink.emit` per `CHG-004` Out of scope #4).
   - If `notice is not None`: awaits `send_burst_notice_if_registered(self._adapter_registry, buf=buf, masked_uid=masked_uid, notice_category="voice_stt_error", text=notice)`.
   - Logs `logger.warning("burst_failed_stt", trace_id=buf.trace_id, turn_id=buf.turn_id, channel=buf.channel, channel_user_id=masked_uid, stt_status=first_err.status, status="failed")`.

7. **`FlushBurstUseCase._complete_burst(self, buf: BurstBuffer, items: list[BurstItem], stt_updates: list[tuple[BurstItem, SttResult]]) -> None`** (`~44L`, CC `3`):
   - Reads `tx_now = self._clock()` (same single clock read before the completion transaction).
   - Opens `async with self._uow_factory() as uow:`:
     - Updates each `(item, res)` in `stt_updates` in-memory (`text`, `detected_language`, `audio_duration_sec`) and via `await uow.bursts.update_item_transcript(item.id, text=transcript, detected_language=res.detected_language, audio_duration_sec=res.audio_duration_sec)` where `transcript = res.transcript or ""`.
     - Generates `event_id = generate_id("evt_")`, builds `envelope = build_user_turn_received_envelope(event_id=event_id, burst=buf, items=items, occurred_at=tx_now)`, and enqueues `OutboxEvent(event_id=event_id, event_type="user.turn.received", target_path="/v1/turns", payload_json=envelope, trace_id=buf.trace_id, turn_id=buf.turn_id, status=OutboxStatus.PENDING, attempts=0, run_at=tx_now, created_at=tx_now)`.
     - Sets `buf.status = BurstStatus.COMPLETED`, `buf.locked_until = None`, `buf.updated_at = tx_now`, calls `await uow.bursts.update_buffer(buf)`, and awaits `uow.commit()`.
   - After commit/exit: if `self._metrics is not None`: calls `self._metrics.inc("bursts_flushed")`. (Keeping `bursts_flushed` here keeps `_process_burst` at `~40L`, CC `4` and `_complete_burst` at `~44L`, CC `3`, both cleanly below `50L` and `CC ≤ 5`.)

8. **`FlushBurstUseCase._process_burst(self, buf: BurstBuffer, items: list[BurstItem], *, now: datetime, config: dict[str, Any]) -> None`** (`~40L`, CC `4`):
   - Computes `masked_uid = mask_channel_user_id(buf.channel_user_id)` and calls `bind_log_context(trace_id=buf.trace_id, turn_id=buf.turn_id)` verbatim (unentered `@contextmanager` call — see §5).
   - If `any(it.media_fetch_status == "failed" for it in items)`: awaits `self._handle_media_store_failure(buf, masked_uid=masked_uid, config=config)` and returns.
   - Builds `pending_stt_items = [it for it in items if it.original_modality == "voice" and it.text is None]`.
   - Initializes `stt_updates: list[tuple[BurstItem, SttResult]] = []`.
   - If `pending_stt_items`: awaits `stt_updates = await self._run_burst_stt(buf, pending_stt_items)`; computes `failed_results = [res for _, res in stt_updates if res.status != "Success"]`; if `failed_results`: awaits `self._handle_stt_failure(buf, failed_results[0], masked_uid=masked_uid, config=config)` and returns.
   - Awaits `self._complete_burst(buf, items, stt_updates)`.
   - Logs `logger.info("burst_flushed", trace_id=buf.trace_id, turn_id=buf.turn_id, channel=buf.channel, channel_user_id=masked_uid, item_count=len(items), voice_count=buf.voice_count, status="completed")`.

9. **`FlushBurstUseCase.sweep_stuck_voice(self, *, batch_size: int = 10) -> int`** (`~35L`, CC `3`):
   - Retains `now = self._clock()`, the single `UnitOfWork` transaction (`load_merged_config`, `claim_stuck_transcribing_bursts`, `prepare_cooldown_notice` loop, `uow.commit()`), and `return len(notifications)` verbatim.
   - Replaces the post-commit loop body with `await notify_stuck_burst(buf=buf, notice=notice, adapter_registry=self._adapter_registry, alert_sink=self._alert_sink)`.

### Unchanged layers & files
- `api/`, `domain/`, `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All other files in `application/` (including `_helpers.py`, `dispatch_outbox_use_case.py` from `C4.9`, `fetch_voice_media_use_case.py` from `C4.10`, and `ingest_webhook_use_case.py` / `send_message_use_case.py` deferred to `C4.12`–`C4.13`).
- All 15 `src/` files modified by `C4.2`–`C4.10`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).
- `docs/tech/services/messaging-gateway.md` §3a (line 86 already lists `burst_notifications.py`).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & layer contracts (`00-baseline.md` §4–§7, `01-code-architecture.md` §3, `02-orchestration.md` §1/§2/§4/§5/§6, `messaging-gateway.md` §3a/§3b/§4.6/§4.7/§4.9/§4.10/§6.2/§6.3/§6.6/§7.1/§8/§9/§10/§11, `REQ-MSG-005`, `REQ-MSG-010`, `REQ-MSG-015`, `REQ-MSG-016`, `REQ-MSG-020`, `REQ-MSG-028`, `D-009`, `D-011`, `D-012`, `D-013`, `D-014`, `D-015`, `D-024`, `D-077`, `D-095`):**
  - `FlushBurstUseCase.__init__`, `execute_once(*, batch_size: int = 5) -> int`, and `sweep_stuck_voice(*, batch_size: int = 10) -> int` signatures stay identical.
  - `_STT_LEASE_SEC = 210`, `stuck_voice_timeout_sec` default `360`, whole-burst failure on `media_fetch_status == "failed"` (`D-024`), parallel `asyncio.gather` STT (`0` gateway retries per `D-014`), `Needs Clarification` alert suppression, `stt_failed` / `stuck_voice_timeout` `AlertPayload` fields and key order, unguarded `alert_sink.emit`, `notice_cooldown_sec` gating, atomic transcript + `user.turn.received` outbox enqueue + `COMPLETED` update, exact `self._clock()` call counts/ordering, `metrics.inc(...)` ordering, and `structlog` logger/event/field names stay unchanged.
  - Zero `"whatsapp"` literals or imports outside `adapters/providers/whatsapp/` and `bootstrap.py` (`test_c1_2_provider_isolation_unit.py`).
  - Neither `flush_burst_use_case.py` nor new `burst_notifications.py` imports `adapters`, `fastapi`, `sqlalchemy`, or `httpx` (`import-linter` contracts in `pyproject.toml`).
  - Zero raw message text, transcripts, access tokens, or internal API keys logged.
- **Callers verified via `git grep`:**
  - `bootstrap.py:46-47, 93, 124, 207`: imports, instantiates, and exposes `FlushBurstUseCase`.
  - `worker/runner.py:19-20, 30, 52, 136-138`: injects `FlushBurstUseCase` and schedules `run_sweep_stuck_voice`.
  - `worker/tasks.py:11-12, 23, 27-28`: calls `execute_once` and `sweep_stuck_voice`.
  - `tests/unit/test_4_1b_inbound_burst_stt_unit.py:27-28, 1254..1736` and `tests/unit/test_4_2_fix1_unit.py:33, 373`: unit tests `FlushBurstUseCase` (`sweep_stuck_voice` called at line `1559`).
  - `tests/integration/test_4_1b_workers_postgres_integration.py:28-29, 253, 343, 485, 492`: Postgres worker integration tests.
  - Private methods `_send_notice_if_registered`, `_fail_burst`, `_transcribe_item`, `_process_burst`: zero references outside `flush_burst_use_case.py`.
  - `burst_notifications.py`: zero references in `src/` or `tests/` prior to `C4.11` (already listed in `docs/tech/services/messaging-gateway.md:86`).

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.11/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Create `services/messaging-gateway/src/messaging_gateway/application/burst_notifications.py` with `send_burst_notice_if_registered`, `emit_burst_alert`, and `notify_stuck_burst` as specified in §1.
   - Edit `services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` to import those 3 helpers, remove `_send_notice_if_registered` and unused imports (`AlertPayload`, `send_notice_best_effort`, `UnknownChannelError`), extract `_handle_media_store_failure`, `_run_burst_stt`, `_handle_stt_failure`, and `_complete_burst`, simplify `_process_burst`, and delegate `sweep_stuck_voice` notifications to `notify_stuck_burst`.
3. **Verification (`test-runner`, covering `C4.11-01`..`C4.11-08`):**
   - `C4.11-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_15_16_burst_flush_happy.json`, `c4_1_17_19_burst_flush_failures.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`).
   - `C4.11-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.11-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, confirming new `burst_notifications.py` passes `test_c1_2_provider_isolation_unit.py` AST checks).
   - `C4.11-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` (expect exit `0`, `PASSED`; `source files: 55 -> 56`; `long_function` drops `8 -> 6` vs baseline `20`; `complex` drops `3 -> 2` vs baseline `10`; `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`; zero findings on `flush_burst_use_case.py` or `burst_notifications.py`).
   - `C4.11-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py`, `services/messaging-gateway/src/messaging_gateway/application/burst_notifications.py`, and `git status --short services/messaging-gateway/src/` (confirm only those 2 files change for `C4.11`, all 15 prior `C4.2`–`C4.10` `src/` edits remain intact, flat inside `application/`, exact approved names, unguarded `alert_sink.emit`, unentered `bind_log_context`, `D-024` whole-burst failure, `D-014` parallel STT with `0` retries, cooldown gating, zero `"whatsapp"` literals/imports, zero `fastapi`/ORM/`httpx` imports, zero raw text/transcript/secret logging).
   - `C4.11-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.11-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.11-08` *(optional in `C4.11`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. The target (`flush_burst_use_case.py`: `_process_burst` and `sweep_stuck_voice`), the new flat sibling (`application/burst_notifications.py`), all 7 approved function/method names (`send_burst_notice_if_registered`, `emit_burst_alert`, `notify_stuck_burst`, `_handle_media_store_failure`, `_run_burst_stt`, `_handle_stt_failure`, `_complete_burst`), zero-test-unlock scope, and strictly behaviour-preserving constraints (unguarded `alert_sink.emit`, unentered `bind_log_context`, failed voice-fetch double-write, `D-024` whole-burst failure, `D-014` parallel STT) are settled by `CHG-004/change.md`, `D-095`, `docs/tech/services/messaging-gateway.md`, `flush_burst_use_case.py`, and `C4.11/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope bug #4** (`CHG-004/change.md` §Out of scope #4): `alert_sink.emit(...)` inside `burst_notifications.py::emit_burst_alert` stays unguarded (no `try/except`), strictly behaviour-preserving per `D-095`.
- **No fix to out-of-scope bug #5** (`CHG-004/change.md` §Out of scope #5): double-write on failed voice fetch claim (`repositories.py` vs `flush_burst_use_case.py::_handle_media_store_failure`) stays untouched per `D-095`.
- **No fix to pre-existing unentered `bind_log_context(...)` call** (`flush_burst_use_case.py:149`, a `@contextmanager` called without `with`): converting it to `with bind_log_context(...):` would change runtime log context injection; leave verbatim per `D-095` and carry forward outside `CHG-004` (same as `C4.9` and `C4.10`).
- **No shared `_resolve_adapter_or_none` refactor yet** (deferred post-`C4.11` per `C4.10/report.md`; `fetch_voice_media_use_case.py` must not be modified in `C4.11`).
- **No removal of unused `now: datetime` parameter on `_process_burst`** (keeps exact internal signature unchanged without editing `execute_once`).
- **No extra helpers or subfolders** beyond flat `application/burst_notifications.py` and the 7 approved names.
- **No new behaviour tests** (per `C4.11/cases.md` and `D-095`; unexercised `alert_sink=None` branches stay deferred).
- **No edits to any of the 15 `src/` files modified by `C4.2`–`C4.10` or any other `src/` file** (`ingest_webhook_use_case.py`, `send_message_use_case.py`, `adapters/db/repositories.py` deferred to `C4.12`–`C4.14`).
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No edits to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md` (already lists `burst_notifications.py`), `README.md`, or `.codebase-kb/`.**
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
