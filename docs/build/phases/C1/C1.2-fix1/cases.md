# C1.2-fix1 Test Cases — Fix typing sent flag, httpx.HTTPError catch, test gaps & C1 docs

*Sources: `docs/build/phases/C1/verify.md`, `docs/build/changes/CHG-001/change.md`, `docs/tech/services/messaging-gateway.md` (§5.4, §5.6, §12), `docs/tech/DECISIONS.md` (`D-077`, `D-080`, `D-081`).*

## Case List

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C1.2-fix1#01` | `CHG-001#7`, `messaging-gateway.md` §5.4, `verify.md` LOW #1, `D-081` | unit | `ShowActivityUseCase` has a registered adapter whose `mark_read_and_typing()` raises `RuntimeError("typing endpoint down")`, and the user has a `last_inbound_provider_msg_id` | `POST /v1/activity/typing` is called | Returns HTTP `200`, `status="Success"`, and `data.sent == False` (does not claim `sent: True` when a provider error was caught and logged) |
| `C1.2-fix1#02` | `CHG-001#6`, `verify.md` LOW #3, `D-081` | unit | `resolve_whatsapp_media_download` is configured with a malformed `api_base_url` (or `httpx.AsyncClient.get` raises `httpx.InvalidURL`, a subclass of `httpx.HTTPError` not `httpx.TransportError`) | `resolve_whatsapp_media_download("media_123")` is awaited directly | Returns structured `MediaResolveResult(ok=False, retryable=..., error_code=..., source=None)` without raising an uncaught `httpx.InvalidURL` |
| `C1.2-fix1#03` | `CHG-001#7`, `verify.md` LOW #3, `D-081` | unit | `WhatsAppAdapter.mark_read_and_typing` encounters `httpx.InvalidURL` (a subclass of `httpx.HTTPError` not `httpx.TransportError`) | `adapter.mark_read_and_typing("919876543210", "wamid.in.1")` is awaited directly | Tolerates the error gracefully without raising an uncaught `httpx.InvalidURL` (best-effort) |
| `C1.2-fix1#04` | `CHG-001#4`, `REQ-MSG-028`, `verify.md` LOW #2, `D-081` | unit | Mock second `ChannelAdapter` (`sms`) is registered alongside `whatsapp` in `ChannelAdapterRegistry` with custom webhook auth header (`X-Sms-Token`), normalization (`sms: Alice ` → `alice`), and `session_window_hours=None` | (a) `POST /v1/webhooks/sms` is called with valid `X-Sms-Token` header and inbound SMS payload; (b) `GET /v1/users/sms/sms:%20Alice%20/reachability` is called with internal headers | (a) Returns HTTP `200` `{"status": "Success"}` (ingests using `sms` adapter's auth/parser/normalizer); (b) returns HTTP `200` `reachable=True, reason="Window Open"` (normalized ID, `session_window_hours=None`) |
| `C1.2-fix1#05` | `messaging-gateway#19`, `CHG-001#5`, `messaging-gateway.md` §5.6, `verify.md` LOW #2, `D-081` | contract | `messaging-gateway` app with `DEFAULT_CHANNEL=whatsapp` and `ChannelAdapterRegistry` containing `whatsapp` (plus an in-memory/fake UoW for admin repos) | `POST /v1/admin/blocklist` and `POST /v1/admin/allowlist` are called with `channel` **omitted** and `channel_user_id="+91 98765-43210"` | Both return HTTP `200` `status="Success"` and normalize the stored `channel_user_id` to `"919876543210"` using `DEFAULT_CHANNEL`'s adapter |
| `C1.2-fix1#06` | `messaging-gateway.md` §12, `D-080`, `D-081`, `verify.md` LOW #4 | contract | Repository files `docs/tech/services/messaging-gateway.md` and `.env.example` | Spec & `.env.example` are inspected | `messaging-gateway.md` §12 documents `DEFAULT_CHANNEL` default as `""` (resolved to `"whatsapp"` in `bootstrap.py`, `D-080`) and both `messaging-gateway.md` §12 and `.env.example` document `GATEWAY_WHATSAPP__TIMEOUT_SEC` (default `9.0`) |
| `C1.2-fix1#07` | `CHG-001#10`, `REQ-MSG-028`, `verify.md` HIGH, `D-081` | integration | Local Postgres `127.0.0.1:5433` is running | `uv run pytest services/messaging-gateway/tests/integration -v` | All 19 integration tests pass against Postgres with fakes (zero skipped/errored) |
| `C1.2-fix1#08` | `CHG-001`, `verify.md` HIGH & Human Checks, `D-081` | human | Host with Docker daemon and Postgres available | 1. Ensure `.env` uses `DEFAULT_CHANNEL=whatsapp` and `GATEWAY_WHATSAPP__*` vars (not legacy `WHATSAPP_*`).<br>2. Run `docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build`.<br>3. Check `GET /healthz` and `GET /readyz` on ports `:8001`–`:8007`.<br>4. Run `uv run pytest services/messaging-gateway/tests/integration -v` and `uv run pytest tests/e2e/ -v`. | All 7 services start cleanly, `messaging-gateway` runs `alembic upgrade head` with no errors, `/healthz` and `/readyz` return `200`, all 19 gateway integration tests pass (and E2E fake-mode results are recorded). |

## Stays the same
- `C1.2-fix1#01` also preserves best-effort behavior: `POST /v1/activity/typing` still returns HTTP `200` `status="Success"` on provider errors (never 500).
- `C1.2-fix1#04` keeps existing `CHG-001#4` checks passing (bad `X-Sms-Token` → `401`, valid send within 160 chars, 161 chars → `400`, typing routed to `sms`, `sms-voice:` idempotency key).
- `C1.2-fix1#05` keeps all 5 unknown-channel `404` checks passing.

## Locked Tests Affected (approval required before editing)

| Locked test file | Test function | Old assertion | New assertion |
| :--- | :--- | :--- | :--- |
| `services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py` | `test_chg_001_same_4_show_activity_tolerates_typing_error` | Only asserts `resp.status_code == 200` and `resp.json()["status"] == "Success"` | Also asserts `resp.json()["data"]["sent"] is False` (`C1.2-fix1#01`) |
| `services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py` | `test_chg_001_4_mock_sms_provider_works_end_to_end` | Only asserts bad `X-Sms-Token` returns `401` (no valid webhook POST or reachability GET) | Also asserts valid authenticated `POST /v1/webhooks/sms` returns `200` `status="Success"` and `GET /v1/users/sms/sms:%20Alice%20/reachability` returns `200` `reachable=True, reason="Window Open"` (`C1.2-fix1#04`) |
| `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py` | `test_messaging_gateway_19_unknown_channel_404_across_endpoints` | Only asserts `channel="nonexistent"` returns `404` on all 5 endpoints | Also asserts `POST /v1/admin/blocklist` and `POST /v1/admin/allowlist` with `channel` omitted return `200` and normalize `"+91 98765-43210"` to `"919876543210"` via `DEFAULT_CHANNEL` (`C1.2-fix1#05`) |

*Note: `C1.2-fix1#02`, `C1.2-fix1#03`, and `C1.2-fix1#06` are added in a new test file `services/messaging-gateway/tests/unit/test_c1_2_fix1_unit.py` (no other locked tests touched).*

## Written & Locked Tests

- [test_c1_2_fix1_unit.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/tests/unit/test_c1_2_fix1_unit.py) — `C1.2-fix1#02`, `C1.2-fix1#03`, `C1.2-fix1#06` (all 3 FAIL as expected before fix)
- [test_c1_2_provider_isolation_unit.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py) — updated `test_chg_001_same_4_show_activity_tolerates_typing_error` (`C1.2-fix1#01`, FAILS as expected: `sent` is `True` instead of `False`) and `test_chg_001_4_mock_sms_provider_works_end_to_end` (`C1.2-fix1#04`, PASSES: existing generic webhook & reachability behavior works, closing `verify.md` LOW #2 gap)
- [test_c1_2_webhooks_and_config_contract.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py) — updated `test_messaging_gateway_19_unknown_channel_404_across_endpoints` (`C1.2-fix1#05`, PASSES: existing `DEFAULT_CHANNEL` fallback works, closing `verify.md` LOW #2 gap)
- Locked via `python3 .agents/scripts/tests_lock.py lock`.
- Integration (`C1.2-fix1#07`) and human (`C1.2-fix1#08`) checks remain pending live Postgres / Docker stack.
