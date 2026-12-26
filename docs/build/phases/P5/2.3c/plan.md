# Implementation Plan — Task 2.3c (`voice-speech` 180s Failover, Daily Budgets, Kill Switches, Admin & Cleanup Worker)

**Phase:** P5 (`voice-speech` Service)
**Requirements:** `REQ-VOICE-022`, `REQ-VOICE-023`, `REQ-VOICE-024`, `REQ-VOICE-026`, `REQ-VOICE-027`, `REQ-VOICE-028`, `REQ-VOICE-029`, `REQ-VOICE-030`
**Acceptance Tests:** `voice-speech#12`, `voice-speech#14`, `voice-speech#15`

## Files to Create or Change (by Layer)

### Domain Layer (`src/voice_speech/domain/`) — pure, zero I/O
- **Create** `src/voice_speech/domain/budget_rules.py`:
  - `free_tts_char_cap(daily_cap, paid_reserve_pct) -> int`
  - `can_reserve_tts(priority, used_total, reserved_chars, daily_cap, paid_reserve_pct) -> bool`
  - `can_run_stt(seconds_used, daily_cap_minutes) -> bool`
  - `calculate_provider_cost_usd_micros(pricing_map, provider_id, operation, duration_sec, chars) -> tuple[int, bool]` (returns `(cost, is_priced)`)
- **Update** `src/voice_speech/domain/state_machine.py`:
  - `VoiceProviderHealth` transition helpers: `record_success`, `record_failure(threshold, cooldown_sec, now)`, `is_available(now, bypassed_providers)`, `set_manual_bypass(bypassed)`
- **Update** `src/voice_speech/domain/entities.py` (if needed):
  - `DailyVoiceCounter`, `VoiceProviderHealth` dataclasses / fields matching DB schema

### Ports Layer (`src/voice_speech/ports/`)
- **Update** `src/voice_speech/ports/repositories.py`:
  - Ensure `BudgetCounterRepo` supports pinned-`ist_date` `reserve_tts_chars` (`INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`), `refund_tts_chars` (clamped `>= 0`), `reconcile_tts_commit` (`delta = final_len - reserved`, `tts_requests_count += 1`, `estimated_cost_usd_micros += cost`), `add_stt_usage`, `get_counter(ist_date)`, and `prune_older_than(cutoff_date)`
  - Ensure `ProviderHealthRepo` supports `get_all()`, `get(provider_id)`, `upsert(health)`
  - Ensure `SttCacheRepo` supports `delete_expired(now)`
  - Ensure `UsageLogRepo` supports `get_cache_hit_rate(ist_date_start, ist_date_end)` and `delete_older_than(cutoff)`
  - Ensure `PersonaRepo` supports `list_all()` and `upsert(persona)` (clearing previous `is_default` atomically when `is_default=True`)

### Application Layer (`src/voice_speech/application/`)
- **Update** `src/voice_speech/application/transcribe_voice_use_case.py`:
  - Kill switch check (`stt_enabled=false` → `Service Disabled`, 0 calls) + IST date pin (`ist_date = clock.today_ist()`)
  - Pre-check STT daily budget on cache miss (`stt_seconds_used >= stt_daily_cap_minutes * 60` → `Budget Exceeded` + `voice_budget_exceeded` alert)
  - 180s provider failover loop with `voice_provider_health` circuit breaker (`3` failures → `60s` cooldown), `bypassed_providers` skip, fallback to non-manually-bypassed list when all in cooldown, jittered backoff (`1s→2s→4s→8s` cap), and multi-attempt billable cost summing (plus warning if unpriced)
  - `voice_provider_retry_exhausted` alert (`severity="error"`) when deadline expires
- **Update** `src/voice_speech/application/generate_voice_use_case.py`:
  - Kill switch check (`tts_enabled=false` → `Service Disabled`, 0 calls)
  - IST date pin + upfront TTS char reservation (`SELECT ... FOR UPDATE`) enforcing 70% free cap / 100% paid cap (`Budget Exceeded` + `voice_budget_exceeded` alert)
  - Guaranteed refund on any failure before commit (clamped `>= 0`) while still persisting `estimated_cost_usd_micros` for billable attempts
  - 180s provider failover loop with `voice_provider_health` circuit breaker, `bypassed_providers` skip, fallback when all in cooldown, jittered backoff, and multi-attempt billable cost summing
  - Final atomic reconciliation commit (`delta = len(final_spoken_script) - reserved_chars`)
- **Create** `src/voice_speech/application/manage_config_use_case.py`:
  - `get_config()` and `patch_config(patch, operator_id)` persisting to `service_config` with immediate in-memory cache invalidation and syncing `bypassed_providers` state
- **Create** `src/voice_speech/application/manage_personas_use_case.py`:
  - `list_personas()` and `upsert_persona(persona, operator_id)` with atomic `is_default` switch and cache invalidation
- **Create** `src/voice_speech/application/get_metrics_use_case.py`:
  - Computes today's (`Asia/Kolkata`) `stt_seconds_used`/`remaining`, `tts_chars_used_total`/`paid`/`free`, `tts_free_remaining`, `tts_total_remaining`, `estimated_cost_usd_micros`, `stt_cache_hit_rate`, and `provider_health` list
- **Update** `src/voice_speech/application/dto.py`:
  - Add DTOs for config patch, persona input, and metrics response

### Adapters Layer (`src/voice_speech/adapters/`)
- **Update** `src/voice_speech/adapters/db/repositories.py` & `uow.py`:
  - Implement atomic `FOR UPDATE` reservation/refund/reconciliation, `voice_provider_health` persistence, `persona_profiles` atomic default flip, `stt_cache_hit_rate` aggregation, and retention cleanup queries (`stt_transcript_cache` 30d, `voice_usage_logs` 90d, `daily_voice_counters` 365d)

### API Layer (`src/voice_speech/api/`)
- **Create** `src/voice_speech/api/admin_router.py`:
  - `GET /v1/admin/config`, `PATCH /v1/admin/config`
  - `GET /v1/admin/personas`, `PUT /v1/admin/personas`
  - `GET /v1/admin/metrics`
  - Protected by `verify_admin_api_key` (`X-Admin-Api-Key`) + required `X-Operator-Id` on `PATCH`/`PUT`
- **Update** `src/voice_speech/api/schemas.py`:
  - Add `VoiceConfigPatch` (matching OpenAPI bounds in `voice-speech.yaml`), `PersonaProfileInput`, `VoiceMetricsData`, and admin envelopes

### Worker Layer (`src/voice_speech/worker/`)
- **Create** `src/voice_speech/worker/tasks.py`:
  - `run_daily_cleanup(uow, clock)` deleting expired `stt_transcript_cache` (`expires_at <= now()`), aged `voice_usage_logs` (`> 90d`), and aged `daily_voice_counters` (`> 365d`); idempotent
- **Create** `src/voice_speech/worker/runner.py`:
  - Async background loop running daily at `02:30 IST` (with clean shutdown on lifespan exit)

### Composition Root, Packaging & Infra
- **Update** `src/voice_speech/bootstrap.py` & `src/voice_speech/main.py`:
  - Wire new admin use cases, `admin_router`, and start/stop `worker/runner.py` in lifespan
- **Create** `services/voice-speech/Dockerfile`:
  - Python 3.13 + `uv` workspace install + `ffmpeg` (includes `ffprobe`), non-root/standard entrypoint serving `:8002`
- **Update** `docker-compose.yml`:
  - Add `voice-speech` service on `127.0.0.1:${VOICE_SPEECH_PORT:-8002}:8002`, `DATABASE_URL` → `db_voice`, `MEDIA_STORAGE_BASE_URL`, `LLM_BASE_URL`, provider env vars, `/healthz` healthcheck, `depends_on` `postgres` (healthy), `media-storage`, `llm`

### Tests (written & locked in next step after approval)
- `services/voice-speech/tests/unit/test_failover_and_budgets.py` (`2.3c#1`–`2.3c#9`)
- `services/voice-speech/tests/unit/test_admin_use_cases.py` (`2.3c#10`–`2.3c#12`)
- `services/voice-speech/tests/contract/test_admin_and_infra_contract.py` (`2.3c#13`, `2.3c#17`)
- `services/voice-speech/tests/integration/test_budgets_persistence_cleanup_integration.py` (`2.3c#14`–`2.3c#16`)

## Contracts, Tables & Migrations Involved
- **Contracts:** `docs/tech/contracts/api/voice-speech.yaml` (all `/v1/admin/*`, `/healthz`, `/readyz`, 6 `VoiceStatus` values). No schema/API changes required.
- **Tables (`db_voice`):** `service_config`, `persona_profiles`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `stt_transcript_cache`. All already exist in `0001_initial_voice_schema.py` — **no new migration needed**.

## Order of Work
1. Domain (`budget_rules.py`, `state_machine.py` health helpers, `entities.py`).
2. Ports (`repositories.py`) & DB adapters (`repositories.py`, `uow.py`).
3. Application use cases (`transcribe_voice_use_case.py`, `generate_voice_use_case.py`, `manage_config_use_case.py`, `manage_personas_use_case.py`, `get_metrics_use_case.py`, `dto.py`).
4. API layer (`schemas.py`, `admin_router.py`), `bootstrap.py`, `main.py`.
5. Worker layer (`worker/tasks.py`, `worker/runner.py`).
6. `services/voice-speech/Dockerfile` & `docker-compose.yml`.

## Open Questions
None. All behavior, bounds, pricing defaults, and concurrency rules are settled in `docs/tech/services/voice-speech.md`, `voice-speech.yaml`, `02-orchestration.md`, and `D-025`.

## Deliberately Not Being Done
- Real vendor HTTP credentials / live Navana or Bolna calls in automated tests (all tests use fake adapters).
- User-facing fallback UX, apology messages, or WhatsApp delivery (owned by `messaging-gateway` / `conversation-brain`).
- Async `voice.ready` / `voice.failed` event publishing (deferred beyond v1; correlation IDs already echoed).
- Changes outside `services/voice-speech/` and `docker-compose.yml`.
