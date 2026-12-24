# Phase P9 — `messaging-gateway` Service

## Scope
- Complete `services/messaging-gateway/` (`:8001`, `db_gateway`): Alembic migrations for all 10 tables, `WhatsAppAdapter` + `FakeWhatsAppAdapter`, HMAC webhook verification, E.164 digits-only normalization (`D-024`), blocklist (highest priority, enforced inbound & outbound), allowlist/testers, global pause (15m active session protection), inbound dedup (`wamid`), 3,000-char text cap, unsupported media notices & silent sticker/reaction ignore, typed interactive replies, async `Store Media` worker (fail entire burst on voice store failure per `D-024`), burst settling worker (6/12/18/34s; max 60s/5 items) + parallel `POST /v1/stt` (`D-013`) + 6m stuck-voice sweep (`15s` poll), `callback_outbox` worker (`2s` poll), daily `03:00 IST` pruning worker, `POST /v1/messages` (verbatim text ≤4,096 chars, ephemeral voice/image relay + voice fallback, interactive prompts, strict 24h window, reserve-first idempotency, zero blind retry on `Uncertain`), `POST /v1/activity/typing`, `GET /v1/users/{channel}/{id}/reachability`, `/v1/admin/*`, `Dockerfile` & Docker Compose wiring.

## Out of Scope
- Keyword scanning, conversation state/persona, text splitting, WhatsApp templates outside 24h, Mobile App channel.

## Tasks (in order)
1. **4.1a** — Schema, Webhook Ingest, Blocklist/Allowlist & Global Pause
2. **4.1b** — Inbound Validation, Async Media Relay, Burst Settling & Parallel STT
3. **4.2** — Outbound Delivery, 24h Window, Receipts & Admin

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`), `media-storage.yaml` (`P1`), `voice-speech.yaml` (`P5`), `conversation-brain.yaml` (`P8`).
- **Produced:** `docs/tech/contracts/api/messaging-gateway.yaml`, `user.turn.received` and `message.delivery.updated` signals in `docs/tech/contracts/events.md`.

## Test Strategy
- **Unit:** Gating precedence, 15m pause session, burst settling timers, interactive mapping, 24h window, `Uncertain` zero-retry + critical alert (`messaging-gateway#1`–`#18` with `FakeWhatsAppAdapter`).
- **Contract:** Exact `SendMessageEnvelope`, `ErrorEnvelope`, and `SignalEnvelope` payloads against `messaging-gateway.yaml` & `events.md`.
- **Integration:** Real Postgres (`db_gateway`) + real `media-storage` (`P1`), `voice-speech` (`P5`), `conversation-brain` (`P8`) callback wiring.
- **Human:** Optional real WhatsApp Cloud API webhook verification outside automated CI.

## Integration Points with Earlier Phases
- Wires the front door to `P1` (`media-storage`), `P5` (`voice-speech`), and `P8` (`conversation-brain`).

## Done Criteria
- `4.1a`, `4.1b`, `4.2` committed and `done`.
- `messaging-gateway#1` through `#18` passing; `messaging-gateway` container healthy in Docker Compose.
