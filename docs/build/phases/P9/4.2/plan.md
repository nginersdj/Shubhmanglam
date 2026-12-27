# Task 4.2 — Implementation Plan (`messaging-gateway` Outbound Delivery, 24h Window, Receipts & Admin)

**Phase:** P9 (`messaging-gateway`)  
**Scope:** `REQ-MSG-006`, `REQ-MSG-007`, `REQ-MSG-008`, `REQ-MSG-009`, `REQ-MSG-021`, `REQ-MSG-022`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-025`, `REQ-MSG-026`  
**Folders:** `services/messaging-gateway/`, `docker-compose.yml`

---

## 1. Files to Create or Change (by Layer)

### Domain Layer (`src/messaging_gateway/domain/`)
- **Change `rules.py`**
  - Add outbound validation helpers (raising `DomainError(400, "Invalid Input", ...)`):
    - `validate_outbound_message_limits(...)`: text non-empty & `<= 4096`, voice requires `media_id` and `fallback_text <= 4096`, image requires `media_id` and `caption <= 1024`, interactive `buttons` (`1..3`), `list` (`1..10`), `cta_url` (valid `https://` URL), `flow_form` (`flow_id` + `flow_cta` non-empty).
  - Add `evaluate_reachability(is_blocked, access_mode, is_allowlisted, last_inbound_at, now)` enforcing strict `D-024` priority: `Blocked → Disallowed → Window Closed → Window Open` (with `window_expires_at = last_inbound_at + 24h`).
  - Add `mask_channel_user_id(channel_user_id)` helper for log hygiene (last 4 digits only in info logs).
- **Existing `state_machine.py`:** reuse `DeliveryStatus` and `should_advance_delivery_status` (already matches §7.2 monotonic rules).

### Ports Layer (`src/messaging_gateway/ports/`)
- **Change `clients.py`**
  - Add `MediaTempLinkResult` (`status`, `download_url`, `file_type`, `error_code`, `error_message`) and `MediaDownloadResult` (`ok`, `data`, `content_type`, `error_code`, `error_message`).
  - Extend `MediaStorageClient` with:
    - `get_temp_link(*, media_id: str, trace_id: str) -> MediaTempLinkResult`
    - `download_temp_bytes(*, download_url: str, trace_id: str) -> MediaDownloadResult`
- **Change `repositories.py`**
  - Extend `OutboundMessageRepository` protocol with reserve-first idempotency (`try_reserve_pending`, `get_by_idempotency_key`, `update_outcome`, `get_by_provider_message_id`, `update_delivery_status`).
  - Extend `BurstRepository` / `InboundDedupRepository` / `CallbackOutboxRepository` / `OutboundMessageRepository` with daily prune methods (`prune_older_than(...)` returning deleted row counts, strictly keeping `collecting` bursts and `pending` outbox rows).
  - Verify `CallbackOutboxRepository.count_by_status()` exposes live `outbox_pending` and `outbox_dead_letter` gauges.

### Adapters Layer (`src/messaging_gateway/adapters/`)
- **Change `clients/media_storage_client.py`**
  - Implement `get_temp_link` (`POST /v1/media/{media_id}/temp-link`, `3s` timeout) and `download_temp_bytes` (`GET {download_url}`, `3s` timeout, **1 retry** on transient connect error = `6s` max per §9 / Flow B).
- **Change `db/repositories.py`**
  - Implement the reserve-first `outbound_messages` methods (`INSERT ... ON CONFLICT (idempotency_key) DO NOTHING`), settled `response_json` replay storage, `channel_session_states.last_activity_at` touch on `Accepted`, and the 4 retention prune queries:
    - `inbound_dedup_records`: older than 7 days
    - `burst_buffers` (`completed` / `failed` only): older than 30 days
    - `callback_outbox` (`delivered` / `dead_letter` only): older than 30 days
    - `outbound_messages`: older than 90 days
- **Change `providers/whatsapp_adapter.py` & `providers/fake_whatsapp_adapter.py`**
  - Ensure `send_text`, `send_voice`, `send_image`, `send_interactive`, and `mark_read_and_typing` satisfy §6.5 & §9 (`9s` timeout, definite `Failed` vs `Uncertain` on timeout/connection drop after send leaves gateway).
  - Ensure `FakeWhatsAppAdapter` supports deterministic test hooks for `Accepted`, definite `Failed`, `Uncertain` (timeout/drop), and recording received bytes/interactive payloads/typing calls without exposing any temp URL.

### Application Layer (`src/messaging_gateway/application/`)
- **Create `send_message_use_case.py`**
  - Implements §6.5 end-to-end:
    1. Normalize WhatsApp `channel_user_id` (`D-024`) and validate domain limits (`400 Invalid Input`).
    2. Short `UnitOfWork`: reserve-first `outbound_messages(status='Pending')`; on conflict return `409 Conflict` if `Pending`, else replay stored `response_json` verbatim.
    3. Blocklist check (`D-024`) → persist `Failed` (`failure_reason="Blocked"`), store `response_json`, return `200` `status="Failed"`.
    4. 24h window check (`REQ-MSG-026`) → persist `Window Closed`, store `response_json`, return `200` `status="Window Closed"` (Global Pause does **not** block outbound).
    5. Ephemeral media relay for `voice`/`image` in `try ... finally` discarding bytes immediately; emit `AlertSink` (`media_storage_outbound_error`) on `Service Disabled`/`Storage Unavailable`/network errors; voice fallback to `fallback_text` (`used_text_fallback=True`) when media fetch fails or definite provider send fails.
    6. Channel send (`9s` timeout); on `Uncertain`, **never retry**, persist `Uncertain`, emit critical alert (`outbound_send_uncertain`). On `Accepted`, persist `provider_message_id` and update `channel_session_states.last_activity_at`.
    7. Increment process-local metrics counters (`outbound_accepted`, `outbound_window_closed`, `outbound_failed`, `outbound_uncertain`) and emit structured log with `trace_id`, `turn_id`, `message_id`, masked `channel_user_id`, `status`, `latency_ms` (never message text or tokens).
- **Create `show_activity_use_case.py`**
  - Normalizes `channel_user_id`, looks up `last_inbound_provider_msg_id`, calls `adapter.mark_read_and_typing(...)` best-effort if present, returns `{"sent": True | False}`.
- **Create `check_reachability_use_case.py`**
  - Normalizes `channel_user_id`, reads `blocklist_entries`, `allowlist_entries`, `service_config.access_mode`, and `channel_session_states.last_inbound_at`, returns `{reachable, reason, window_expires_at}` via `domain.rules.evaluate_reachability`.
- **Create `prune_records_use_case.py`**
  - Runs idempotent retention deletes for all 4 tables inside a single `UnitOfWork` and logs deleted counts.
- **Change `ingest_webhook_use_case.py`**
  - Confirm delivery status webhooks enforce `should_advance_delivery_status` (already wired in `4.1a`) and write complete `SignalEnvelope` (`message.delivery.updated`) to `callback_outbox.payload_json` atomically.

### API Layer (`src/messaging_gateway/api/`)
- **Change `schemas.py`**
  - Add typed discriminated union schemas for outbound `interactive` (`buttons`, `list`, `cta_url`, `flow_form`), `SendMessageRequest`, `SendMessageData`, `TypingRequest`, `TypingData`, `ReachabilityData`, and ensure `ErrorEnvelope` covers `400`, `401`, `409`, `422`, `503`.
- **Change `router.py`**
  - Wire `POST /v1/messages` (`X-Internal-Api-Key`, `X-Caller-Service`, mandatory `X-Idempotency-Key`, optional `X-Trace-Id`, `X-Turn-Id`).
  - Wire `POST /v1/activity/typing` (`X-Internal-Api-Key`, `X-Caller-Service`).
  - Wire `GET /v1/users/{channel}/{channel_user_id}/reachability` (`X-Internal-Api-Key`, `X-Caller-Service`).
- **Verify `admin_router.py`**
  - Ensure `GET /v1/admin/metrics` returns all 13 fields (11 process-local counters + live DB `outbox_pending` and `outbox_dead_letter`).

### Worker, Bootstrap & Deployment
- **Change `bootstrap.py`**
  - Wire `SendMessageUseCase`, `ShowActivityUseCase`, `CheckReachabilityUseCase`, `PruneRecordsUseCase`, and pass into FastAPI app state and worker runner.
- **Change `worker/tasks.py` & `worker/runner.py`**
  - Add daily `03:00 IST` scheduling loop invoking `PruneRecordsUseCase` (idempotent, survives restart).
- **Create `services/messaging-gateway/Dockerfile`**
  - Follow `services/conversation-brain/Dockerfile` / `services/media-storage/Dockerfile` pattern (`python:3.13-slim`, `uv`, port `8001`, Alembic migrate on startup + `uvicorn`).
- **Change `docker-compose.yml`**
  - Add `messaging-gateway` service (`:8001`, `db_gateway`, depends on healthy `postgres`, `media-storage`, `voice-speech`, `conversation-brain`, healthcheck `/readyz`, `WHATSAPP_MODE=${WHATSAPP_MODE:-real}`).

---

## 2. Contracts, Tables & Migrations Involved

- **Contracts:** `docs/tech/contracts/api/messaging-gateway.yaml` (no changes needed), `docs/tech/contracts/events.md` §2 (`message.delivery.updated`).
- **Tables:** Reuses existing `db_gateway` schema from `4.1a`/`4.1b` (`outbound_messages`, `channel_session_states`, `blocklist_entries`, `allowlist_entries`, `inbound_dedup_records`, `burst_buffers`, `callback_outbox`, `service_config`). **No new migration required.**

---

## 3. Order of Work

1. Domain rules (`rules.py`) & ports (`clients.py`, `repositories.py`).
2. Adapters (`media_storage_client.py`, `db/repositories.py`, `whatsapp_adapter.py`, `fake_whatsapp_adapter.py`).
3. Application use cases (`send_message_use_case.py`, `show_activity_use_case.py`, `check_reachability_use_case.py`, `prune_records_use_case.py`).
4. API schemas, router wiring, `bootstrap.py`, and daily `03:00 IST` worker task.
5. `services/messaging-gateway/Dockerfile` and `docker-compose.yml` service block.
6. Run `test-runner` against locked `4.2` tests (`unit`, `contract`, `integration`) + `ruff` + `mypy --strict`.

---

## 4. Deliberately Not Doing

- No WhatsApp templates outside 24h window (`REQ-MSG-026`).
- No outbound message splitting or keyword scanning (`REQ-MSG-002`).
- No blind auto-retry on `Uncertain` outbound sends (`REQ-MSG-025`).
- No new dependencies (`pyproject.toml` and `uv.lock` untouched).
- No changes to existing locked `4.1a`/`4.1b` tests.

---

## 5. Open Questions

None.
