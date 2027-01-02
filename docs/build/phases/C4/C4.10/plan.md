# Task C4.10 — Plan: Decompose `application/fetch_voice_media_use_case.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.10/cases.md` (`C4.10-01`..`C4.10-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.9` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 14 unique `src/` files modified across `C4.2`–`C4.9`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `application/dispatch_outbox_use_case.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 14 modified `src/` files.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies; only stdlib `dataclasses.dataclass` plus existing domain entities `BurstBuffer` and `BurstItem`).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only 1 existing application module under `services/messaging-gateway/src/messaging_gateway/application/` changes. Verified against the current working tree (`code_health.py`: `55` files, `7272` lines, `2` big files, `9` long functions, `4` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.10` |
| :--- | :---: | :---: | :---: |
| `application/fetch_voice_media_use_case.py::FetchVoiceMediaUseCase.execute_once` | `168L` (line `63`), CC `14` | `168L` (line `63`), CC `14` | `6L`, CC `2` |

### Application layer (`application/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py` (`230L`) | In-place flat decomposition of `FetchVoiceMediaUseCase.execute_once` into `_VoiceFetchOutcome` and 5 approved private async methods on `FetchVoiceMediaUseCase` | Add `from dataclasses import dataclass` and `from messaging_gateway.domain.entities import BurstBuffer, BurstItem`. Keep `_FETCH_LEASE_SEC`, `_resolve_adapter_or_none`, and `FetchVoiceMediaUseCase.__init__` untouched. Add module-level `@dataclass(slots=True) class _VoiceFetchOutcome`. Extract `_claim_item_contexts`, `_process_claimed_item`, `_fetch_item_media`, `_persist_fetch_outcome`, and `_notify_fetch_failure` as flat private async methods on `FetchVoiceMediaUseCase`. Projected file length: `~260L` (well under `400L`). |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures function length as `end_lineno - lineno + 1` (AST span, ≤50 lines) and cyclomatic complexity via `ruff --select C901` (McCabe, ≤10). Decorated `@dataclass(slots=True)` classes are skipped by `is_stub_class`. Every helper below is designed to stay comfortably under `50L` and `CC ≤ 10` after `ruff format` (88-char lines), using **only** the 6 approved names from `CHG-004/change.md` and `C4.10/cases.md`.

1. **`_VoiceFetchOutcome`** (module-level `@dataclass(slots=True)`, `8L`):
   - Fields in order:
     - `error_code: str | None = None`
     - `error_message: str | None = None`
     - `retryable: bool | None = None`
     - `media_id: str | None = None`
     - `adapter: ChannelAdapter | None = None`
   - Placing `error_code` and `error_message` first keeps early returns in `_fetch_item_media` compact while preserving keyword readability for `retryable=`, `media_id=`, and `adapter=`.

2. **`FetchVoiceMediaUseCase.execute_once(self, *, batch_size: int = 5) -> int`** (`6L`, CC `2`):
   - Calls `config, item_contexts = await self._claim_item_contexts(batch_size=batch_size)`.
   - Loops `for item, buf in item_contexts:` and awaits `self._process_claimed_item(item, buf, config)`.
   - Returns `len(item_contexts)` (always equal to `len(claimed)` because `_claim_item_contexts` appends one pair per claimed item).

3. **`FetchVoiceMediaUseCase._claim_item_contexts(self, *, batch_size: int) -> tuple[dict[str, Any], list[tuple[BurstItem, BurstBuffer | None]]]`** (`~16L`, CC `2`):
   - Calls `now = self._clock()` and computes `lease_until = now + timedelta(seconds=_FETCH_LEASE_SEC)` (same single clock read before Tx 1).
   - Opens `async with self._uow_factory() as uow:`, loads `config = await load_merged_config(uow, self._config_provider)`, calls `claimed = await uow.bursts.claim_pending_voice_items(now=now, lease_until=lease_until, limit=batch_size)`, reads `buf, _ = await uow.bursts.get_buffer_with_items(item.burst_id)` for each claimed item, commits, and returns `(config, item_contexts)`.

4. **`FetchVoiceMediaUseCase._process_claimed_item(self, item: BurstItem, buf: BurstBuffer | None, config: dict[str, Any]) -> None`** (`~40L`, CC `7`):
   - Derives `trace_id`, `turn_id`, `channel`, `user_id`, and `masked_uid` identically to lines `80-84`.
   - Calls `bind_log_context(trace_id=trace_id, turn_id=turn_id)` verbatim (unentered `@contextmanager` call, matching current runtime behaviour — see §5).
   - Builds `log_fields: dict[str, Any]` preserving the exact original key order (`"trace_id"`, `"turn_id"`, `"channel"`, `"channel_user_id"`).
   - Awaits `outcome = await self._fetch_item_media(item, channel=channel, trace_id=trace_id)`.
   - Awaits `notice_to_send = await self._persist_fetch_outcome(item, outcome, config)`.
   - If `outcome.media_id is not None`: logs `logger.info("voice_media_stored", **log_fields, media_id=outcome.media_id, status="stored")` and returns.
   - Else: logs `logger.warning("voice_media_store_failed", **log_fields, error_code=outcome.error_code, retryable=outcome.retryable, status="failed")` and awaits `self._notify_fetch_failure(...)`.
   - *Placement note:* Logging runs immediately after `_persist_fetch_outcome` completes `await uow.commit()` and exits the `UnitOfWork` context (instead of immediately after `commit()` inside `async with`), keeping `_persist_fetch_outcome` focused purely on persistence at `36L`. No DB mutation occurs during `__aexit__` after `commit()`.

5. **`FetchVoiceMediaUseCase._fetch_item_media(self, item: BurstItem, *, channel: str | None, trace_id: str) -> _VoiceFetchOutcome`** (`~44L`, CC `7`):
   - If `channel is None`: returns `_VoiceFetchOutcome("Storage Unavailable", "missing_burst_buffer")` (does **not** call `_resolve_adapter_or_none`).
   - Calls `adapter = _resolve_adapter_or_none(self._adapter_registry, channel)` (preserving the call on missing `provider_media_id` so `"voice_media_unknown_channel"` is still logged and notices still send when registered).
   - If `not item.provider_media_id`: returns `_VoiceFetchOutcome("Storage Unavailable", "missing_provider_media_id", adapter=adapter)`.
   - If `adapter is None`: returns `_VoiceFetchOutcome("UNKNOWN_CHANNEL", f"unregistered_channel:{channel}", retryable=False)`.
   - Inside `try:`:
     - Awaits `resolved = await adapter.resolve_media_download(item.provider_media_id)`.
     - If `not resolved.ok or resolved.source is None`: returns `_VoiceFetchOutcome(err or "Storage Unavailable", f"resolve_failed:{err or 'unknown'}", retryable=resolved.retryable, adapter=adapter)` where `err = resolved.error_code`.
     - Calls `self._media_storage_client.store_media_from_url(category="user_voice_notes", source_url=src.source_url, source_auth_header=src.auth_header, file_type=src.mime_type, idempotency_key=f"{channel}-voice:{item.provider_message_id}", trace_id=trace_id)` (0 inline retries per `D-014`).
     - If `res.status == "Success" and res.media_id`: returns `_VoiceFetchOutcome(media_id=res.media_id, adapter=adapter)`.
     - Else: returns `_VoiceFetchOutcome(res.error_code or res.status, res.error_message, adapter=adapter)`.
   - Inside `except Exception as exc:`: returns `_VoiceFetchOutcome("Storage Unavailable", f"fetch_error:{type(exc).__name__}", adapter=adapter)`.
   - Note: `mypy --strict` narrows `channel` (`str`), `item.provider_media_id` (`str`), `adapter` (`ChannelAdapter`), and `resolved.source` (`MediaSourceInfo`) via the early returns with zero casts or `assert`s.

6. **`FetchVoiceMediaUseCase._persist_fetch_outcome(self, item: BurstItem, outcome: _VoiceFetchOutcome, config: dict[str, Any]) -> str | None`** (`~36L`, CC `4`):
   - Initializes `notice_to_send: str | None = None`, reads `tx_now = self._clock()` (same single clock read per item before Tx 2), and computes `stored = outcome.media_id is not None`.
   - Opens `async with self._uow_factory() as uow:`:
     - Calls `await uow.bursts.update_item_media_fetch(item.id, status="stored" if stored else "failed", audio_media_id=outcome.media_id, fetch_locked_until=None)`.
     - If `not stored`: re-reads `fresh_buf, _ = await uow.bursts.get_buffer_with_items(item.burst_id)` (preserving concurrent-item protection comment and behaviour); if `fresh_buf is not None`, sets `status = BurstStatus.FAILED`, `failure_reason = "voice_store_error"`, `locked_until = None`, `updated_at = tx_now`, calls `await uow.bursts.update_buffer(fresh_buf)`, and awaits `notice_to_send, _ = await prepare_cooldown_notice(uow, channel=fresh_buf.channel, user_id=fresh_buf.channel_user_id, notice_category="voice_store_error", config_key="notice_voice_store_error", now=tx_now, config=config)`.
     - Calls `await uow.commit()`.
   - Returns `notice_to_send`.

7. **`FetchVoiceMediaUseCase._notify_fetch_failure(self, outcome: _VoiceFetchOutcome, *, notice_to_send: str | None, channel: str | None, user_id: str, masked_uid: str, trace_id: str, turn_id: str | None) -> None`** (`~46L`, CC `3`):
   - If `self._alert_sink is not None`: awaits `self._alert_sink.emit(AlertPayload(service="messaging-gateway", severity="error", category="media_storage_inbound_error", message=(outcome.error_message or f"Inbound voice store failed: {outcome.error_code}"), context={"trace_id": trace_id, "turn_id": turn_id, "error_code": outcome.error_code, "retryable": outcome.retryable, "channel_user_id": masked_uid}))` — **unguarded** (no `try/except`, per `CHG-004` §Out of scope #4 and `D-095`).
   - If `notice_to_send is not None and user_id and channel is not None and outcome.adapter is not None`: awaits `send_notice_best_effort(outcome.adapter, channel=channel, user_id=user_id, masked_user_id=masked_uid, notice_category="voice_store_error", text=notice_to_send, trace_id=trace_id, turn_id=turn_id)`.

### Unchanged layers & files
- `api/`, `domain/`, `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All other files in `application/` (including `dispatch_outbox_use_case.py` from `C4.9`, and `flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py` deferred to `C4.11`–`C4.13`).
- All 14 `src/` files modified by `C4.2`–`C4.9`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & layer contracts (`00-baseline.md` §4/§5/§6/§7, `01-code-architecture.md` §3, `02-orchestration.md` §1/§4/§5/§6, `messaging-gateway.md` §3a/§3b/§4.6/§4.7/§4.9/§6.1/§6.6/§7.1/§9/§10/§11, `REQ-MSG-015`, `REQ-MSG-028`, `D-007`, `D-009`, `D-011`, `D-012`, `D-013`, `D-014`, `D-015`, `D-024`, `D-077`, `D-095`):**
  - Constructor signature, `execute_once(*, batch_size: int = 5) -> int` signature, lease duration (`_FETCH_LEASE_SEC = 45`), `category="user_voice_notes"`, `X-Idempotency-Key` (`{channel}-voice:{item.provider_message_id}`), single-attempt resolve/store (0 inline retries), `media_fetch_status` transitions (`pending` → `stored` / `failed`), concurrent-safe buffer re-read and parent burst failure (`status="failed"`, `failure_reason="voice_store_error"`), `notice_cooldown_sec` gating, `AlertPayload` fields/order, unguarded `alert_sink.emit`, and `structlog` event names/levels/fields/order stay unchanged.
  - Zero `"whatsapp"` literals or imports outside `adapters/providers/whatsapp/` and `bootstrap.py` (`test_c1_2_provider_isolation_unit.py`).
  - Zero `fastapi`, SQLAlchemy ORM, or `httpx` imports; only stdlib `dataclasses.dataclass` and existing `domain.entities` dataclasses (`BurstBuffer`, `BurstItem`) added. `import-linter` is unaffected.
  - Zero raw message text, access tokens, or internal API keys logged.
- **Callers verified via `git grep`:**
  - `bootstrap.py:43-44, 92, 123, 200`: imports, instantiates, and exposes `FetchVoiceMediaUseCase`.
  - `worker/runner.py:16-17, 51`: injects `FetchVoiceMediaUseCase`.
  - `worker/tasks.py:8-9, 19`: calls `run_fetch_pending_voice(use_case)`.
  - `tests/unit/test_4_1b_inbound_burst_stt_unit.py:24-25, 1105, 1176`: unit tests `FetchVoiceMediaUseCase`.
  - `tests/unit/test_c1_2_provider_isolation_unit.py:23-24, 419, 678`: verifies `{channel}-voice:` idempotency key and provider isolation.
  - `tests/integration/test_4_1b_workers_postgres_integration.py:25-26, 244, 334, 415, 421`: Postgres worker integration tests.
  - `_VoiceFetchOutcome`, `_claim_item_contexts`, `_process_claimed_item`, `_fetch_item_media`, `_persist_fetch_outcome`, `_notify_fetch_failure`: private to `application/fetch_voice_media_use_case.py`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.10/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py` to add `dataclass`, `BurstBuffer`, and `BurstItem` imports, define `_VoiceFetchOutcome`, extract `_claim_item_contexts`, `_process_claimed_item`, `_fetch_item_media`, `_persist_fetch_outcome`, and `_notify_fetch_failure`, and simplify `execute_once` exactly as specified in §1.
3. **Verification (`test-runner`, covering `C4.10-01`..`C4.10-08`):**
   - `C4.10-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_13_14_voice_media_relay.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`).
   - `C4.10-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.10-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`).
   - `C4.10-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py::FetchVoiceMediaUseCase.execute_once` (expect exit `0`, `PASSED`, `long_function` drops `9 -> 8` vs baseline `20`, `complex` drops `4 -> 3` vs baseline `10`, `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`, zero findings on `execute_once` or any of the 6 approved additions/helpers).
   - `C4.10-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py` and `git status --short services/messaging-gateway/src/` (confirm only `fetch_voice_media_use_case.py` changes for `C4.10`, all 14 prior `C4.2`–`C4.9` `src/` edits remain intact, no new files/subfolders, flat approved helpers used, `{channel}-voice:{item.provider_message_id}`, `category="user_voice_notes"`, single-attempt resolve/store, parent burst fail, `notice_cooldown_sec` gating, unguarded alert-sink call, and unentered `bind_log_context(...)` preserved verbatim, zero `"whatsapp"` literals/imports, zero `fastapi`/ORM/`httpx` imports, zero raw text or secret logging).
   - `C4.10-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.10-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.10-08` *(optional in `C4.10`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. The target (`FetchVoiceMediaUseCase.execute_once`), all 6 approved flat additions/helpers (`_VoiceFetchOutcome`, `_claim_item_contexts`, `_fetch_item_media`, `_persist_fetch_outcome`, `_notify_fetch_failure`, `_process_claimed_item`), zero-test-unlock scope, and strictly behaviour-preserving constraints (unguarded `alert_sink.emit`, unentered `bind_log_context`, exact `{channel}-voice:` key and `category="user_voice_notes"`, single-attempt resolve/store) are settled by `CHG-004/change.md`, `D-095`, `fetch_voice_media_use_case.py`, and `C4.10/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope bug #4** (`CHG-004/change.md` §Out of scope #4): `self._alert_sink.emit(...)` stays unguarded (no `try/except`), strictly behaviour-preserving per `D-095`.
- **No fix to pre-existing unentered `bind_log_context(...)` call** (`fetch_voice_media_use_case.py:85`, a `@contextmanager` called without `with`): converting it to `with bind_log_context(...):` would change runtime log context injection; leave verbatim per `D-095` and note for separate follow-up outside `CHG-004` (same as `C4.9`).
- **No change to `_resolve_adapter_or_none` call on missing `provider_media_id`** (kept so `"voice_media_unknown_channel"` logging and notice sending remain identical).
- **No extra helpers beyond the 6 approved names** (`_VoiceFetchOutcome`, `_claim_item_contexts`, `_fetch_item_media`, `_persist_fetch_outcome`, `_notify_fetch_failure`, `_process_claimed_item`).
- **No new behaviour tests** (`C4.1` already covers all lines/branches in `fetch_voice_media_use_case.py` per `C4.10/cases.md`).
- **No edits to any of the 14 `src/` files modified by `C4.2`–`C4.9` or any other `src/` file** (`flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py`, `adapters/db/repositories.py` deferred to `C4.11`–`C4.14`).
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No new files, subfolders, or third-party dependencies**, and no changes to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
