# Task `C1.1` — Implementation Plan

**Goal:** Purely additive introduction of channel-neutral `domain/` DTOs (`Interactive*Payload`, `SendMessageCommand`, `MediaResolveResult`), `DomainError` subclasses for `403`/`404`/`405`, `ChannelAdapterRegistry`, and the self-contained `adapters/providers/whatsapp/` subpackage (`__init__.py`, `settings.py`, `webhook.py`, `payloads.py`, `media.py`, `adapter.py`, `fake.py`). Zero edits to existing runtime wiring or locked tests (`C1.2` handles cutover).

## Files to create or change (by layer)

### 1. Domain layer (`services/messaging-gateway/src/messaging_gateway/domain/` — pure, zero I/O)
- **Create** `domain/models.py`:
  - Pydantic v2 models matching `docs/tech/contracts/api/messaging-gateway.yaml`:
    - `InteractiveButtonItem`, `InteractiveButtonsPayload` (`subtype: Literal["buttons"]`, `buttons: list[InteractiveButtonItem]` with `min_length=1`)
    - `InteractiveListItem`, `InteractiveListPayload` (`subtype: Literal["list"]`, `list_items: list[InteractiveListItem]` with `min_length=1`)
    - `InteractiveCtaUrlPayload` (`subtype: Literal["cta_url"]`)
    - `InteractiveFlowFormPayload` (`subtype: Literal["flow_form"]`)
    - `InteractivePayload` = `Annotated[Union[...], Field(discriminator="subtype")]`
    - `SendMessageCommand` (`channel`, `channel_user_id`, `message_type`, `text`, `media_id`, `fallback_text`, `caption`, `interactive: InteractivePayload | None`)
  - No provider-specific max counts/lengths in `domain/models.py` (those live on `ChannelAdapter.validate_outbound`).
- **Edit** `domain/entities.py`:
  - Add `MediaResolveResult(ok: bool, retryable: bool = False, error_code: str | None = None, source: MediaSourceInfo | None = None)` dataclass alongside existing `MediaSourceInfo` (keeping all existing classes intact for `C1.2`).
- **Edit** `domain/errors.py`:
  - Add `UnknownChannelError` (`404`, `"Not Found"`, `code="UNKNOWN_CHANNEL"`), `WebhookChallengeForbiddenError` (`403`, `"Forbidden"`, `code="INVALID_VERIFY_TOKEN"`), and `WebhookChallengeUnsupportedError` (`405`, `"Method Not Allowed"`, `code="CHALLENGE_NOT_SUPPORTED"`).

### 2. Adapters — Provider Registry (`services/messaging-gateway/src/messaging_gateway/adapters/providers/`)
- **Create** `adapters/providers/registry.py`:
  - `ChannelAdapterRegistry` keyed by `channel_name`: `register(adapter)` (rejects duplicate registration with `ValueError`), `get(channel)` (raises `UnknownChannelError` if missing), `contains(channel)`, `channels()`.
  - Type-annotated against a local structural protocol / `Any`-free interface so `C1.1` does not modify `ports/providers.py` yet (avoiding breaking existing `FakeWhatsAppAdapter` / `WhatsAppAdapter` until `C1.2`).

### 3. Adapters — WhatsApp Subpackage (`services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/`)
- **Create** `whatsapp/settings.py`:
  - `WhatsAppSettings(BaseSettings)` with `model_config = SettingsConfigDict(env_prefix="GATEWAY_WHATSAPP__", extra="ignore")` covering `mode` (`fake | real`), `api_base_url`, `api_version`, `phone_number_id`, `access_token`, `verify_token`, `app_secret`, `fake_media_base_url`, `timeout_sec`.
- **Create** `whatsapp/webhook.py`:
  - `verify_whatsapp_challenge(query_params, verify_token) -> str` (raises `WebhookChallengeForbiddenError` on wrong token or missing/invalid `hub.mode`).
  - `verify_whatsapp_signature_headers(headers, raw_body, app_secret) -> bool` (reads `X-Hub-Signature-256` case-insensitively; delegates to constant-time HMAC-SHA256 via `shared.auth.verify_whatsapp_signature`).
  - `normalize_whatsapp_user_id(raw_id) -> str` (digits-only E.164 without `+`).
  - `parse_whatsapp_webhook(payload, channel_name="whatsapp") -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]` including WhatsApp `nfm_reply` / `flow_reply` normalization into provider-neutral `interactive_reply` (`reply_type="flow_response"`).
- **Create** `whatsapp/payloads.py`:
  - `WHATSAPP_WINDOW_HOURS = 24`, WhatsApp text/caption/button/list/title limits (`4096`, `1024`, `3` buttons, `10` list items, HTTPS-only `cta_url`).
  - `validate_whatsapp_outbound(command: SendMessageCommand) -> None` (raises `InvalidGatewayInputError` → `400`).
  - Pure outbound Cloud API JSON builders for text, voice, image, and all 4 interactive subtypes.
- **Create** `whatsapp/media.py`:
  - `resolve_whatsapp_media_download(client, provider_media_id, ...) -> MediaResolveResult` — never raises uncaught HTTP/parse exceptions; timeout/`5xx`/network error → `ok=False, retryable=True`; `4xx`/missing `url` → `ok=False, retryable=False`; valid response → `ok=True, source=MediaSourceInfo(...)`.
  - `upload_whatsapp_media_bytes(...) -> str | None` — timeouts/network/non-2xx return `None` (caller returns `Failed`, safe to retry since no message was sent).
- **Create** `whatsapp/adapter.py`:
  - `WhatsAppAdapter` implementing the full isolated `ChannelAdapter` surface (`channel_name = "whatsapp"`, `session_window_hours = 24`, `normalize_user_id`, `validate_outbound`, `verify_challenge`, `verify_webhook_signature`, `parse_webhook`, `resolve_media_download`, `send_text`, `send_voice`, `send_image`, `send_interactive`, `mark_read_and_typing`).
  - Post-upload send timeouts / unknown transport errors return `ProviderSendResult(status="Uncertain")` (`D-014`).
  - Upload failures return `ProviderSendResult(status="Failed")`.
  - `mark_read_and_typing` catches and logs exceptions (best-effort).
- **Create** `whatsapp/fake.py`:
  - `FakeWhatsAppAdapter` implementing the same isolated surface (`channel_name = "whatsapp"`, `session_window_hours = 24`), supporting `fake_media_base_url` and returning `MediaResolveResult(ok=False, ...)` for `force_media_fetch_error_*` IDs (preserving `e2e#fix1-1` behavior).
- **Create** `whatsapp/__init__.py`:
  - Exports `WhatsAppAdapter`, `FakeWhatsAppAdapter`, `WhatsAppSettings`, and `build_whatsapp_adapter(settings=None, http_client=None)`.

### 4. Tests (created in `test-design` Step 2 after approval)
- **Create** `services/messaging-gateway/tests/unit/test_c1_1_provider_isolation_unit.py` covering all 14 approved cases in `C1.1/cases.md`.

## Contracts, tables, and migrations
- **Contracts referenced:** `docs/tech/contracts/api/messaging-gateway.yaml` (already updated for `CHG-001`), `docs/tech/services/messaging-gateway.md` (§3a, §5.1–§5.2), `D-077`.
- **Database tables / migrations:** None (no schema change).

## Order of work
1. `domain/models.py`, `domain/entities.py` (`MediaResolveResult`), `domain/errors.py` (`403`/`404`/`405` errors).
2. `adapters/providers/registry.py`.
3. `adapters/providers/whatsapp/` (`settings.py` → `webhook.py` → `payloads.py` → `media.py` → `adapter.py` → `fake.py` → `__init__.py`).
4. Run `test-runner` on `C1.1` unit tests + `ruff` + `mypy --strict` + `lint-imports`.

## Deliberately not doing in `C1.1`
- No edits to `ports/providers.py`, `bootstrap.py`, `settings.py`, `main.py`, `api/`, `application/`, `domain/rules.py`, `.env.example`, Compose files, or `pyproject.toml` (`import-linter` rule). All cutover work and deletion of legacy `whatsapp_adapter.py` / `fake_whatsapp_adapter.py` happen in `C1.2`.
- No edits to any locked test file or `tests/e2e/conftest.py`.
- No edits to `libs/shared/src/shared/auth.py` or `services/conversation-brain/`.

## Open questions
None — all design decisions are settled in `D-077` and `docs/build/changes/CHG-001/change.md`.
