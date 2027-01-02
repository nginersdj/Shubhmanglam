# `messaging-gateway` Service

Channel-neutral inbound/outbound Messaging Gateway microservice (`:8001`, `db_gateway`) for Shubhmanglam v1. In v1 it implements the WhatsApp Business Cloud API behind the `ChannelAdapter` protocol so future channels can be added without changing internal services.

## Scope (Phase P9 — Tasks `4.1a`, `4.1b`, `4.2`, `4.2-fix1`; `CHG-001` — Tasks `C1.1`, `C1.2`, `C1.2-fix1`)

- **Database & config:** Alembic schema (`db_gateway`, `0001_initial_gateway_schema`) creating all 10 tables (`service_config`, `blocklist_entries`, `allowlist_entries`, `channel_session_states`, `inbound_dedup_records`, `burst_buffers`, `burst_items`, `outbound_messages`, `notice_cooldowns`, `callback_outbox`) and startup idempotent seeding of all 18 `service_config` defaults (`RuntimeConfigStore`, 30s TTL cache invalidated immediately on `PATCH /v1/admin/config`). DB connect timeout is `5s`.
- **Channel adapter isolation (`CHG-001`):** `ChannelAdapter` protocol behind `ChannelAdapterRegistry`, with `WhatsAppAdapter` (`GATEWAY_WHATSAPP__MODE=real`) and `FakeWhatsAppAdapter` (`GATEWAY_WHATSAPP__MODE=fake`) isolated under `adapters/providers/whatsapp/` and configured via `WhatsAppSettings` (`GATEWAY_WHATSAPP__*`). Provider-specific normalization, outbound limits, session window hours, challenge verification, webhook signature verification, and `flow_reply` mapping live on the adapter.
- **Inbound webhook & gating:** `GET /v1/webhooks/{channel}` challenge verification and adapter-verified `POST /v1/webhooks/{channel}` ingestion for both inbound messages and delivery receipts (`statuses`). WhatsApp digits-only E.164 normalization (no leading `+`), `wamid` deduplication (`inbound_dedup_records`), zero keyword scanning or message splitting (`REQ-MSG-002`), gating precedence (`blocklist` > `access_mode=approved_only` > `global_pause` with 15m active-session and `is_tester` bypass), `max_inbound_text_chars` (`3000`) enforcement, `unsupported_media` notices, silent ignore for `sticker`/`reaction`, typed interactive replies mapped to the canonical `conversation-brain.yaml` `reply_type` schema (`button_reply`, `list_reply`, `flow_response` with `flow_token`/`response_json`, per `D-065`), and 5-minute `notice_cooldowns`.
- **Outbound delivery & reachability:** `POST /v1/messages` with typed `InteractivePayload` request validation (`422` on malformed shape) and adapter `validate_outbound` checks (`400 Invalid Input`, including WhatsApp `buttons`/`list` item `id`/`title`, `list_button_text`, `cta_display_text`, and HTTPS-only `cta_url`), `WhatsAppAdapter.send_interactive` forwarding optional `header_text`, `footer_text`, `flow_token`, `flow_screen`, and `flow_data`, reserve-first idempotency (`409` on concurrent `Pending`, settled `response_json` replay), blocklist check (`Failed`, `"Blocked"`), adapter-defined session window enforcement (strict 24h for WhatsApp: `Window Closed`, no templates; `None` for windowless channels), ephemeral in-RAM `media-storage` temp-link relay for `voice`/`image` with internal auth headers (`X-Internal-Api-Key` + `X-Caller-Service`, voice `fallback_text` support), no blind retry on `Uncertain` (`outbound_send_uncertain` critical alert), `POST /v1/activity/typing` (best-effort mark-read + typing indicator; provider errors logged and tolerated), and `GET /v1/users/{channel}/{channel_user_id}/reachability` (`Blocked -> Disallowed -> Window Closed -> Window Open`).
- **Monotonic delivery receipts:** WhatsApp status webhooks advance `outbound_messages` strictly monotonically (`Accepted -> Delivered -> Read`, or `Accepted`/`Delivered -> Failed`) and atomically enqueue `message.delivery.updated` into `callback_outbox`.
- **Background `GatewayWorkerRunner` (FastAPI lifespan):**
  - **Pending voice relay (`1s` poll, `45s` lease):** claims `burst_items` with `media_fetch_status='pending'`, resolves download URL via the channel adapter (`MediaResolveResult`), calls `media-storage` `POST /v1/media` (`<channel>-voice:<provider_message_id>`, `35s` timeout); on failure fails the whole burst (`D-024`), emits `media_storage_inbound_error`, and sends rate-limited `voice_store_error`.
  - **Burst settling & parallel STT (`1s` poll, `210s` lease):** claims due `collecting` bursts (no pending voice fetches, setting `locked_until` on text-only bursts too) and stale `transcribing` bursts (`FOR UPDATE SKIP LOCKED`), runs parallel `POST /v1/stt` (`asyncio.gather`, `190s` timeout), emits `stt_failed` except on `Needs Clarification`, and atomically enqueues `user.turn.received` to `callback_outbox`.
  - **Stuck-voice sweep (`15s` poll):** fails `transcribing` bursts older than `stuck_voice_timeout_sec` (`360s` default) with `stuck_voice_timeout` warning alert and rate-limited `voice_stt_error`.
  - **Outbox dispatcher (`2s` poll, `30s` lease):** POSTs `callback_outbox` envelopes to `conversation-brain` (`10s` timeout) with backoff `min(2^attempts, 60)s` up to 10 attempts; permanent `4xx` (except `429`) dead-letters immediately with critical `brain_callback_dead_letter` alert.
  - **Daily retention prune (`03:00 IST`):** idempotently prunes `inbound_dedup_records` (`>7d`), completed/failed `burst_buffers` (`>30d`), delivered/dead-letter `callback_outbox` (`>30d`), and `outbound_messages` (`>90d`).
- **Deployment & observability:** Multi-stage `Dockerfile` (runs `alembic upgrade head` on startup), `docker-compose.yml` service (`:8001`, healthcheck `/readyz`), `AlertSink` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`), masked `structlog` JSON logging (last 4 digits of `channel_user_id` only), and `GET /v1/admin/metrics` with all 11 process-local counters wired across ingest, burst flush/STT, and outbound send plus live DB outbox gauges.

### Deferred / Human Verification
- **Phase P10 E2E:** full-stack `docker compose up` verification across all 7 services.
- **Human check:** run `uv sync && make lint` if `.venv` references an old mount path; real Meta WhatsApp Cloud API webhook, outbound delivery, and receipt verification.

## Endpoints

`X-Trace-Id` is optional and echoed in envelopes (a `trc_*` ID is minted if omitted).

All internal and admin routes use `shared.auth.verify_internal_api_key` / `shared.auth.verify_admin_api_key` (`D-007`, `D-065`), which read `INTERNAL_API_KEY` / `ADMIN_API_KEY` from `os.environ` (`401` on missing/invalid API key, `403` on missing `X-Caller-Service` or `X-Operator-Id`). Missing `X-Idempotency-Key` on `POST /v1/messages` returns `422`.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `GET /v1/webhooks/{channel}` | None | Delegates challenge verification to the registered adapter (`200 text/plain` echo, `403` invalid token, `404` unknown channel, `405` unsupported). |
| `POST /v1/webhooks/{channel}` | Adapter-specific | Delegates auth verification (`401` on failure, `404` unknown channel, `400` malformed JSON) and payload parsing to the registered adapter. Ingests inbound messages and monotonic delivery receipts. Returns `200 {"status": "Success"}`. |
| `POST /v1/messages` | Internal + `X-Idempotency-Key` | Sends `text` (WhatsApp ≤4,096), `voice` (`media_id` + optional `fallback_text`), `image` (`media_id` + optional `caption`, WhatsApp ≤1,024), or typed `interactive` (`buttons`, `list`, `cta_url`, `flow_form`). Returns `200` (`Accepted \| Window Closed \| Failed \| Uncertain`), `400` on adapter `validate_outbound` limits, `404` on unknown channel, `409` on in-flight duplicate key, `422` on malformed schema/interactive shape. |
| `POST /v1/activity/typing` | Internal | `{"channel": "whatsapp", "channel_user_id": "..."}`. Best-effort mark-read + typing indicator (`{"sent": true \| false}`). Returns `404` on unknown channel. |
| `GET /v1/users/{channel}/{channel_user_id}/reachability` | Internal | Evaluates strict `D-024` order: `Blocked -> Disallowed -> Window Closed -> Window Open` with `window_expires_at` (`null` if channel has no session window). Returns `404` on unknown channel. |
| `GET /v1/admin/metrics` | Admin | 11 wired process-local counters (`inbound_received`, `inbound_deduped`, `inbound_blocked`, `inbound_paused`, `bursts_flushed`, `stt_succeeded`, `stt_failed`, `outbound_accepted`, `outbound_window_closed`, `outbound_failed`, `outbound_uncertain`) + live DB gauges (`outbox_pending`, `outbox_dead_letter`). |
| `GET /v1/admin/config` | Admin | Returns effective merged `service_config` map wrapped in `ApiResponse`. |
| `PATCH /v1/admin/config` | Admin | Partial JSON map validated against the 18 §12 keys (`stuck_voice_timeout_sec > 180`). Returns `400` on invalid input; invalidates 30s cache immediately. |
| `POST /v1/admin/blocklist` | Admin | `{"action": "add\|remove", "channel_user_id": "...", "channel": "optional", "reason": "..."}`. Uses `channel` (or `DEFAULT_CHANNEL`) solely to pick the adapter normalizer for the shared blocklist table. Returns `404` if an unknown `channel` is provided. |
| `POST /v1/admin/allowlist` | Admin | `{"action": "add\|remove", "channel_user_id": "...", "channel": "optional", "is_tester": false, "note": "..."}`. Uses `channel` (or `DEFAULT_CHANNEL`) solely to pick the adapter normalizer for the shared allowlist table. Returns `404` if an unknown `channel` is provided. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe running `SELECT 1` on `db_gateway` (`200 {"status": "ready"}` / `503 {"status": "not_ready"}`). |

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway` | Async Postgres DSN for `db_gateway` (host port per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (`D-007`); must be present in `os.environ` for `shared.auth` |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*`; must be present in `os.environ` for `shared.auth` |
| `DEFAULT_CHANNEL` | `""` (falls back to `whatsapp` in `bootstrap.py`) | Default channel for optional-channel admin routes; must be registered in `ChannelAdapterRegistry` at startup |
| `GATEWAY_WHATSAPP__MODE` | `real` | `real` or `fake` (`D-009`); invalid values raise `ValueError` at startup |
| `GATEWAY_WHATSAPP__API_BASE_URL` | `https://graph.facebook.com` | Meta Graph API base URL |
| `GATEWAY_WHATSAPP__API_VERSION` | `v21.0` | Meta Graph API version |
| `GATEWAY_WHATSAPP__TIMEOUT_SEC` | `9.0` | HTTP client timeout (seconds) for WhatsApp Graph API requests |
| `GATEWAY_WHATSAPP__PHONE_NUMBER_ID` | `""` | Sender phone number ID (required when `GATEWAY_WHATSAPP__MODE=real`) |
| `GATEWAY_WHATSAPP__ACCESS_TOKEN` | `""` | Bearer token for Graph API (required when `GATEWAY_WHATSAPP__MODE=real`) |
| `GATEWAY_WHATSAPP__APP_SECRET` | `""` | HMAC-SHA256 secret for `POST /v1/webhooks/whatsapp` (required when `real`) |
| `GATEWAY_WHATSAPP__VERIFY_TOKEN` | `""` | Challenge verification token for `GET /v1/webhooks/whatsapp` (required when `real`) |
| `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL` | `None` | Base URL for fake WhatsApp media fixture (used when `GATEWAY_WHATSAPP__MODE=fake`) |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Internal `media-storage` URL (inbound store + outbound temp-link relay) |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Internal `voice-speech` URL (`POST /v1/stt` parallel transcription) |
| `CONVERSATION_BRAIN_URL` | `http://conversation-brain:8004` | Internal `conversation-brain` URL (`POST /v1/turns` & delivery callbacks) |
| `ALERT_WEBHOOK_URL` | `""` | Optional `WebhookAlertSink` endpoint (`D-009`) |
| `LOG_LEVEL` | `INFO` | Reserved in `GatewaySettings` |

## Migrate

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway \
  uv run --directory services/messaging-gateway alembic upgrade head
```

## Run with Docker Compose

```bash
docker compose up -d --build messaging-gateway
```

*(Migrations run automatically in the container entrypoint before starting `uvicorn` on port `8001`.)*

## Run Locally (`uvicorn`)

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway \
DEFAULT_CHANNEL=whatsapp \
GATEWAY_WHATSAPP__MODE=fake \
GATEWAY_WHATSAPP__APP_SECRET=dev-app-secret \
GATEWAY_WHATSAPP__VERIFY_TOKEN=dev-verify-token \
  uv run uvicorn --factory messaging_gateway.main:create_app --host 0.0.0.0 --port 8001
```

## Test & Lint

```bash
uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -v
uv run pytest services/messaging-gateway/tests/integration -v
uv run ruff check services/messaging-gateway
uv run ruff format --check services/messaging-gateway
uv run mypy .
uv run lint-imports
docker compose config -q
```
