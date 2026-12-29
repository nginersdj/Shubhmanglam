# Task `C1.2` — Implementation Plan

## Goal
Cut over `messaging-gateway` from the single-adapter, flat-config layout to `ChannelAdapterRegistry` + `adapters/providers/whatsapp/` (`C1.1`), parameterize webhooks to `/v1/webhooks/{channel}` (no alias), remove all WhatsApp leaks from shared gateway code, enforce the boundary with `import-linter`, switch env vars to `DEFAULT_CHANNEL` + `GATEWAY_WHATSAPP__*`, and update Compose / `.env.example` / `tests/e2e/conftest.py` and the locked test suite (`REQ-MSG-028`, `CHG-001`, `D-077`).

## Files to create, change, or delete (by layer)

### 1. Settings & Composition Root
- **`services/messaging-gateway/src/messaging_gateway/settings.py`**
  - Add `default_channel: str = "whatsapp"`.
  - Remove all 8 flat `whatsapp_*` fields (`whatsapp_mode`, `whatsapp_fake_media_base_url`, `whatsapp_api_base_url`, `whatsapp_api_version`, `whatsapp_phone_number_id`, `whatsapp_access_token`, `whatsapp_app_secret`, `whatsapp_verify_token`).
- **`services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py`** & **`__init__.py`** (created in `C1.1`, tightened here if needed)
  - Ensure `build_whatsapp_adapter()` fails fast with `ValueError` when `GATEWAY_WHATSAPP__MODE=real` and any of `phone_number_id`, `access_token`, `app_secret`, `verify_token` is empty (deferred from `C1.1` quality review #2).
- **`services/messaging-gateway/src/messaging_gateway/bootstrap.py`**
  - Replace `channel_adapter: ChannelAdapter` on `GatewayContainer` with `adapter_registry: ChannelAdapterRegistry`.
  - Import only `build_whatsapp_adapter` from `messaging_gateway.adapters.providers.whatsapp` to register the default adapter in `ChannelAdapterRegistry`.
  - Validate `settings.default_channel` is registered in `adapter_registry` at startup (`ValueError` if missing).
  - Pass `adapter_registry` (and `default_channel=settings.default_channel` to admin blocklist/allowlist use cases) into all use cases.
  - Remove imports of deleted `whatsapp_adapter.py` and `fake_whatsapp_adapter.py`.
- **`services/messaging-gateway/src/messaging_gateway/main.py`**
  - Replace `channel_adapter: ChannelAdapter | None = None` parameter on `create_app()` with `adapter_registry: ChannelAdapterRegistry | None = None`.

### 2. Ports Layer (`ports/`)
- **`services/messaging-gateway/src/messaging_gateway/ports/providers.py`**
  - Update `ChannelAdapter` protocol to match `C1.1`'s `WhatsAppAdapter` & `ChannelAdapterRegistry` interface:
    - `channel_name: str`
    - `session_window_hours: int | None`
    - `normalize_user_id(raw_id: str) -> str`
    - `validate_outbound(command: SendMessageCommand) -> None`
    - `verify_challenge(query_params: Mapping[str, str]) -> str`
    - `verify_webhook_signature(headers: Mapping[str, str], raw_body: bytes) -> bool`
    - `parse_webhook(payload: dict[str, Any]) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]`
    - `async resolve_media_download(provider_media_id: str) -> MediaResolveResult`
    - `async send_text(...)`, `async send_voice(...)`, `async send_image(...)`
    - `async send_interactive(channel_user_id: str, interactive: InteractivePayload) -> ProviderSendResult`
    - `async mark_read_and_typing(channel_user_id: str, provider_message_id: str) -> None`
  - Define `ChannelAdapterRegistry` protocol (or import concrete `ChannelAdapterRegistry` from `adapters/providers/registry.py` only in `bootstrap.py`, keeping `application/` depending strictly on a `ports/providers.py` `ChannelAdapterRegistry` protocol — preserves hexagonal `import-linter` rule).

### 3. Domain Layer (`domain/`)
- **`services/messaging-gateway/src/messaging_gateway/domain/rules.py`**
  - Remove `normalize_channel_user_id`, `WHATSAPP_WINDOW_HOURS`, `MAX_OUTBOUND_TEXT_CHARS`, `MAX_OUTBOUND_IMAGE_CAPTION_CHARS`, `MAX_OUTBOUND_BUTTONS`, `MAX_OUTBOUND_LIST_ITEMS`, `validate_outbound_message_limits`, and `map_interactive_reply_for_signal` (all moved to `adapters/providers/whatsapp/` in `C1.1`).
  - Update `evaluate_reachability` to take `session_window_hours: int | None` instead of hardcoding `WHATSAPP_WINDOW_HOURS` (`None` means no session-window expiry).
  - Keep channel-neutral burst settling, gating, config-patch validation, and `DEFAULT_SERVICE_CONFIG` rules untouched.
- *(Note: `domain/errors.py` already has `UnknownChannelError` (404), `WebhookChallengeForbiddenError` (403), `WebhookChallengeUnsupportedError` (405), `WebhookSignatureError` (401), and `InvalidGatewayInputError` (400) from `C1.1`.)*

### 4. Application Layer (`application/`)
- **`services/messaging-gateway/src/messaging_gateway/application/dto.py`**
  - Add optional `channel: str | None = None` to `BlocklistCommand` and `AllowlistCommand`.
- **`services/messaging-gateway/src/messaging_gateway/application/admin_use_cases.py`**
  - Accept `adapter_registry` and `default_channel: str` in `ManageBlocklistUseCase` and `ManageAllowlistUseCase`.
  - Resolve `adapter = adapter_registry.get(cmd.channel or self._default_channel)` (raises `UnknownChannelError` → `404` if unknown) and normalize via `adapter.normalize_user_id(cmd.channel_user_id)`.
- **`services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py`**
  - Take `adapter_registry` instead of single `channel_adapter`.
  - Accept `channel: str` in `execute(channel, payload, trace_id=...)`, resolve `adapter = adapter_registry.get(channel)`, use `adapter.normalize_user_id(...)` and `adapter.parse_webhook(payload)`.
  - Pass `session_window_hours=adapter.session_window_hours` where needed.
- **`services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py`**
  - Take `adapter_registry` instead of single `channel_adapter`.
  - Remove `"whatsapp"` fallback on `item.channel`.
  - Resolve `adapter = adapter_registry.get(channel)`.
  - Handle structured `MediaResolveResult` (`ok=False` → mark item/burst `failed`, emit alert, send rate-limited `voice_store_error` notice, never crash).
  - Change idempotency key from `f"wa-voice:{item.provider_message_id}"` to `f"{channel}-voice:{item.provider_message_id}"`.
- **`services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py`**
  - Take `adapter_registry`; resolve adapter per `burst.channel` when sending `voice_stt_error` notices.
- **`services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py`**
  - Take `adapter_registry`; resolve `adapter = adapter_registry.get(cmd.channel)`.
  - Normalize via `adapter.normalize_user_id(cmd.channel_user_id)`.
  - Validate via `adapter.validate_outbound(cmd)` (raises `InvalidGatewayInputError` → `400 Invalid Input`).
  - Use `adapter.session_window_hours` for window check (`None` skips window-closed check); replace hardcoded `"24-hour customer service window is closed"` with `f"{window_hours}-hour customer service window is closed"`.
  - Remove duplicate local `SendMessageCommand` (use `domain.commands.SendMessageCommand` / `C1.1`'s `domain/` DTO — finishes `C1.1` quality review #7).
- **`services/messaging-gateway/src/messaging_gateway/application/show_activity_use_case.py`**
  - Take `adapter_registry`; resolve `adapter = adapter_registry.get(channel)`.
  - Normalize via `adapter.normalize_user_id(channel_user_id)`.
  - Wrap `adapter.mark_read_and_typing(...)` in best-effort `try`/`except` with warning log so provider errors never fail the request.
- **`services/messaging-gateway/src/messaging_gateway/application/check_reachability_use_case.py`**
  - Take `adapter_registry`; resolve `adapter = adapter_registry.get(channel)`.
  - Normalize via `adapter.normalize_user_id(channel_user_id)`.
  - Pass `session_window_hours=adapter.session_window_hours` to `evaluate_reachability`.

### 5. API Layer (`api/`)
- **`services/messaging-gateway/src/messaging_gateway/api/schemas.py`**
  - Replace `interactive: dict[str, Any] | None = None` on `SendMessageRequest` with typed `InteractivePayload | None = None` imported from `domain/`.
  - Add `channel: str | None = Field(default=None, min_length=1)` to `AdminBlocklistRequest` and `AdminAllowlistRequest`.
- **`services/messaging-gateway/src/messaging_gateway/api/router.py`**
  - Replace `GET /v1/webhooks/whatsapp` with `GET /v1/webhooks/{channel}`:
    - Resolve `adapter = container.adapter_registry.get(channel)` (`404` if unknown).
    - Delegate to `adapter.verify_challenge(dict(request.query_params))` (`403` / `405` via `DomainError` handlers).
    - Return `PlainTextResponse(content=challenge, status_code=200)`.
  - Replace `POST /v1/webhooks/whatsapp` with `POST /v1/webhooks/{channel}`:
    - Resolve `adapter = container.adapter_registry.get(channel)` (`404` if unknown).
    - Delegate to `adapter.verify_webhook_signature(request.headers, raw_body)` (`401` on `False`).
    - Call `await container.ingest_webhook.execute(channel, payload, trace_id=trace_id)`.
  - Remove hardcoded `"whatsapp"` and `hmac`/`whatsapp_verify_token` imports from `api/router.py`.
  - Pass `channel_user_id`, typed `interactive`, etc. via `domain.commands.SendMessageCommand`.
- **`services/messaging-gateway/src/messaging_gateway/api/admin_router.py`**
  - Pass `channel=payload.channel` into `BlocklistCommand` and `AllowlistCommand`.

### 6. Adapters Cleanup & Boundary Enforcement
- **Delete:**
  - `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp_adapter.py`
  - `services/messaging-gateway/src/messaging_gateway/adapters/providers/fake_whatsapp_adapter.py`
- **`pyproject.toml`**
  - Add an `import-linter` `forbidden` contract ensuring no module in `messaging_gateway` outside `messaging_gateway.bootstrap` and `messaging_gateway.adapters.providers.whatsapp` imports `messaging_gateway.adapters.providers.whatsapp`.

### 7. Environment & Compose Config
- **`.env.example`** — Rename `WHATSAPP_*` to `GATEWAY_WHATSAPP__*` (including `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL`) and add `DEFAULT_CHANNEL=whatsapp`.
- **`docker-compose.yml`** — Update `messaging-gateway` env vars from `WHATSAPP_*` to `GATEWAY_WHATSAPP__*` and add `DEFAULT_CHANNEL`.
- **`tests/e2e/docker-compose.e2e.yml`** — Update `messaging-gateway` env vars to `GATEWAY_WHATSAPP__*` (`GATEWAY_WHATSAPP__MODE=fake`, `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL`, etc.).
- **`services/messaging-gateway/README.md`** — Update env var names and `/v1/webhooks/{channel}` docs.

## Contracts, tables, and migrations
- **Contracts:** `docs/tech/contracts/api/messaging-gateway.yaml` is already updated (`CHG-001`). No edits needed to `conversation-brain.yaml`, `events.md`, or `ownership.md`.
- **Database tables / migrations:** **None** (`blocklist_entries` and `allowlist_entries` remain single shared tables per `D-077` / `REQ-MSG-011`).

## Order of work
1. Tighten `build_whatsapp_adapter()` fail-fast validation for empty secrets when `mode="real"`.
2. Update `ports/providers.py`, `domain/rules.py`, and `settings.py`.
3. Refactor `application/` use cases (`dto.py`, `admin_use_cases.py`, `ingest_webhook_use_case.py`, `fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, `send_message_use_case.py`, `show_activity_use_case.py`, `check_reachability_use_case.py`).
4. Cut over `api/schemas.py`, `api/router.py`, `api/admin_router.py`, `bootstrap.py`, and `main.py`.
5. Delete legacy `whatsapp_adapter.py` and `fake_whatsapp_adapter.py`.
6. Update `pyproject.toml` (`import-linter`), `.env.example`, `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, and `services/messaging-gateway/README.md`.
7. Unlock, update, and re-lock the 14 locked test files + add new `C1.2` tests (`test-design` Step 2 — separate chat).
8. Run `ruff`, `mypy --strict`, `lint-imports`, unit, contract, and (when Postgres is up) integration tests via `test-runner`.

## Open questions
None. All design decisions are settled in `D-077` and `CHG-001/change.md`.

## Deliberately not done
- No edits to `services/conversation-brain/`.
- No real second provider (mock second provider only in tests).
- No database migration for `blocklist_entries` / `allowlist_entries`.
- No re-export shims for deleted `whatsapp_adapter.py` / `fake_whatsapp_adapter.py`.
- No changes to `libs/shared/src/shared/auth.py` or unrelated cross-service drift (`MEDIA_STORAGE_URL`, `LOG_LEVEL`).
