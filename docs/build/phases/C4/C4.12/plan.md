# Task C4.12 — Plan: Decompose `application/ingest_webhook_use_case.py` (+ `burst_enqueue.py`)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.12/cases.md` (`C4.12-01`..`C4.12-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.11` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 16 modified `src/` files + 1 new `src/` file across `C4.2`–`C4.11`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `application/burst_notifications.py` [new], `application/dispatch_outbox_use_case.py`, `application/fetch_voice_media_use_case.py`, `application/flush_burst_use_case.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 17 `src/` files.
- **New files / dependencies:** 1 approved flat sibling source file (`services/messaging-gateway/src/messaging_gateway/application/burst_enqueue.py`, already listed in `docs/tech/services/messaging-gateway.md:84` and approved in `D-095`), 0 new subfolders, 0 new test files, 0 new dependencies.
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Create / Change (by layer, per `01-code-architecture.md`)

Only 2 files under `services/messaging-gateway/src/messaging_gateway/application/` are touched (1 new flat sibling + 1 in-place decomposition). Verified against the current working tree (`code_health.py`: `56` files, `7401` lines, `2` big files, `6` long functions, `2` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.12` |
| :--- | :---: | :---: | :---: |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._handle_delivery_status` | `57L` (line `87`), CC `≤10` | `57L` (line `87`), CC `≤10` | `~27L`, CC `4` |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._enqueue_burst_item` | `70L` (line `145`), CC `≤10` | `70L` (line `145`), CC `≤10` | moved to `burst_enqueue.py` (`~35L` + `~43L`, CC `4` / `3`) |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._handle_inbound` | `170L` (line `216`), CC `13` | `170L` (line `216`), CC `13` | `~36L`, CC `6` |

### Application layer (`application/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/application/burst_enqueue.py` (new, flat sibling, `~100L`) | Create | Extract burst buffer creation/advancement and item enqueue using the 2 approved helpers (`_prepare_burst_buffer`, `enqueue_burst_item`). Zero logger/provider/adapter/framework imports. |
| `services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` (`385L` → `~360L`) | Modify (in-place decomposition) | Add `dataclass` import, import `enqueue_burst_item` from `messaging_gateway.application.burst_enqueue`, add `OutboundMessage` import, remove now-unused `BurstBuffer`, `BurstItem`, `compute_burst_run_at`, and `BurstStatus` imports; delete `IngestWebhookUseCase._enqueue_burst_item`; add `_InboundOutcome` dataclass; extract `_enqueue_delivery_status_update`, `_log_inbound`, `_handle_allowed_inbound`, and `_handle_inbound_tx` plus 2 small private `@staticmethod` helpers (`_evaluate_gate` and `_commit_notice` — see rationale below); decompose `_handle_delivery_status` and `_handle_inbound`. Keep `__init__`, `execute`, and logger name `"messaging_gateway.ingest"` untouched. |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures function length as `end_lineno - lineno + 1` (AST span, `≤50L`) and cyclomatic complexity via `ruff --select C901` (McCabe, `≤10`). Every function below stays below `50L` (minimum `4L` headroom) and `CC ≤ 7` after `ruff format` (88-char lines).

**Rationale for 2 extra private `@staticmethod` helpers (`_evaluate_gate`, `_commit_notice`):**
Because `evaluate_inbound_gate(...)` (`11L`), `ChannelSessionState(...)` (`8L`), and `prepare_cooldown_notice(...)` (`9L`) expand across multiple lines under 88-char `ruff format`, keeping dedup, gate evaluation, drop handling, session construction, `pause_notice`, and `_handle_allowed_inbound` dispatch all inside `_handle_inbound_tx` yields `53–57L` (exceeding `code_health.py`'s `50L` cap). Adding `_evaluate_gate` (`~35L`, CC `3`) and `_commit_notice` (`~21L`, CC `1` — also removing all 3 duplicated `prepare_cooldown_notice` + `commit` + `_InboundOutcome` sequences) keeps every method comfortably ≤46L with zero extra files, folders, or public API changes. *(Note for combined `cases.md` + `plan.md` approval: `C4.12/cases.md` lists the 5 `change.md` names without forbidding additional private helpers inside `ingest_webhook_use_case.py`.)*

#### `application/burst_enqueue.py` (new flat sibling)
Imports: `from __future__ import annotations`, `datetime.datetime`, `typing.Any`, `shared.ids.generate_id`, `messaging_gateway.domain.entities.{BurstBuffer, BurstItem, NormalizedInboundEvent}`, `messaging_gateway.domain.rules.compute_burst_run_at`, `messaging_gateway.domain.state_machine.BurstStatus`, `messaging_gateway.ports.repositories.GatewayUnitOfWork`.

1. **`_prepare_burst_buffer(existing: BurstBuffer | None, event: NormalizedInboundEvent, normalized_user_id: str, trace_id: str, now: datetime, is_voice: bool) -> tuple[BurstBuffer, int, bool]`** (`~35L`, CC `4`):
   - Positional args so `ruff format` wraps the call cleanly in 3 lines.
   - If `existing is None`: constructs `BurstBuffer` with `generate_id("brs_")` then `generate_id("trn_")`, `status=BurstStatus.COLLECTING`, `item_count=1`, `voice_count=1 if is_voice else 0`, `first_item_at=last_item_at=run_at=created_at=updated_at=now`, and returns `(buf, 0, True)`.
   - Else: captures `item_index = existing.item_count`, increments `item_count` (and `voice_count` if `is_voice`), updates `last_item_at = updated_at = now`, and returns `(existing, item_index, False)`.

2. **`enqueue_burst_item(uow: GatewayUnitOfWork, *, event: NormalizedInboundEvent, normalized_user_id: str, trace_id: str, now: datetime, config: dict[str, Any]) -> str`** (`~43L`, CC `3`):
   - Preserves original `_enqueue_burst_item` keyword-only signature (with `uow` positional).
   - Fetches `buf = await uow.bursts.get_collecting_for_user(event.channel, normalized_user_id)`, computes `is_voice = event.modality == "voice"`, calls `_prepare_burst_buffer(buf, event, normalized_user_id, trace_id, now, is_voice)`.
   - Computes `buf.run_at = compute_burst_run_at(...)` with exact original kwargs.
   - Calls `await uow.bursts.create_buffer(buf)` if `is_new` else `await uow.bursts.update_buffer(buf)`.
   - Constructs `BurstItem(id=generate_id("bit_"), burst_id=buf.burst_id, item_index=item_index, provider_message_id=event.provider_message_id, original_modality=event.modality, arrived_at=event.arrived_at, text=event.text, provider_media_id=event.provider_media_id, media_fetch_status="pending" if is_voice else "stored", interactive_reply_json=event.interactive_reply)`, calls `await uow.bursts.add_item(item)`, and returns `buf.turn_id`.

#### `application/ingest_webhook_use_case.py` (in-place decomposition)

3. **`_InboundOutcome`** (`@dataclass(slots=True)`, `~9L`):
   - Fields: `log_status: str = "accepted"`, `turn_id: str | None = None`, `notice_text: str | None = None`, `early_log_event: str | None = None`, `early_metric: str | None = None`.
   - Matches `@dataclass(slots=True)` style in `domain/entities.py` and `fetch_voice_media_use_case.py::_VoiceFetchOutcome`.

4. **`IngestWebhookUseCase._handle_delivery_status(self, event: NormalizedDeliveryEvent, *, trace_id: str) -> None`** (`~27L`, CC `4`):
   - Reads `now = self._clock()`, opens `async with self._uow_factory() as uow:`, fetches `record = await uow.outbound.get_by_provider_message_id(event.channel, event.provider_message_id)`.
   - Commits and returns early on `record is None`, `ValueError` parsing `DeliveryStatus`, or `not should_advance_delivery_status(current_status, incoming_status)`.
   - Delegates atomic update + outbox enqueue to `await self._enqueue_delivery_status_update(uow, record, event, trace_id=trace_id, now=now)`, then `await uow.commit()`.

5. **`IngestWebhookUseCase._enqueue_delivery_status_update(uow: GatewayUnitOfWork, record: OutboundMessage, event: NormalizedDeliveryEvent, *, trace_id: str, now: datetime) -> None`** (`@staticmethod`, `~41L`, CC `1`):
   - Moved verbatim from lines 111–142: computes `updated_at = event.occurred_at or now`, calls `uow.outbound.update_delivery_status(...)`, generates `event_id = generate_id("evt_")`, calls `build_delivery_updated_envelope(...)` (with `trace_id=record.trace_id or trace_id`), and calls `uow.outbox.enqueue(OutboxEvent(..., event_type="message.delivery.updated", target_path="/v1/callbacks/delivery-status", status=OutboxStatus.PENDING, run_at=now, created_at=now))`.

6. **`IngestWebhookUseCase._log_inbound(log_event: str, event: NormalizedInboundEvent, masked_user_id: str, trace_id: str, outcome: _InboundOutcome) -> None`** (`@staticmethod`, `~17L`, CC `1`):
   - Single `logger.info(log_event, trace_id=trace_id, turn_id=outcome.turn_id, channel=event.channel, channel_user_id=masked_user_id, modality=event.modality, status=outcome.log_status)` helper consolidating the 3 original log sites (`"inbound_deduped"`, `"inbound_dropped"`, `"inbound_received"`).

7. **`IngestWebhookUseCase._evaluate_gate(uow: GatewayUnitOfWork, event: NormalizedInboundEvent, user_id: str, now: datetime, config: dict[str, Any]) -> tuple[str, ChannelSessionState | None]`** (`@staticmethod`, `~35L`, CC `3`):
   - Private helper (see rationale above). Fetches `is_blocked`, `allowlist_entry`, `session` in exact original order and calls `evaluate_inbound_gate(...)` with exact original kwargs/defaults.
   - If `decision in {"drop_blocked", "drop_disallowed"}`: returns `(decision, None)` (no wasted allocation).
   - Else returns `(decision, ChannelSessionState(channel=event.channel, channel_user_id=user_id, last_inbound_at=now, last_activity_at=session.last_activity_at if session is not None else None, last_inbound_provider_msg_id=event.provider_message_id, updated_at=now))`.

8. **`IngestWebhookUseCase._commit_notice(uow: GatewayUnitOfWork, event: NormalizedInboundEvent, user_id: str, notice_category: str, config_key: str, now: datetime, config: dict[str, Any]) -> _InboundOutcome`** (`@staticmethod`, `~21L`, CC `1`):
   - Private helper (see rationale above). Awaits `notice, status = await prepare_cooldown_notice(uow, channel=event.channel, user_id=user_id, notice_category=notice_category, config_key=config_key, now=now, config=config)`, awaits `uow.commit()`, and returns `_InboundOutcome(log_status=status, notice_text=notice)`.

9. **`IngestWebhookUseCase._handle_allowed_inbound(self, uow: GatewayUnitOfWork, event: NormalizedInboundEvent, session: ChannelSessionState, user_id: str, trace_id: str, now: datetime, config: dict[str, Any]) -> _InboundOutcome`** (`~40L`, CC `5`):
   - Sets `session.last_activity_at = now` and awaits `uow.sessions.upsert(session)`.
   - Evaluates `modality_class = classify_inbound_modality(event.modality)` and `max_text_chars = int(config.get("max_inbound_text_chars", 3000))` in exact original order.
   - On `"silent_ignore"`: awaits `uow.commit()` and returns `_InboundOutcome(log_status="ignored_silent")`.
   - Sets `notice_spec: tuple[str, str] | None = None`: `("unsupported_media", "notice_unsupported_media")` on `"unsupported_media"`, else `("text_too_long", "notice_text_too_long")` when `event.modality == "text" and event.text is not None and len(event.text) > max_text_chars`.
   - If `notice_spec is not None`: returns `await self._commit_notice(uow, event, user_id, notice_spec[0], notice_spec[1], now, config)`.
   - Else awaits `turn_id = await enqueue_burst_item(uow, event=event, normalized_user_id=user_id, trace_id=trace_id, now=now, config=config)`, awaits `uow.commit()`, and returns `_InboundOutcome(turn_id=turn_id)`.

10. **`IngestWebhookUseCase._handle_inbound_tx(self, event: NormalizedInboundEvent, user_id: str, trace_id: str, now: datetime) -> _InboundOutcome`** (`~46L`, CC `7`):
    - Opens `async with self._uow_factory() as uow:`.
    - Loads `config = await load_merged_config(uow, self._config_provider)` and acquires `await uow.bursts.acquire_user_lock(event.channel, user_id)`.
    - Calls `await uow.dedup.insert_if_new(event.channel, event.provider_message_id, now)`; if falsy, commits and returns `_InboundOutcome(log_status="deduped", early_log_event="inbound_deduped", early_metric="inbound_deduped")`.
    - Calls `decision, session = await self._evaluate_gate(uow, event, user_id, now, config)`.
    - If `session is None` (`drop_blocked` / `drop_disallowed`): computes `blocked = decision == "drop_blocked"`, commits, and returns `_InboundOutcome(log_status="dropped_blocked" if blocked else "dropped_disallowed", early_log_event="inbound_dropped", early_metric="inbound_blocked" if blocked else None)`.
    - If `decision == "pause_notice"`: upserts `session`, increments `"inbound_paused"` if `self._metrics is not None`, and returns `await self._commit_notice(uow, event, user_id, "global_pause", "notice_global_pause", now, config)`.
    - Else returns `await self._handle_allowed_inbound(uow, event, session, user_id, trace_id, now, config)`.

11. **`IngestWebhookUseCase._handle_inbound(self, adapter: ChannelAdapter, event: NormalizedInboundEvent, *, trace_id: str) -> None`** (`~36L`, CC `6`):
    - Reads `now = self._clock()`, normalizes `user_id = adapter.normalize_user_id(event.channel_user_id)`, computes `masked_uid = mask_channel_user_id(user_id)`.
    - Awaits `outcome = await self._handle_inbound_tx(event, user_id, trace_id, now)`.
    - If `outcome.early_log_event is not None`: increments `outcome.early_metric` (if `self._metrics is not None and outcome.early_metric is not None`), calls `self._log_inbound(outcome.early_log_event, event, masked_uid, trace_id, outcome)`, and returns (no `bind_log_context`, no `send_notice_best_effort`, no `"inbound_received"`).
    - Else: if `outcome.turn_id is not None`, calls `bind_log_context(turn_id=outcome.turn_id)` verbatim (unentered `@contextmanager` call — see §5).
    - Strictly outside the DB transaction: if `outcome.notice_text is not None`, awaits `send_notice_best_effort(adapter, channel=event.channel, user_id=user_id, masked_user_id=masked_uid, notice_category=outcome.log_status, text=outcome.notice_text, trace_id=trace_id, turn_id=outcome.turn_id)` (preserves `CHG-004` Out-of-scope #8 verbatim).
    - Increments `"inbound_received"` if `self._metrics is not None`, and calls `self._log_inbound("inbound_received", event, masked_uid, trace_id, outcome)`.

### Unchanged layers & files
- `api/`, `domain/`, `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All other files in `application/` (including `_helpers.py`, `burst_notifications.py` / `flush_burst_use_case.py` from `C4.11`, `dispatch_outbox_use_case.py` from `C4.9`, `fetch_voice_media_use_case.py` from `C4.10`, and `send_message_use_case.py` deferred to `C4.13`).
- All 17 `src/` files modified/added by `C4.2`–`C4.11`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).
- `docs/tech/services/messaging-gateway.md` §3a (line 84 already lists `burst_enqueue.py`).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & layer contracts (`00-baseline.md` §4–§7, `01-code-architecture.md` §3, `02-orchestration.md` §1/§2/§4/§5/§6, `messaging-gateway.md` §3a/§3b/§4.4–§4.10/§5.2/§6.1/§6.6/§7.1/§7.2/§8/§9/§10/§11/§12, `REQ-MSG-002`, `REQ-MSG-005`, `REQ-MSG-009`, `REQ-MSG-011..015`, `REQ-MSG-017..020`, `REQ-MSG-028`, `D-007`, `D-009`, `D-011`, `D-012`, `D-013`, `D-015`, `D-024`, `D-025`, `D-077`, `D-095`):**
  - `IngestWebhookUseCase.__init__` and `execute(channel, payload, *, trace_id=None) -> dict[str, Any]` signatures stay identical.
  - Monotonic delivery status transitions + atomic `outbound_messages` update & `message.delivery.updated` outbox enqueue preserved verbatim.
  - Inbound normalization (`D-024`), advisory lock + dedup, gating priority (`blocklist` → `approved_only` → `last_inbound_at` update → `global_pause` with tester/active-session bypass → `last_activity_at` update), modality/length checks, pending `voice` enqueue with `0` synchronous STT/`media-storage` calls, burst quiet-wait / 5-item / 60s / `burst_enabled=False` math, `notice_cooldown_sec` gating, external `send_notice_best_effort` outside the DB transaction, exact `self._clock()` and `generate_id(...)` call order, `metrics.inc(...)` keys/counts, and `structlog` logger/event/field names stay unchanged.
  - **Minor internal ordering note:** For `deduped` / `dropped_*` early returns, `metrics.inc(...)` and `self._log_inbound(...)` now execute immediately after `async with self._uow_factory() as uow:` exits (`uow.commit()` still completes first; `uow.__aexit__` performs no observable work on commit and neither metrics nor logging touches `uow`).
  - Zero `"whatsapp"` literals or imports outside `adapters/providers/whatsapp/` and `bootstrap.py` (`test_c1_2_provider_isolation_unit.py`).
  - Neither `ingest_webhook_use_case.py` nor new `burst_enqueue.py` imports `adapters`, `fastapi`, `sqlalchemy`, or `httpx` (`import-linter` contracts in `pyproject.toml`).
  - Zero raw message text, transcripts, access tokens, or internal API keys logged.
- **Callers verified via `git grep`:**
  - `bootstrap.py:49-50, 87, 131, 244`: imports, stores, and constructs `IngestWebhookUseCase`.
  - Tests importing `IngestWebhookUseCase`: `test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_fix1_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_4_1b_workers_postgres_integration.py`.
  - Private methods `_handle_delivery_status`, `_enqueue_burst_item`, `_handle_inbound`: zero references outside `ingest_webhook_use_case.py`.
  - `burst_enqueue.py`: zero references in `src/` or `tests/` prior to `C4.12` (already listed in `docs/tech/services/messaging-gateway.md:84`).

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.12/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Create `services/messaging-gateway/src/messaging_gateway/application/burst_enqueue.py` with `_prepare_burst_buffer` and `enqueue_burst_item` as specified in §1.
   - Edit `services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` to update imports, delete `_enqueue_burst_item`, add `_InboundOutcome`, extract `_enqueue_delivery_status_update`, `_log_inbound`, `_evaluate_gate`, `_commit_notice`, `_handle_allowed_inbound`, and `_handle_inbound_tx`, and simplify `_handle_delivery_status` and `_handle_inbound`.
3. **Verification (`test-runner`, covering `C4.12-01`..`C4.12-08`):**
   - `C4.12-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_05_06`, `c4_1_07_10`, `c4_1_11`, `c4_1_12`, `c4_1_20_21`, `c4_1_36`, `c4_1_37`).
   - `C4.12-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.12-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, confirming new `burst_enqueue.py` passes `test_c1_2_provider_isolation_unit.py` AST checks).
   - `C4.12-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` (expect exit `0`, `PASSED`; `source files: 56 -> 57`; `long_function` drops `6 -> 3` vs baseline `20`; `complex` drops `2 -> 1` vs baseline `10`; `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`; zero findings on `ingest_webhook_use_case.py` or `burst_enqueue.py`).
   - `C4.12-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py`, `services/messaging-gateway/src/messaging_gateway/application/burst_enqueue.py`, and `git status --short services/messaging-gateway/src/` (confirm only those 2 files change for `C4.12`, all 17 prior `C4.2`–`C4.11` `src/` edits remain intact, flat inside `application/`, exact approved helpers + documented private `@staticmethod` helpers `_evaluate_gate` and `_commit_notice`, advisory-lock burst enqueue, atomic delivery-status + outbox enqueue, gating priority, cooldown gating, out-of-scope #8 `notice_category=outcome.log_status`, unentered `bind_log_context`, zero `"whatsapp"` literals/imports, zero `fastapi`/ORM/`httpx` imports, zero raw text/transcript/secret logging).
   - `C4.12-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.12-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.12-08` *(optional in `C4.12`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. The target (`ingest_webhook_use_case.py`: `_handle_delivery_status`, `_enqueue_burst_item`, `_handle_inbound`), the new flat sibling (`application/burst_enqueue.py`), the approved names (`_prepare_burst_buffer`, `enqueue_burst_item`, `_InboundOutcome`, `_enqueue_delivery_status_update`, `_log_inbound`, `_handle_allowed_inbound`, `_handle_inbound_tx`), the 2 cohesive private `@staticmethod` helpers inside `ingest_webhook_use_case.py` (`_evaluate_gate`, `_commit_notice`, required to keep `_handle_inbound_tx` ≤50L under `ruff format`), zero-test-unlock scope, and strictly behaviour-preserving constraints are settled by `CHG-004/change.md`, `D-095`, `docs/tech/services/messaging-gateway.md`, `ingest_webhook_use_case.py`, and `C4.12/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope bug #3** (`CHG-004/change.md` §Out of scope #3): unknown WhatsApp inbound message types dropped before `classify_inbound_modality` fallback (`webhook.py` not touched in `C4.12`).
- **No fix to out-of-scope bug #8** (`CHG-004/change.md` §Out of scope #8): `notice_category=outcome.log_status` passed to `send_notice_best_effort(...)` (originally `ingest_webhook_use_case.py:362`) is preserved verbatim per `D-095`.
- **No fix to pre-existing unentered `bind_log_context(...)` calls** (`ingest_webhook_use_case.py:72` and `:359`, a `@contextmanager` called without `with`): converting them to `with bind_log_context(...):` would change runtime log context injection; leave verbatim per `D-095` and carry forward outside `CHG-004` (same as `C4.9`–`C4.11`).
- **No new behaviour tests** (per `C4.12/cases.md` and `D-095`; unexercised `ingest_webhook_use_case.py:81->77` non-inbound/non-delivery event guard remains deferred).
- **No new subfolders** (keeps `burst_enqueue.py` flat inside `application/`).
- **No edits to any of the 17 `src/` files modified/added by `C4.2`–`C4.11` or any other `src/` file** (`send_message_use_case.py`, `adapters/db/repositories.py` deferred to `C4.13`–`C4.14`).
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No edits to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md` (already lists `burst_enqueue.py`), `docs/build/changes/CHG-004/change.md` (helper-list drift carried forward to `C4.15`), `README.md`, or `.codebase-kb/`.**
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
