# CHG-001: Messaging Gateway Provider Isolation

Status: verified
Size: Full
Date: 2026-12-28

## Request
> `/change @docs/build/messaging-gateway-provider-isolation-brief.md understand this docs this what I inteded.`

Goal from the brief: make `messaging-gateway` genuinely provider-agnostic so that improving or decommissioning WhatsApp only touches `adapters/providers/whatsapp/` (plus its registration line and env vars), and adding a new channel/provider only requires adding `adapters/providers/<provider>/` and registering it in `bootstrap.py`—with no edits to `api/router.py`, `domain/`, or `application/`.

## Why
Today WhatsApp-specific rules, webhook paths, authentication headers, settings, and message limits are scattered across `api/`, `domain/`, `application/`, `settings.py`, and a single oversized adapter file. That makes changing WhatsApp risky, prevents adding a second provider cleanly, and makes decommissioning WhatsApp require hunting across layers.

## Today
- Single-adapter wiring: `GatewayContainer` holds one `channel_adapter: ChannelAdapter` (`services/messaging-gateway/src/messaging_gateway/bootstrap.py:76,106-124,147`); `create_app()` accepts a single `channel_adapter` (`main.py:20-27`); no use case checks `channel == adapter.channel_name` (`send_message_use_case.py:108-207`, `show_activity_use_case.py:23-35`, `ingest_webhook_use_case.py:66-85`, `fetch_voice_media_use_case.py:67-89`, `flush_burst_use_case.py:131,199,338`).
- Hardcoded Meta webhook route and auth: `GET/POST /v1/webhooks/whatsapp` hardcodes `hub.mode`/`hub.verify_token`/`hub.challenge`, `settings.whatsapp_verify_token`, and `X-Hub-Signature-256` (`api/router.py:25,28-68`).
- Provider rules in `domain/` and `application/`:
  - `normalize_channel_user_id` branches on `"whatsapp"` (`domain/rules.py:83-95`).
  - `MAX_OUTBOUND_TEXT_CHARS`, `MAX_OUTBOUND_IMAGE_CAPTION_CHARS`, `MAX_OUTBOUND_BUTTONS`, `MAX_OUTBOUND_LIST_ITEMS`, `WHATSAPP_WINDOW_HOURS = 24`, and `validate_outbound_message_limits` encode WhatsApp button/list/`cta_url`/`flow_form` limits (`domain/rules.py:344-497`).
  - `evaluate_reachability` (`domain/rules.py:500-521`) and `SendMessageUseCase.execute` (`send_message_use_case.py:23,174,205`) hardcode `WHATSAPP_WINDOW_HOURS` and `"24-hour customer service window is closed"`.
  - `map_interactive_reply_for_signal` absorbs WhatsApp's `"flow_reply"` / `"data"` / `"type"` payload quirks (`domain/rules.py:269-299`).
  - `ManageBlocklistUseCase` and `ManageAllowlistUseCase` hardcode `"whatsapp"` (`application/admin_use_cases.py:73,103`).
  - `FetchVoiceMediaUseCase` falls back to `"whatsapp"` (`application/fetch_voice_media_use_case.py:67`) and hardcodes `idempotency_key=f"wa-voice:{item.provider_message_id}"` (`fetch_voice_media_use_case.py:88`).
- Untyped `interactive` payload in code: `api/schemas.py:37` and `ports/providers.py:49` use `dict[str, Any]`, even though `docs/tech/contracts/api/messaging-gateway.yaml` already defines the typed discriminated union (`InteractiveButtonsPayload | InteractiveListPayload | InteractiveCtaUrlPayload | InteractiveFlowFormPayload`).
- Flat config and oversized adapter with inconsistent error handling: `settings.py:18-25` has 8 flat `whatsapp_*` fields; `whatsapp_adapter.py` (613 lines) mixes `resolve_media_download` raising exceptions (`:290-304`), `_post_message_payload` returning `Uncertain`/`Failed`/`Accepted` (`:318-370`), `_upload_media_bytes` returning `None` (`:391-427`), `send_interactive` raising `InvalidGatewayInputError` (`:562`), and `mark_read_and_typing` swallowing errors (`:581-613`); `fake_whatsapp_adapter.py:7-11` imports `verify_whatsapp_signature` (from `libs/shared/src/shared/auth.py:22-30`) and `parse_whatsapp_webhook` (from `whatsapp_adapter.py`).
- Blocklist and allowlist tables have no `channel` column (`adapters/db/models.py:41-73`), intentionally uniform across channels (`REQ-MSG-011`, `docs/tech/contracts/ownership.md:7-8`).
- OpenAPI `channel` enum restricts `POST /v1/messages`, `POST /v1/activity/typing`, and `GET /v1/users/{channel}/{channel_user_id}/reachability` to `enum: [whatsapp]` (`docs/tech/contracts/api/messaging-gateway.yaml:53,129,165`).

## After the change
- **Adapter registry:** `ChannelAdapterRegistry` in `adapters/providers/registry.py` maps `channel -> ChannelAdapter`, wired in `bootstrap.py` (following the repo's `voice-speech` `ProviderRegistry` pattern). All use cases resolve the adapter by `channel` and fail cleanly when a channel is unknown.
- **Parameterized webhooks (no alias):** `GET /v1/webhooks/{channel}` and `POST /v1/webhooks/{channel}` replace `/v1/webhooks/whatsapp`. Challenge verification and webhook authentication/signature verification (receiving `headers` and `raw_body`) are delegated to the resolved `ChannelAdapter`.
  - Unknown channel → `404`.
  - Channel that does not require GET challenge verification → `405`.
  - Wrong verify token on `GET /v1/webhooks/{channel}` → `403` (keeps existing Meta behavior).
  - Invalid signature on `POST /v1/webhooks/{channel}` → `401`.
- **Provider policies live on `ChannelAdapter`:** `normalize_user_id`, `session_window_hours: int | None`, `validate_outbound` (text/caption/button/list/`cta_url`/`flow_form` limits), and webhook reply normalization (including WhatsApp `flow_reply`) live on the adapter—not in `domain/rules.py` or `application/`.
- **All WhatsApp leaks removed from shared gateway code:**
  - `ManageBlocklistUseCase` and `ManageAllowlistUseCase` accept an optional `channel` parameter (falling back to `GatewaySettings.default_channel`, configured via `DEFAULT_CHANNEL` in `settings.py` and validated at startup to be registered in `ChannelAdapterRegistry`) strictly to choose the user-ID normalizer; the database stays one shared blocklist/allowlist table.
  - `FetchVoiceMediaUseCase` removes the `"whatsapp"` fallback and uses `f"{channel}-voice:{item.provider_message_id}"` for the idempotency key.
  - `map_interactive_reply_for_signal`'s WhatsApp `"flow_reply"` normalization moves into `adapters/providers/whatsapp/webhook.py`.
  - WhatsApp signature verification logic stays inside `adapters/providers/whatsapp/webhook.py` (reusing or relocating the existing helper without breaking `libs/shared` callers/tests).
- **WhatsApp subpackage layout:** `adapters/providers/whatsapp/` contains `__init__.py`, `adapter.py`, `settings.py` (`WhatsAppSettings`), `webhook.py`, `payloads.py`, `media.py`, and `fake.py`. No code outside `adapters/providers/whatsapp/` (except adapter registration in `bootstrap.py`) imports from it or hardcodes `"whatsapp"`.
- **Nested environment variables & settings ownership:**
  - `WhatsAppSettings` lives in `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py` (using `env_prefix="GATEWAY_WHATSAPP__"`, e.g., `GATEWAY_WHATSAPP__VERIFY_TOKEN`) and is loaded inside `adapters/providers/whatsapp/__init__.py` (`build_whatsapp_adapter()`) when registered in `bootstrap.py`. `settings.py` holds **no** `whatsapp_*` fields, so decommissioning WhatsApp requires no edit to `settings.py`.
  - The default channel lives on `GatewaySettings.default_channel` in `services/messaging-gateway/src/messaging_gateway/settings.py` (env var `DEFAULT_CHANNEL`), validated at startup against `ChannelAdapterRegistry`.
  - `.env.example`, `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, specs, and contract tests are updated together to stay valid.
- **Typed `interactive` payload (single definition):** `messaging-gateway` replaces `dict[str, Any]` in `api/schemas.py` and `ports/providers.py` with typed Pydantic models matching `docs/tech/contracts/api/messaging-gateway.yaml`. `conversation-brain` is not edited because it already calls `POST /v1/messages` over HTTP with JSON matching that contract (no duplicate port is created).
- **Consistent failure semantics across `ChannelAdapter`:**
  - `resolve_media_download` returns a structured result (`MediaResolveResult` with `ok`, `retryable`, `error_code`, `source`) instead of raising uncaught exceptions.
  - `_upload_media_bytes` timeouts/network errors return a failed result (safe to retry/fall back since no message was sent).
  - `_post_message_payload` timeouts/unknown delivery errors remain `Uncertain` (no blind retry, preserving `D-014`).
  - `mark_read_and_typing` remains best-effort (failures are tolerated/logged and do not break outbound delivery).

## Stays the same
- Top-level hexagonal structure of `services/messaging-gateway/` (`api/`, `application/`, `domain/`, `ports/`, `adapters/`, `worker/`).
- WhatsApp user-visible behavior: text, voice, image, interactive buttons/list/`cta_url`/`flow_form` payloads, receipts, 24-hour customer service window enforcement, and `Uncertain` delivery safety (`D-014`).
- One shared (channel-agnostic) `blocklist_entries` and `allowlist_entries` database table (`REQ-MSG-011`) — no database schema change or migration.
- `conversation-brain` HTTP calls and existing `POST /v1/messages` / `POST /v1/activity/typing` / `GET /v1/users/{channel}/{channel_user_id}/reachability` route paths.
- `POST /v1/messages` idempotency and outbox/worker guarantees.

## Acceptance criteria
| ID | Given | When | Then |
|----|-------|------|------|
| CHG-001#1 | `messaging-gateway` is configured with `whatsapp` in `ChannelAdapterRegistry` | Inbound `GET /v1/webhooks/whatsapp` or `POST /v1/webhooks/whatsapp` is called | Returns `404` for unknown channel; valid WhatsApp `GET/POST /v1/webhooks/{channel}` with `channel="whatsapp"` works using the adapter's challenge & signature verifier |
| CHG-001#2 | A registered channel does not implement GET challenge verification | `GET /v1/webhooks/{channel}` is called | Returns `405` |
| CHG-001#3 | A registered channel receives a wrong verify token on `GET` or an invalid signature on `POST` | `GET` or `POST /v1/webhooks/{channel}` is called | Wrong verify token on `GET` returns `403`; invalid signature on `POST` returns `401` |
| CHG-001#4 | A second mock `ChannelAdapter` is registered in `ChannelAdapterRegistry` with its own normalization, limits, session window, and webhook auth | Sending/receiving/reachability/typing run for that channel | Works with zero edits to `api/router.py`, `domain/`, or `application/` |
| CHG-001#5 | Static boundary check scans `services/messaging-gateway/src/messaging_gateway/` | Checking imports and `"whatsapp"` literals outside `adapters/providers/whatsapp/` and `bootstrap.py` | Zero imports from `adapters/providers/whatsapp/` and zero hardcoded `"whatsapp"` channel literals outside `adapters/providers/whatsapp/` and registration in `bootstrap.py` |
| CHG-001#6 | `resolve_media_download` encounters a network error, HTTP error, or missing `url` | `FetchVoiceMediaUseCase` processes the inbound voice item | Returns structured failed `MediaResolveResult` (`ok=False`, `retryable` flag, `error_code`) without crashing |
| CHG-001#7 | `mark_read_and_typing` encounters a provider error | `ShowActivityUseCase` runs | Failure is tolerated (best-effort) without failing the request |
| CHG-001#8 | `POST /v1/messages` sends an interactive payload | Payload has an invalid shape/type OR violates provider limits (e.g., WhatsApp >3 buttons, >10 list items, non-HTTPS `cta_url`) | Valid payloads pass through typed `domain/` models to the adapter; malformed shapes return `422`, and provider-limit violations return `400 Invalid Input` from `ChannelAdapter.validate_outbound` |
| CHG-001#9 | Environment defines `GATEWAY_WHATSAPP__*` and `DEFAULT_CHANNEL` variables | Gateway starts | `WhatsAppSettings` (in `adapters/providers/whatsapp/settings.py`) loads `GATEWAY_WHATSAPP__*`, `GatewaySettings.default_channel` loads `DEFAULT_CHANNEL` and is validated against `ChannelAdapterRegistry`, and `.env.example` / Compose files validate against them |
| CHG-001#10 | All existing WhatsApp tests (updated for new routes, env vars, registry, and import paths) | Test suite runs with fakes/test doubles | All unit, contract, and integration tests pass with zero regression |

## Impact
- Services and folders:
  - `services/messaging-gateway/` (`api/router.py`, `api/schemas.py`, `api/admin_router.py`, `application/`, `domain/rules.py`, `ports/providers.py`, `adapters/providers/` → `registry.py` + `whatsapp/`, `bootstrap.py`, `main.py`, `settings.py`, `README.md`)
  - `.env.example`, `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, `tests/e2e/conftest.py`
  - `pyproject.toml` (add `import-linter` rule forbidding imports of `messaging_gateway.adapters.providers.*` outside `bootstrap.py`)
- Specs and contracts:
  - `docs/tech/contracts/api/messaging-gateway.yaml` (webhook path `/v1/webhooks/{channel}`, `404`/`405`/`401` responses, relax `channel` enum from `[whatsapp]` to non-empty string, optional `channel` on admin blocklist/allowlist requests)
  - `docs/tech/services/messaging-gateway.md` (§3a, §5.1–§5.6, §12 env vars & `ChannelAdapter` contract)
  - `docs/tech/DECISIONS.md` (new `D-` rows for decisions below)
- Database or stored data: None (blocklist/allowlist remain one shared table).
- Money, safety, personal data: Webhook authentication (`401`) and blocklist/allowlist gating protect inbound access and PII (`REQ-MSG-011`, `REQ-MSG-012`); `normalize_user_id` mismatches would bypass blocklist/allowlist. `Uncertain` vs `Failed` semantics (`D-014`) are preserved so failed uploads can retry safely while uncertain sends are never blindly retried.
- Approved tests that will have to change (all currently locked in `docs/build/test-lock.json`, unlocked/re-locked via `tests_lock.py`):
  - `services/messaging-gateway/tests/contract/test_4_1a_webhooks_admin_contract.py` (new `fake.py` import path, `/v1/webhooks/{channel}`, `404`/`405`/`403`/`401`)
  - `services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py` (`fake.py` import, normalization moved to adapter)
  - `services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py` (`fake.py` import, `{channel}-voice:` idempotency key)
  - `services/messaging-gateway/tests/unit/test_4_2_fix1_unit.py` (`fake.py` / `adapter.py` imports, outbound limits moved to adapter, `bootstrap.py` timeout check)
  - `services/messaging-gateway/tests/contract/test_4_2_fix1_contract.py` (asserts `GATEWAY_WHATSAPP__*` env var names)
  - `services/messaging-gateway/tests/contract/test_4_2_outbound_admin_contract.py` (`fake.py` import, registry wiring in `create_app`)
  - `services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py` (`fake.py` import, `container.adapter_registry` / `create_app`)
  - `services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py` (`fake.py` import)
  - `services/messaging-gateway/tests/integration/test_4_1a_schema_admin_gating_integration.py` (`fake.py` import, registry wiring, `/v1/webhooks/{channel}`)
  - `services/messaging-gateway/tests/integration/test_4_1b_workers_postgres_integration.py` (`fake.py` import)
  - `services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py` (`fake.py` import, registry wiring)
  - `services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py` (`fake.py` import, registry wiring, `/v1/webhooks/{channel}`)
  - `tests/e2e/conftest.py` (update `_REQUIRED_FAKE_ENV["messaging-gateway"]` at `:326` from `WHATSAPP_MODE` to `GATEWAY_WHATSAPP__MODE`; `/v1/webhooks/whatsapp` already matches `/v1/webhooks/{channel}`)

## Risks and undo
- **Env var rename (`WHATSAPP_*` → `GATEWAY_WHATSAPP__*`):** Any running deployment or local `.env` using old `WHATSAPP_*` variables will fail to configure WhatsApp until updated. Mitigation: update `.env.example`, `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, and `README.md` together, and assert them in `test_4_2_fix1_contract.py`.
- **Behavioral drift during refactor:** Moving normalization, limits, and `flow_reply` parsing into `adapters/providers/whatsapp/` could accidentally alter edge-case behavior. Mitigation: run full updated unit/contract/integration suites and add a second mock provider test proving isolation.
- **Timing relative to `P10` (`e2e#7`):** Real-provider WhatsApp smoke test (`e2e#7`, `D-076`) has not run yet against the old layout; it will run against the refactored gateway once `CHG-001` lands.
- **Undo:** Standard git revert of the `CHG-001` commits (no database migration to reverse).

## Questions and answers
| Question | Answer | Decision (`D-`) |
|----------|--------|-----------------|
| Keep `/v1/webhooks/whatsapp` alias or cut over directly to `/v1/webhooks/{channel}`? | Cut over directly to `/v1/webhooks/{channel}` (no alias route) | D-077 |
| Replace `interactive: dict[str, Any]` inside `messaging-gateway` only or also in `conversation-brain`? | Keep inside `messaging-gateway` with one typed model set matching `messaging-gateway.yaml` (no duplicate port; no edit to `conversation-brain` needed) | D-077 |
| Keep blocklist/allowlist as one shared table or add a `channel` column? | Keep one shared table (channels share the same phone number); optional `channel` hint on admin requests only selects normalization | D-077 |
| How should typing failures vs media lookup failures behave? | Typing (`mark_read_and_typing`) stays best-effort (failures tolerated); media lookup (`resolve_media_download`) returns structured ok/failed result | D-077 |
| Webhook status codes for unknown channel / unsupported GET check / wrong verify token / invalid signature? | Unknown channel → `404`; channel without GET challenge → `405`; wrong verify token on `GET` → `403`; invalid signature on `POST` → `401` | D-077 |
| Where do WhatsApp settings and the default channel live? | `WhatsAppSettings` lives in `adapters/providers/whatsapp/settings.py` (loaded via `env_prefix="GATEWAY_WHATSAPP__"` in `build_whatsapp_adapter()`); `GatewaySettings.default_channel` lives in `settings.py` (env var `DEFAULT_CHANNEL`, validated at startup against `ChannelAdapterRegistry`). `settings.py` has no `whatsapp_*` fields | D-077 |
| Env var naming for nested `WhatsAppSettings`? | Rename to nested `GATEWAY_WHATSAPP__*` and update `.env.example`, Compose files, specs, and contract tests | D-077 |
| Extra leaks (`flow_reply`, `wa-voice:`)? | Fix all WhatsApp leaks now so decommissioning WhatsApp later is easy | D-077 |
| Shims vs updating locked tests cleanly? | Update locked tests directly with no re-export shims so tests accurately verify provider isolation | D-077 |

## Out of scope
- Editing `services/conversation-brain/` (it already calls `POST /v1/messages` over HTTP with JSON matching `messaging-gateway.yaml`).
- Adding a real second provider (only a mock second provider is used in tests to prove isolation).
- Database migrations for `blocklist_entries` / `allowlist_entries` (intentionally kept as one shared table).
- Unrelated cross-service drift: `MEDIA_STORAGE_URL` vs `MEDIA_STORAGE_BASE_URL` across `astrology-kundli`/`voice-speech` and ignored `LOG_LEVEL` in `libs/shared`.
- Changing or breaking `libs/shared/src/shared/auth.py` signature helper callers/tests outside `messaging-gateway`.
