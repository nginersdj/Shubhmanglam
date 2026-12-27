# Implementation Plan — Task 4.1b (`messaging-gateway` Inbound Validation, Async Media Relay, Burst Settling & Parallel STT)

## Scope
Complete the inbound pipeline in `services/messaging-gateway/`:
1. Inbound provider message deduplication (`inbound_dedup_records` via `wamid`).
2. Inbound text length validation (`<= max_inbound_text_chars`, default `3000`), unsupported-media polite notices (`image`, `document`, `video`, `location`), and silent ignore for `sticker`/`reaction`.
3. Typed interactive reply parsing (`button_reply`, `list_reply`, `nfm_reply`/`flow_reply`) with deterministic `text` derivation (`D-025`).
4. Async pending-voice media fetch worker (`1s` poll, `fetch_locked_until` lease, `media-storage` `POST /v1/media` with `wa-voice:<provider_message_id>`, fail entire burst on voice store failure per `D-024`).
5. Burst settling & parallel STT worker (`1s` poll, `FOR UPDATE SKIP LOCKED`, `asyncio.gather` `POST /v1/stt`, stale `transcribing` re-claim, `user.turn.received` `SignalEnvelope` enqueued to `callback_outbox`).
6. Stuck-voice safety sweep (`15s` poll, `stt_started_at <= now() - stuck_voice_timeout_sec`, rate-limited notice + warning alert).
7. `callback_outbox` dispatcher (`2s` poll, exponential backoff up to 10 attempts, permanent `4xx` except `429` -> immediate `dead_letter` + critical alert).
8. Wire `AlertSink` (`libs/shared/alerts.py`) and HTTP clients into `bootstrap.py` and `worker/`.

---

## Files to Create or Change (by layer)

### `domain/` (pure, zero I/O)
- **Modify** `services/messaging-gateway/src/messaging_gateway/domain/entities.py` — add `OutboxEvent` dataclass (for `callback_outbox` rows).
- **Modify** `services/messaging-gateway/src/messaging_gateway/domain/rules.py` — add pure helpers:
  - `classify_inbound_modality(modality)` (`supported_burst | unsupported_media | silent_ignore`)
  - `compute_outbox_backoff_sec(attempts)` (`min(2 ** attempts, 60)`)
  - `build_user_turn_received_envelope(...)` (builds exact `SignalEnvelope` dict matching `docs/tech/contracts/events.md §1`)

### `ports/`
- **Create** `services/messaging-gateway/src/messaging_gateway/ports/clients.py` — `MediaStorageClient`, `VoiceSpeechClient`, `ConversationBrainClient` protocols + typed result dataclasses (`StoreMediaResult`, `SttResult`, `BrainCallbackResult`).
- **Modify** `services/messaging-gateway/src/messaging_gateway/ports/repositories.py` — extend `BurstRepository` with:
  - `claim_pending_voice_items(now, lease_until, limit)`
  - `update_item_media_fetch(item_id, *, status, audio_media_id, fetch_locked_until)`
  - `get_buffer_with_items(burst_id)`
  - `has_pending_voice_items(burst_id)`
  - `claim_due_bursts(now, stt_lease_until, stuck_timeout_sec, limit)`
  - `claim_stuck_transcribing_bursts(now, stuck_timeout_sec, limit)`
  - `update_item_transcript(item_id, *, text, detected_language, audio_duration_sec)`
  and add `OutboxRepository` (`enqueue`, `claim_due`, `mark_delivered`, `mark_retry`, `mark_dead_letter`) on `GatewayUnitOfWork`.

### `adapters/`
- **Modify** `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp_adapter.py` & `fake_whatsapp_adapter.py` — verify `button_reply`, `list_reply`, `nfm_reply` parsing produces exact `text` and `interactive_reply` dicts (`button_reply` / `list_reply` / `flow_reply` matching `events.md §1`), and `sticker`/`reaction`/`image`/`document`/`video`/`location` map cleanly to their normalized modalities.
- **Modify** `services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py` & `uow.py` — implement the new `BurstRepository` claim/update methods (`FOR UPDATE SKIP LOCKED`) and `SqlAlchemyOutboxRepository`.
- **Create** `services/messaging-gateway/src/messaging_gateway/adapters/clients/__init__.py`
- **Create** `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py` — `httpx` client (`POST /v1/media`, `35s` timeout, `X-Internal-Api-Key`, `X-Caller-Service`, `X-Idempotency-Key`, `X-Trace-Id`).
- **Create** `services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` — `httpx` client (`POST /v1/stt`, `190s` timeout, `X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`).
- **Create** `services/messaging-gateway/src/messaging_gateway/adapters/clients/brain_client.py` — `httpx` client (`POST /v1/turns`, `10s` timeout, `X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`, `X-Turn-Id`, `X-Idempotency-Key`).

### `application/`
- **Modify** `services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` — add:
  - `uow.dedup.insert_if_new(...)` check before gating (silent skip on duplicate `wamid`)
  - `sticker`/`reaction` silent ignore
  - `image`/`document`/`video`/`location` rate-limited `unsupported_media` notice
  - `text` length `> max_inbound_text_chars` rate-limited `text_too_long` notice
  - shared `_prepare_cooldown_notice(...)` helper replacing pause-only helper
- **Create** `services/messaging-gateway/src/messaging_gateway/application/fetch_pending_voice_use_case.py` — claims pending voice `burst_items` (`fetch_locked_until`), resolves WhatsApp media download URL, calls `media-storage` `POST /v1/media` (`wa-voice:<provider_message_id>`), updates item to `stored` or marks item + parent burst `failed` (`voice_store_error`) with rate-limited notice + `media_storage_inbound_error` alert (`D-024`).
- **Create** `services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` — claims due `collecting` bursts (no `pending` voice items) and stale `transcribing` bursts (`locked_until <= now()` within `stuck_voice_timeout_sec`); fails whole burst if any voice item has `media_fetch_status='failed'`; runs parallel `POST /v1/stt` via `asyncio.gather` for voice items where `text IS NULL`; on failure sends rate-limited `voice_stt_error` notice (and emits `stt_failed` alert except for `Needs Clarification`); on success atomically updates items, marks burst `completed`, and inserts `user.turn.received` into `callback_outbox`. Also includes `SweepStuckVoiceUseCase` (`> stuck_voice_timeout_sec` -> `failed` + notice + warning alert).
- **Create** `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` — claims due `callback_outbox` rows, POSTs `payload_json` verbatim to `conversation-brain`, marks `delivered` on `2xx`, immediate `dead_letter` + critical alert on permanent `4xx` (except `429`), exponential backoff up to 10 attempts on `429`/`5xx`/timeout/network error then `dead_letter` + critical alert.

### `worker/` & wiring
- **Create** `services/messaging-gateway/src/messaging_gateway/worker/tasks.py` — thin async task handlers calling the use cases.
- **Create** `services/messaging-gateway/src/messaging_gateway/worker/runner.py` — background asyncio loop polling pending voice (`1s`), due bursts (`1s`), outbox (`2s`), stuck-voice sweep (`15s`).
- **Modify** `services/messaging-gateway/src/messaging_gateway/bootstrap.py` — wire `AlertSink`, `MediaStorageClient`, `VoiceSpeechClient`, `ConversationBrainClient`, `FetchPendingVoiceUseCase`, `FlushBurstUseCase`, `SweepStuckVoiceUseCase`, `DispatchOutboxUseCase`, and worker lifecycle hooks.
- **Modify** `services/messaging-gateway/src/messaging_gateway/main.py` — start/stop worker runner in FastAPI lifespan (skippable via container setting if needed in tests).

---

## Contracts, Tables & Migrations
- **Tables used (already created in `0001_initial_gateway_schema.py`):** `inbound_dedup_records`, `burst_buffers`, `burst_items`, `notice_cooldowns`, `callback_outbox`, `channel_session_states`, `blocklist_entries`, `allowlist_entries`, `service_config`.
- **Migrations needed:** None.
- **Contracts honored:**
  - `docs/tech/contracts/events.md §1` (`user.turn.received` `SignalEnvelope` + `button_reply`/`list_reply`/`flow_reply` mapping)
  - `docs/tech/contracts/api/media-storage.yaml` (`POST /v1/media`)
  - `docs/tech/contracts/api/voice-speech.yaml` (`POST /v1/stt`)
  - `docs/tech/contracts/api/messaging-gateway.yaml`

---

## Order of Work
1. Domain entities & pure rules (`entities.py`, `rules.py`).
2. Ports (`clients.py`, `repositories.py`).
3. Adapter updates (`whatsapp_adapter.py`, `fake_whatsapp_adapter.py`, `db/repositories.py`, `db/uow.py`).
4. HTTP clients (`adapters/clients/*.py`).
5. Use cases (`ingest_webhook_use_case.py`, `fetch_pending_voice_use_case.py`, `flush_burst_use_case.py`, `dispatch_outbox_use_case.py`).
6. Worker (`tasks.py`, `runner.py`) and wiring (`bootstrap.py`, `main.py`).

---

## Open Questions
None.

---

## Deliberately Not Done in 4.1b
- Outbound `POST /v1/messages`, 24h window enforcement, ephemeral voice/image relay, `POST /v1/activity/typing`, `GET /v1/users/{channel}/{id}/reachability`, WhatsApp delivery receipt processing, `GET /v1/admin/metrics`, daily `03:00 IST` pruning worker, `Dockerfile` and Docker Compose wiring (task **4.2**).
- Real WhatsApp Cloud API human verification (held until post-P9 per user).
