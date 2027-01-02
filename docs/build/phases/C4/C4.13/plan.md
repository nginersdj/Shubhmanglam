# Task C4.13 — Plan: Split `application/send_message_use_case.py` (+ `outbound_delivery.py`)

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.13/cases.md` (`C4.13-01`..`C4.13-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.12` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 17 modified `src/` files + 2 new `src/` files across `C4.2`–`C4.12`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `application/burst_enqueue.py` [new], `application/burst_notifications.py` [new], `application/dispatch_outbox_use_case.py`, `application/fetch_voice_media_use_case.py`, `application/flush_burst_use_case.py`, `application/ingest_webhook_use_case.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 19 `src/` files.
- **New files / dependencies:** 1 approved flat sibling source file (`services/messaging-gateway/src/messaging_gateway/application/outbound_delivery.py`, already listed in `docs/tech/services/messaging-gateway.md` §3a and approved in `D-095`), 0 new subfolders, 0 new test files, 0 new dependencies.
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Create / Change (by layer, per `01-code-architecture.md`)

Only 2 files under `services/messaging-gateway/src/messaging_gateway/application/` are touched (1 new flat sibling + 1 in-place split/decomposition). Verified against the current working tree via `code_health.py` (`57` files, `7495` lines, `2` big files, `3` long functions, `1` complex function, `0` stub/noop/duplicate/unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.13` |
| :--- | :---: | :---: | :---: |
| `application/send_message_use_case.py` (`big_file`) | `549L` | `549L` | `~360L` (`≤400L`) |
| `application/send_message_use_case.py::SendMessageUseCase.execute` | `167L` (line `109`), CC `11` | `167L` (line `109`), CC `11` | `~40L` (`≤50L`), CC `5` (`≤10`) |
| `application/send_message_use_case.py::SendMessageUseCase._fetch_and_send_media` | `78L` (line `380`), CC `≤10` | `78L` (line `380`), CC `≤10` | moved to `outbound_delivery.py` (`~43L` + `~45L`, CC `4` / `4`) |

### Application layer (`application/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/application/outbound_delivery.py` (new, flat sibling, `~252L`) | Create | Move outbound envelope, metric-key, safe alert/provider-call, fallback, media download, media relay, and provider dispatch helpers into the 8 approved functions (`build_outbound_envelope`, `metric_key_for_outbound_status`, `safe_emit_alert`, `safe_call_provider`, `fallback_or_fail`, `_download_outbound_media`, `fetch_and_send_media`, `dispatch_to_provider`) plus 1 private helper (`_emit_media_error_alert` — see rationale below). Reuse `fallback_or_fail` on provider definite `Failed`. Keep logger name `"messaging_gateway.outbound"`. Zero provider/adapter/framework imports. |
| `services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py` (`549L` → `~360L`) | Modify (in-place split/decomposition) | Import `build_outbound_envelope`, `dispatch_to_provider`, `metric_key_for_outbound_status`, and `safe_emit_alert` from `messaging_gateway.application.outbound_delivery`; remove now-unused `Awaitable`, `timedelta`, `ChannelAdapter`, and `ProviderSendResult` imports only if unused (`ProviderSendResult` stays for `_error_for_send_status` / `_emit_uncertain_alert`, `ChannelAdapter` stays for `_PreparedSend`); remove `_ALERTING_MEDIA_STATUSES`, `_build_envelope`, `_metric_key_for_status`, `_safe_emit_alert`, `_dispatch_to_provider`, `_fetch_and_send_media`, `_fallback_or_fail`, and `_safe_call_provider`; keep `SendMessageCommand`, `SendMessageUseCase.__init__` (preserving `_media_storage_client` and `_alert_sink` attribute names), `_settle`, `_log_outcome` (taking `_PreparedSend`), and logger name `"messaging_gateway.outbound"`; add `_PreparedSend` dataclass; extract `_prepare_command`, `_reserve_and_check_window`, `_error_for_send_status`, `_emit_uncertain_alert` plus 2 small private helpers (`_replay_or_conflict`, `_finish_blocked_or_closed` — see rationale below); simplify `execute` and `_finish` (taking `_PreparedSend`). |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures file length as `text.count("\n")` (`≤400L`), function length as `end_lineno - lineno + 1` (AST span, `≤50L`), and cyclomatic complexity via `ruff --select C901` (McCabe, `≤10`). Every function below stays below `50L` (minimum `5L` headroom) and `CC ≤ 7` after `ruff format` (88-char lines, `quote-style = "preserve"`).

**Rationale for small private helpers beyond the names listed in `change.md`:**
Under 88-char `ruff format`, 4 cohesive private helpers keep every function comfortably under `50L` with zero extra files, folders, or public API changes (same pattern as `C4.12`'s `_evaluate_gate` and `_commit_notice`):
1. `outbound_delivery.py::_emit_media_error_alert` (`~16L`, CC `1`): removes the duplicated `AlertPayload(service="messaging-gateway", severity="error", category="media_storage_outbound_error", ...)` literal so `_download_outbound_media` drops from `~51L` to `~43L`.
2. `send_message_use_case.py::_PreparedSend` (`~8L`, `@dataclass(slots=True)`): bundles `(adapter, channel, normalized_user_id, masked_user_id, domain_cmd)` returned by `_prepare_command`, eliminating repeated 3–5 keyword arguments across `execute`, `_reserve_and_check_window`, `_finish_blocked_or_closed`, `_finish`, and `_log_outcome` so `send_message_use_case.py` stays `~360L` (vs `400L` limit).
3. `send_message_use_case.py::_replay_or_conflict` (`~26L`, CC `4`): handles the `if not reserved:` idempotency replay / `409 Conflict` branch so `_reserve_and_check_window` drops from `~65L` to `~35L`.
4. `send_message_use_case.py::_finish_blocked_or_closed` (`~23L`, CC `3`): handles the blocked / window-closed `_finish` call so `execute` drops from `~68L` to `~40L`.

#### `application/outbound_delivery.py` (new flat sibling, `~252L`)
Imports: `from __future__ import annotations`, `collections.abc.{Awaitable, Callable}`, `typing.Any`, `shared.alerts.{AlertPayload, AlertSink}`, `shared.logging.get_logger`, `messaging_gateway.domain.entities.ProviderSendResult`, `messaging_gateway.domain.messages.SendMessageCommand as DomainSendMessageCommand`, `messaging_gateway.ports.clients.MediaStorageClient`, `messaging_gateway.ports.providers.ChannelAdapter`. (No import from `send_message_use_case.py`, avoiding any circular import.)

Module attributes: `logger = get_logger("messaging_gateway.outbound")` (exact original logger name), `_ALERTING_MEDIA_STATUSES = frozenset({"Service Disabled", "Storage Unavailable"})`.

1. **`build_outbound_envelope(*, status: str, trace_id: str, message_id: str, used_text_fallback: bool, provider_message_id: str | None = None, error_code: str | None = None, error_message: str | None = None) -> dict[str, Any]`** (`~24L`, CC `2`):
   - Moved verbatim from `_build_envelope`.
2. **`metric_key_for_outbound_status(status: str) -> str`** (`~8L`, CC `4`):
   - Moved verbatim from `_metric_key_for_status`.
3. **`safe_emit_alert(alert_sink: AlertSink, payload: AlertPayload) -> None`** (`~9L`, CC `2`):
   - Moved verbatim from `SendMessageUseCase._safe_emit_alert` (catches `Exception`, logs `"alert_emit_failed"` with `category` and `error_type`).
4. **`safe_call_provider(op: Callable[[], Awaitable[ProviderSendResult]]) -> ProviderSendResult`** (`~10L`, CC `2`):
   - Moved verbatim from `SendMessageUseCase._safe_call_provider` (never retries; maps `Exception` to `ProviderSendResult(status="Uncertain", failure_reason=f"transport_error:{type(exc).__name__}")`).
5. **`fallback_or_fail(*, adapter: ChannelAdapter, normalized_user_id: str, fallback_text: str | None, failure_reason: str) -> tuple[ProviderSendResult, bool]`** (`~16L`, CC `2`):
   - Moved verbatim from `SendMessageUseCase._fallback_or_fail` (if `fallback_text`, calls `safe_call_provider(lambda: adapter.send_text(normalized_user_id, fallback_text))` and returns `(res, res.status == "Accepted")`; else returns `(ProviderSendResult(status="Failed", failure_reason=failure_reason), False)`).
6. **`_emit_media_error_alert(alert_sink: AlertSink, *, message: str, context: dict[str, Any]) -> None`** (`~16L`, CC `1`):
   - Private helper calling `await safe_emit_alert(alert_sink, AlertPayload(service="messaging-gateway", severity="error", category="media_storage_outbound_error", message=message, context=context))`.
7. **`_download_outbound_media(*, media_storage_client: MediaStorageClient, alert_sink: AlertSink, media_id: str, trace_id: str, default_mime_type: str) -> tuple[bytes, str] | tuple[None, str]`** (`~43L`, CC `4` / `6` w/ `or`):
   - Calls `await media_storage_client.get_temp_link(media_id=media_id, trace_id=trace_id)` (intentionally **not** wrapped in `try/except`, preserving `C4.1-27(a)` baseline verbatim).
   - If `temp.status != "Success" or not temp.download_url`: emits `_emit_media_error_alert` only when `temp.status in _ALERTING_MEDIA_STATUSES` (exact original message & context keys: `trace_id`, `media_id`, `status`), then returns `(None, temp.error_code or temp.status)`.
   - Calls `await media_storage_client.download_temp_bytes(download_url=temp.download_url, trace_id=trace_id)`.
   - If `not dl.ok or dl.data is None`: emits `_emit_media_error_alert` (exact original message `"media-storage outbound download failed"` & context keys: `trace_id`, `media_id`, `error`), then returns `(None, dl.error_code or "Storage Unavailable")`.
   - Extracts `media_bytes = dl.data`, `mime_type = dl.content_type or default_mime_type`, clears `dl.data = None`, returns `(media_bytes, mime_type)`.
8. **`fetch_and_send_media(*, adapter: ChannelAdapter, media_storage_client: MediaStorageClient, alert_sink: AlertSink, media_id: str, trace_id: str, normalized_user_id: str, default_mime_type: str, fallback_text: str | None, sender: Callable[[bytes, str], Awaitable[ProviderSendResult]]) -> tuple[ProviderSendResult, bool]`** (`~45L`, CC `3`):
   - Awaits `media_bytes, mime_or_reason = await _download_outbound_media(...)`.
   - If `media_bytes is None`: returns `await fallback_or_fail(adapter=adapter, normalized_user_id=normalized_user_id, fallback_text=fallback_text, failure_reason=mime_or_reason)`.
   - Defines local `def _send_op(data: bytes = media_bytes) -> Awaitable[ProviderSendResult]: return sender(data, mime_or_reason)`; runs `try: res = await safe_call_provider(_send_op)` / `finally: del media_bytes` so downloaded bytes are discarded immediately.
   - Reuses `fallback_or_fail` on provider definite `Failed`: if `res.status == "Failed" and fallback_text`, returns `await fallback_or_fail(adapter=adapter, normalized_user_id=normalized_user_id, fallback_text=fallback_text, failure_reason=res.failure_reason or "Send Failed")` (identical behaviour: calls `safe_call_provider(send_text(fallback_text))` and returns `(fb_res, fb_res.status == "Accepted")`).
   - Otherwise returns `(res, False)`.
9. **`dispatch_to_provider(*, adapter: ChannelAdapter, media_storage_client: MediaStorageClient, alert_sink: AlertSink, domain_cmd: DomainSendMessageCommand, trace_id: str, normalized_user_id: str) -> tuple[ProviderSendResult, bool]`** (`~42L`, CC `3`):
   - Uses `domain_cmd` (already populated from `cmd` in `_prepare_command`) to avoid importing `SendMessageCommand` back from `send_message_use_case.py`.
   - `msg_type = domain_cmd.message_type.strip().lower()`.
   - `"text"`: calls `safe_call_provider(lambda: adapter.send_text(normalized_user_id, domain_cmd.text or ""))`, returns `(res, False)`.
   - `"interactive"`: `assert domain_cmd.interactive is not None`, calls `safe_call_provider(lambda: adapter.send_interactive(normalized_user_id, interactive))`, returns `(res, False)`.
   - Otherwise: `assert domain_cmd.media_id is not None`, `is_voice = msg_type == "voice"`, defines inner `def _send_media(data: bytes, mime: str) -> Awaitable[ProviderSendResult]:` dispatching `adapter.send_voice(normalized_user_id, data, mime)` if `is_voice` else `adapter.send_image(normalized_user_id, data, mime, domain_cmd.caption)` (avoids `ruff` `E731` lambda assignment and preserves `CHG-004` Out-of-scope #9 implicit `else` → `"image"` verbatim), then returns `await fetch_and_send_media(...)` with `default_mime_type="audio/ogg" if is_voice else "image/png"`, `fallback_text=domain_cmd.fallback_text if is_voice else None`, `sender=_send_media`.

#### `application/send_message_use_case.py` (in-place split/decomposition, `~360L`)

10. **`SendMessageCommand`** (`@dataclass(slots=True)`, unchanged lines 38–50): stays in `application/send_message_use_case.py` per `CHG-004/change.md` §Stays the same.
11. **`_PreparedSend`** (`@dataclass(slots=True)`, `~8L`):
    - Fields: `adapter: ChannelAdapter`, `channel: str`, `normalized_user_id: str`, `masked_user_id: str`, `domain_cmd: DomainSendMessageCommand`.
12. **`SendMessageUseCase.__init__`** (unchanged): keeps `self._media_storage_client` and `self._alert_sink` attribute names verbatim; `execute` and `_emit_uncertain_alert` read those attributes at call time so test monkey-patches (`test_4_2_fix1_integration.py:153`, `test_4_2_outbound_receipts_pruning_integration.py:444,652`) continue to work seamlessly.
13. **`SendMessageUseCase.execute(self, cmd: SendMessageCommand) -> dict[str, Any]`** (`~40L`, CC `5`):
    - `started = time.monotonic()`; `prep = self._prepare_command(cmd)`; `now = self._clock()`; `message_id = generate_id("msg_")`; `window_hours = prep.adapter.session_window_hours`.
    - Awaits `replay, is_blocked, window_open = await self._reserve_and_check_window(cmd=cmd, prep=prep, message_id=message_id, now=now, window_hours=window_hours)`.
    - If `replay is not None`: returns `replay`.
    - If `is_blocked or not window_open`: returns `await self._finish_blocked_or_closed(cmd, prep, message_id, is_blocked, window_hours, started)`.
    - Outside any DB transaction: awaits `send_result, used_fallback = await dispatch_to_provider(adapter=prep.adapter, media_storage_client=self._media_storage_client, alert_sink=self._alert_sink, domain_cmd=prep.domain_cmd, trace_id=cmd.trace_id, normalized_user_id=prep.normalized_user_id)`.
    - `error_code, error_message = self._error_for_send_status(send_result)`.
    - Awaits `envelope = await self._finish(cmd=cmd, prep=prep, message_id=message_id, status=send_result.status, provider_message_id=send_result.provider_message_id, used_text_fallback=used_fallback, failure_reason=send_result.failure_reason, error_code=error_code, error_message=error_message, started=started)`.
    - If `send_result.status == "Uncertain"`: awaits `self._emit_uncertain_alert(cmd, prep, message_id, send_result)`.
    - Returns `envelope`.
14. **`SendMessageUseCase._prepare_command(self, cmd: SendMessageCommand) -> _PreparedSend`** (`~27L`, CC `1`):
    - Resolves `adapter = self._adapter_registry.get(cmd.channel)`, reads `channel = adapter.channel_name`, normalizes `normalized_user_id = adapter.normalize_user_id(cmd.channel_user_id)`, computes `masked_user_id = mask_channel_user_id(normalized_user_id)`, constructs `domain_cmd = DomainSendMessageCommand(...)` with exact original `cast(Literal["text", "voice", "image", "interactive"], cmd.message_type)` and fields, calls `adapter.validate_outbound(domain_cmd)`, and returns `_PreparedSend(...)`.
15. **`SendMessageUseCase._reserve_and_check_window(self, *, cmd: SendMessageCommand, prep: _PreparedSend, message_id: str, now: datetime, window_hours: int | None) -> tuple[dict[str, Any] | None, bool, bool]`** (`~35L`, CC `5` / `7` w/ `and`):
    - Short DB transaction 1: calls `uow.outbound.try_reserve_pending(OutboundMessage(...))`.
    - If `not reserved`: returns `await self._replay_or_conflict(uow, cmd.idempotency_key)`.
    - Checks `is_blocked = await uow.blocklist.exists(prep.normalized_user_id)` and (when `not is_blocked and window_hours is not None`) reads `uow.sessions.get(prep.channel, prep.normalized_user_id)` to evaluate `now < session.last_inbound_at + timedelta(hours=window_hours)`.
    - Commits `uow` and returns `(None, is_blocked, window_open)`.
16. **`SendMessageUseCase._replay_or_conflict(uow: GatewayUnitOfWork, idempotency_key: str) -> tuple[dict[str, Any], bool, bool]`** (`@staticmethod`, `~26L`, CC `4`):
    - Reads `existing = await uow.outbound.get_by_idempotency_key(idempotency_key)` and commits `uow`.
    - Raises `DomainError(http_status=409, domain_status="Conflict", message="A request with this idempotency key is already in flight", code="IDEMPOTENCY_CONFLICT")` when `existing is None or existing.status == "Pending"`.
    - Returns `(existing.response_json, False, False)` when `existing.response_json is not None`, else builds fallback envelope via `build_outbound_envelope(...)` and returns `(envelope, False, False)`.
17. **`SendMessageUseCase._finish_blocked_or_closed(self, cmd: SendMessageCommand, prep: _PreparedSend, message_id: str, is_blocked: bool, window_hours: int | None, started: float) -> dict[str, Any]`** (`~23L`, CC `3`):
    - Blocked: `status="Failed"`, `failure_reason=error_code="Blocked"`, `error_message="Recipient is blocked"`.
    - Window closed: `status="Window Closed"`, `failure_reason=error_code="Window Closed"`, `error_message=f"{window_hours}-hour customer service window is closed"`.
    - Delegates to `await self._finish(..., provider_message_id=None, used_text_fallback=False, started=started)`.
18. **`SendMessageUseCase._error_for_send_status(send_result: ProviderSendResult) -> tuple[str | None, str | None]`** (`@staticmethod`, `~10L`, CC `3`):
    - `"Failed"`: `(send_result.failure_reason or "Send Failed", send_result.failure_reason or "Provider rejected message")`.
    - `"Uncertain"`: `("Uncertain", send_result.failure_reason or "Send outcome unknown")`.
    - Otherwise: `(None, None)`.
19. **`SendMessageUseCase._emit_uncertain_alert(self, cmd: SendMessageCommand, prep: _PreparedSend, message_id: str, send_result: ProviderSendResult) -> None`** (`~25L`, CC `1`):
    - Calls `await safe_emit_alert(self._alert_sink, AlertPayload(service="messaging-gateway", severity="critical", category="outbound_send_uncertain", message="Outbound message send outcome uncertain; no automatic retry performed", context={"trace_id": cmd.trace_id, "turn_id": cmd.turn_id, "message_id": message_id, "channel": prep.channel, "channel_user_id": prep.masked_user_id, "failure_reason": send_result.failure_reason}))`.
20. **`SendMessageUseCase._finish`**, **`_settle`**, **`_log_outcome`** (`~32L`, `~37L`, `~19L`; CC `1`, `3`, `1`):
    - `_finish` calls `build_outbound_envelope`, `await self._settle(...)`, `self._metrics.inc(metric_key_for_outbound_status(status))`, and `self._log_outcome(...)`. `_settle` logic is unchanged verbatim; `_finish` and `_log_outcome` accept `prep: _PreparedSend` (same exact field values passed into `_settle` and `logger.info`).

### Unchanged layers & files
- `api/`, `domain/`, `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All other files in `application/` (including `_helpers.py`, `burst_enqueue.py` / `ingest_webhook_use_case.py` from `C4.12`, `burst_notifications.py` / `flush_burst_use_case.py` from `C4.11`, `dispatch_outbox_use_case.py` from `C4.9`, and `fetch_voice_media_use_case.py` from `C4.10`).
- All 19 `src/` files modified/added by `C4.2`–`C4.12`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).
- `docs/tech/services/messaging-gateway.md` §3a (already lists `outbound_delivery.py`).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & layer contracts (`00-baseline.md` §4–§7, `01-code-architecture.md` §3, `02-orchestration.md` §3–§5, `messaging-gateway.md` §3a/§3b/§4.8/§5.3/§6.5/§7.2/§9/§10/§11, `messaging-gateway.yaml`, `REQ-MSG-006`, `REQ-MSG-008`, `REQ-MSG-011`, `REQ-MSG-013`, `REQ-MSG-021..026`, `REQ-MSG-028`, `D-006`, `D-007`, `D-009`, `D-011`, `D-012`, `D-014`, `D-024`, `D-025`, `D-077`, `D-095`):**
  - Exact outbound execution order preserved: normalize & validate (`404`/`400`/`422`) → reserve-first `Pending` idempotency tx (`409` on concurrent `Pending`, replay on settled) → blocklist (`200 Failed`, `failure_reason="Blocked"`) → session window check (`200 Window Closed`, global pause allowed) → external ephemeral media relay (temp link + download + discard bytes in `finally`, `C4.1-27(a)` baseline with no new `try/except` around `get_temp_link`) → channel send (no retry on `Uncertain` + `critical`/`outbound_send_uncertain` alert; `fallback_or_fail` reused on provider `Failed` for `voice` w/ `fallback_text`; `last_activity_at` updated on `Accepted`).
  - `SendMessageCommand` stays in `application/send_message_use_case.py`; `_media_storage_client` and `_alert_sink` attribute names stay intact on `SendMessageUseCase`.
  - Exact `self._clock()`, `generate_id("msg_")`, `metrics.inc(...)`, `AlertPayload` fields, and `structlog` logger/event/field names stay unchanged.
  - Zero `"whatsapp"` literals or imports outside `adapters/providers/whatsapp/` and `bootstrap.py` (`test_c1_2_provider_isolation_unit.py`).
  - Neither `send_message_use_case.py` nor new `outbound_delivery.py` imports `adapters`, `fastapi`, `sqlalchemy`, or `httpx` (`import-linter` contracts in `pyproject.toml`).
  - Zero raw message text, internal temp download URLs, media bytes, access tokens, or internal API keys logged.
- **Callers verified via `git grep`:**
  - `api/router.py:18`: imports `SendMessageCommand` only.
  - `bootstrap.py:56-57, 88, 132, 250`: imports, stores, and constructs `SendMessageUseCase`.
  - Tests importing `SendMessageUseCase` / mutating attributes: `test_c1_2_webhooks_and_config_contract.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_4_2_fix1_integration.py:153` (`._media_storage_client`), `test_4_2_outbound_receipts_pruning_integration.py:444,652` (`._alert_sink`).
  - Module-private helpers (`_ALERTING_MEDIA_STATUSES`, `_build_envelope`, `_metric_key_for_status`) and private methods (`_safe_emit_alert`, `_dispatch_to_provider`, `_fetch_and_send_media`, `_fallback_or_fail`, `_safe_call_provider`, `_finish`): zero references outside `send_message_use_case.py`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.13/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Create `services/messaging-gateway/src/messaging_gateway/application/outbound_delivery.py` with the 8 approved functions plus `_emit_media_error_alert` as specified in §1.
   - Edit `services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py` to update imports, remove moved constants/helpers/methods, add `_PreparedSend`, extract `_prepare_command`, `_reserve_and_check_window`, `_replay_or_conflict`, `_finish_blocked_or_closed`, `_error_for_send_status`, and `_emit_uncertain_alert`, and simplify `execute`, `_finish`, and `_log_outcome`.
3. **Verification (`test-runner`, covering `C4.13-01`..`C4.13-08`):**
   - `C4.13-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_24`, `c4_1_25`, `c4_1_26`, `c4_1_27_28`, `c4_1_36`, `c4_1_37`).
   - `C4.13-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.13-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, confirming new `outbound_delivery.py` passes `test_c1_2_provider_isolation_unit.py` AST checks).
   - `C4.13-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py` (expect exit `0`, `PASSED`; `source files: 57 -> 58`; `big_file` drops `2 -> 1`, leaving only `adapters/db/repositories.py`; `long_function` drops `3 -> 1` vs baseline `20`, leaving only `SqlAlchemyBurstRepository.claim_due_bursts`; `complex` drops `1 -> 0` vs baseline `10`; `unused`, `duplicate`, `noop`, `stub_class` stay `0`; `test_only` stays `1`; zero findings on `send_message_use_case.py` or `outbound_delivery.py`).
   - `C4.13-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py`, `services/messaging-gateway/src/messaging_gateway/application/outbound_delivery.py`, and `git status --short services/messaging-gateway/src/` (confirm only those 2 files change for `C4.13`, all 19 prior `C4.2`–`C4.12` `src/` edits remain intact, flat inside `application/`, `SendMessageCommand` and `_media_storage_client`/`_alert_sink` attribute names preserved, exact approved helpers + documented private helpers present, `fallback_or_fail` reused on provider `Failed`, reserve-first idempotency / no-retry `Uncertain` / `finally` media discard / `C4.1-27(a)` baseline / out-of-scope #9/#10/#11 preserved verbatim, zero `"whatsapp"` literals/imports, zero `fastapi`/ORM/`httpx` imports, zero raw message text / temp URL / media byte / secret logging).
   - `C4.13-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.13-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.13-08` *(optional in `C4.13`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. The target (`send_message_use_case.py`: file length `549L`, `execute` `167L`/CC `11`, `_fetch_and_send_media` `78L`), the new flat sibling (`application/outbound_delivery.py`), the approved names (`build_outbound_envelope`, `metric_key_for_outbound_status`, `safe_emit_alert`, `safe_call_provider`, `fallback_or_fail`, `_download_outbound_media`, `fetch_and_send_media`, `dispatch_to_provider`, `_prepare_command`, `_reserve_and_check_window`, `_error_for_send_status`, `_emit_uncertain_alert`), the 4 small cohesive private helpers (`_emit_media_error_alert`, `_PreparedSend`, `_replay_or_conflict`, `_finish_blocked_or_closed`, required to keep every function ≤50L and the file ≤400L under `ruff format`), zero-test-unlock scope, and strictly behaviour-preserving constraints are settled by `CHG-004/change.md`, `D-095`, `docs/tech/services/messaging-gateway.md` §3a, `send_message_use_case.py`, and `C4.13/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope items #9, #10, #11** (`CHG-004/change.md` §Out of scope): implicit `else` → `"image"` in `dispatch_to_provider`, duplicate class name `SendMessageCommand` in `domain/messages.py` and `application/send_message_use_case.py`, magic `timeout=3.0` constants, and temp-link alerting asymmetry (`C4.1-27(a)` baseline — no new `try/except` around `media_storage_client.get_temp_link`) all stay verbatim per `D-095`.
- **No new behaviour tests** (per `C4.13/cases.md` and `D-095`; unexercised `send_message_use_case.py:513->526` branch where `Accepted` occurs with session row `None` remains deferred).
- **No new subfolders** (keeps `outbound_delivery.py` flat inside `application/`).
- **No edits to any of the 19 `src/` files modified/added by `C4.2`–`C4.12` or any other `src/` file** (`adapters/db/repositories.py` is deferred to `C4.14`).
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No edits to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md` (already lists `outbound_delivery.py`), `docs/build/changes/CHG-004/change.md` (helper-list drift carried forward to `C4.15`), `README.md`, or `.codebase-kb/`.**
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
