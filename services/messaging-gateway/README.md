# `messaging-gateway` Service

Channel-neutral inbound/outbound Messaging Gateway microservice (`:8001`, `db_gateway`) for Shubhmanglam v1. In v1 it implements the WhatsApp Business Cloud API behind the `ChannelAdapter` protocol so future channels can be added without changing internal services.

## Scope (Phase P9 — Tasks `4.1a` & `4.1b`)

- Alembic schema (`db_gateway`, `0001_initial_gateway_schema`) creating all 10 tables: `service_config`, `blocklist_entries`, `allowlist_entries`, `channel_session_states`, `inbound_dedup_records`, `burst_buffers`, `burst_items`, `outbound_messages`, `notice_cooldowns`, and `callback_outbox`.
- Startup idempotent seeding of all 18 `service_config` defaults (`RuntimeConfigStore` with 30s TTL cache, invalidated immediately on `PATCH /v1/admin/config`).
- `ChannelAdapter` protocol with `WhatsAppAdapter` (`WHATSAPP_MODE=real`) and `FakeWhatsAppAdapter` (`WHATSAPP_MODE=fake`).
- WhatsApp webhook verification (`GET /v1/webhooks/whatsapp`) and HMAC-SHA256-verified webhook ingestion (`POST /v1/webhooks/whatsapp`) with `wamid` deduplication (`inbound_dedup_records`), zero keyword scanning or message splitting (`REQ-MSG-002`), `max_inbound_text_chars` (`3000`) enforcement (`text_too_long` notice), `unsupported_media` notices (`image`, `document`, `video`, `location`), silent ignore (`sticker`, `reaction`), and typed interactive reply parsing (`button_reply`, `list_reply`, `nfm_reply`/`flow_reply` per `D-025`).
- Digits-only E.164 normalization for WhatsApp `channel_user_id` (no leading `+`), gating precedence (`blocklist` > `access_mode=approved_only` > `global_pause` with 15m active-session & `is_tester` bypass), and 5-minute `notice_cooldowns` for gateway-generated notices (`global_pause`, `unsupported_media`, `text_too_long`, `voice_store_error`, `voice_stt_error`).
- Background `GatewayWorkerRunner` started/stopped in FastAPI lifespan:
  - **Pending voice relay (`1s` poll, `45s` lease):** claims `burst_items` with `media_fetch_status='pending'`, resolves WhatsApp download URL, calls `media-storage` `POST /v1/media` (`wa-voice:<provider_message_id>`, `35s` timeout); on failure fails the whole burst (`D-024`), emits `media_storage_inbound_error` alert, and sends rate-limited `voice_store_error` notice.
  - **Burst settling & parallel STT (`1s` poll, `210s` lease):** claims due `collecting` bursts (with no pending voice fetches) and stale `transcribing` bursts via `FOR UPDATE SKIP LOCKED`, runs parallel `POST /v1/stt` (`asyncio.gather`, `190s` timeout), emits `stt_failed` alert on failures except `Needs Clarification`, and atomically writes `user.turn.received` `SignalEnvelope` to `callback_outbox` with `burst_buffers.status='completed'`.
  - **Stuck-voice sweep (`15s` poll):** fails `transcribing` bursts older than `stuck_voice_timeout_sec` (`360s` default) with `stuck_voice_timeout` warning alert and rate-limited `voice_stt_error` notice.
  - **Outbox dispatcher (`2s` poll, `30s` lease):** POSTs `callback_outbox` payloads to `conversation-brain` (`10s` timeout) with exponential backoff `min(2^attempts, 60)s` up to 10 attempts; permanent `4xx` (except `429`) dead-letters immediately and emits a critical `brain_callback_dead_letter` alert.
- Internal HTTP clients (`media-storage`, `voice-speech`, `conversation-brain`) and `AlertSink` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`).
- Admin APIs (`/v1/admin/config`, `/v1/admin/blocklist`, `/v1/admin/allowlist`) and health probes (`/healthz`, `/readyz`).
- Masked `structlog` JSON logging (`configure_logging("messaging-gateway")`, last 4 digits of `channel_user_id` only; no raw message text or secrets).

### Deferred to Later Tasks

- **Task `4.2`:** `POST /v1/messages`, 24h window enforcement, ephemeral voice/image relay, `POST /v1/activity/typing`, `GET /v1/users/{channel}/{channel_user_id}/reachability`, delivery receipt callbacks, `GET /v1/admin/metrics`, daily `03:00 IST` pruning worker, `Dockerfile`, and `docker-compose.yml` service wiring.
- **Post-P9 human check:** real WhatsApp Cloud API verification.

## Endpoints

Admin routes use `shared.auth.verify_admin_api_key`, requiring `X-Admin-Api-Key` (`401` on missing/invalid) and `X-Operator-Id` (`403` on missing). `X-Trace-Id` is optional and echoed in envelopes (a `trc_*` ID is minted if omitted).

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `GET /v1/webhooks/whatsapp` | None | Query params `hub.mode`, `hub.verify_token`, `hub.challenge`. Echoes `hub.challenge` (`200 text/plain`) when `hub.mode=subscribe` and token matches `WHATSAPP_VERIFY_TOKEN` via `hmac.compare_digest`; else `403`. |
| `POST /v1/webhooks/whatsapp` | `X-Hub-Signature-256` | Raw JSON body HMAC-SHA256 verified against `WHATSAPP_APP_SECRET` (`401` on missing/invalid, `400` on malformed JSON / invalid UTF-8 / non-object). Deduplicates by `wamid` and enqueues allowed text/voice/interactive messages into `burst_buffers`/`burst_items`. Returns `200 {"status": "Success"}`. |
| `GET /v1/admin/config` | Admin | Returns effective merged `service_config` map wrapped in `ApiResponse`. |
| `PATCH /v1/admin/config` | Admin | Partial JSON map validated against the 18 §12 keys (`access_mode` in `everyone\|approved_only`, `stuck_voice_timeout_sec > 180`, typed booleans/ints/non-empty strings). Returns `400` on invalid input; invalidates 30s cache immediately. |
| `POST /v1/admin/blocklist` | Admin | `{"action": "add\|remove", "channel_user_id": "...", "reason": "..."}`. Normalizes WhatsApp ID to digits-only E.164 without `+`. |
| `POST /v1/admin/allowlist` | Admin | `{"action": "add\|remove", "channel_user_id": "...", "is_tester": false, "note": "..."}`. Normalizes WhatsApp ID to digits-only E.164 without `+`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe running `SELECT 1` on `db_gateway` (`200 {"status": "ready"}` / `503 {"status": "not_ready"}`). |

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway` | Async Postgres DSN for `db_gateway` (host port per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (`D-007`) |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*` |
| `WHATSAPP_MODE` | `real` | `real` or `fake` (`D-009`); invalid values raise `ValueError` at startup |
| `WHATSAPP_API_BASE_URL` | `https://graph.facebook.com` | Meta Graph API base URL |
| `WHATSAPP_API_VERSION` | `v21.0` | Meta Graph API version |
| `WHATSAPP_PHONE_NUMBER_ID` | `""` | Sender phone number ID (required when `WHATSAPP_MODE=real`) |
| `WHATSAPP_ACCESS_TOKEN` | `""` | Bearer token for Graph API (required when `WHATSAPP_MODE=real`) |
| `WHATSAPP_APP_SECRET` | `""` | HMAC-SHA256 secret for `POST /v1/webhooks/whatsapp` |
| `WHATSAPP_VERIFY_TOKEN` | `""` | Challenge verification token for `GET /v1/webhooks/whatsapp` |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Internal `media-storage` URL (`POST /v1/media` voice relay) |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Internal `voice-speech` URL (`POST /v1/stt` parallel transcription) |
| `CONVERSATION_BRAIN_URL` | `http://conversation-brain:8004` | Internal `conversation-brain` URL (`POST /v1/turns` outbox dispatch) |
| `ALERT_WEBHOOK_URL` | `""` | Optional `WebhookAlertSink` endpoint (`D-009`) |
| `LOG_LEVEL` | `INFO` | Reserved in `GatewaySettings` |

## Migrate

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway \
  uv run --directory services/messaging-gateway alembic upgrade head
```

## Run Locally (`uvicorn`)

*(Docker Compose / `Dockerfile` wiring is added in Task `4.2`.)*

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway \
WHATSAPP_MODE=fake \
WHATSAPP_APP_SECRET=dev-app-secret \
WHATSAPP_VERIFY_TOKEN=dev-verify-token \
  uv run uvicorn --factory messaging_gateway.main:create_app --host 0.0.0.0 --port 8001
```

## Test & Lint

```bash
uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -v
uv run pytest services/messaging-gateway/tests/integration -v
uv run ruff check services/messaging-gateway
uv run ruff format --check services/messaging-gateway
uv run mypy --strict services/messaging-gateway/src
uv run lint-imports
```
