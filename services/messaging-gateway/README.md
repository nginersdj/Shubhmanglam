# `messaging-gateway` Service

Channel-neutral inbound/outbound Messaging Gateway microservice (`:8001`, `db_gateway`) for Shubhmanglam v1. In v1 it implements the WhatsApp Business Cloud API behind the `ChannelAdapter` protocol so future channels can be added without changing internal services.

## Scope (Phase P9 — Task `4.1a`)

- Alembic schema (`db_gateway`, `0001_initial_gateway_schema`) creating all 10 tables: `service_config`, `blocklist_entries`, `allowlist_entries`, `channel_session_states`, `inbound_dedup_records`, `burst_buffers`, `burst_items`, `outbound_messages`, `notice_cooldowns`, and `callback_outbox` (plus `uq_burst_collecting_user`, `idx_burst_due`, `idx_burst_stuck_stt`, `idx_burst_items_pending_fetch`, `idx_outbound_provider_msg_id`, `idx_outbound_user_created`, `idx_inbound_dedup_received_at`, `idx_outbox_due`, and `UNIQUE (burst_id, item_index)`).
- Startup idempotent seeding of all 18 `service_config` defaults (`RuntimeConfigStore` with 30s TTL cache, invalidated immediately on `PATCH /v1/admin/config`).
- `ChannelAdapter` protocol with `WhatsAppAdapter` (`WHATSAPP_MODE=real`) and `FakeWhatsAppAdapter` (`WHATSAPP_MODE=fake`).
- WhatsApp webhook verification (`GET /v1/webhooks/whatsapp`) and HMAC-SHA256-verified text webhook ingestion (`POST /v1/webhooks/whatsapp`).
- Zero keyword scanning or message splitting (`REQ-MSG-002`): allowed text messages are stored verbatim in `burst_buffers`/`burst_items`.
- Digits-only E.164 normalization for WhatsApp `channel_user_id` (no leading `+`), gating precedence (`blocklist` > `access_mode=approved_only` > `global_pause` with 15m active-session & `is_tester` bypass), and 5-minute `notice_cooldowns` for `global_pause` notices.
- Admin APIs (`/v1/admin/config`, `/v1/admin/blocklist`, `/v1/admin/allowlist`) and health probes (`/healthz`, `/readyz`).
- Masked `structlog` JSON logging (`configure_logging("messaging-gateway")`, last 4 digits of `channel_user_id` only; no raw message text or secrets).

### Deferred to Later P9 Tasks

- **Task `4.1b`:** inbound `wamid` dedup execution, 3,000-char text limit, unsupported media notices, sticker/reaction ignore, interactive replies, async voice `Store Media` worker, burst settling + parallel `POST /v1/stt` worker, 6m stuck-voice sweep, `callback_outbox` dispatch worker, and daily `03:00 IST` pruning worker.
- **Task `4.2`:** `POST /v1/messages`, `POST /v1/activity/typing`, `GET /v1/users/{channel}/{channel_user_id}/reachability`, delivery receipt callbacks, `GET /v1/admin/metrics`, `Dockerfile`, and `docker-compose.yml` service wiring.

## Endpoints

Admin routes use `shared.auth.verify_admin_api_key`, requiring `X-Admin-Api-Key` (`401` on missing/invalid) and `X-Operator-Id` (`403` on missing). `X-Trace-Id` is optional and echoed in envelopes (a `trc_*` ID is minted if omitted).

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `GET /v1/webhooks/whatsapp` | None | Query params `hub.mode`, `hub.verify_token`, `hub.challenge`. Echoes `hub.challenge` (`200 text/plain`) when `hub.mode=subscribe` and token matches `WHATSAPP_VERIFY_TOKEN` via `hmac.compare_digest`; else `403`. |
| `POST /v1/webhooks/whatsapp` | `X-Hub-Signature-256` | Raw JSON body HMAC-SHA256 verified against `WHATSAPP_APP_SECRET` (`401` on missing/invalid, `400` on malformed JSON / invalid UTF-8 / non-object). Returns `200 {"status": "Success"}`. |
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
| `INTERNAL_API_KEY` | `""` | Shared internal API key (`D-007`; used by internal routes in `4.2`) |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*` (`shared.auth` reads `os.environ["ADMIN_API_KEY"]`) |
| `WHATSAPP_MODE` | `real` | `real` or `fake` (`D-009`); invalid values raise `ValueError` at startup |
| `WHATSAPP_API_BASE_URL` | `https://graph.facebook.com` | Meta Graph API base URL |
| `WHATSAPP_API_VERSION` | `v21.0` | Meta Graph API version |
| `WHATSAPP_PHONE_NUMBER_ID` | `""` | Sender phone number ID (required when `WHATSAPP_MODE=real`) |
| `WHATSAPP_ACCESS_TOKEN` | `""` | Bearer token for Graph API (required when `WHATSAPP_MODE=real`) |
| `WHATSAPP_APP_SECRET` | `""` | HMAC-SHA256 secret for `POST /v1/webhooks/whatsapp` |
| `WHATSAPP_VERIFY_TOKEN` | `""` | Challenge verification token for `GET /v1/webhooks/whatsapp` |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Internal `media-storage` URL (used in `4.1b`/`4.2`) |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Internal `voice-speech` URL (used in `4.1b`) |
| `CONVERSATION_BRAIN_URL` | `http://conversation-brain:8004` | Internal `conversation-brain` URL (used in `4.1b`/`4.2`) |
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
