# Task C4.6 — Plan: Decompose `whatsapp/media.py` & `whatsapp/adapter.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.6/cases.md` (`C4.6-01`..`C4.6-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.5` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 9 unique `src/` files modified across `C4.2`–`C4.5`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 9 modified `src/` files.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only 2 existing adapter modules under `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` change. Verified against the current working tree (`code_health.py`: `55` files, `7198` lines, `2` big files, `16` long functions, `9` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.6` |
| :--- | :---: | :---: | :---: |
| `whatsapp/media.py::resolve_whatsapp_media_download` | `73L` (line `30`) | `73L` (line `30`) | `~27L`, CC `2` |
| `whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` | `53L` (line `117`) | `53L` (line `117`) | `~22L`, CC `3` |

### Adapters layer (`adapters/providers/whatsapp/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py` (`147L`) | Extract module-level `_parse_media_resolve_response` | Keep `filename_for_mime` and `upload_whatsapp_media_bytes` untouched. Extract `_parse_media_resolve_response(resp, *, auth_header)` (`~39L`, CC `≤7`) and simplify `resolve_whatsapp_media_download` (`~27L`, CC `2`) to perform `client.get(...)`, handle `(httpx.HTTPError, httpx.InvalidURL)`, and delegate response parsing. Collapse the consecutive `>= 500` and `not (200 <= status_code < 300)` returns into one `not (200 <= status_code < 300)` branch with `retryable=resp.status_code >= 500` (exact same mapping across all status codes, including `429 -> retryable=False`). Projected: `~143L`. |
| `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py` (`276L`) | Extract `_messages_request_target` and `_parse_send_success_response` on `WhatsAppAdapter` | Keep `__init__`, `_acquire_client`, `normalize_user_id`, `validate_outbound`, `verify_challenge`, `verify_webhook_signature`, `parse_webhook`, `resolve_media_download`, `send_text`, `_upload_and_send_media`, `send_voice`, `send_image`, and `send_interactive` untouched. Add `_messages_request_target(self) -> tuple[str, dict[str, str]]` (`~10L`, CC `1`), shared by `_post_message_payload` and `mark_read_and_typing`. Add `_parse_send_success_response(self, resp, *, action_name) -> ProviderSendResult` (`~23L`, CC `≤8`). Shrink `_post_message_payload` to `~22L` (CC `3`) and `mark_read_and_typing` from `34L` to `~26L` (CC `3`). Projected: `~285L`. |

### Exact Helper & Method Design (strictly behaviour-preserving, `mypy --strict` clean)

1. **`media.py::_parse_media_resolve_response`** (`~39L`, CC `≤7`)
   ```python
   def _parse_media_resolve_response(
       resp: httpx.Response, *, auth_header: str
   ) -> MediaResolveResult:
       """Parse a Graph API media-metadata response without raising."""
       if not (200 <= resp.status_code < 300):
           return MediaResolveResult(
               ok=False,
               retryable=resp.status_code >= 500,
               error_code=f"http_{resp.status_code}",
               source=None,
           )
       try:
           data = resp.json()
       except ValueError:
           return MediaResolveResult(
               ok=False,
               retryable=False,
               error_code="invalid_json",
               source=None,
           )
       raw_url = data.get("url") if isinstance(data, dict) else None
       if not raw_url or not str(raw_url).strip():
           return MediaResolveResult(
               ok=False,
               retryable=False,
               error_code="missing_media_url",
               source=None,
           )
       mime_type = str(data.get("mime_type") or "audio/ogg")
       return MediaResolveResult(
           ok=True,
           retryable=False,
           error_code=None,
           source=MediaSourceInfo(
               source_url=str(raw_url),
               auth_header=auth_header,
               mime_type=mime_type,
           ),
       )
   ```
   - Status-code equivalence: `<200` and `300..499` (incl. `404`, `429`) → `ok=False, retryable=False, error_code=f"http_{resp.status_code}"`; `>=500` → `ok=False, retryable=True, error_code=f"http_{resp.status_code}"`; `200..299` → JSON/URL parsing unchanged.
   - `resolve_whatsapp_media_download` (`~27L`, CC `2`): builds `url` and `auth_header`, calls `await client.get(url, headers={"Authorization": auth_header})`, keeps exact `except (httpx.HTTPError, httpx.InvalidURL)` warning log (`"whatsapp_media_resolve_http_error"`, `channel="whatsapp"`, `error_type=type(exc).__name__`) and `retryable=not isinstance(exc, httpx.InvalidURL)` return, then returns `_parse_media_resolve_response(resp, auth_header=auth_header)`.

2. **`adapter.py::WhatsAppAdapter._messages_request_target`** (`~10L`, CC `1`)
   ```python
   def _messages_request_target(self) -> tuple[str, dict[str, str]]:
       """Build Graph API messages endpoint URL and auth/JSON headers."""
       url = f"{self._api_base_url}/{self._api_version}/{self._phone_number_id}/messages"
       headers = {
           "Authorization": f"Bearer {self._access_token}",
           "Content-Type": "application/json",
       }
       return url, headers
   ```
   - Called by both `_post_message_payload` and `mark_read_and_typing`, removing the duplicated URL/header construction with zero change to URL, headers, or token handling.

3. **`adapter.py::WhatsAppAdapter._parse_send_success_response`** (`~23L`, CC `≤8`)
   ```python
   def _parse_send_success_response(
       self, resp: httpx.Response, *, action_name: str
   ) -> ProviderSendResult:
       """Parse a 2xx Graph API messages response without raising."""
       try:
           data = resp.json() if resp.content else {}
       except ValueError:
           logger.warning(
               f"whatsapp_{action_name}_malformed_2xx_body",
               channel=self.channel_name,
               status_code=resp.status_code,
           )
           return ProviderSendResult(status="Accepted", provider_message_id=None)
       messages = data.get("messages") if isinstance(data, dict) else None
       provider_msg_id = None
       if isinstance(messages, list) and messages and isinstance(messages[0], dict):
           raw_id = messages[0].get("id")
           if raw_id is not None:
               provider_msg_id = str(raw_id)
       return ProviderSendResult(
           status="Accepted",
           provider_message_id=provider_msg_id,
       )
   ```
   - `_post_message_payload` (`~22L`, CC `3`): calls `url, headers = self._messages_request_target()`, preserves `async with self._acquire_client() as client:` and `except httpx.TransportError` (`status="Uncertain"`, `failure_reason=f"transport_error:{type(exc).__name__}"`, warning `f"whatsapp_{action_name}_uncertain"`), delegates `200 <= resp.status_code < 300` to `self._parse_send_success_response(resp, action_name=action_name)`, and returns `ProviderSendResult(status="Failed", failure_reason=f"http_{resp.status_code}")` otherwise.
   - `mark_read_and_typing` (`~26L`, CC `3`): replaces duplicated URL/header dict with `url, headers = self._messages_request_target()`, keeps `body`, `_acquire_client(3.0)`, `except (httpx.HTTPError, httpx.InvalidURL)` warning `"whatsapp_typing_failed"`, and non-`2xx` warning `"whatsapp_typing_non_2xx"` untouched.

### Unchanged layers & files
- `adapters/providers/whatsapp/__init__.py`, `fake.py`, `payloads.py`, `settings.py`, `webhook.py`.
- `api/`, `application/` (incl. `show_activity_use_case.py`), `domain/`, `ports/`, `adapters/clients/`, `adapters/db/`, `adapters/providers/registry.py`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All 9 `src/` files modified by `C4.2`–`C4.5`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Provider & runtime contracts (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `02-orchestration.md`, `messaging-gateway.md` §3a/§6.1/§6.5/§9/§10, `D-014`, `D-077`, `D-080`, `D-081`, `D-095`):**
  - `resolve_whatsapp_media_download` signature and `MediaResolveResult` mapping unchanged (called by `adapter.py:109` and `tests/unit/test_c1_2_fix1_unit.py:30`).
  - `WhatsAppAdapter` public methods, `mark_read_and_typing` signature (called by `show_activity_use_case.py:39`), `GATEWAY_WHATSAPP__TIMEOUT_SEC` (`9.0s` default), `mark_read_and_typing` `3.0s` timeout, upload-failure retryability, send-timeout `Uncertain` with 0 retries, `httpx.HTTPError` + `httpx.InvalidURL` catches (`D-081`), zero temp-link exposure, and zero raw message/body/access-token logging are all unchanged.
- **Layer & provider-isolation boundaries (`REQ-MSG-028`, `D-011`, `D-012`, `D-077`, `D-080`):** Zero new imports; all helpers stay strictly inside `adapters/providers/whatsapp/` (`test_c1_2_provider_isolation_unit.py` and `import-linter` unaffected).
- **Callers verified via `git grep`:** `_post_message_payload` is called only inside `adapter.py` (lines `173`, `201`, `241`); `resolve_whatsapp_media_download` is called only in `adapter.py:109` and `tests/unit/test_c1_2_fix1_unit.py:30`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.6/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py` (extract `_parse_media_resolve_response`, delegate from `resolve_whatsapp_media_download`).
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py` (extract `_messages_request_target` and `_parse_send_success_response`, reuse in `_post_message_payload` and `mark_read_and_typing`).
3. **Verification (`test-runner`, covering `C4.6-01`..`C4.6-08`):**
   - `C4.6-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs, incl. `c4_1_34_whatsapp_adapter.json`).
   - `C4.6-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.6-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, incl. `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_c1_2_fix1_unit.py`, `test_c1_2_webhooks_and_config_contract.py`, and `test_fake_whatsapp_media_url.py`).
   - `C4.6-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py::resolve_whatsapp_media_download --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` (expect exit `0`, `PASSED`, `long_function` drops `16 -> 14` vs baseline `20`, `complex` stays `9` vs baseline `10`, `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `test_only` stays `1`, zero new findings on new/updated helpers).
   - `C4.6-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` and `git status --short services/messaging-gateway/src/` (confirm only `media.py` and `adapter.py` change for `C4.6`, prior `C4.2`–`C4.5` edits remain intact, all 3 approved helpers extracted, `httpx.HTTPError`/`InvalidURL` catches, `MediaResolveResult` mapping incl. `429 -> retryable=False`, send-timeout `Uncertain`/0-retry, `mark_read_and_typing` swallowing, zero temp-link exposure, and zero raw-body/token logging preserved).
   - `C4.6-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.6-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.6-08` *(optional in `C4.6`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None blocking `C4.6`. All target functions, approved helpers (`_parse_media_resolve_response`, `_messages_request_target`, `_parse_send_success_response`), zero-test-unlock scope, and behaviour-preserving constraints are settled by `CHG-004/change.md`, `D-095`, and `C4.6/cases.md`.

- **Factual note (non-blocking — resolved by `D-095` and locked golden recording):** `C4.6/cases.md` lines 29 and 42 summarize `resolve_media_download` prose as "`429/500/timeout retryable`" (drafted without reading `media.py`). Both the existing code (`media.py:58-71`) and the locked golden snapshot (`services/messaging-gateway/tests/contract/golden/c4_1_34_whatsapp_adapter.json:421-426`) return `{"ok": false, "retryable": false, "error_code": "http_429", "source": null}` — only `>= 500` and non-`InvalidURL` HTTP errors are retryable. Per `D-095` (strictly behaviour-preserving), this plan keeps `retryable=resp.status_code >= 500` (`429 -> retryable=False`) so `C4.1-34` passes verbatim. (`docs/tech/services/messaging-gateway.md` only specifies `429` as retryable for `DispatchOutboxUseCase` callbacks on lines 514–515, not for `resolve_media_download`.)

---

## 5. Deliberately Not Being Done

- **No change to `resolve_whatsapp_media_download` `429` retryability** (stays `retryable=False` to match existing code and locked `c4_1_34_whatsapp_adapter.json`; changing it would be a behaviour change outside `CHG-004`).
- **No widening of `except httpx.TransportError` in `_post_message_payload`** and **no change to `timeout=3.0` in `mark_read_and_typing`** (behaviour-preserving per `D-095` and `CHG-004/change.md` §Out of scope #11).
- **No edit to `ShowActivityUseCase`** (`CHG-004/change.md` §Out of scope #7: reporting `{"sent": True}` on swallowed adapter errors is explicitly deferred).
- **No edits to `whatsapp/payloads.py` (`C4.7`), `whatsapp/webhook.py` (`C4.8`), `whatsapp/fake.py`, `whatsapp/settings.py`, `whatsapp/__init__.py`, or any of the 9 `src/` files modified by `C4.2`–`C4.5`.**
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No new files, subfolders, or dependencies**, and no changes to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
