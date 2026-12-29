# C1.2-fix1 Implementation Plan — Fix typing sent flag, httpx.HTTPError catch, test gaps & C1 docs

## Files to Create or Change (by layer)

### Application layer
- `services/messaging-gateway/src/messaging_gateway/application/show_activity_use_case.py`
  - Return `{"sent": False}` inside the `except Exception as exc:` branch after logging `activity_typing_failed` (keep HTTP `200`, `status="Success"`).

### Adapters layer (`whatsapp` provider)
- `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py`
  - In `resolve_whatsapp_media_download`, widen `except httpx.TransportError as exc:` to `except httpx.HTTPError as exc:` so invalid URLs (`httpx.InvalidURL`) and other client-side `httpx` errors return `MediaResolveResult(ok=False, retryable=False if isinstance(exc, httpx.InvalidURL) else True, error_code=type(exc).__name__, source=None)` without raising.
  - Keep `upload_whatsapp_media_bytes` unchanged (outside `C1.2-fix1` scope).
- `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py`
  - In `WhatsAppAdapter.mark_read_and_typing`, widen `except httpx.TransportError as exc:` to `except httpx.HTTPError as exc:` so `httpx.InvalidURL` and similar errors are logged and swallowed gracefully (best-effort).

### Config & Docs
- `docs/tech/services/messaging-gateway.md` (§12)
  - Update `DEFAULT_CHANNEL` row: `Required: No`, `Default: ""` (resolved to `"whatsapp"` in `bootstrap.py` per `D-080`).
  - Add `GATEWAY_WHATSAPP__TIMEOUT_SEC` row (`Required: No`, `Default: 9.0`, description referencing `WhatsAppSettings`).
- `.env.example`
  - Add `GATEWAY_WHATSAPP__TIMEOUT_SEC=9.0` under `# messaging-gateway Service (P9 / CHG-001)`.

### Tests (step 2, after approval, via `tests_lock.py`)
- New file: `services/messaging-gateway/tests/unit/test_c1_2_fix1_unit.py`
  - `C1.2-fix1#02`: `resolve_whatsapp_media_download` returns `MediaResolveResult(ok=False, ...)` on `httpx.InvalidURL`.
  - `C1.2-fix1#03`: `WhatsAppAdapter.mark_read_and_typing` swallows `httpx.InvalidURL` without raising.
  - `C1.2-fix1#06`: asserts `docs/tech/services/messaging-gateway.md` §12 and `.env.example` document `DEFAULT_CHANNEL` (`D-080`) and `GATEWAY_WHATSAPP__TIMEOUT_SEC`.
- Unlock, edit, and re-lock:
  - `services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py`
    - `test_chg_001_same_4_show_activity_tolerates_typing_error`: add `assert resp.json()["data"]["sent"] is False` (`C1.2-fix1#01`).
    - `test_chg_001_4_mock_sms_provider_works_end_to_end`: add valid authenticated `POST /v1/webhooks/sms` (`200`, `status="Success"`) and `GET /v1/users/sms/sms:%20Alice%20/reachability` (`200`, `reachable=True`, `reason="Window Open"`) (`C1.2-fix1#04`).
  - `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py`
    - `test_messaging_gateway_19_unknown_channel_404_across_endpoints`: add `POST /v1/admin/blocklist` and `POST /v1/admin/allowlist` with `channel` omitted using a fake in-memory admin UoW, asserting HTTP `200` and normalized `"919876543210"` (`C1.2-fix1#05`).

## Contracts, Tables & Migrations
- No database tables or Alembic migrations changed.
- No OpenAPI YAML changes required (`POST /v1/activity/typing` already documents `data: {"sent": true|false}` in `messaging-gateway.md` §5.4).
- No new dependencies.

## Order of Work
1. Approve `cases.md` and `plan.md` → status `approved`.
2. In test-writing step (`approved` → `tests_written`): create `test_c1_2_fix1_unit.py`, unlock & edit the 2 C1.2 test files, verify failing tests (`#01`, `#02`, `#03`, `#06`), and lock all test files with `tests_lock.py`.
3. In implement step (`tests_written` → `testing`): apply the 3 minimal code edits and 2 doc/env edits.
4. Run `test-runner` (unit, contract, lint, and integration tests if Postgres `:5433` is available).
5. Run `quality-reviewer` if needed, write `report.md`, and complete `C1.2-fix1#08` human check on a host with Docker + Postgres before closing `C1`.

## Deliberately Not Done
- Changing `ChannelAdapter.mark_read_and_typing` return type from `None` to `bool` (not requested by `D-081` and would touch all adapter implementations and mocks).
- Touching `upload_whatsapp_media_bytes` (only `resolve_whatsapp_media_download` and `mark_read_and_typing` were flagged in `verify.md` and `D-081`).
- Changing `docs/build/changes/CHG-001/change.md` `Status:` to `verified` (that happens in `next` / `phase-verify` after `C1` is verified with Postgres + Docker).
- Touching `voice-speech` `2.3c-fix2` (deferred per `D-078`/`D-079`).

## Open Questions
None.
