# Change Brief: Messaging Gateway Provider Isolation

> Draft input for `/change` — not a `CHG-NNN` spec yet.

## Goal
Make `messaging-gateway` genuinely provider-agnostic so that:
1. Improving WhatsApp (payloads, limits, webhook quirks, API version, media, error mapping) only requires editing `adapters/providers/whatsapp/`.
2. Adding a new channel/provider (e.g., Telegram, Gupshup, Webchat) only requires adding a new `adapters/providers/<provider>/` subpackage and registering it in `bootstrap.py`—with no edits to `api/router.py`, `domain/`, or `application/`.

## Current State (verified via `.codebase-kb`)
The service already has the right top-level hexagonal layout and two key boundaries:
- Channel-neutral HTTP API for callers (`POST /v1/messages`, `POST /v1/activity/typing`, `GET /v1/users/{channel}/{channel_user_id}/reachability`) in `services/messaging-gateway/src/messaging_gateway/api/router.py`.
- A `ChannelAdapter` `Protocol` in `services/messaging-gateway/src/messaging_gateway/ports/providers.py`.

However, WhatsApp details leak across layers and block adding a second provider:
- **Single-adapter wiring:** `GatewayContainer` holds one `channel_adapter` instead of a registry keyed by channel (`bootstrap.py:80-124`), and `SendMessageUseCase` never checks `cmd.channel == adapter.channel_name` (`application/send_message_use_case.py:194-207`).
- **Hardcoded webhook route & auth:** `api/router.py:28-57` hardcodes `/webhooks/whatsapp`, Meta's `hub.mode`/`hub.verify_token`/`hub.challenge`, `settings.whatsapp_verify_token`, and `X-Hub-Signature-256`.
- **Provider rules in `domain/` and `application/`:**
  - `normalize_channel_user_id` branches on `"whatsapp"` (`domain/rules.py:84-95`).
  - `WHATSAPP_WINDOW_HOURS = 24` and `"24-hour customer service window is closed"` are hardcoded (`domain/rules.py:348,512-516`, `application/send_message_use_case.py:23,173-176`).
  - `validate_outbound_message_limits` encodes WhatsApp button/list/title/`cta_url`/`flow_form` limits (`domain/rules.py:345-497`).
  - `ManageBlocklistUseCase` and `ManageAllowlistUseCase` hardcode `"whatsapp"` (`application/admin_use_cases.py:73,103`), and `FetchVoiceMediaUseCase` falls back to `"whatsapp"` (`application/fetch_voice_media_use_case.py:67`).
- **Untyped `interactive` payload:** `dict[str, Any]` in `api/schemas.py:37` and `ports/providers.py:48-50`, with shape built directly in `conversation-brain/domain/probing_rules.py:227-247`.
- **Flat config & oversized adapter:** `whatsapp_*` fields live at the top level of `GatewaySettings` (`settings.py:18-25`), `whatsapp_adapter.py` is 613 lines with inconsistent error handling (`resolve_media_download` raises vs `_post_message_payload` returning `ProviderSendResult` vs `mark_read_and_typing` swallowing errors), and `fake_whatsapp_adapter.py` imports Meta webhook/signature helpers directly.

## Proposed Folder Change
Top-level layout stays unchanged (`api/`, `application/`, `domain/`, `ports/`, `adapters/`, `worker/`). Only `adapters/providers/` changes:

```text
services/messaging-gateway/src/messaging_gateway/adapters/providers/
├── __init__.py
├── registry.py                  # ChannelAdapterRegistry (channel -> ChannelAdapter)
└── whatsapp/                    # all WhatsApp-specific code lives here only
    ├── __init__.py              # exports WhatsAppAdapter + build_whatsapp_adapter()
    ├── adapter.py               # ChannelAdapter impl + consistent error mapping
    ├── settings.py              # WhatsAppSettings
    ├── webhook.py               # challenge verification, X-Hub-Signature-256, parsing
    ├── payloads.py              # outbound text/voice/image/interactive builders + limits
    ├── media.py                 # Graph API media download/upload
    └── fake.py                  # FakeWhatsAppAdapter
```

## Planned Changes
1. **Adapter registry:** Add `ChannelAdapterRegistry` (`dict[str, ChannelAdapter]`) in `adapters/providers/registry.py`, wire it in `bootstrap.py`, and have use cases resolve the adapter by `channel` (failing cleanly on unknown channel).
2. **Webhook parameterization:** Move `/webhooks/whatsapp` to `/webhooks/{channel}` and delegate challenge verification and signature verification (`headers`, `raw_body`) to `ChannelAdapter`.
3. **Move channel policies to `ChannelAdapter`:** Expose `normalize_user_id`, `session_window_hours: int | None`, and `validate_outbound` (plus interactive limits) on the adapter interface instead of hardcoding them in `domain/rules.py` and `application/`.
4. **Explicit `channel` parameter:** Pass `channel` into `ManageBlocklistUseCase` and `ManageAllowlistUseCase` instead of hardcoding `"whatsapp"`; remove the `"whatsapp"` fallback in `FetchVoiceMediaUseCase`.
5. **Restructure WhatsApp adapter:** Split `whatsapp_adapter.py`, `fake_whatsapp_adapter.py`, and `whatsapp_*` settings into `adapters/providers/whatsapp/` and standardize error handling across all `ChannelAdapter` methods (including `resolve_media_download`).
6. **Typed `interactive` schema (optional cross-service step):** Replace `dict[str, Any]` with a channel-neutral discriminated union shared with `conversation-brain`.

## Acceptance Criteria
- No code outside `adapters/providers/whatsapp/` (and adapter registration in `bootstrap.py`) imports from `adapters/providers/whatsapp/` or hardcodes `"whatsapp"`.
- Adding a mock second provider in tests only requires registering a new `ChannelAdapter` implementation—no changes to `api/router.py`, `domain/`, or `application/`.
- All existing messaging-gateway tests pass with no behavior regression for WhatsApp.

## Decisions to Confirm in `/change`
1. **Webhook path backwards compatibility:** Keep `/webhooks/whatsapp` as an alias to `/webhooks/{channel}` or cut over directly?
2. **Cross-service scope:** Include replacing `interactive: dict[str, Any]` in `conversation-brain` now, or keep this change strictly inside `messaging-gateway`?
3. **Minor unrelated drift:** Leave `MEDIA_STORAGE_URL` vs `MEDIA_STORAGE_BASE_URL` and ignored `LOG_LEVEL` out of scope (separate fix) or fold in?
