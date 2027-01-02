# Messaging Gateway Service (`messaging-gateway`)
Status: READY

---

## 1. Purpose, and what is explicitly out of scope

### Purpose
`messaging-gateway` is the single channel-neutral front door and exit door for all user conversations (`REQ-MSG-001`). In v1 it provides a complete **WhatsApp Business Cloud API** implementation behind a pluggable `ChannelAdapter` protocol so future channels can be added without modifying any internal service.

Specifically, `messaging-gateway` owns:
- **Access & traffic gating at the door:** uniform blocklist, access mode (`Everyone` vs `Approved List Only` + testers), global pause mode with 15-minute active-session protection, and strict WhatsApp 24-hour customer service window enforcement.
- **Inbound reliability & burst settling:** provider message deduplication, immediate voice-note persistence to `media-storage`, unsupported-media/oversized-text rejection notices, and restart-safe per-user ordered burst combining (`6s`/`12s`/`18s`/`34s`; capped at `60s` or `5` items).
- **Gateway-side parallel STT (`D-013`):** after a burst settles, `messaging-gateway` transcribes all voice items in parallel via `voice-speech` (`POST /v1/stt`) *before* forwarding the completed text turn to `conversation-brain` (`POST /v1/turns`), handling STT failures, unclear audio, and stuck-voice timeouts directly with rate-limited (5m cooldown) user notices.
- **Outbound delivery & tracking:** verbatim text, voice (`Media ID` + optional text fallback), image (`Media ID` + caption), and interactive prompts (buttons, lists, clickable links, in-chat forms), ephemeral in-memory media relay from `media-storage`, typing/read receipts, delivery status tracking (`Accepted` → `Delivered` → `Read` / `Failed` / `Uncertain`), and delivery callbacks to `conversation-brain`.
- **Standalone operations:** boots with safe defaults, persists runtime config in `db_gateway`, exposes `/v1/admin/...` APIs, and emits operational alerts via the shared `AlertSink` (`D-009`).

### Explicitly Out of Scope (v1)
- **Conversation meaning, keyword scanning, persona, or text splitting (`REQ-MSG-002`):** never inspects message text for commands (`stop`, `human`, `text only`, crisis keywords), never rewrites copy, never splits long messages into bubbles (owned by `conversation-brain`).
- **Speech recognition or synthesis implementation:** never runs STT/TTS models locally; delegates STT to `voice-speech` (`D-013`) and never calls TTS directly.
- **Payment screenshots & QR images:** inbound images are politely rejected; outbound payment QR images are excluded (payments use clickable links/UPI deep links).
- **WhatsApp Templates outside 24h window (`REQ-MSG-026`):** no template fallback in v1; outbound attempts outside 24h return `Window Closed`.
- **Other channels & features (`D-NA-01`):** Mobile App, Web Form, Instagram, Telegram, push notifications, `LOGIN <code>` handoff, quoted/replied-to context, inbound media captions, outbound reactions, and flood reassurance notices.

---

## 2. Requirements covered (IDs from inventory)

Covers **`REQ-MSG-001` through `REQ-MSG-027`** from [inventory.md](../inventory.md) and [01-messaging-gateway-service.md](../../../prds/01-messaging-gateway-service.md):

| Requirement IDs | Scope |
| :--- | :--- |
| `REQ-MSG-001`, `REQ-MSG-002`, `REQ-MSG-003` | Channel neutrality (WhatsApp v1 + extensible adapters), zero meaning/keyword/splitting logic, standalone defaults + admin APIs + pluggable alert sink |
| `REQ-MSG-004` | Sync REST `/v1/` endpoints, Controller/Caller/Worker layering (`D-011`), `turn_id`/`message_id` correlation, WhatsApp webhook ingestion & delivery callbacks |
| `REQ-MSG-005` | `Receive User Turn` — ordered burst items forwarded to `conversation-brain` (`POST /v1/turns`) as text + modality/media metadata per `D-013` |
| `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-022`, `REQ-MSG-023`, `REQ-MSG-024` | `Send Message` — verbatim text (≤4,096 chars), voice (`Media ID` + optional fallback), image (`Media ID` + caption ≤1,024 chars), interactive (≤3 buttons, ≤10 list items, CTA URL, in-chat form) |
| `REQ-MSG-007` | `Show Activity / Typing` — WhatsApp read receipt + typing indicator |
| `REQ-MSG-008`, `REQ-MSG-026` | `Check Reachability` & strict 24-hour WhatsApp messaging window (`Window Closed`, no templates) |
| `REQ-MSG-009`, `REQ-MSG-025` | `Report Delivery Status` callback (`Accepted`/`Delivered`/`Read`/`Failed`/`Uncertain`); never blindly auto-resend on `Uncertain`; ops alert |
| `REQ-MSG-010`, `REQ-MSG-016` | **Superseded in part by APPROVED `D-013`:** because `messaging-gateway` itself executes parallel STT via `voice-speech` before calling `conversation-brain`, `conversation-brain` no longer calls STT or an external `Acknowledge Turn` endpoint. Instead, `messaging-gateway` owns the 6-minute stuck-voice safety deadline internally on its `burst_buffers` job (`stt_started_at`), clears it upon STT completion, and sends the rate-limited (5m) retry notice if STT fails or exceeds the stuck threshold |
| `REQ-MSG-011`, `REQ-MSG-012`, `REQ-MSG-013` | Uniform blocklist (highest priority, silent drop), access mode (`Open to Everyone` / `Approved List Only` + testers), Global Pause (polite notice, 15m active-session & tester bypass, in-flight outbound allowed) |
| `REQ-MSG-014`, `REQ-MSG-015`, `REQ-MSG-017`, `REQ-MSG-018`, `REQ-MSG-019` | Inbound text ≤3,000 chars, immediate voice `Store Media` (5m cooldown notice + alert on error), interactive replies, polite notice for unsupported media, silent ignore for stickers/reactions, inbound provider message dedup |
| `REQ-MSG-020` | Per-user burst settling (`6s`/`12s`/`18s`/`34s`, max `60s` or `5` items, toggleable) |
| `REQ-MSG-027` | Runtime configurable controls with safe standalone defaults and `/v1/admin/...` APIs |
| `REQ-MSG-028` | **Provider isolation (`CHG-001`, `D-077`):** `ChannelAdapterRegistry` keyed by channel; direct cutover to `/v1/webhooks/{channel}` (`404` unknown, `405` no GET challenge, `403` wrong verify token on `GET`, `401` invalid signature on `POST`); provider policies (`normalize_user_id`, `session_window_hours`, `validate_outbound`, `flow_reply` mapping) live on `ChannelAdapter`; `{channel}-voice:` idempotency prefix; structured `MediaResolveResult` on `resolve_media_download`; best-effort typing; typed `interactive` Pydantic models matching `messaging-gateway.yaml`; `DEFAULT_CHANNEL` in `GatewaySettings`; `WhatsAppSettings` in `adapters/providers/whatsapp/settings.py` loaded via `GATEWAY_WHATSAPP__*` in `build_whatsapp_adapter()`; zero imports or `"whatsapp"` channel literals outside `adapters/providers/whatsapp/` and registration in `bootstrap.py` |

---

## 3. Stack: baseline, plus any approved exceptions (decision IDs)

Follows [00-baseline.md](../00-baseline.md) with **zero exceptions**:
- **Runtime & Web:** Python `3.13.x`, `uv`, FastAPI `>=0.168,<0.169`, Uvicorn, Pydantic `>=2.14,<2.15`, `pydantic-settings`, `httpx >=0.28` (`D-002`).
- **Database:** PostgreSQL 18 (`postgres:18-alpine`), isolated logical database `db_gateway`, SQLAlchemy `>=2.1,<2.2` async + `asyncpg`, Alembic `>=1.20` (`D-003`).
- **Ephemeral State & Locks:** PostgreSQL-backed tables + `SELECT ... FOR UPDATE SKIP LOCKED` / `pg_advisory_xact_lock` (no Redis in v1; `D-004`, `D-015`).
- **Auth, Config & Alerts:** `libs/shared/auth.py` (`X-Internal-Api-Key`, `X-Admin-Api-Key`, HMAC-SHA256 webhook verification), `libs/shared/config_store.py` (30s cache), `libs/shared/alerts.py` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`) (`D-007`, `D-009`).
- **Observability & Quality:** `structlog` JSON to `stdout`, `pytest` + `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` (`D-010`, `D-012`).
- **Local Port:** `8001`.

---

## 3a. Internal architecture

Follows [01-code-architecture.md](../01-code-architecture.md) (`D-011`, `D-012`):

```text
services/messaging-gateway/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── src/messaging_gateway/
│   ├── main.py                          # FastAPI app factory + lifespan starting worker
│   ├── bootstrap.py                     # Composition root wiring DB, adapters, use cases
│   ├── settings.py                      # pydantic-settings env vars + safe defaults
│   ├── api/                             # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py                    # /v1/webhooks/{channel}, /v1/messages, /v1/activity/typing, /v1/users/.../reachability
│   │   ├── admin_router.py              # /v1/admin/config, /blocklist, /allowlist, /metrics
│   │   ├── health_router.py             # /healthz, /readyz
│   │   └── schemas.py                   # Pydantic DTOs (ConfigDict(extra="ignore"))
│   ├── application/                     # CALLER / USE CASE LAYER
│   │   ├── ingest_webhook_use_case.py   # Dedup, gating, voice Store Media, burst enqueue, status callbacks
│   │   ├── burst_enqueue.py             # Burst buffer creation and item enqueue helpers
│   │   ├── flush_burst_use_case.py      # Settled burst -> parallel STT -> enqueue turn to Brain
│   │   ├── burst_notifications.py       # Burst notice/alert and stuck-voice notification helpers
│   │   ├── dispatch_outbox_use_case.py  # Deliver user.turn.received & message.delivery.updated to Brain
│   │   ├── send_message_use_case.py     # Window check, ephemeral media relay, WhatsApp send, fallback
│   │   ├── outbound_delivery.py         # Envelope, media download, provider dispatch, fallback helpers
│   │   ├── show_activity_use_case.py    # Mark read + typing indicator
│   │   ├── check_reachability_use_case.py
│   │   ├── admin_use_cases.py           # Config, blocklist, allowlist, metrics
│   │   └── dto.py
│   ├── domain/                          # PURE DOMAIN LAYER (zero I/O)
│   │   ├── entities.py                  # InboundItem, BurstBuffer, OutboundMessage, GatewayConfig
│   │   ├── state_machine.py             # BurstStatus, DeliveryStatus, OutboxStatus transitions
│   │   ├── rules.py                     # Gating priority, 24h window, 15m active session, quiet-wait math, length checks
│   │   └── errors.py                    # DomainError subclasses
│   ├── ports/                           # INTERFACES (Protocols)
│   │   ├── repositories.py              # GatewayUnitOfWork & repo protocols
│   │   ├── clients.py                   # MediaStorageClient, VoiceSpeechClient, ConversationBrainClient
│   │   └── providers.py                 # ChannelAdapter protocol (WhatsApp v1)
│   ├── adapters/                        # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py                # SQLAlchemy 2.1 ORM models for db_gateway
│   │   │   ├── repositories.py
│   │   │   ├── burst_repository.py
│   │   │   ├── outbound_repositories.py
│   │   │   └── uow.py
│   │   ├── clients/
│   │   │   ├── media_storage_client.py  # httpx client -> http://media-storage:8007
│   │   │   ├── voice_speech_client.py   # httpx client -> http://voice-speech:8002
│   │   │   └── brain_client.py          # httpx client -> http://conversation-brain:8004
│   │   └── providers/
│   │       ├── registry.py              # ChannelAdapterRegistry (channel -> ChannelAdapter)
│   │       └── whatsapp/                # All WhatsApp-specific code lives here only
│   │           ├── __init__.py          # Exports WhatsAppAdapter + build_whatsapp_adapter()
│   │           ├── adapter.py           # ChannelAdapter impl + consistent error mapping
│   │           ├── settings.py          # WhatsAppSettings (env_prefix="GATEWAY_WHATSAPP__")
│   │           ├── webhook.py           # Challenge verification, X-Hub-Signature-256, parsing & flow_reply mapping
│   │           ├── payloads.py          # Outbound text/voice/image/interactive builders + limits
│   │           ├── media.py             # Graph API media download/upload
│   │           └── fake.py              # FakeWhatsAppAdapter
│   └── worker/                          # WORKER LAYER
│       ├── runner.py                    # Async loop polling bursts (1s), stuck-voice (15s), outbox (2s)
│       └── tasks.py                     # Thin handlers invoking application/ use cases
└── tests/
    ├── unit/
    ├── contract/
    └── integration/
```

### Key Interfaces (`ports/`)
- **`ChannelAdapter` (`ports/providers.py`):**
  - Channel-neutral DTOs (`InteractivePayload` discriminated union, `SendMessageCommand`, `MediaResolveResult`, `MediaSourceInfo`) live in `domain/` (zero I/O) so `ports/`, `api/`, `application/`, and `adapters/` depend strictly inward (`D-011`).
  - `channel_name: str` (e.g. `"whatsapp"`)
  - `session_window_hours: int | None` (e.g. `24` for WhatsApp; `None` for channels without a window)
  - `normalize_user_id(raw_id: str) -> str` *(sync)*
  - `validate_outbound(command: SendMessageCommand) -> None` *(sync; raises `InvalidGatewayInputError` → `400 Invalid Input` on provider limits such as text/caption/title lengths, button/list counts, or HTTPS-only `cta_url`)*
  - `verify_challenge(query_params: Mapping[str, str]) -> str` *(sync; returns challenge string on match; raises typed `DomainError` subclasses: `403 Forbidden` on wrong verify token, `405 Method Not Allowed` if channel does not support GET challenge verification)*
  - `verify_webhook_signature(headers: Mapping[str, str], raw_body: bytes) -> bool` *(sync)*
  - `parse_webhook(payload: dict) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]` *(sync; normalizes provider quirks such as WhatsApp `flow_reply`)*
  - `async resolve_media_download(provider_media_id: str) -> MediaResolveResult` *(`ok: bool`, `retryable: bool`, `error_code: str | None`, `source: MediaSourceInfo | None`; never raises uncaught HTTP/parse exceptions)*
  - `async send_text(channel_user_id: str, text: str) -> ProviderSendResult`
  - `async send_voice(channel_user_id: str, audio_bytes: bytes, mime_type: str) -> ProviderSendResult`
  - `async send_image(channel_user_id: str, image_bytes: bytes, mime_type: str, caption: str | None) -> ProviderSendResult`
  - `async send_interactive(channel_user_id: str, interactive: InteractivePayload) -> ProviderSendResult`
  - `async mark_read_and_typing(channel_user_id: str, provider_message_id: str) -> None` *(best-effort; failures tolerated and logged)*
- **`MediaStorageClient` (`ports/clients.py`):** `store_media_from_url(...)`, `get_temp_link(media_id)`, `download_temp_bytes(download_url)`.
- **`VoiceSpeechClient` (`ports/clients.py`):** `transcribe(audio_media_id, turn_id, part_index)`.
- **`ConversationBrainClient` (`ports/clients.py`):** `deliver_turn(payload)`, `deliver_status(payload)`.

---

## 3b. Orchestration

Follows [02-orchestration.md](../02-orchestration.md) and [flows.md](../contracts/flows.md) (`D-013`, `D-014`, `D-015`):

### Flows Coordinated / Joined
1. **Inbound Webhook → Async Media Store → Burst Settle → Parallel STT → Forward to Brain (Owner):**
   - Receives WhatsApp webhook → verifies HMAC → persists dedup & gating check (normalizing `channel_user_id` to digits-only E.164 without `+`) → appends item to `burst_buffers` & `burst_items` (voice items start with `media_fetch_status = 'pending'` and `provider_media_id`, returning HTTP `200` within `<500ms`).
   - `worker/` (`1s` poll) claims pending voice `burst_items` via `fetch_locked_until`, resolves WhatsApp media URL, and calls `media-storage` (`POST /v1/media`, `35s` timeout) to populate `audio_media_id` (`media_fetch_status = 'stored'`). If any voice item fails `Store Media`, the worker marks the item `'failed'`, marks the parent `burst_buffers.status = 'failed'` (never forwarding a partial burst, `D-024`), and sends the rate-limited `voice_store_error` notice.
   - `worker/` polls due bursts every `1s` (`SELECT ... FOR UPDATE SKIP LOCKED`), marks burst `transcribing` (`stt_started_at = now()`, `locked_until = now() + 210s`), runs `asyncio.gather` parallel `POST /v1/stt` to `voice-speech` for all voice items (`≤180s`), and re-claims stale `transcribing` bursts when `locked_until <= now()` within `stuck_voice_timeout_sec`.
   - On all items succeeding: builds complete `SignalEnvelope` JSON for `user.turn.received` (all items as text + `original_modality`, `audio_media_id`, `detected_language`, `audio_duration_sec`, `interactive_reply`) and writes it to `callback_outbox.payload_json` atomically with `burst_buffers.status = 'completed'`.
   - On any STT failure / `Needs Clarification` / stuck-voice timeout (`>360s`): marks burst `failed`, sends rate-limited (5m cooldown) polite retry notice to user, and emits an `AlertSink` event on provider/budget/service failures.
2. **Outbound Message Delivery (Participant called by `conversation-brain`):**
   - Validates input limits → reserves `outbound_messages(status='Pending')` in a short tx (`409` on concurrent duplicate `Pending`, replay on settled duplicate) → enforces `blocklist_entries` (`Failed`, `failure_reason="Blocked"`) and 24h window (`Window Closed` if expired) → if `voice`/`image`, fetches internal temp link from `media-storage`, downloads bytes into memory (`3s` timeout, 1 retry = `6s`), sends via `ChannelAdapter` (`9s` timeout), discards bytes immediately → updates `outbound_messages` → returns `Accepted` / `Window Closed` / `Failed` / `Uncertain` synchronously.
3. **WhatsApp Delivery Receipt Callback (Owner):**
   - Receives WhatsApp `statuses` webhook → updates `outbound_messages` monotonically (`Accepted → Delivered → Read`; `Accepted`/`Delivered → Failed` only, never `Read → Failed`) → inserts complete `SignalEnvelope` JSON for `message.delivery.updated` into `callback_outbox.payload_json` → `worker/` delivers verbatim to `conversation-brain` (`POST /v1/callbacks/delivery-status`).

### State Owned
`blocklist_entries`, `allowlist_entries`, `channel_session_states`, `inbound_dedup_records`, `burst_buffers`, `burst_items`, `outbound_messages`, `notice_cooldowns`, `callback_outbox`, `service_config` ([ownership.md](../contracts/ownership.md)).

### Time Budgets
- **Webhook HTTP ACK (`02-orchestration.md` §1):** `< 500ms` for ALL webhooks (text, voice, interactive, status). Inbound voice notes are persisted immediately as `pending_media_fetch` inside `burst_items`, returning HTTP `200` right away while `worker/` runs `resolve_media_download()` + `media-storage` `POST /v1/media` (`35s` timeout) asynchronously before settling the burst.
- **Inbound Voice Burst End-to-End (Flow A):** `Store Media (≤30s)` + `Burst Settle (≤60s)` + `Parallel STT (≤180s)` + `Forward to Brain (≤5s)` = **`275s` worst-case**.
- **Stuck-Voice Safety Ceiling:** Default **`360s` (6 minutes)** from `stt_started_at` (strictly above `voice-speech`'s `180s` retry ceiling).
- **Outbound `POST /v1/messages`:** `≤ 15s` (`media-storage` temp-link + download `3s` with 1 retry = `6s` max + WhatsApp upload/send `9s` = `15s` worst-case, matching `02-orchestration.md` §5 Flow B).

### Compensation & Retry Ownership (`D-014`)
- `messaging-gateway` **never** retries `voice-speech` STT (`voice-speech` owns the 180s provider failover loop) and **never** retries `media-storage` source downloads (`media-storage` owns the 30s fetch retry).
- `messaging-gateway` **never** blindly auto-retries outbound WhatsApp sends that return `Uncertain` (`REQ-MSG-025`); it persists `status = 'Uncertain'`, emits an Ops alert, and returns `Uncertain` to `conversation-brain`.
- `messaging-gateway` **does** own durable exponential-backoff retries in `callback_outbox` for delivering `user.turn.received` and `message.delivery.updated` to `conversation-brain`.

---

## 4. Data

Logical database: **`db_gateway`** (PostgreSQL 18, `TIMESTAMPTZ` UTC everywhere, prefixed UUIDv7 IDs per `D-008`, Alembic migrations in `services/messaging-gateway/alembic/versions/`).

### 4.1 `service_config`
Shared runtime configuration table (`D-009`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `key` | `VARCHAR(100)` | `PRIMARY KEY` | Config key (see Section 12) |
| `value_json` | `JSONB` | `NOT NULL` | Typed value |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_by` | `VARCHAR(100)` | `NOT NULL DEFAULT 'system'` | Operator ID or `'system'` |

### 4.2 `blocklist_entries`
Uniform cross-channel blocklist (`REQ-MSG-011`). WhatsApp `channel_user_id` values are always normalized to **digits-only E.164 without leading `+`** (strip spaces, hyphens, parentheses, and `+`) on both admin endpoints and webhooks (`D-024`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(40)` | `PRIMARY KEY` | Prefixed UUIDv7 (`blk_...`) |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL UNIQUE` | Normalized phone/user ID (digits-only E.164 without `+` for WhatsApp) |
| `reason` | `TEXT` | `NULL` | Optional operator reason |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `created_by` | `VARCHAR(100)` | `NOT NULL` | `X-Operator-Id` |

### 4.3 `allowlist_entries`
Allowlist & designated tester registry (`REQ-MSG-012`, `REQ-MSG-013`). Same `channel_user_id` normalization as `blocklist_entries`.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(40)` | `PRIMARY KEY` | Prefixed UUIDv7 (`alw_...`) |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL UNIQUE` | Normalized phone/user ID (digits-only E.164 without `+` for WhatsApp) |
| `is_tester` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Bypasses Global Pause & Approved-Only gating |
| `note` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_by` | `VARCHAR(100)` | `NOT NULL` | `X-Operator-Id` |

### 4.4 `channel_session_states`
Tracks WhatsApp 24-hour window and 15-minute active-session heuristic (`REQ-MSG-008`, `REQ-MSG-013`, `REQ-MSG-026`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `channel` | `VARCHAR(32)` | `PRIMARY KEY (channel, channel_user_id)` | `'whatsapp'` |
| `channel_user_id` | `VARCHAR(128)` | `PRIMARY KEY (channel, channel_user_id)` | |
| `last_inbound_at` | `TIMESTAMPTZ` | `NULL` | Governs 24h window (`last_inbound_at + 24h`) |
| `last_activity_at` | `TIMESTAMPTZ` | `NULL` | Updated on allowed inbound or outbound; governs 15m pause bypass |
| `last_inbound_provider_msg_id` | `VARCHAR(128)` | `NULL` | Used by `POST /v1/activity/typing` to mark read |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.5 `inbound_dedup_records`
Prevents duplicate processing of redelivered provider webhooks (`REQ-MSG-019`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `channel` | `VARCHAR(32)` | `PRIMARY KEY (channel, provider_message_id)` | |
| `provider_message_id` | `VARCHAR(128)` | `PRIMARY KEY (channel, provider_message_id)` | WhatsApp `wamid.*` |
| `received_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
- **Index:** `idx_inbound_dedup_received_at (received_at)` for pruning.
- **Retention:** Pruned after **7 days** by daily worker sweep.

### 4.6 `burst_buffers`
Durable per-user burst settling & STT coordination table (`REQ-MSG-020`, `D-013`, `D-015`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `burst_id` | `VARCHAR(40)` | `PRIMARY KEY` | `brs_...` |
| `turn_id` | `VARCHAR(40)` | `NOT NULL UNIQUE` | `trn_...` generated when burst opens |
| `channel` | `VARCHAR(32)` | `NOT NULL` | `'whatsapp'` |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL` | |
| `status` | `VARCHAR(32)` | `NOT NULL` | `collecting \| transcribing \| completed \| failed` |
| `item_count` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `voice_count` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `first_item_at` | `TIMESTAMPTZ` | `NOT NULL` | Governs 60s max cap |
| `last_item_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `run_at` | `TIMESTAMPTZ` | `NOT NULL` | Next flush deadline |
| `stt_started_at` | `TIMESTAMPTZ` | `NULL` | Governs 6m stuck-voice safety timer |
| `locked_until` | `TIMESTAMPTZ` | `NULL` | Worker lease for crash recovery |
| `trace_id` | `VARCHAR(40)` | `NOT NULL` | `trc_...` |
| `failure_reason` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
- **Indexes:**
  - Partial unique index `uq_burst_collecting_user ON burst_buffers (channel, channel_user_id) WHERE status = 'collecting'` (guarantees at most 1 open collecting burst per user).
  - `idx_burst_due ON burst_buffers (status, run_at)` for 1s worker poll.
  - `idx_burst_stuck_stt ON burst_buffers (status, stt_started_at) WHERE status = 'transcribing'`.
- **Retention:** Completed/failed rows retained **30 days**, then pruned.

### 4.7 `burst_items`
Ordered items inside a burst (`REQ-MSG-005`, `REQ-MSG-020`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `VARCHAR(40)` | `PRIMARY KEY` | `bit_...` |
| `burst_id` | `VARCHAR(40)` | `NOT NULL REFERENCES burst_buffers(burst_id) ON DELETE CASCADE` | |
| `item_index` | `INTEGER` | `NOT NULL` | `0, 1, 2, ...` exact arrival order |
| `provider_message_id` | `VARCHAR(128)` | `NOT NULL` | |
| `original_modality` | `VARCHAR(32)` | `NOT NULL` | `text \| voice \| interactive` |
| `text` | `TEXT` | `NULL` | Populated at ingest for `text`/`interactive`, or after STT for `voice` |
| `audio_media_id` | `VARCHAR(40)` | `NULL` | `med_...` populated once worker finishes `Store Media` |
| `provider_media_id` | `VARCHAR(128)` | `NULL` | WhatsApp media ID queued for async `Store Media` fetch |
| `media_fetch_status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'stored'` | `'pending' \| 'stored' \| 'failed'` (voice starts `'pending'`) |
| `fetch_locked_until` | `TIMESTAMPTZ` | `NULL` | Worker lease (`now() + 45s`) for `1s` async voice-fetch worker |
| `audio_duration_sec` | `DOUBLE PRECISION` | `NULL` | Returned by `voice-speech` |
| `detected_language` | `VARCHAR(32)` | `NULL` | Returned by `voice-speech` |
| `interactive_reply_json` | `JSONB` | `NULL` | Typed structured interactive selection (`button_reply \| list_reply \| flow_response`) |
| `arrived_at` | `TIMESTAMPTZ` | `NOT NULL` | |
- **Constraints & Indexes:**
  - `UNIQUE (burst_id, item_index)`.
  - Partial index `idx_burst_items_pending_fetch ON burst_items (arrived_at) WHERE media_fetch_status = 'pending'` (fast `1s` async voice-fetch worker poll).

### 4.8 `outbound_messages`
Tracks every outbound send attempt & delivery receipt lifecycle (`REQ-MSG-006`, `REQ-MSG-009`, `REQ-MSG-025`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `message_id` | `VARCHAR(40)` | `PRIMARY KEY` | `msg_...` |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL UNIQUE` | From `X-Idempotency-Key` |
| `turn_id` | `VARCHAR(40)` | `NULL` | Correlated `trn_...` |
| `channel` | `VARCHAR(32)` | `NOT NULL` | `'whatsapp'` |
| `channel_user_id` | `VARCHAR(128)` | `NOT NULL` | Normalized digits-only E.164 without `+` |
| `message_type` | `VARCHAR(32)` | `NOT NULL` | `text \| voice \| image \| interactive` |
| `media_id` | `VARCHAR(40)` | `NULL` | `med_...` if voice/image |
| `provider_message_id` | `VARCHAR(128)` | `NULL` | WhatsApp `wamid.*` returned on `Accepted` |
| `status` | `VARCHAR(32)` | `NOT NULL` | `Pending \| Accepted \| Delivered \| Read \| Failed \| Uncertain \| Window Closed` |
| `used_text_fallback` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | `TRUE` if voice fell back to text |
| `failure_reason` | `TEXT` | `NULL` | Sanitized reason (e.g., `"Blocked"`) |
| `response_json` | `JSONB` | `NULL` | Settled `SendMessageEnvelope` JSON replayed on idempotent retry |
| `trace_id` | `VARCHAR(40)` | `NOT NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
- **Indexes:**
  - `idx_outbound_provider_msg_id ON outbound_messages (channel, provider_message_id) WHERE provider_message_id IS NOT NULL` (webhook receipt lookup).
  - `idx_outbound_user_created ON outbound_messages (channel, channel_user_id, created_at DESC)`.
- **Retention:** 90 days.

### 4.9 `notice_cooldowns`
Enforces 5-minute rate-limit cooldown on gateway notices (`REQ-MSG-015`, `REQ-MSG-016`, `REQ-MSG-027`).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `channel` | `VARCHAR(32)` | `PRIMARY KEY (channel, channel_user_id, notice_category)` | |
| `channel_user_id` | `VARCHAR(128)` | `PRIMARY KEY (channel, channel_user_id, notice_category)` | |
| `notice_category` | `VARCHAR(64)` | `PRIMARY KEY (channel, channel_user_id, notice_category)` | `voice_store_error \| voice_stt_error \| global_pause \| unsupported_media \| text_too_long` |
| `last_sent_at` | `TIMESTAMPTZ` | `NOT NULL` | |

### 4.10 `callback_outbox`
Durable Postgres outbox for at-least-once callbacks to `conversation-brain` (`D-015`, [events.md](../contracts/events.md)).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `event_id` | `VARCHAR(40)` | `PRIMARY KEY` | `evt_...` |
| `event_type` | `VARCHAR(64)` | `NOT NULL` | `user.turn.received \| message.delivery.updated` |
| `target_path` | `VARCHAR(128)` | `NOT NULL` | `/v1/turns` or `/v1/callbacks/delivery-status` |
| `payload_json` | `JSONB` | `NOT NULL` | Complete `SignalEnvelope` JSON (POSTed verbatim by `DispatchOutboxUseCase`) |
| `trace_id` | `VARCHAR(40)` | `NOT NULL` | |
| `turn_id` | `VARCHAR(40)` | `NULL` | |
| `status` | `VARCHAR(32)` | `NOT NULL DEFAULT 'pending'` | `pending \| delivered \| dead_letter` |
| `attempts` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `run_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Backoff schedule |
| `locked_until` | `TIMESTAMPTZ` | `NULL` | |
| `last_error` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
- **Index:** `idx_outbox_due ON callback_outbox (status, run_at) WHERE status = 'pending'`.

---

## 5. API

Authoritative OpenAPI 3.1 contract: [messaging-gateway.yaml](../contracts/api/messaging-gateway.yaml).  
All internal/admin responses use the uniform envelope (`D-006`, `D-008`): `{schema_version, status, data, error, trace_id}`.

### 5.1 `GET /v1/webhooks/{channel}`
- **Auth:** None (public webhook verification challenge delegated to `ChannelAdapter.verify_challenge(query_params)`).
- **Query Params:** Optional provider-specific params (for WhatsApp: `hub.mode`, `hub.verify_token`, `hub.challenge`).
- **Response:** `200 text/plain` echoing the returned challenge string; `404` (`ErrorEnvelope`) for unknown channel; `405` (`ErrorEnvelope`) if channel does not support GET challenge verification; `403` (`ErrorEnvelope`) on invalid verify token.

### 5.2 `POST /v1/webhooks/{channel}`
- **Auth:** Delegated to `ChannelAdapter.verify_webhook_signature(headers, raw_body)` (`D-007`, `D-077`). For WhatsApp, `X-Hub-Signature-256` HMAC-SHA256 verified against `GATEWAY_WHATSAPP__APP_SECRET` using constant-time comparison. Unknown channel → `404` (`ErrorEnvelope`); invalid/missing signature → `401` (`ErrorEnvelope`).
- **Request:** Raw provider webhook JSON.
- **Response:** `200 OK` `{ "status": "Success" }` once events are verified and persisted.

### 5.3 `POST /v1/messages`
- **Auth:** `X-Internal-Api-Key` + `X-Caller-Service` + `X-Idempotency-Key` (mandatory) + `X-Trace-Id` + optional `X-Turn-Id`.
- **Request Body:**
  ```json
  {
    "turn_id": "trn_019...",
    "channel": "whatsapp",
    "channel_user_id": "919876543210",
    "message_type": "text | voice | image | interactive",
    "text": "string | null",
    "media_id": "med_019... | null",
    "fallback_text": "string | null",
    "caption": "string | null",
    "interactive": {
      "subtype": "buttons | list | cta_url | flow_form",
      "body_text": "string",
      "header_text": "string | null",
      "footer_text": "string | null",
      "buttons": [{ "id": "string", "title": "string" }],
      "list_button_text": "string | null",
      "list_items": [{ "id": "string", "title": "string", "description": "string | null" }],
      "cta_display_text": "string | null",
      "cta_url": "https://... | null",
      "flow_id": "string | null",
      "flow_cta": "string | null",
      "flow_token": "string | null",
      "flow_screen": "string | null",
      "flow_data": {}
    }
  }
  ```
  *(Typed discriminated union on `subtype` in [messaging-gateway.yaml](../contracts/api/messaging-gateway.yaml): `buttons`, `list`, `cta_url`, `flow_form`.)*
- **Validation (`404 Not Found` for unknown `channel`; `400 Invalid Input` via `ErrorEnvelope` for provider limits in `ChannelAdapter.validate_outbound`; `422` via `ErrorEnvelope` for schema/type errors):**
  - `message_type == "text"`: `text` required, non-empty, provider max length (e.g., `len(text) <= 4096` for WhatsApp, `REQ-MSG-021`).
  - `message_type == "voice"`: `media_id` required; if `fallback_text` provided, provider max length (e.g., `<= 4096` for WhatsApp).
  - `message_type == "image"`: `media_id` required; if `caption` provided, provider max length (e.g., `<= 1024` for WhatsApp, `REQ-MSG-023`).
  - `message_type == "interactive"`: `interactive` required (discriminated union on `subtype`); provider limits enforced in `ChannelAdapter.validate_outbound` (`400 Invalid Input`, e.g., WhatsApp `buttons`: `1..3` items; `list`: `1..10` items; `cta_url`: valid HTTPS URL; `flow_form`: `flow_id` and `flow_cta` required, `REQ-MSG-024`).
- **Concurrency Conflict (`409` via `ErrorEnvelope`):** Returned if an identical `X-Idempotency-Key` is currently in-flight (`status == "Pending"`).
- **Response (`200 OK`):** `SendMessageEnvelope`:
  - `status`: `"Accepted" | "Window Closed" | "Failed" | "Uncertain"`
  - `data`: `{ "message_id": "msg_019...", "used_text_fallback": false }`
  - `error`: populated on `Failed` (including `failure_reason="Blocked"`), `Window Closed`, or `Uncertain`.

### 5.4 `POST /v1/activity/typing`
- **Auth:** `X-Internal-Api-Key` + `X-Caller-Service`.
- **Request:** `{ "channel": "whatsapp", "channel_user_id": "919876543210" }`.
- **Response (`200 OK`):** `ApiResponse(status="Success", data={"sent": true|false})`. Best-effort; returns `sent: false` gracefully if no `last_inbound_provider_msg_id` exists or channel does not support typing (`REQ-MSG-007`).

### 5.5 `GET /v1/users/{channel}/{channel_user_id}/reachability`
- **Auth:** `X-Internal-Api-Key` + `X-Caller-Service`.
- **Evaluation Priority (`D-024`):** Normalizes `channel_user_id` (digits-only E.164 without `+` for WhatsApp), then evaluates strictly in order:
  1. `blocklist_entries` match → `reachable: false, reason: "Blocked"`
  2. `access_mode == "approved_only"` and not in `allowlist_entries` → `reachable: false, reason: "Disallowed"`
  3. `last_inbound_at is None` or `now() > last_inbound_at + 24h` → `reachable: false, reason: "Window Closed"`
  4. Else → `reachable: true, reason: "Window Open"`
- **Response (`200 OK`):**
  ```json
  {
    "schema_version": "1.0",
    "status": "Success",
    "data": {
      "reachable": true,
      "reason": "Window Open | Window Closed | Blocked | Disallowed",
      "window_expires_at": "2026-12-25T10:00:00Z"
    },
    "error": null,
    "trace_id": "trc_019..."
  }
  ```

### 5.6 Admin & Health Endpoints
- `GET /v1/admin/config` (`X-Admin-Api-Key` + `X-Operator-Id`) → returns effective runtime config map.
- `PATCH /v1/admin/config` (`X-Admin-Api-Key` + `X-Operator-Id`) → validates and updates `service_config` keys; invalidates 30s cache immediately (`D-009`).
- `POST /v1/admin/blocklist` (`X-Admin-Api-Key` + `X-Operator-Id`) → `{ "action": "add | remove", "channel_user_id": "...", "channel": "optional", "reason": "..." }` (uses `channel` or `DEFAULT_CHANNEL` solely to pick `ChannelAdapter.normalize_user_id`; returns `404` if unknown `channel` is provided).
- `POST /v1/admin/allowlist` (`X-Admin-Api-Key` + `X-Operator-Id`) → `{ "action": "add | remove", "channel_user_id": "...", "channel": "optional", "is_tester": false, "note": "..." }` (uses `channel` or `DEFAULT_CHANNEL` solely to pick `ChannelAdapter.normalize_user_id`; returns `404` if unknown `channel` is provided).
- `GET /v1/admin/metrics` (`X-Admin-Api-Key` + `X-Operator-Id`) → counters (`inbound_received`, `inbound_deduped`, `inbound_blocked`, `inbound_paused`, `bursts_flushed`, `stt_succeeded`, `stt_failed`, `outbound_accepted`, `outbound_window_closed`, `outbound_failed`, `outbound_uncertain`) are process-local in-memory counters (reset on restart); `outbox_pending` and `outbox_dead_letter` are live DB-queried gauges from `callback_outbox`.
- `GET /healthz` → `200 { "status": "ok" }`.
- `GET /readyz` → executes `SELECT 1` on `db_gateway`; `200` or `503`.

---

## 6. Logic

### 6.1 Inbound Webhook Ingestion (`IngestWebhookUseCase`)
1. Resolve `ChannelAdapter` by `channel` (`404` if unknown), then verify webhook via `adapter.verify_webhook_signature(headers, raw_body)`; reject with `401` on mismatch.
2. Parse payload via `ChannelAdapter.parse_webhook()` into normalized inbound messages and delivery status events.
3. For each **delivery status event**:
   - Open `UnitOfWork`: look up `outbound_messages` by `(channel, provider_message_id)`. If not found, ignore.
   - Apply monotonic transition (`Accepted → Delivered → Read`, or `Accepted`/`Delivered → Failed` only — never `Read → Failed`). If status did not advance (duplicate/out-of-order webhook), commit no-op.
   - Else update `outbound_messages.status`, `failure_reason`, `updated_at`, and insert complete `SignalEnvelope` JSON for `message.delivery.updated` into `callback_outbox.payload_json` in the **same transaction**.
4. For each **inbound message event**:
   - **Normalize ID (`D-024`):** Normalize WhatsApp `channel_user_id` to digits-only E.164 without leading `+` (strip whitespace, hyphens, parentheses, `+`).
   - **Dedup (`REQ-MSG-019`):** `INSERT INTO inbound_dedup_records ... ON CONFLICT DO NOTHING`. If 0 rows inserted, skip silently.
   - **Gating (`REQ-MSG-011`..`013`):**
     1. Check `blocklist_entries` by normalized `channel_user_id` → if present, **silent drop**.
     2. If `access_mode == "approved_only"` and user not in `allowlist_entries` → **silent drop**.
     3. Check `channel_session_states` for `(channel, channel_user_id)`:
        - Update `last_inbound_at = arrived_at` and `last_inbound_provider_msg_id = provider_message_id` (WhatsApp 24h window reopens whenever a non-blocked/allowed user messages).
        - If `global_pause_enabled == True`: allow only if `is_tester == True` OR `last_activity_at >= now() - active_session_window_minutes (15m)`. Otherwise send rate-limited `global_pause` notice (5m cooldown) and stop (do **not** update `last_activity_at`).
     4. Update `last_activity_at = arrived_at`.
   - **Type handling (`REQ-MSG-014`..`018`):**
     - `sticker` / `reaction`: **silent ignore**.
     - `image` / `document` / `video` / `location` (unsupported v1): send rate-limited `unsupported_media` polite notice (5m cooldown) and stop.
     - `text` with `len(text) > max_inbound_text_chars (3000)`: send rate-limited `text_too_long` polite notice (5m cooldown) and stop.
     - `interactive`: derive `text` and typed `interactive_reply_json` explicitly:
       - `button_reply`: `text = title`, `interactive_reply_json = {"reply_type": "button_reply", "id": id, "title": title}`.
       - `list_reply`: `text = title`, `interactive_reply_json = {"reply_type": "list_reply", "id": id, "title": title, "description": description}`.
       - `nfm_reply` (WhatsApp Flow): `text = body` if non-empty else canonical JSON string of `response_json`; `interactive_reply_json = {"reply_type": "flow_response", "flow_token": flow_token, "response_json": parsed_json}`.
     - `voice`: insert immediately into `burst_items` with `media_fetch_status = 'pending'` (storing `provider_media_id`) so `POST /v1/webhooks/{channel}` returns HTTP `200` within `<500ms` (`02-orchestration.md` §1). The `1s` `worker/` claims rows where `media_fetch_status = 'pending' AND (fetch_locked_until IS NULL OR fetch_locked_until <= now())` (`FOR UPDATE SKIP LOCKED`, setting `fetch_locked_until = now() + 45s`), resolves the provider download URL via `ChannelAdapter.resolve_media_download()` (which returns `MediaResolveResult` with `ok`, `retryable`, `error_code`, `source`; gateway does **not** retry inline — `retryable` is logged/recorded for ops visibility), calls `media-storage` `POST /v1/media` (`category="user_voice_notes"`, `source_url`, `source_auth_header`, `X-Idempotency-Key: <channel>-voice:<provider_message_id>`, timeout `35s`), and updates `audio_media_id` (`media_fetch_status = 'stored'`, `fetch_locked_until = NULL`). If `resolve_media_download()` returns `ok=False`, or `media-storage` returns non-`Success` or times out, the worker marks `burst_items.media_fetch_status = 'failed'`, marks the parent `burst_buffers.status = 'failed'` (`failure_reason = 'voice_store_error'`, never forwarding a partial burst per `D-024`), sends a rate-limited `voice_store_error` notice (5m cooldown), and emits `AlertSink` (`severity="error"`, `category="media_storage_inbound_error"`). A burst waits for all `pending` voice fetches to finish before entering `transcribing`.
   - **Burst enqueue (`REQ-MSG-020`):**
     - Acquire `pg_advisory_xact_lock(hashtext(channel || ':' || channel_user_id))` inside `UnitOfWork`.
     - Fetch or create `burst_buffers` row where `status = 'collecting'`.
     - Insert `burst_items` row with `item_index = burst.item_count`.
     - Increment `item_count` (and `voice_count` if `voice`).
     - Compute quiet wait: `voice_count >= 2 → 34s`; `voice_count == 1 → 18s`; `original_modality == 'interactive'` → `0s` immediate flush if sole item (`item_count == 1`), else `6s`; latest item `text` has `<= 3 words` → `12s`; else `6s`.
     - If `not burst_enabled` OR `item_count >= max_burst_items (5)` OR `quiet_wait == 0s`: set `run_at = now()`.
     - Else: `run_at = min(now() + quiet_wait, first_item_at + max_burst_wait_sec (60s))`.
     - Commit transaction.

### 6.2 Burst Settling & Parallel STT (`FlushBurstUseCase`, `D-013`)
Triggered by `worker/` every `1s`:
1. Claim up to 5 due bursts in a short transaction:
   - First, check for due `collecting` bursts:
     `SELECT ... FROM burst_buffers b WHERE b.status = 'collecting' AND b.run_at <= now() AND NOT EXISTS (SELECT 1 FROM burst_items bi WHERE bi.burst_id = b.burst_id AND bi.media_fetch_status = 'pending') FOR UPDATE SKIP LOCKED`
     - If any `burst_items` row has `media_fetch_status = 'failed'`: mark `burst_buffers.status = 'failed'`, `failure_reason = 'voice_store_error'`, commit, send rate-limited `voice_store_error` notice, and do **not** call STT or forward partial burst (`D-024`).
     - If `voice_count > 0`: update `status = 'transcribing'`, `stt_started_at = now()`, `locked_until = now() + 210s`.
     - If `voice_count == 0`: skip STT and jump directly to step 4.
   - Also re-claim stale crashed `transcribing` bursts:
     `SELECT ... FROM burst_buffers b WHERE b.status = 'transcribing' AND b.locked_until <= now() AND b.stt_started_at > now() - stuck_voice_timeout_sec FOR UPDATE SKIP LOCKED`
     - Renew `locked_until = now() + 210s` and proceed to step 2 (only transcribing voice items where `text IS NULL`).
2. Load ordered `burst_items`. For all items with `original_modality == 'voice'` (and `text IS NULL`), invoke `voice-speech` `POST /v1/stt` in parallel (`asyncio.gather`) passing `audio_media_id`, `turn_id`, `part_index = item_index` (HTTP timeout `190s` to accommodate `voice-speech`'s `180s` failover window).
3. Evaluate STT results:
   - If **any** voice item returns status != `Success` (e.g., `Needs Clarification`, `Invalid Input / Limit Exceeded`, `Budget Exceeded`, `Service Disabled`, `Provider Failed / Retry Exhausted`) or raises timeout/network error:
     - Open `UnitOfWork`: set `burst_buffers.status = 'failed'`, `failure_reason = ...`; commit.
     - Send rate-limited `voice_stt_error` notice (5m cooldown) via `ChannelAdapter.send_text()`.
     - Emit `AlertSink` (`severity="error"`, `category="stt_failed"`) for `Budget Exceeded`, `Service Disabled`, `Provider Failed / Retry Exhausted`, or network/timeout errors (not for user-side `Needs Clarification`).
     - Return (do **not** forward partial/broken burst to `conversation-brain`).
   - If **all** voice items succeed: update each voice `burst_items` row with `text = transcript`, `detected_language`, `audio_duration_sec`.
4. Open `UnitOfWork`:
   - Build complete `SignalEnvelope` JSON for `user.turn.received` with all `burst_items` ordered by `item_index` (`is_burst_combined = item_count > 1`).
   - Insert into `callback_outbox` (`target_path = "/v1/turns"`, `turn_id = burst.turn_id`, `payload_json = complete SignalEnvelope JSON`).
   - Update `burst_buffers.status = 'completed'`.
   - Commit.

### 6.3 Stuck-Voice Safety Sweep (`REQ-MSG-016`, `D-013`)
Triggered by `worker/` every `15s`:
1. Query `burst_buffers WHERE status = 'transcribing' AND stt_started_at <= now() - stuck_voice_timeout_sec (360s) FOR UPDATE SKIP LOCKED`.
2. Mark `status = 'failed'`, `failure_reason = 'stuck_voice_timeout'`.
3. Send rate-limited `voice_stt_error` notice (5m cooldown) and emit `AlertSink` (`severity="warning"`, `category="stuck_voice_timeout"`).

### 6.4 Outbox Delivery to `conversation-brain` (`DispatchOutboxUseCase`)
Triggered by `worker/` every `2s`:
1. Claim due `callback_outbox` rows (`status = 'pending' AND run_at <= now() FOR UPDATE SKIP LOCKED`).
2. `POST` `payload_json` (complete `SignalEnvelope` JSON) verbatim to `conversation-brain` (`target_path`) with `X-Trace-Id`, `X-Turn-Id`, `X-Idempotency-Key = event_id`, `X-Internal-Api-Key`, `X-Caller-Service = messaging-gateway`.
3. On `2xx`: mark `status = 'delivered'`.
4. On permanent `4xx` (except `429`): mark `status = 'dead_letter'` immediately and emit `AlertSink` (`severity="critical"`, `category="brain_callback_dead_letter"`) — never retry malformed payloads infinitely.
5. On `429`/`5xx`/timeout/network error: increment `attempts`; if `attempts >= 10`, mark `status = 'dead_letter'` and emit `AlertSink` (`severity="critical"`, `category="brain_callback_dead_letter"`). Else schedule exponential backoff (`2s, 4s, 8s, ..., max 60s`).

### 6.5 Outbound Message Delivery (`SendMessageUseCase`)
1. **Normalize & Validate:** Normalize WhatsApp `channel_user_id` to digits-only E.164 without `+`. Enforce text ≤4,096 chars, image caption ≤1,024 chars, interactive subtype constraints → `400 Invalid Input` (`ErrorEnvelope`) on domain-limit violation (`422` on schema error).
2. **Reserve-First Idempotency (`D-025`):** Open a short `UnitOfWork` and attempt `INSERT INTO outbound_messages (message_id, idempotency_key, ..., status='Pending') ON CONFLICT (idempotency_key) DO NOTHING`:
   - If conflict occurred, read existing row:
     - If `status == 'Pending'` (concurrent duplicate in flight): return HTTP `409` (`ErrorEnvelope`).
     - Else (settled): replay stored `response_json` (`SendMessageEnvelope`) immediately (callers retrying a definite `Failed` Part 2+ send use a fresh per-attempt `X-Idempotency-Key` such as `msg:<turn_id>:p<part>:a<attempt>`, and never retry `Uncertain`).
   - Else commit the `'Pending'` reservation before any external HTTP I/O.
3. **Blocklist Check (`D-024`):** Check `blocklist_entries` by normalized `channel_user_id`. If present, update `outbound_messages(status="Failed", failure_reason="Blocked", response_json=...)` and return `200` with `status="Failed"`, `error={code: "Blocked", ...}`.
4. **24h Window Check (`REQ-MSG-026`):** Read `channel_session_states`. If `last_inbound_at is None` OR `now() > last_inbound_at + 24h`:
   - Update `outbound_messages(status="Window Closed", response_json=...)` and return `status="Window Closed"`.
   - *(Note: Global Pause does **not** block outbound messages per `REQ-MSG-013`.)*
5. **Media Relay (for `voice` / `image`):**
   - Call `media-storage` `POST /v1/media/{media_id}/temp-link`, then download bytes into memory via `GET /v1/internal/download/{token}` (`3s` timeout, 1 retry on transient connect error = `6s` max) inside a `try ... finally` block that zeroes/discards bytes immediately after send (`REQ-MSG-022`, `REQ-MSG-023`).
   - If `media-storage` returns `Not Found`, `Expired / Deleted`, `Service Disabled`, or `Storage Unavailable` (or network error):
     - Emit `AlertSink` on `Service Disabled` / `Storage Unavailable` / network error.
     - If `message_type == "voice"` and `fallback_text` is provided: send `fallback_text` as text (`used_text_fallback = True`).
     - Else update `outbound_messages(status="Failed", failure_reason=..., response_json=...)` and return `status="Failed"`.
6. **Channel Send:** Call `ChannelAdapter.send_*()` (`9s` timeout).
   - If `voice` send fails with definite provider rejection and `fallback_text` is provided: attempt `send_text(fallback_text)` (`used_text_fallback = True`).
   - **Never retry `Uncertain`** (network timeout / connection drop after request left gateway, `REQ-MSG-025`): update `outbound_messages(status="Uncertain", response_json=...)`, emit `AlertSink` (`severity="critical"`, `category="outbound_send_uncertain"`), return `Uncertain`.
   - On `Accepted`: update `outbound_messages(status="Accepted", provider_message_id=..., response_json=...)`, update `channel_session_states.last_activity_at = now()`, return `Accepted` with `message_id`.
   - On definite `Failed`: update `outbound_messages(status="Failed", failure_reason=..., response_json=...)`, return `Failed`.

### 6.6 Rate-Limited Gateway Notice Helper
Before sending any gateway-generated notice (`voice_store_error`, `voice_stt_error`, `global_pause`, `unsupported_media`, `text_too_long`):
- Check `notice_cooldowns` for `(channel, channel_user_id, notice_category)`.
- If `last_sent_at >= now() - notice_cooldown_sec (300s)`: suppress notice silently.
- Else upsert `last_sent_at = now()` and send the configured notice text via `ChannelAdapter.send_text()` (respecting 24h window).

---

## 7. State machines

### 7.1 `BurstBuffer.status`
```mermaid
stateDiagram-v2
    [*] --> collecting : First inbound item
    collecting --> collecting : Additional item (cap < 5 & < 60s)
    collecting --> failed : Any voice item media_fetch_status = 'failed'
    collecting --> transcribing : Due & voice_count > 0
    collecting --> completed : Due & voice_count == 0 (enqueued to outbox)
    transcribing --> completed : All parallel STT succeeded (enqueued to outbox)
    transcribing --> failed : Any STT failed / unclear / >360s stuck timeout
```

### 7.2 `OutboundMessageRecord.status`
```mermaid
stateDiagram-v2
    [*] --> Pending : Reserve-first idempotency row
    Pending --> Window_Closed : Outside 24h window
    Pending --> Accepted : WhatsApp accepted (wamid)
    Pending --> Failed : Blocked or definite send/media failure
    Pending --> Uncertain : Timeout/drop after send (NEVER auto-retried)
    Accepted --> Delivered : WhatsApp delivered webhook
    Accepted --> Read : WhatsApp read webhook
    Accepted --> Failed : WhatsApp failed webhook
    Delivered --> Read : WhatsApp read webhook
    Delivered --> Failed : WhatsApp failed webhook
```
*Monotonic rank for webhook updates:* `Accepted (1) < Delivered (2) < Read (3)`; `Failed` is terminal from `Accepted`/`Delivered`. Out-of-order lower ranks are ignored.

### 7.3 `CallbackOutbox.status`
`pending → delivered` (on `2xx`) or `pending → dead_letter` (after 10 failed attempts + critical alert).

---

## 8. Events published and consumed, and what happens on duplicate or failure

Per [events.md](../contracts/events.md):

| Event | Direction | Transport (v1) | Duplicate Handling | Failure Handling |
| :--- | :--- | :--- | :--- | :--- |
| `user.turn.received` | **Published** | `callback_outbox` → `POST conversation-brain/v1/turns` | `conversation-brain` deduplicates by `turn_id` | Exponential backoff up to 10 attempts → `dead_letter` + critical Ops alert |
| `message.delivery.updated` | **Published** | `callback_outbox` → `POST conversation-brain/v1/callbacks/delivery-status` | `conversation-brain` deduplicates by `event_id` & monotonic status | Exponential backoff up to 10 attempts → `dead_letter` + critical Ops alert |
| `ops.alert.emitted` | **Published** | `libs/shared/alerts.py` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`) | N/A | Always logged to `stdout`; webhook is best-effort |
| Channel Inbound & Status Webhooks | **Consumed** | `POST /v1/webhooks/{channel}` | `inbound_dedup_records` (PK `(channel, provider_message_id)`) ignores duplicates; delivery statuses enforce monotonic transitions | Unknown channel → `404`; invalid signature → `401`; internal error → `500` so provider retries delivery |

---

## 9. Dependencies, timeouts, retries, fallback when each is down

| Dependency | Purpose | Timeout | Retries (Gateway-side) | Fallback When Down |
| :--- | :--- | :-: | :--- | :--- |
| `media-storage` (`:8007`) | Inbound `Store Media` (source URL) | `35s` (above `media-storage` 30s fetch) | **0** (`media-storage` owns fetch retry) | Send rate-limited (5m) `voice_store_error` notice + Ops alert |
| `media-storage` (`:8007`) | Outbound `temp-link` + download | `3s` per attempt (`6s` max) | **1** on transient connect error | Voice: send `fallback_text` if provided + Ops alert; Image/Voice without fallback: return `Failed` + Ops alert |
| `voice-speech` (`:8002`) | Parallel `POST /v1/stt` | `190s` (above `voice-speech` 180s failover) | **0** (`voice-speech` owns 180s failover) | Abort burst, send rate-limited (5m) `voice_stt_error` notice + Ops alert |
| `conversation-brain` (`:8004`) | `POST /v1/turns`, `POST /v1/callbacks/delivery-status` | `10s` | **10** exponential backoff in `callback_outbox` | Remains queued in `db_gateway`; recovers automatically when Brain restarts; dead-letter alert after 10 attempts |
| WhatsApp Cloud API (External) | Outbound messages, media upload, typing | `9s` | **0** on `POST` send (`REQ-MSG-025`) | On timeout/drop after send → `Uncertain` + critical Ops alert; on definite 4xx/5xx → `Failed` (or `fallback_text` for voice) |
| PostgreSQL (`db_gateway`) | All state & outbox | `5s` | Connection pool reconnect | `/readyz` returns `503`; webhooks return `500` (WhatsApp retries) |

---

## 10. Security and privacy

- **Webhook Integrity (`D-007`, `D-077`):** `GET/POST /v1/webhooks/{channel}` delegates challenge and signature verification to the registered `ChannelAdapter` (`404` unknown channel, `405` unsupported GET challenge, `403` wrong verify token on `GET`, `401` invalid signature on `POST`). WhatsApp uses HMAC-SHA256 (`X-Hub-Signature-256`) with `hmac.compare_digest` inside `adapters/providers/whatsapp/webhook.py`.
- **Service & Admin Auth (`D-007`, `D-065`):** Internal routes require `X-Internal-Api-Key` (`401`) + `X-Caller-Service` (`403`) via `shared.auth.verify_internal_api_key`; `/v1/admin/...` requires separate `X-Admin-Api-Key` (`401`) + `X-Operator-Id` (`403`) via `shared.auth.verify_admin_api_key`.
- **Ephemeral Media Hygiene (`REQ-MSG-022`, `REQ-MSG-023`, `F-023`):** `media-storage` temporary links are strictly internal and **never** sent to WhatsApp or end users. Downloaded bytes stay strictly in RAM for the duration of the WhatsApp Media API upload and are discarded immediately in a `finally` block (never written to disk or logged).
- **Zero Message-Body Leakage in Logs:** `structlog` logs record `trace_id`, `turn_id`, `message_id`, `channel`, hashed/masked `channel_user_id` (last 4 digits in info logs), `modality`, `latency_ms`, and `status` — never raw message text or WhatsApp access tokens.
- **Secrets:** `GATEWAY_WHATSAPP__ACCESS_TOKEN`, `GATEWAY_WHATSAPP__APP_SECRET`, `GATEWAY_WHATSAPP__VERIFY_TOKEN`, `INTERNAL_API_KEY`, `ADMIN_API_KEY` loaded from `.env` (gitignored).

---

## 11. Performance targets, caching, observability

- **Scale Target (`D-001`):** v1 ~10 users / 2–3 concurrent chats; designed to scale horizontally via Postgres `FOR UPDATE SKIP LOCKED` and per-user advisory locks.
- **Latency Targets:**
  - `GET /v1/users/.../reachability`: `< 20ms` p95
  - `POST /v1/webhooks/{channel}` (text/status): `< 100ms` p95
  - `POST /v1/messages` (text): `< 500ms` p95 (excluding external WhatsApp RTT)
- **Caching:** Runtime `service_config` cached in memory for `30s` (`libs/shared/config_store.py`), invalidated immediately on `PATCH /v1/admin/config`.
- **Observability (`D-010`):**
  - `structlog` JSON to `stdout` propagating `X-Trace-Id` and `X-Turn-Id`.
  - `/healthz`, `/readyz`, `/v1/admin/metrics`.
  - Alerts via `AlertSink` for: `outbound_send_uncertain` (critical), `brain_callback_dead_letter` (critical), `media_storage_inbound_error` (error), `media_storage_outbound_error` (error), `stt_failed` (error), `stuck_voice_timeout` (warning).

---

## 12. Configuration and environment variables

### Environment Variables (`.env`)
| Variable | Required | Default | Description |
| :--- | :-: | :--- | :--- |
| `DATABASE_URL` | Yes | — | `postgresql+asyncpg://.../db_gateway` |
| `INTERNAL_API_KEY` | Yes | — | Shared internal service key (`D-007`) |
| `ADMIN_API_KEY` | Yes | — | Admin-ready endpoint key (`D-007`) |
| `DEFAULT_CHANNEL` | No | `""` | Default channel on `GatewaySettings.default_channel` (`settings.py`), resolved to `"whatsapp"` in `bootstrap.py` when empty (`D-080`); used only as fallback for admin blocklist/allowlist ID normalization and validated at startup to exist in `ChannelAdapterRegistry` |
| `GATEWAY_WHATSAPP__MODE` | No | `real` | `real \| fake` (`D-009`) — loaded by `WhatsAppSettings` in `adapters/providers/whatsapp/settings.py` |
| `GATEWAY_WHATSAPP__API_BASE_URL` | No | `https://graph.facebook.com` | WhatsApp Cloud API base URL (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__API_VERSION` | No | `v21.0` | Graph API version (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__PHONE_NUMBER_ID` | If `real` | `""` | WhatsApp sender phone number ID (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__ACCESS_TOKEN` | If `real` | `""` | Bearer token for Graph API & media download (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__APP_SECRET` | If `real` | `""` | HMAC-SHA256 webhook signature secret (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__VERIFY_TOKEN` | If `real` | `""` | Webhook GET verification token (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__TIMEOUT_SEC` | No | `9.0` | HTTP request timeout in seconds for WhatsApp Cloud API calls (`WhatsAppSettings`) |
| `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL` | No | `""` | Base URL for `FakeWhatsAppAdapter` voice downloads in E2E/local fake mode (`WhatsAppSettings`) |
| `MEDIA_STORAGE_URL` | No | `http://media-storage:8007` | Internal URL |
| `VOICE_SPEECH_URL` | No | `http://voice-speech:8002` | Internal URL |
| `CONVERSATION_BRAIN_URL` | No | `http://conversation-brain:8004` | Internal URL |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional `WebhookAlertSink` target (`D-009`) |
| `LOG_LEVEL` | No | `INFO` | `structlog` level |

### Runtime Config Keys (`service_config` table, seeded on startup)
| Key | Default | Description |
| :--- | :--- | :--- |
| `access_mode` | `"everyone"` | `"everyone"` \| `"approved_only"` (`REQ-MSG-012`) |
| `global_pause_enabled` | `false` | Global Pause toggle (`REQ-MSG-013`) |
| `active_session_window_minutes` | `15` | Active-session bypass window during Global Pause |
| `burst_enabled` | `true` | Toggle burst settling (`REQ-MSG-020`) |
| `burst_wait_normal_text_sec` | `6` | Quiet wait for text >3 words |
| `burst_wait_short_text_sec` | `12` | Quiet wait for text 1–3 words |
| `burst_wait_single_voice_sec` | `18` | Quiet wait for 1 voice note |
| `burst_wait_multi_voice_sec` | `34` | Quiet wait for ≥2 voice notes |
| `burst_max_wait_sec` | `60` | Hard cap from first item |
| `burst_max_items` | `5` | Hard cap on item count |
| `max_inbound_text_chars` | `3000` | Inbound text limit (`REQ-MSG-014`) |
| `stuck_voice_timeout_sec` | `360` | 6m stuck-voice safety threshold (validated `> 180`) (`REQ-MSG-016`) |
| `notice_cooldown_sec` | `300` | 5m rate-limit cooldown for gateway notices |
| `notice_global_pause` | `"We are briefly paused for maintenance. Please message again shortly."` | |
| `notice_unsupported_media` | `"I can only read text and voice messages right now. Please type or send a voice note."` | |
| `notice_text_too_long` | `"Your message is a bit too long. Please shorten it to under 3,000 characters and send again."` | |
| `notice_voice_store_error` | `"I had trouble receiving your voice note. Please try sending it again or type your message."` | |
| `notice_voice_stt_error` | `"I couldn't hear that clearly. Please try sending your voice note again or type your message."` | |

---

## 13. Acceptance tests (Given / When / Then)

1. **`REQ-MSG-001`, `REQ-MSG-004` — Channel-Neutral Inbound & Outbound Contract:**
   - **Given** `GATEWAY_WHATSAPP__MODE=fake` and valid internal headers, **When** a WhatsApp text webhook arrives and `conversation-brain` replies via `POST /v1/messages`, **Then** `conversation-brain` receives a channel-neutral `user.turn.received` payload with `turn_id` and sends a reply without any WhatsApp-specific fields.
2. **`REQ-MSG-002` — Zero Keyword Scanning:**
   - **Given** a user sends `"STOP"` or `"human"`, **When** ingested by `messaging-gateway`, **Then** the message undergoes normal burst settling and is forwarded unchanged to `conversation-brain` with no gateway-side interception.
3. **`REQ-MSG-003`, `REQ-MSG-027` — Standalone Defaults & Runtime Config Update:**
   - **Given** a fresh `db_gateway` with no Admin UI running, **When** `messaging-gateway` starts, **Then** all `service_config` defaults are seeded and `PATCH /v1/admin/config` updates `burst_enabled` immediately without restart.
4. **`REQ-MSG-011` — Uniform Blocklist Priority:**
   - **Given** a user is on both `allowlist_entries` (`is_tester=true`) and `blocklist_entries`, **When** they send a WhatsApp message, **Then** the message is silently dropped (no reply, no burst, no Brain call).
5. **`REQ-MSG-012` — Approved-Only Access Mode:**
   - **Given** `access_mode="approved_only"`, **When** an unlisted user messages, **Then** it is silently dropped; **When** an allowlisted user messages, **Then** it is processed normally.
6. **`REQ-MSG-013` — Global Pause & 15m Active-Session Protection:**
   - **Given** `global_pause_enabled=true`, **When** a user with no activity in the last 15m messages, **Then** they receive the pause notice (rate-limited 5m) and are not forwarded; **When** a user with activity 10m ago or a tester messages, **Then** their turn is forwarded; **When** `conversation-brain` sends an outbound reply during pause, **Then** it is delivered normally.
7. **`REQ-MSG-014` — Oversized Inbound Text:**
   - **Given** a user sends a 3,001-character text, **When** ingested, **Then** they receive `notice_text_too_long` and nothing is forwarded to Brain.
8. **`REQ-MSG-015` — Inbound Voice Storage & Failure Handling:**
   - **Given** a WhatsApp voice webhook arrives, **When** `media-storage` returns `Success (med_123)`, **Then** `med_123` is stored in `burst_items`; **When** `media-storage` returns `Storage Unavailable`, **Then** the user receives `notice_voice_store_error` (max once per 5m) and an `AlertSink` error is emitted.
9. **`REQ-MSG-005`, `REQ-MSG-010`, `REQ-MSG-016`, `REQ-MSG-020`, `D-013` — Burst Settling + Parallel Gateway STT:**
   - **Given** a user sends `Text 1`, then `Voice 1`, then `Text 2` within 10s, **When** the 18s quiet window elapses (or 60s / 5-item cap is reached), **Then** `messaging-gateway` calls `voice-speech` `POST /v1/stt` for `Voice 1`, and forwards a single `user.turn.received` to `conversation-brain` with `is_burst_combined=true` and 3 text items in exact order (`0: text`, `1: voice` with transcript + `audio_media_id`, `2: text`).
10. **`REQ-MSG-016`, `D-013` — STT Failure / Unclear & Stuck-Voice Safety Timer:**
    - **Given** a settled voice burst where `voice-speech` returns `Needs Clarification` (or `stt_started_at` exceeds 360s), **When** handled by the worker, **Then** the burst is marked `failed`, nothing is forwarded to Brain, and the user receives `notice_voice_stt_error` (rate-limited 5m).
11. **`REQ-MSG-017` — Interactive Inbound Replies:**
    - **Given** a WhatsApp button tap, list selection, or Flow submission webhook arrives, **Then** it is captured as `original_modality="interactive"` with `interactive_reply` and forwarded in order.
12. **`REQ-MSG-018` — Unsupported Media & Stickers/Reactions:**
    - **Given** a user sends a photo or location pin, **Then** they receive `notice_unsupported_media`; **Given** a user sends a sticker or reaction, **Then** it is silently ignored.
13. **`REQ-MSG-019` — Inbound Deduplication:**
    - **Given** WhatsApp delivers the same `wamid` twice, **Then** the second delivery is ignored and only one burst item is created.
14. **`REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-024` — Outbound Text & Interactive Validation:**
    - **Given** `POST /v1/messages` with 4,097-char text or 4 quick-reply buttons (exceeding WhatsApp's adapter limit), **Then** gateway returns `400 Invalid Input` without truncating or calling WhatsApp; malformed payload shapes/missing required fields return `422`.
15. **`REQ-MSG-022`, `REQ-MSG-023` — Outbound Voice (+ Fallback) & Image Ephemeral Relay:**
    - **Given** `POST /v1/messages` (`voice`, `media_id`, `fallback_text`), **When** `media-storage` returns `Expired / Deleted`, **Then** gateway sends `fallback_text` and returns `status="Accepted", used_text_fallback=true`; **When** `media-storage` succeeds, **Then** gateway downloads via internal temp link, uploads to WhatsApp, discards bytes, and never exposes the temp link.
16. **`REQ-MSG-007` — Typing & Read Receipt:**
    - **Given** a user has a `last_inbound_provider_msg_id`, **When** `POST /v1/activity/typing` is called, **Then** `ChannelAdapter.mark_read_and_typing` is invoked and `200 Success` is returned.
17. **`REQ-MSG-008`, `REQ-MSG-026` — 24-Hour Window Enforcement:**
    - **Given** `last_inbound_at` is 24h01m ago, **When** `GET /v1/users/whatsapp/{id}/reachability` is called, **Then** `reachable=false, reason="Window Closed"`; **When** `POST /v1/messages` is called, **Then** gateway returns `status="Window Closed"` without calling WhatsApp.
18. **`REQ-MSG-009`, `REQ-MSG-025` — Delivery Receipts & No Blind Retry on `Uncertain`:**
    - **Given** WhatsApp times out after a send request leaves gateway, **Then** gateway persists `Uncertain`, emits a critical Ops alert, does **not** retry, and returns `Uncertain`; **Given** WhatsApp later delivers `delivered` and `read` webhooks for an `Accepted` message, **Then** `outbound_messages` advances monotonically and `message.delivery.updated` is delivered to `conversation-brain`.
19. **`REQ-MSG-028` — Provider Isolation & Multi-Channel Registry (`CHG-001`, `D-077`):**
    - **Given** `ChannelAdapterRegistry` registers `whatsapp` plus a mock second `ChannelAdapter` (with custom normalization, outbound limits, `session_window_hours`, and webhook verifier), **When** requests hit `/v1/webhooks/{channel}`, `/v1/messages`, `/v1/activity/typing`, and `/v1/users/{channel}/{id}/reachability`, **Then**:
      - unknown channel returns `404`; channel without GET challenge returns `405`; wrong verify token on `GET` returns `403`; invalid signature on `POST` returns `401`;
      - the mock second provider works end-to-end with zero edits to `api/router.py`, `domain/`, or `application/`;
      - `resolve_media_download` failure returns a structured `MediaResolveResult(ok=False, retryable=..., error_code=...)` without raising uncaught exceptions;
      - `mark_read_and_typing` failure is tolerated (best-effort);
      - `DEFAULT_CHANNEL` is validated against `ChannelAdapterRegistry` at startup (fail fast with `ValueError` if unregistered), `GATEWAY_WHATSAPP__MODE=real` fails fast if required secrets are empty, `WhatsAppSettings` loads `GATEWAY_WHATSAPP__*` (including `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL`) inside `adapters/providers/whatsapp/settings.py`, and static boundary checks find zero imports or `"whatsapp"` channel literals outside `adapters/providers/whatsapp/` and registration in `bootstrap.py`.

---

## 14. Open questions

None.
