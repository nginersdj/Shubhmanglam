# Task C4.1 — Cases: Record Golden Behaviour Baseline for `messaging-gateway`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095`
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`
- **Task scope:** `services/messaging-gateway/tests/` only — **zero edits to `services/messaging-gateway/src/`**, contracts, or migrations.
- **Locked tests to unlock:** None (`C4.1` unlocks zero existing tests; the 3 unit test fake unlocks belong to `C4.2`).
- **Direction (refactor recording rule):** Every case in `C4.1` records what the **untouched code does right now** and MUST **pass** on the untouched code. A scenario that fails means either the recording is wrong or a pre-existing bug was found (stop and report — never fix source code in `C4.1`).

---

## Recording & Normalization Rules
1. **Public entry points only:** Drive flows through HTTP routes (`httpx.AsyncClient` + `ASGITransport`), public `worker/tasks.py` / use-case entry points (`execute`, `execute_once`, `sweep_stuck_voice`), and `WhatsAppAdapter` public methods over `httpx.MockTransport` — never private helper functions, so moving/extracting helpers in `C4.2`–`C4.14` cannot break recordings.
2. **No real providers:** All external vendors and downstream services use fakes/test doubles (`FakeWhatsAppAdapter`, `httpx.MockTransport`, fake `MediaStorageClient` / `VoiceSpeechClient` / `ConversationBrainClient`, recording `AlertSink`).
3. **Deterministic snapshots:** Capture HTTP status codes, response bodies, stored DB/fake rows, outbound/client/provider calls, `AlertSink` calls, and metrics. Freeze/inject clock where supported, and replace dynamic IDs (`msg_*`, `trn_*`, `brs_*`, `bit_*`, `evt_*`, `trc_*`, `blk_*`, `alw_*`), absolute timestamps (preserving relative deltas such as `run_at - now`), and tokens with deterministic placeholders (e.g. `<MSG_1>`, `<TRN_1>`, `<EVT_1>`, `<TS>`, `<TRC_1>`) so consecutive runs compare identically.
4. **Target files:**
   - `services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py` + `services/messaging-gateway/tests/contract/golden/*.json` (in-memory fakes + `httpx.MockTransport`, no Postgres required)
   - `services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py` + `services/messaging-gateway/tests/integration/golden/*.json` (isolated Postgres DB via `services/messaging-gateway/tests/integration/conftest.py`, requires local Postgres on `:5433`)
5. **Run-twice & lock gate (Step 2):** Run the recorded tests twice and confirm identical output between runs, run branch coverage (`uv run coverage run --branch --source=messaging_gateway -m pytest services/messaging-gateway/tests` and `uv run coverage report -m`), add reachable scenarios through public entry points for uncovered branches (zero source edits), update the Unproven section below with actual results, and lock both the test files and their golden JSON files via `python3 .agents/scripts/tests_lock.py lock <files>`.

---

## Test Cases

### 1. Webhook GET Challenge (`CHG-004` §Proof #1)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-01` | `CHG-004#1`, §Proof #1, `REQ-MSG-028`, `messaging-gateway.md` §5.1, `D-077` | contract | App wired with `whatsapp` adapter and known `verify_token` | `GET /v1/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=<valid>&hub.challenge=chal_123` | Record `200 text/plain` echoing `"chal_123"` (0 DB/fake mutations) |
| `C4.1-02` | `CHG-004#1`, §Proof #1, `REQ-MSG-028`, `messaging-gateway.md` §5.1, `D-077` | contract | App wired with `whatsapp` adapter | `GET /v1/webhooks/whatsapp` with (a) wrong `hub.verify_token`, (b) invalid `hub.mode` | Record `403` `ErrorEnvelope` body & status verbatim (`trace_id` normalized) |
| `C4.1-03` | `CHG-004#1`, §Proof #1, `REQ-MSG-028`, `messaging-gateway.md` §5.1, `D-077` | contract | App wired with `ChannelAdapterRegistry` | `GET /v1/webhooks/unknown` | Record `404` `ErrorEnvelope` verbatim |
| `C4.1-04` | `CHG-004#1`, §Proof #1, `REQ-MSG-028`, `messaging-gateway.md` §5.1, `D-077`, `D-095` | contract | App with mock second channel adapter raising `WebhookChallengeUnsupportedError` | `GET /v1/webhooks/{mock_channel}` | Record `405` `ErrorEnvelope` verbatim (anchors `WebhookChallengeUnsupportedError` kept per `D-095`) |

### 2. Webhook POST Inbound Gating & Burst Enqueue (`CHG-004` §Proof #2)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-05` | `CHG-004#1`, §Proof #2, `REQ-MSG-028`, `messaging-gateway.md` §5.2, `D-007`, `D-077` | contract | App wired with `whatsapp` adapter | (a) `POST /v1/webhooks/unknown`; (b) `POST /v1/webhooks/whatsapp` with missing signature; (c) invalid `X-Hub-Signature-256` | Record `404` / `401` `ErrorEnvelope`s, 0 DB/burst mutations, 0 fake calls |
| `C4.1-06` | `CHG-004#1`, §Proof #2, `messaging-gateway.md` §5.2 | contract | Valid `X-Hub-Signature-256` over raw body | `POST /v1/webhooks/whatsapp` with (a) malformed JSON bytes, (b) valid non-dict JSON (`[]`, `"hi"`) | Record exact current untouched HTTP status, body, metrics delta, and 0 DB mutations |
| `C4.1-07` | `CHG-004#1`, §Proof #2, `REQ-MSG-019`, `messaging-gateway.md` §6.1 | contract | Valid inbound text webhook (`wamid.dup1`) | Same webhook POSTed twice with valid HMAC | Record both responses, 1 `burst_items` row, `inbound_dedup_records` entry, and `inbound_deduped` counter delta |
| `C4.1-08` | `CHG-004#1`, §Proof #2, `REQ-MSG-011`, `messaging-gateway.md` §6.1, `D-024` | contract | User on both `blocklist_entries` and `allowlist_entries(is_tester=True)` | Valid inbound text webhook with unnormalized phone (`+91 98765-43210`) | Record `200`, silent drop (0 bursts, 0 notices, `last_inbound_at` unchanged, `inbound_blocked` delta) |
| `C4.1-09` | `CHG-004#1`, §Proof #2, `REQ-MSG-012`, `messaging-gateway.md` §6.1 | contract | `access_mode="approved_only"`, one unlisted user and one allowlisted user | Valid inbound text webhook from each | Record unlisted silent drop (0 bursts, 0 notices) and allowlisted burst enqueue |
| `C4.1-10` | `CHG-004#1`, §Proof #2, `REQ-MSG-013`, `messaging-gateway.md` §6.1, §6.6 | contract | `global_pause_enabled=True`, `notice_cooldown_sec=300`, `active_session_window_minutes=15` | Inbound text from (a) inactive user twice within 300s; (b) active user (`last_activity_at` 10m ago); (c) tester (`is_tester=True`, stale/null `last_activity_at`) | Record (a) 1st sends `global_pause` notice, 2nd suppresses notice, `last_inbound_at` updated, `last_activity_at` unchanged, `inbound_paused` delta; (b) & (c) allowed and enqueued |
| `C4.1-11` | `CHG-004#1`, §Proof #2, `REQ-MSG-002`, `REQ-MSG-014`, `REQ-MSG-018`, `messaging-gateway.md` §6.1, §6.6 | contract | Allowed user, open config defaults (`max_inbound_text_chars=3000`, `notice_cooldown_sec=300`) | Valid webhooks for: (a) `sticker` & `reaction`; (b) unsupported media (`image`, `document`, `video`, `location`) + repeat within 300s; (c) oversized text (`3001` chars) + repeat within 300s; (d) boundary text (`3000` chars); (e) keyword text `"STOP"` / `"human"` | Record (a) silent ignore (0 bursts, 0 notices); (b) `unsupported_media` notice sent once then suppressed; (c) `text_too_long` notice sent once then suppressed; (d) & (e) enqueued verbatim with 0 keyword interception |
| `C4.1-12` | `CHG-004#1`, §Proof #2, `REQ-MSG-005`, `REQ-MSG-015`, `REQ-MSG-017`, `REQ-MSG-020`, `messaging-gateway.md` §6.1, §12, `events.md`, `D-025` | contract | Allowed users with default burst waits (`6s`/`12s`/`18s`/`34s`, `max=60s`, `max_items=5`) and `burst_enabled=False` case | Valid webhooks covering: (a) normal text (`>3` words); (b) short text (`1..3` words); (c) mixed `text` + `voice` (`media_fetch_status="pending"`, `provider_media_id`) + 2nd `voice`; (d) sole `button_reply`; (e) `list_reply` and `nfm_reply` (`flow_response`, non-empty body and empty-body JSON fallback) appended to open burst; (f) 5th item cap & 60s max cap; (g) `burst_enabled=False` | Record exact `burst_buffers` (`item_count`, `voice_count`, `run_at - now`, `status`), ordered `burst_items` (incl. `interactive_reply_json`, `text`, `original_modality`, `media_fetch_status`), `inbound_received` delta, and `0` synchronous STT/media-storage calls during webhook POST |

### 3. Voice Media Relay (`CHG-004` §Proof #3)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-13` | `CHG-004#1`, §Proof #3, `REQ-MSG-015`, `REQ-MSG-028`, `messaging-gateway.md` §6.1, `D-077` | contract | Pending voice `burst_items` row with `provider_media_id="wa_med_1"` | `FetchVoiceMediaUseCase.execute_once()` | Record exact `resolve_media_download` call, `media_storage.store_media_from_url` args (`category="user_voice_notes"`, `X-Idempotency-Key` `{channel}-voice:{provider_media_id}`), updated item (`audio_media_id`, `media_fetch_status="stored"`, `fetch_locked_until=None`), 0 notices, 0 alerts |
| `C4.1-14` | `CHG-004#1`, §Proof #3, `REQ-MSG-015`, `REQ-MSG-028`, `messaging-gateway.md` §6.1, `D-024`, `D-077` | contract | Pending voice items covering each failure mode | `FetchVoiceMediaUseCase.execute_once()` for: (a) missing `provider_media_id`; (b) unknown channel; (c) `resolve_media_download` `MediaResolveResult(ok=False, retryable=True)`; (d) `MediaResolveResult(ok=False, retryable=False)`; (e) `media_storage` non-`Success` response; (f) `media_storage` raising exception; (g) repeat failure within `notice_cooldown_sec` | Record item `media_fetch_status="failed"`, parent burst `status="failed"` & `failure_reason`, exact `voice_store_error` notice (and cooldown suppression on (g)), exact `AlertSink` payloads (`media_storage_inbound_error`), and exact fake calls |

### 4. Burst Flush & Stuck-Voice Sweep (`CHG-004` §Proof #4)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-15` | `CHG-004#1`, §Proof #4, `REQ-MSG-005`, `REQ-MSG-020`, `messaging-gateway.md` §6.2, `events.md` | contract | Due `collecting` burst with text-only items (`voice_count=0`) | `FlushBurstUseCase.execute_once()` | Record `0` STT calls, `burst_buffers.status="completed"`, complete `user.turn.received` `callback_outbox` row (`target_path="/v1/turns"`, ordered `items`, `is_burst_combined`), `bursts_flushed` delta |
| `C4.1-16` | `CHG-004#1`, §Proof #4, `REQ-MSG-005`, `REQ-MSG-010`, `REQ-MSG-020`, `messaging-gateway.md` §6.2, `D-013`, `events.md` | contract | Due `collecting` burst with mixed `text` + 2 `voice` (stored `audio_media_id`) + `interactive` items | `FlushBurstUseCase.execute_once()` | Record parallel `voice_speech.transcribe` calls (`audio_media_id`, `turn_id`, `part_index`), persisted item transcripts/`detected_language`/`audio_duration_sec`, `burst_buffers.status="completed"`, single ordered `user.turn.received` outbox row (`is_burst_combined=True`), `bursts_flushed` & `stt_succeeded` deltas |
| `C4.1-17` | `CHG-004#1`, §Proof #4, `REQ-MSG-015`, `messaging-gateway.md` §6.2, `D-024` | contract | Due `collecting` burst containing 1 `text` item and 1 voice item with `media_fetch_status="failed"` | `FlushBurstUseCase.execute_once()` | Record `0` STT calls, `0` outbox rows (no partial burst forwarded), burst `status="failed"` (`voice_store_error`), `voice_store_error` notice (respecting cooldown) |
| `C4.1-18` | `CHG-004#1`, §Proof #4, `REQ-MSG-016`, `messaging-gateway.md` §6.2, `D-013` | contract | Due voice bursts where (a) STT returns `Needs Clarification`; (b) STT returns `Provider Failed / Retry Exhausted` (plus `Budget Exceeded` / `Service Disabled`); (c) STT raises exception; (d) voice item missing `audio_media_id` | `FlushBurstUseCase.execute_once()` | Record burst `status="failed"` & `failure_reason`, `0` outbox rows, `voice_stt_error` notice, `stt_failed` metric delta, and **0 alerts on (a)** vs exact `stt_failed` alert on (b)/(c)/(d) |
| `C4.1-19` | `CHG-004#1`, §Proof #4, `REQ-MSG-016`, `messaging-gateway.md` §6.3, `D-013`, `D-015` | contract | One `transcribing` burst with `stt_started_at` older than `360s` and one younger than `360s` | `FlushBurstUseCase.sweep_stuck_voice()` | Record stale burst marked `failed` (`stuck_voice_timeout`), `warning`/`stuck_voice_timeout` alert, `voice_stt_error` notice; younger burst untouched |

### 5. Delivery Status Webhooks (`CHG-004` §Proof #5)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-20` | `CHG-004#1`, §Proof #5, `REQ-MSG-009`, `messaging-gateway.md` §6.1, §7.2, `events.md` | contract | Seeded `outbound_messages` rows (`Accepted`, `Delivered`) with known `provider_message_id` | Valid HMAC `POST /v1/webhooks/whatsapp` status webhooks for `Accepted -> Delivered -> Read`, `Accepted -> Failed` (with error details), and `Delivered -> Failed` | Record `200`, updated `status` & `failure_reason`, and atomically enqueued `message.delivery.updated` `callback_outbox` rows (`target_path="/v1/callbacks/delivery-status"`, normalized payload) |
| `C4.1-21` | `CHG-004#1`, §Proof #5, `REQ-MSG-009`, `messaging-gateway.md` §6.1, §7.2 | contract | Seeded `outbound_messages` rows (`Delivered`, `Read`) | Valid status webhooks for: (a) duplicate `Delivered -> Delivered`; (b) backward `Delivered -> Accepted` & `Read -> Delivered`; (c) forbidden `Read -> Failed`; (d) unknown `provider_message_id` | Record `200`, unchanged rows, and `0` new `callback_outbox` rows |

### 6. Outbox Dispatch (`CHG-004` §Proof #6)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-22` | `CHG-004#1`, §Proof #6, `REQ-MSG-004`, `REQ-MSG-009`, `messaging-gateway.md` §6.4, `D-015` | contract | Pending `callback_outbox` rows for `/v1/turns` and `/v1/callbacks/delivery-status` | `DispatchOutboxUseCase.execute_once()` with `brain_client` returning: (a) `200`; (b) `500`, `429`, and transport exception (`attempts < 10`); (c) permanent `4xx` (`400`, `404`); (d) `500`/`429`/exception at `attempts == 9` (reaching `max_attempts=10`) | Record exact `brain_client` calls (target path, verbatim `payload_json`, correlation headers), resulting `status` (`delivered` / `pending` / `dead_letter`), `attempts`, `run_at - now` backoff delta, `last_error`, and `critical`/`brain_callback_dead_letter` alerts on (c) & (d) only |
| `C4.1-23` | `CHG-004#1`, §Proof #6, `D-095` | contract | Pending `callback_outbox` row | `DispatchOutboxUseCase.execute()` alias | Record identical outcome/mutations as `execute_once()` (also verified on Postgres in `C4.1-33b`) |

### 7. Outbound Send (`CHG-004` §Proof #7)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-24` | `CHG-004#1`, §Proof #7, `REQ-MSG-006`, `REQ-MSG-021..024`, `messaging-gateway.md` §5.3, §6.5, `messaging-gateway.yaml` | contract | Open 24h window, valid internal auth & `X-Idempotency-Key` | `POST /v1/messages` for: `text` (incl. 4,096 chars), `voice` (media relay), `image` (caption 1,024 chars), and all 4 `interactive` subtypes (`buttons` 1..3, `list` 1..10, `cta_url` HTTPS, `flow_form`) | Record `200`, `Accepted`, `message_id`, `used_text_fallback=false`, `outbound_messages` row, `last_activity_at` update, `outbound_accepted` delta, and provider calls confirming internal temp link is never passed to the provider |
| `C4.1-25` | `CHG-004#1`, §Proof #7, `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-028`, `messaging-gateway.yaml`, `D-077` | contract | Valid internal auth | `POST /v1/messages` with: unknown `channel` (`404`); provider limit violations (`400 Invalid Input`: empty text, 4,097-char text, 4,097-char `fallback_text`, 1,025-char caption, 4 buttons, 11 list items, non-HTTPS `cta_url`, empty `flow_id`/`flow_cta`, over-limit titles); malformed DTO (`422`) | Record exact HTTP statuses, `ErrorEnvelope`s, and `0` provider calls |
| `C4.1-26` | `CHG-004#1`, §Proof #7, `REQ-MSG-008`, `REQ-MSG-011`, `REQ-MSG-013`, `REQ-MSG-026`, `messaging-gateway.md` §6.5, `D-024`, `D-025` | contract | Existing settled/pending idempotency rows, blocklisted user, expired/missing 24h window, and `global_pause_enabled=True` | `POST /v1/messages` for: (a) settled `X-Idempotency-Key` replay; (b) `Pending` duplicate; (c) blocklisted user (unnormalized ID); (d) expired/absent 24h window; (e) allowed open-window user during `global_pause_enabled=True` | Record (a) replayed `response_json` (0 provider calls); (b) `409` `ErrorEnvelope`; (c) `200` `Failed` (`failure_reason="Blocked"`, `outbound_failed` delta, 0 provider calls); (d) `200` `Window Closed` (`outbound_window_closed` delta, 0 provider calls); (e) `200` `Accepted` |
| `C4.1-27` | `CHG-004#1`, §Proof #7, `REQ-MSG-022`, `REQ-MSG-023`, `messaging-gateway.md` §6.5, §9 | contract | Open 24h window, outbound `voice` (with & without `fallback_text`) and `image` | `POST /v1/messages` with: (a) temp-link alerting failure (`Service Disabled`, `Storage Unavailable`, exception); (b) temp-link non-alerting failure (`Not Found`, `Expired / Deleted`); (c) download transient failure succeeding on retry #2; (d) download failing both attempts | Record exact `AlertSink` calls (alerting vs non-alerting), retry count (1 retry on download), `status` (`Accepted` + `used_text_fallback=true` on voice w/ fallback, else `Failed`), `outbound_messages` row, and `outbound_accepted`/`outbound_failed` deltas |
| `C4.1-28` | `CHG-004#1`, §Proof #7, `REQ-MSG-022`, `REQ-MSG-025`, `messaging-gateway.md` §6.5, §9, `D-014` | contract | Open 24h window | `POST /v1/messages` where: (a) provider returns definite `Failed` for `voice` with `fallback_text`, without `fallback_text`, and for `text`/`image`; (b) provider raises timeout/transport exception | Record (a) fallback `send_text` call (`Accepted`, `used_text_fallback=true`) vs `Failed` (`outbound_failed` delta); (b) `status="Uncertain"`, **0 retries**, `critical`/`outbound_send_uncertain` alert, `outbound_uncertain` delta, and exact `last_activity_at` value |

### 8. Reachability, Typing, Admin, Pruning, Health & WhatsApp Adapter (`CHG-004` §Proof #8)

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-29` | `CHG-004#1`, §Proof #8, `messaging-gateway.md` §5.6, `D-010` | contract | App with fake readiness probe returning healthy / failing | `GET /healthz`, `GET /readyz` (ok & failing) | Record `200 {"status": "ok"}`, `200` ready, and `503` not ready |
| `C4.1-30` | `CHG-004#1`, §Proof #8, `REQ-MSG-008`, `REQ-MSG-026`, `REQ-MSG-028`, `messaging-gateway.md` §5.5, `D-024`, `D-077` | contract | Users covering every priority rank, plus mock channel with `session_window_hours=None` | `GET /v1/users/{channel}/{id}/reachability` (with unnormalized phone ID, unknown channel) | Record exact priority order (`Blocked -> Disallowed -> Window Closed -> Window Open`), `window_expires_at`, `404` unknown channel, and mock non-window channel behaviour |
| `C4.1-31` | `CHG-004#1`, §Proof #8, `REQ-MSG-007`, `REQ-MSG-028`, `messaging-gateway.md` §5.4, `D-077`, `D-081` | contract | User with `last_inbound_provider_msg_id`, user without one, and adapter raising exception | `POST /v1/activity/typing` (also unknown channel) | Record `sent: true` + provider call, `sent: false` + 0 calls, `sent: false` when exception caught, and `404` on unknown channel |
| `C4.1-32` | `CHG-004#1`, §Proof #8, `REQ-MSG-003`, `REQ-MSG-027`, `REQ-MSG-028`, `messaging-gateway.md` §5.6, `D-007`, `D-077`, `D-080` | contract | Admin & internal auth configured | `GET /v1/admin/config`; `PATCH /v1/admin/config` (valid `access_mode`/bool/int/str keys + invalid values/`stuck_voice_timeout_sec <= 180`/unknown key); `POST /v1/admin/blocklist` (`add`, `remove`, explicit/omitted/unknown `channel`); `POST /v1/admin/allowlist` (`add` w/ `is_tester`, `remove`, explicit/omitted/unknown `channel`); `GET /v1/admin/metrics`; auth failure checks (`401`/`403`) | Record exact response envelopes, normalized IDs, config cache invalidation, all 13 metrics fields, and `401`/`403`/`404`/`400` responses |
| `C4.1-33` | `CHG-004#1`, §Proof #8, `messaging-gateway.md` §4.5–4.8, `D-015` | integration | Isolated Postgres `:5433` DB seeded with old & fresh rows (`inbound_dedup_records` 7d, `burst_buffers`+`burst_items` 30d incl. `collecting`, `callback_outbox` 30d incl. `pending`, `outbound_messages` 90d) | `PruneRecordsUseCase.execute()` | Record exact pruned counts and exact surviving rows per table *(requires Postgres `:5433`; report honestly as unrunnable if DB is stopped)* |
| `C4.1-33b` | `CHG-004#1`, §Proof #6, §Proof #8, `D-015`, `D-095` | integration | Isolated Postgres `:5433` DB with Alembic migrations applied | End-to-end DB round-trip: `GET /readyz`, `POST /v1/webhooks/whatsapp` (text + voice) → `FetchVoiceMediaUseCase.execute_once()` → `FlushBurstUseCase.execute_once()` → `DispatchOutboxUseCase.execute()` → `POST /v1/messages` → status webhook → `GET /v1/admin/metrics` (with fake external HTTP clients/adapter) | Record exact DB-backed statuses, rows, outbox gauges, and `.execute()` alias parity *(protects `repositories.py` / `uow.py` ahead of `C4.14`; requires Postgres `:5433`)* |
| `C4.1-34` | `CHG-004#1`, §Proof #8, `REQ-MSG-028`, `messaging-gateway.md` §3a, §6.1, §6.5, `D-077`, `D-081` | contract | `WhatsAppAdapter` backed by `httpx.MockTransport` (zero network) | Call public methods: `resolve_media_download` (200 ok, 404 non-retryable, 429/500/timeout retryable, invalid JSON/missing URL); `send_text`; `send_voice` & `send_image` (upload ok, upload 4xx/5xx/error, send ok/4xx/timeout); `send_interactive` (all 4 subtypes); `mark_read_and_typing` (200 ok, 500/transport error swallowed) | Record exact outbound Graph API request URLs/methods/headers/JSON bodies, `MediaResolveResult`, `ProviderSendResult`, and swallowed-error return behaviour |

### 9. Recording Hygiene, Coverage & `Stays the same` Anchors

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.1-35` | `CHG-004#1`, `refactor.md` §Done, `test-design/SKILL.md` | contract | Recorded golden JSON snapshots from `C4.1-01`..`C4.1-34` | Run golden suite twice consecutively | Both runs pass with zero diff against committed golden JSON snapshots (proves placeholder normalization is deterministic) |
| `C4.1-36` | `refactor.md` §1, `test-design/SKILL.md` | contract | All `messaging-gateway` runnable tests on untouched code | Run `uv run coverage run --branch --source=messaging_gateway -m pytest services/messaging-gateway/tests` and `uv run coverage report -m` | Add public-entry-point scenarios for reachable uncovered branches (zero source edits); list remaining unexecuted lines/branches under Unproven below |
| `C4.1-37` | `CHG-004#3`, `CHG-004` §Stays the same, `REQ-MSG-028`, `messaging-gateway.md` §10, §12, `D-077`, `D-080` | contract | App built via `create_app` / `bootstrap.build_container` with fakes | (a) Snapshot `app.openapi()` paths/methods/schemas; (b) capture `structlog` output during inbound text + outbound send; (c) call `bootstrap.build_container` with unknown `DEFAULT_CHANNEL` and with `GATEWAY_WHATSAPP__MODE=real` + empty secrets | Record (a) OpenAPI structure matches baseline; (b) raw message text and access tokens absent from logs; (c) fail-fast `ValueError` behaviour preserved |

---

## Unproven Lines & Branches (Actual Step 2 Result)

Measured by running:
`uv run coverage run --branch --source=messaging_gateway -m pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q && uv run coverage report -m`

- **Result:** **118 passed** (99 existing + 19 new golden contract tests). **Total branch coverage: 89%** (`2,703 stmts, 294 miss, 534 branch, 18 brpart` — up from 80% / `469 miss, 95 brpart`).
- **Golden determinism check:** `pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` passed twice consecutively (`19 passed` both runs) with identical golden JSON snapshots and zero raw UUIDv7s.
- **Unrunnable cases in this environment (Postgres `:5433` down, `/var/run/docker.sock` unavailable):** `C4.1-33` and `C4.1-33b` (`test_chg_004_golden_integration.py` + `tests/integration/golden/*.json` were NOT written or fabricated). Existing 19 integration tests also were not run.
- **Locked files (`21` files via `tests_lock.py lock`):**
  - `services/messaging-gateway/tests/contract/_golden_helpers.py`
  - `services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py`
  - `services/messaging-gateway/tests/contract/golden/*.json` (19 snapshot files)
- **Baseline notes (untouched code recorded verbatim):**
  - `C4.1-13`: actual `idempotency_key` sent to `media-storage` is `{channel}-voice:{item.provider_message_id}` (e.g. `whatsapp-voice:wamid.v.ok`), not `{channel}-voice:{provider_media_id}` as drafted in the table above.
  - `C4.1-27(a)`: `SendMessageUseCase.execute` does not wrap `media_storage_client.get_temp_link` in `try/except`; network errors are caught inside `HttpMediaStorageClient.get_temp_link` and returned as `Storage Unavailable` (recorded via `HttpMediaStorageClient` over `httpx.MockTransport`).

### Integration-only (unrunnable without Postgres `:5433`)
- `adapters/db/repositories.py` (24%, 206 miss, 32 branches — includes dead `388-396`, `800-821`)
- `adapters/db/uow.py` (37%, 26 miss, 8 branches)
- `application/prune_records_use_case.py` (52%, 10 miss)
- `bootstrap.py:157` (99% — `uow_factory()` body only invoked during DB requests)
- `main.py:31-38` (77% — FastAPI lifespan `startup_seed` / `worker_runner.start`)
- `worker/runner.py:38-42,77-87,90-99,106-144,152-157` (38%)
- `worker/tasks.py:36-37` (88% — `run_daily_prune`)

### Remaining unexercised lines & branches after unit + golden contract run
- `adapters/clients/media_storage_client.py:150->184, 187` (96% — loop-exit / unreachable trailing return; Group B deletion target)
- `adapters/providers/whatsapp/adapter.py:103, 153->161` (97% — `owns_client` real client close; non-list `messages` on 2xx)
- `adapters/providers/whatsapp/payloads.py:69, 126->exit, 230->232, 232->234` (97% — defensive unknown `message_type` / unknown interactive type; partial `flow_action_payload` branches)
- `api/dependencies.py:18` (91% — `get_trace_id()` structlog contextvar fallback)
- `application/dispatch_outbox_use_case.py:108->53` (98% — dead-letter with `alert_sink=None`)
- `application/flush_burst_use_case.py:224->231, 346->360` (99% — `alert_sink=None` on STT failure / stuck sweep)
- `application/ingest_webhook_use_case.py:81->77` (99% — non-inbound/non-delivery event guard)
- `application/send_message_use_case.py:513->526` (99% — `Accepted` when session row is `None`)
- `domain/rules.py:126, 162, 210->175, 236` (96% — `cooldown_sec <= 0`, `quiet_sec <= 0`, unknown config key type fallthrough, unknown modality fallback)
- `domain/state_machine.py:54` (97% — dead `can_transition_burst`; Group B deletion target)

---

## Human Checks
None for `C4.1` (automated golden baseline only; human checks run at `C4.15`).
