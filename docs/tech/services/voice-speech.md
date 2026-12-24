# Voice & Speech Service (`voice-speech`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

The **Voice & Speech Service** (`voice-speech`) is the single channel-agnostic and provider-agnostic authority for **Speech-to-Text (STT)** and **Text-to-Speech (TTS)** across the platform.

- **Core Purpose:**
  - Transcribe inbound user voice notes via `POST /v1/stt` (called in parallel by `messaging-gateway` **before** forwarding turns to `conversation-brain`, per `D-013`).
  - Synthesize spoken replies via `POST /v1/tts` (called by `conversation-brain` per self-contained reply part, per `D-013` / `D-014`).
  - Exchange all audio strictly by opaque `Media ID` (`med_*`) via `media-storage`; callers never send or receive raw audio bytes.
  - Perform Hindi / Hinglish / English natural-speech script preparation, Hinglish-to-Devanagari conversion via `llm` (`task_type="script_rewrite"`), meaning-preservation verification, and persona-driven pause segmentation.
  - Abstract external speech vendors (Navana, Bolna, local/self-hosted, future providers) behind internal protocols with automatic failover within a configurable **180-second (3-minute)** retry window for both STT and TTS (`F-026`).
  - Enforce independent STT/TTS kill switches and daily usage budgets (`120,000` TTS chars/day with a `30%` Paid-Priority Reserve; `1,000` STT min/day, resetting at `00:00 IST`).
  - Operate standalone in v1 with safe defaults, runtime config in `db_voice`, admin-ready REST APIs (`/v1/admin/...`), and a pluggable ops alert sink (`D-009`, `F-001`).

- **Explicitly Out of Scope (v1):**
  - **Pre-recorded clip library:** All replies are synthesized fresh.
  - **Caller-side UX fallback decisions:** Does not decide whether to send text instead of voice, hold replies, or send user-facing delay/apology messages; returns standardized `VoiceStatus` codes only.
  - **Channel-specific delivery rules:** Channel formatting, 24h windows, and delivery belong to `messaging-gateway`.
  - **Raw audio exchange with callers:** Only `Media ID`s cross the `voice-speech` API boundary.
  - **Conversation, astrology, or billing logic:** Strictly owned by `conversation-brain`, `astrology-kundli`, and `orders-payments`.

---

## 2. Requirements Covered

Covers **`REQ-VOICE-001` through `REQ-VOICE-030`** from `docs/tech/inventory.md` and `prds/02-voice-and-speech-service.md` (with `D-013` caller boundary and `F-026` 180s retry window defaults applied):

| Requirement ID(s) | Summary |
| :--- | :--- |
| `REQ-VOICE-001`–`003` | Sync REST STT & TTS, strict `Media ID` exchange (no raw bytes to/from callers), Controller/Caller/Worker layering, echo `turn_id` & `part_index` |
| `REQ-VOICE-004`–`005` | `POST /v1/stt` (`audio_media_id`, optional `language_hint` → status, transcript, language, duration) and `POST /v1/tts` (`text`, language, persona, `priority` `paid`/`free` → status, `audio_media_id`, duration, optional `final_spoken_script`) |
| `REQ-VOICE-006`–`007` | STT downloads via `media-storage` temporary internal link into memory for the retry window then discards immediately; TTS uploads via `media-storage` direct upload (`Store Media`) then discards buffer |
| `REQ-VOICE-008` | Hindi, Hinglish, and English in v1; config-extensible language registry |
| `REQ-VOICE-009`–`012` | STT limits (`6 MB`, `180s`, `3,000` chars → `Invalid Input / Limit Exceeded`); `Needs Clarification` on silent/noisy/empty/`<2`-char transcripts; STT deduplication by `audio_media_id`; provider noise filtering |
| `REQ-VOICE-013`–`018` | Script preparation (strip non-spoken, verbalize numbers/dates/times/money/ordinals/acronyms/astrology terms); Hinglish→Devanagari via `llm` (`script_rewrite`) with meaning preservation (numbers, negations, uncertainty, names, question tone), retry/sentence-split, and quality-first clean fail (`Provider Failed / Retry Exhausted`) on LLM failure; natural pause segmentation (`1.3s`, `1.0s`, `0.8s`, `0.65s`, `0.28s`) |
| `REQ-VOICE-019` | TTS script length limits (`4,000` chars standard / `12,000` chars extended → `Invalid Input / Limit Exceeded`, never silently truncated) |
| `REQ-VOICE-020`–`021` | Separable Persona profiles stored outside core logic; default `pandit_ji_v1` (Pandit Vishnu Dwivedi Ji, `0.85×` pace, rural-friendly Hindi pronunciation rules, standard human pauses) |
| `REQ-VOICE-022`–`025` | Provider abstraction (Navana, Bolna, local/self-hosted), **180s** retry/failover window for both STT and TTS (`F-026`), provider health bypass, 6-status `VoiceStatus` vocabulary, `media-storage` error mapping + ops alert |
| `REQ-VOICE-026`–`030` | Independent STT & TTS kill switches, `120,000` TTS chars/day cap with `30%` Paid-Priority Reserve (free stops at `70%`), `1,000` STT min/day cap (`00:00 IST` reset), usage & cost logging, standalone defaults + admin-ready APIs |

---

## 3. Stack

Follows the approved system baseline (`docs/tech/00-baseline.md`):

| Layer | Technology | Decision |
| :--- | :--- | :---: |
| Runtime & Package Manager | Python `3.13.x`, `uv` workspace | `D-002` |
| Web Framework | FastAPI `>=0.168,<0.169` + Uvicorn (`port 8002`) | `D-002` |
| Validation & Settings | Pydantic `>=2.14,<2.15` + `pydantic-settings` | `D-002` |
| HTTP Client | `httpx >=0.28` (async, via `libs/shared/http_client.py`) | `D-002` |
| Database & Migrations | PostgreSQL 18 (`db_voice`), SQLAlchemy `>=2.1,<2.2` async + `asyncpg` + Alembic `>=1.20` | `D-003` |
| Ephemeral Cache / Locks | PostgreSQL-backed `KeyValueStore` / `LockStore` (`libs/shared/kv_store.py`) + `stt_dedup_leases` lease table | `D-004` |
| Auth, Envelope, Logging, Alerts | `libs/shared/` (`auth.py`, `envelope.py`, `ids.py`, `errors.py`, `logging.py`, `alerts.py`, `config_store.py`) | `D-006`, `D-007`, `D-008`, `D-009`, `D-010` |
| Quality & Tests | `pytest`, `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` | `D-010`, `D-012` |
| Audio Probing & Stitching | `ffmpeg` + `ffprobe` installed in `services/voice-speech/Dockerfile` (WhatsApp-native `audio/ogg; codecs=opus` output, pause stitching, `<=180s` STT duration probe) | `D-017` |

---

## 3a. Internal Architecture

Follows `docs/tech/01-code-architecture.md` (`D-011`, `D-012`) with strict inward dependency direction enforced by `import-linter`:

```text
services/voice-speech/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── src/voice_speech/
│   ├── main.py                              # FastAPI app factory, lifespan (seed defaults, start worker)
│   ├── bootstrap.py                         # Composition root: DB engine, UoW, clients, provider registry, use cases
│   ├── settings.py                          # pydantic-settings env config + safe local defaults
│   ├── api/                                 # CONTROLLER LAYER (HTTP validation, auth, envelope only)
│   │   ├── router.py                        # POST /v1/stt, POST /v1/tts
│   │   ├── admin_router.py                  # /v1/admin/config, /v1/admin/personas, /v1/admin/metrics
│   │   ├── health_router.py                 # /healthz, /readyz
│   │   └── schemas.py                       # Pydantic DTOs (ConfigDict(extra="ignore"))
│   ├── application/                         # CALLER / USE CASE LAYER
│   │   ├── transcribe_voice_use_case.py     # Orchestrates STT: kill switch, budget, dedup, media fetch, provider failover
│   │   ├── generate_voice_use_case.py       # Orchestrates TTS: kill switch, budget/reserve, script prep, LLM rewrite, failover, upload
│   │   ├── manage_config_use_case.py        # GET/PATCH runtime config + cache invalidation
│   │   ├── manage_personas_use_case.py      # GET/PUT persona profiles
│   │   ├── get_metrics_use_case.py          # Daily STT/TTS usage, remaining budget, cost, provider health
│   │   └── dto.py                           # Internal command & result dataclasses
│   ├── domain/                              # PURE DOMAIN LAYER (zero I/O, zero FastAPI/SQLAlchemy/httpx)
│   │   ├── entities.py                      # PersonaProfile, DailyVoiceCounter, VoiceProviderHealth, SttResult, TtsResult
│   │   ├── state_machine.py                 # ProviderHealthState transitions, VoiceStatus enum
│   │   ├── script_prep.py                   # Pure cleanup, verbalization (numbers/dates/times/money/astrology), pause segmentation
│   │   ├── meaning_guard.py                 # Pure verification: numbers, negations, uncertainty, names, question tone
│   │   ├── budget_rules.py                  # IST day key, 70%/30% Paid-Priority Reserve check, STT minute cap check
│   │   ├── transcript_rules.py              # Empty/<2-char/hallucinated-repetition detection -> Needs Clarification
│   │   └── errors.py                        # Subclasses of shared.DomainError mapped to exact VoiceStatus
│   ├── ports/                               # INTERFACES (typing.Protocol)
│   │   ├── repositories.py                  # PersonaRepo, SttCacheRepo, BudgetCounterRepo, UsageLogRepo, ProviderHealthRepo, VoiceUnitOfWork
│   │   ├── clients.py                       # MediaStorageClient, LlmClient
│   │   ├── providers.py                     # SttProvider, TtsProvider, AudioProcessor
│   │   └── clock.py                         # Clock protocol (UTC & Asia/Kolkata) for deterministic tests
│   ├── adapters/                            # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py                    # SQLAlchemy 2.1 ORM models for db_voice
│   │   │   ├── repositories.py              # Async Postgres repository implementations
│   │   │   └── uow.py                       # Async SqlAlchemyVoiceUnitOfWork
│   │   ├── clients/
│   │   │   ├── media_storage_client.py      # httpx client -> http://media-storage:8007
│   │   │   └── llm_client.py                # httpx client -> http://llm:8003 (script_rewrite ONLY)
│   │   └── providers/
│   │       ├── navana_stt.py                # Navana STT adapter
│   │       ├── navana_tts.py                # Navana TTS adapter
│   │       ├── bolna_stt.py                 # Bolna STT adapter
│   │       ├── bolna_tts.py                 # Bolna TTS adapter
│   │       ├── local_stt.py                 # Local/self-hosted STT adapter
│   │       ├── local_tts.py                 # Local/self-hosted TTS adapter
│   │       ├── audio_processor.py           # Audio duration probe + silence-padded segment concatenation
│   │       ├── fake_stt.py                  # Deterministic fake STT provider for pytest / fake mode
│   │       └── fake_tts.py                  # Deterministic fake TTS provider for pytest / fake mode
│   └── worker/                              # WORKER LAYER (background maintenance & future async voice jobs)
│       ├── runner.py                        # Async loop polling db_voice maintenance tasks
│       └── tasks.py                         # Expired stt_transcript_cache cleanup (30d TTL)
└── tests/
    ├── unit/                                # Pure domain/ (script_prep, meaning_guard, budget_rules) & use-case tests with fakes
    ├── contract/                            # OpenAPI schema & VoiceStatus envelope tests
    └── integration/                         # Real Postgres db_voice tests (budget atomic increments, STT dedup, personas)
```

### Key Port Interfaces (`ports/providers.py` & `ports/clients.py`)
- `SttProvider(Protocol)`: `provider_id: str`; `async def transcribe(self, audio_bytes: bytes, mime_type: str, language_hint: str | None, noise_filter: bool, timeout_sec: float) -> ProviderSttOutput`.
- `TtsProvider(Protocol)`: `provider_id: str`; `async def synthesize(self, text: str, language: str, persona: PersonaProfile, timeout_sec: float) -> ProviderTtsOutput` (returns raw audio bytes, `mime_type`, `duration_sec`, `estimated_cost_usd_micros`).
- `AudioProcessor(Protocol)`: `def probe_duration_sec(self, audio_bytes: bytes, mime_type: str) -> float | None`; `def concat_with_pauses(self, segments: list[tuple[bytes, float]]) -> tuple[bytes, str, float]` (stitches synthesized segments with exact silence durations into final audio bytes + mime type + total duration).
- `MediaStorageClient(Protocol)`: `get_media_info(media_id)`, `get_temp_link(media_id)`, `download_bytes(temp_url)`, `store_media(category, file_bytes, file_type, idempotency_key, ttl_seconds)`.
- `LlmClient(Protocol)`: `rewrite_script(instructions, input_text, max_output_length, custom_time_limit_sec, allow_response_caching, source_tag)` (strictly `task_type="script_rewrite"`, `execution_mode="Live"`, `max_output_length=2500`, `allow_response_caching=True`, `source_tag="voice-speech"`).

---

## 3b. Orchestration

Follows `docs/tech/02-orchestration.md` (`D-013`, `D-014`, `D-015`) and `docs/tech/contracts/flows.md`:

- **Flows Joined (Participant Only — Never Coordinates User Flows):**
  1. **Flow A — Inbound Voice Burst (`D-013`):** Invoked in parallel by `messaging-gateway` (`POST /v1/stt`) after `messaging-gateway` stores voice notes in `media-storage` and settles the burst, **before** forwarding the transcribed turn to `conversation-brain`.
  2. **Flow B — Outbound Voice Replies & Paid Readings (`D-014`):** Invoked by `conversation-brain` (`POST /v1/tts`) per self-contained reply part (`<=4,000` chars) while `conversation-brain` holds and heartbeats the user's credit hold (`60s` cadence, `15m` ceiling).
- **State Owned:** `persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config` (all in `db_voice`).
- **Time Budgets (`F-026`):**
  - `POST /v1/stt`: Total provider retry/failover window default **`180s`** (3 min, configurable), fitting well inside `messaging-gateway`'s 6-minute stuck-voice notice. Multi-voice bursts are called in parallel by `messaging-gateway`.
  - `POST /v1/tts`: Total provider retry/failover window default **`180s`** (3 min, configurable) per part, matching `conversation-brain`'s `180s` voice-fallback timeout. Any `llm` `script_rewrite` call runs *within* this `180s` deadline (bounded by remaining time budget).
- **Single-Layer Retry Ownership & Compensation (`D-014`):**
  - `voice-speech` is the **sole** retry owner for external STT and TTS vendors. Callers must **not** wrap `POST /v1/stt` or `POST /v1/tts` in long retry loops.
  - `voice-speech` does **not** retry `llm` beyond `llm`'s own backup chain, except for **semantic meaning-guard failures** (retry paragraph once, then sentence-by-sentence rewrite; if `llm` itself returns an error status, fail the TTS job cleanly with `Provider Failed / Retry Exhausted` — never degraded rule-only fallback).
  - On `Provider Failed / Retry Exhausted`, `Budget Exceeded`, or `Service Disabled`, `voice-speech` performs no user-facing compensation: `messaging-gateway` sends a rate-limited (5m) retry/type notice on STT failure, and `conversation-brain` falls back to written text for that part on TTS failure.

---

## 4. Data (`db_voice`)

Single logical PostgreSQL 18 database (`db_voice`), zero cross-DB foreign keys (`D-003`). All timestamps are UTC `TIMESTAMPTZ` (`D-008`). Migrations live in `services/voice-speech/alembic/versions/` and run automatically on container startup.

### 4.1 `persona_profiles`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `persona_id` | `VARCHAR(64)` | `PRIMARY KEY` | e.g. `pandit_ji_v1` |
| `display_name` | `VARCHAR(128)` | `NOT NULL` | e.g. `Pandit Vishnu Dwivedi Ji` |
| `is_default` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Partial unique index enforces at most 1 default |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Soft-disable without deleting |
| `tone_description` | `TEXT` | `NOT NULL` | Calm, warm, elder family-mentor tone |
| `speaking_pace` | `NUMERIC(4,2)` | `NOT NULL DEFAULT 0.85` | Check `speaking_pace BETWEEN 0.50 AND 2.00` |
| `pronunciation_dict_json` | `JSONB` | `NOT NULL DEFAULT '{}'` | e.g. `{"dharm":"dharam","karm":"karam","vivah":"biyah","samay":"samai","janm":"janam"}` |
| `pause_timings_json` | `JSONB` | `NOT NULL` | `{"paragraph_sec":1.3,"question_sec":1.0,"sentence_sec":0.8,"ellipsis_sec":0.65,"comma_sec":0.28}` |
| `language_rules_json` | `JSONB` | `NOT NULL DEFAULT '{}'` | Language preference & script rewrite hints |
| `provider_voice_map_json` | `JSONB` | `NOT NULL DEFAULT '{}'` | Per-provider voice IDs (e.g. `{"navana":"...","bolna":"..."}`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_by` | `VARCHAR(128)` | `NOT NULL DEFAULT 'system'` | Operator ID from `X-Operator-Id` |

- **Indexes:** `CREATE UNIQUE INDEX uq_persona_single_default ON persona_profiles (is_default) WHERE is_default = TRUE;`
- **Seed Data:** Startup seeds `pandit_ji_v1` (`is_default=TRUE`, `speaking_pace=0.85`, rural-friendly Hindi pronunciation rules, standard pauses) if no default exists.
- **Retention:** Permanent.

### 4.2 `stt_transcript_cache`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `audio_media_id` | `VARCHAR(64)` | `PRIMARY KEY` | Opaque `med_*` from `media-storage` (`REQ-VOICE-011`) |
| `status` | `VARCHAR(48)` | `NOT NULL` | Only `Success` or `Needs Clarification` cached |
| `transcript` | `TEXT` | `NULL` | Clean transcript (`<=3,000` chars) |
| `detected_language` | `VARCHAR(32)` | `NULL` | `hindi`, `hinglish`, `english`, etc. |
| `audio_duration_sec` | `NUMERIC(8,2)` | `NULL` | Seconds |
| `provider_id` | `VARCHAR(64)` | `NOT NULL` | Provider that produced the cached result |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | `created_at + 30 days` (aligned with `User Voice Notes` TTL) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Indexes:** `idx_stt_cache_expires_at ON stt_transcript_cache (expires_at)` (for daily worker purge).
- **Retention:** 30 days (cleaned daily by `worker/tasks.py`).

### 4.2a `stt_dedup_leases` (Postgres Lease-Table Lock for STT Deduplication)
Prevents holding a PostgreSQL connection / advisory lock open during the `180s` STT provider failover window (`D-025`):

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `audio_media_id` | `VARCHAR(64)` | `PRIMARY KEY` | Opaque `med_*` being actively transcribed |
| `holder_id` | `VARCHAR(64)` | `NOT NULL` | Request/worker UUIDv7 owning the lease |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | `now() + 200 seconds` (`> stt_retry_window_sec`) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Acquire Rule:** `INSERT INTO stt_dedup_leases ... ON CONFLICT (audio_media_id) DO UPDATE SET holder_id = EXCLUDED.holder_id, expires_at = EXCLUDED.expires_at WHERE stt_dedup_leases.expires_at <= now() RETURNING holder_id`. Waiters poll `stt_transcript_cache` + lease expiry every `500ms` (within remaining budget) without pinning a DB connection. Deleted on completion in a `finally` block.

### 4.3 `daily_voice_counters`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `ist_date` | `DATE` | `PRIMARY KEY` | Calendar date in `Asia/Kolkata` (`00:00 IST` reset, `D-008`) |
| `tts_chars_used_total` | `BIGINT` | `NOT NULL DEFAULT 0` | Check `>= 0` |
| `tts_chars_used_paid` | `BIGINT` | `NOT NULL DEFAULT 0` | Check `>= 0` |
| `tts_chars_used_free` | `BIGINT` | `NOT NULL DEFAULT 0` | Check `>= 0` |
| `stt_seconds_used` | `NUMERIC(12,2)` | `NOT NULL DEFAULT 0` | Compared against `stt_daily_cap_minutes * 60` |
| `tts_requests_count` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `stt_requests_count` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `estimated_cost_usd_micros` | `BIGINT` | `NOT NULL DEFAULT 0` | Integer micro-USD (no floats) |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Concurrency & IST Date Pinning (`D-025`):** Both STT and TTS pin `ist_date = clock.today_ist()` once at request start so IST midnight rollover never splits reservation and commit across two dates. TTS reserves `len(text)` upfront via `INSERT ... ON CONFLICT (ist_date) DO NOTHING` followed by `SELECT ... FOR UPDATE` on `daily_voice_counters` (refunding the reservation on failure and reconciling `final_delta = len(final_spoken_script) - reserved_chars` on commit).
- **Retention:** 365 days (lightweight daily aggregates; pruned daily by `worker/tasks.py`).

### 4.4 `voice_usage_logs`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `log_id` | `VARCHAR(64)` | `PRIMARY KEY` | Prefixed UUIDv7 (`vlg_*`) |
| `operation` | `VARCHAR(16)` | `NOT NULL` | `stt` or `tts` |
| `status` | `VARCHAR(48)` | `NOT NULL` | Exact `VoiceStatus` |
| `provider_id` | `VARCHAR(64)` | `NULL` | Winning or last-attempted provider |
| `priority` | `VARCHAR(16)` | `NULL` | `paid` or `free` (for TTS) |
| `language` | `VARCHAR(32)` | `NULL` | Detected or requested language |
| `persona_id` | `VARCHAR(64)` | `NULL` | For TTS |
| `chars_billed` | `INTEGER` | `NOT NULL DEFAULT 0` | TTS characters |
| `audio_duration_sec` | `NUMERIC(8,2)` | `NULL` | Seconds |
| `estimated_cost_usd_micros` | `BIGINT` | `NOT NULL DEFAULT 0` | Integer micro-USD summed across **all billable provider attempts** (using `provider_pricing_usd_micros` in `service_config`; `0` + warning alert if unpriced) |
| `latency_ms` | `INTEGER` | `NOT NULL` | End-to-end use-case latency |
| `attempts_count` | `INTEGER` | `NOT NULL DEFAULT 1` | Total provider attempts across failover |
| `from_cache` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | True on STT dedup hit |
| `trace_id` | `VARCHAR(64)` | `NOT NULL` | Propagated `X-Trace-Id` |
| `turn_id` | `VARCHAR(64)` | `NULL` | Correlation `trn_*` |
| `part_index` | `INTEGER` | `NULL` | Correlation part index |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

- **Privacy:** Stores **zero** raw transcripts, zero raw scripts, and zero user PII.
- **Indexes:** `idx_voice_usage_created_op ON voice_usage_logs (created_at DESC, operation)`, `idx_voice_usage_trace ON voice_usage_logs (trace_id)`.
- **Retention:** 90 days (configurable).

### 4.5 `voice_provider_health`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `provider_id` | `VARCHAR(64)` | `PRIMARY KEY` | e.g. `navana_stt`, `bolna_stt`, `navana_tts`, `bolna_tts`, `local_stt`, `local_tts` |
| `operation` | `VARCHAR(16)` | `NOT NULL` | `stt` or `tts` |
| `state` | `VARCHAR(32)` | `NOT NULL DEFAULT 'healthy'` | `healthy`, `unhealthy`, `manually_bypassed` |
| `consecutive_failures` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `cooldown_until` | `TIMESTAMPTZ` | `NULL` | Bypassed until timestamp when `unhealthy` |
| `last_error_code` | `VARCHAR(64)` | `NULL` | Sanitized error summary |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

### 4.6 `service_config`
Standard runtime config table (`D-009`, `libs/shared/config_store.py`): `key VARCHAR(128) PRIMARY KEY`, `value_json JSONB NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`, `updated_by VARCHAR(128) NOT NULL`. Cached in memory for `30s`, invalidated immediately on `PATCH /v1/admin/config`.

---

## 5. API

Authoritative OpenAPI 3.1 contract: [voice-speech.yaml](../contracts/api/voice-speech.yaml).

All endpoints return the uniform response envelope (`D-006`):
`{"schema_version": "1.0", "status": "<VoiceStatus>", "data": ..., "error": ..., "trace_id": "trc_..."}`.
All request/response Pydantic models use `ConfigDict(extra="ignore")` (`D-008`).

### 5.1 Endpoints Summary

| Endpoint | Auth & Roles | Purpose |
| :--- | :--- | :--- |
| `POST /v1/stt` | `X-Internal-Api-Key` + `X-Caller-Service` (`messaging-gateway`, internal callers) | Transcribe voice note by `audio_media_id` (`<=180s` retry window) |
| `POST /v1/tts` | `X-Internal-Api-Key` + `X-Caller-Service` (`conversation-brain`, internal callers) | Prepare script, synthesize voice, store in `media-storage`, return `audio_media_id` (`<=180s` retry window) |
| `GET /v1/admin/config` | `X-Admin-Api-Key` + `X-Operator-Id` | Read active runtime config (kill switches, caps, provider order, limits, languages) |
| `PATCH /v1/admin/config` | `X-Admin-Api-Key` + `X-Operator-Id` | Update runtime config keys atomically & invalidate 30s cache |
| `GET /v1/admin/personas` | `X-Admin-Api-Key` + `X-Operator-Id` | List all persona profiles |
| `PUT /v1/admin/personas` | `X-Admin-Api-Key` + `X-Operator-Id` | Upsert a persona profile (and optionally switch `is_default`) |
| `GET /v1/admin/metrics` | `X-Admin-Api-Key` + `X-Operator-Id` | Daily STT/TTS usage, remaining budgets (total & free-tier), estimated cost, provider health |
| `GET /healthz` | None | Liveness probe (`200 OK`) |
| `GET /readyz` | None | Readiness probe — verifies `db_voice` connectivity (`200 OK` / `503`) |

### 5.2 Validation Rules
- **`POST /v1/stt`:**
  - `audio_media_id`: required, non-empty string (`med_*`).
  - `language_hint`: optional; if provided, must be in configured `supported_languages` (v1 default: `["hindi", "hinglish", "english"]`).
  - File size `<= stt_max_file_bytes` (`6 * 1024 * 1024` = 6 MB).
  - Audio duration `<= stt_max_duration_sec` (`180` sec).
  - Resulting transcript length `<= stt_max_transcript_chars` (`3,000` chars).
- **`POST /v1/tts`:**
  - `text`: required, non-empty after trimming whitespace.
  - `language`: optional, default `"hinglish"`; must be in configured `supported_languages`.
  - `persona_profile_id`: optional; if provided, must exist and be `is_active=TRUE` (else `Invalid Input / Limit Exceeded`); if omitted, uses active default persona (`pandit_ji_v1`).
  - `priority`: `"paid"` or `"free"` (default `"free"`).
  - `extended_mode`: boolean (default `false`).
  - Length check: `len(text) <= tts_max_chars_standard` (`4,000`) when `extended_mode=false`, or `<= tts_max_chars_extended` (`12,000`) when `extended_mode=true`. Exceeding rejects immediately with `Invalid Input / Limit Exceeded` (never silently truncated).

### 5.3 Status Vocabulary & HTTP Status Mapping (`D-006`, `REQ-VOICE-024`)

| `VoiceStatus` (in `envelope.status`) | HTTP Status | Trigger |
| :--- | :-: | :--- |
| `Success` | `200` | Transcript or `audio_media_id` ready |
| `Needs Clarification` | `200` | STT audio silent, noisy, unintelligible, repetitive hallucination, empty, or `<2` chars |
| `Invalid Input / Limit Exceeded` | `422` (or `400`) | Missing/invalid fields, unsupported language, unknown persona, audio >6 MB or >180s, transcript >3,000 chars, script >4,000/12,000 chars, or `media-storage` returned `Not Found` / `Expired / Deleted` / `Invalid File / Limit Exceeded` |
| `Budget Exceeded` | `429` | Daily STT minutes cap reached, or daily TTS char cap reached (including free-tier reaching 70% Paid-Priority Reserve threshold) |
| `Service Disabled` | `503` | `stt_enabled=false` (for STT), `tts_enabled=false` (for TTS), or `media-storage` returned `Service Disabled` |
| `Provider Failed / Retry Exhausted` | `503` | All STT/TTS providers failed within 180s window, `llm` `script_rewrite` failed, or `media-storage` returned `Storage Unavailable` |

---

## 6. Logic

### 6.1 `TranscribeVoiceUseCase` (`POST /v1/stt`)
1. **Kill Switch Check & IST Date Pin:** Read `stt_enabled` from `RuntimeConfigStore` (30s cache) and pin `ist_date = clock.today_ist()` for this request. If `false`, log usage and return `Service Disabled`.
2. **Input Validation:** Validate `audio_media_id` non-empty and `language_hint` (if set) in `supported_languages`. On failure, return `Invalid Input / Limit Exceeded`.
3. **Deduplication Check & Lease Acquisition (`REQ-VOICE-011`, `D-025`):** Query `stt_transcript_cache` by `audio_media_id` where `expires_at > now()`.
   - On cache hit: record `voice_usage_logs` (`from_cache=TRUE`, `estimated_cost_usd_micros=0`), echo `turn_id` and `part_index`, and return cached `status`, `transcript`, `detected_language`, `audio_duration_sec` immediately (does **not** consume daily STT budget or call providers).
   - On cache miss: acquire row lease in `stt_dedup_leases` (`200s` TTL). If another request holds a live lease, poll `stt_transcript_cache` every `500ms` until cached result appears or lease expires (re-acquiring if expired). Release lease in `finally`.
4. **Daily STT Budget Pre-Check (`REQ-VOICE-028`):** Read pinned `ist_date`'s `daily_voice_counters` row. If `stt_seconds_used >= stt_daily_cap_minutes * 60`, emit `voice_budget_exceeded` ops alert, log usage, and return `Budget Exceeded`.
5. **Fetch Audio from `media-storage` (`REQ-VOICE-006`, `REQ-VOICE-025`):**
   - Call `media-storage` `POST /v1/media/{audio_media_id}/temp-link` (timeout `10s`) and read `mime_type = response.data.file_type` (fallback `application/octet-stream` if absent).
   - Map `media-storage` error statuses:
     - `Not Found` / `Expired / Deleted` → return `Invalid Input / Limit Exceeded`.
     - `Service Disabled` → emit ops alert, return `Service Disabled`.
     - `Storage Unavailable` / network failure → emit ops alert, return `Provider Failed / Retry Exhausted`.
   - Download audio bytes into local memory via `GET` on the internal temp link (timeout `30s`, max stream guard `stt_max_file_bytes + 1` bytes so oversized files are aborted early).
   - Wrap steps 6–8 in `try ... finally: audio_bytes = b""` so raw audio is retained in memory across retries (avoiding temp-link expiry) and **discarded immediately** when the job finishes.
6. **Size & Duration Limit Checks (`REQ-VOICE-009`, `D-025`):**
   - If `len(audio_bytes) == 0` → return `Needs Clarification`.
   - If `len(audio_bytes) > stt_max_file_bytes` (`6 MB`) → return `Invalid Input / Limit Exceeded`.
   - Probe duration via `AudioProcessor.probe_duration_sec(audio_bytes, mime_type)`. If `duration_sec is None` (corrupt/unprobeable audio) or `duration_sec > stt_max_duration_sec` (`180s`) → return `Invalid Input / Limit Exceeded` (`422`).
7. **Provider Failover Loop (`<= stt_retry_window_sec`, default `180s`, `F-026`):**
   - Compute `deadline = monotonic() + stt_retry_window_sec`.
   - Select ordered STT providers from `stt_provider_order`, skipping providers listed in `bypassed_providers` or currently in `manually_bypassed` / `unhealthy` (unless `cooldown_until <= now()`). If all non-manually-bypassed providers are in cooldown, fall back to attempting the ordered list rather than failing prematurely.
   - Track `total_cost_usd_micros = 0` across all billable provider attempts using `provider_pricing_usd_micros` (summing every attempt that incurred vendor billing).
   - For each attempt while `monotonic() < deadline`:
     - Call `provider.transcribe(audio_bytes, mime_type, language_hint, noise_filter=True, timeout_sec=min(30.0, remaining))`.
     - On transport/5xx/timeout/invalid-payload error: increment provider `consecutive_failures` in `voice_provider_health` (transitioning to `unhealthy` with `cooldown_until = now() + provider_cooldown_sec` at threshold `3`), rotate to next healthy provider with jittered backoff (`1s → 2s → 4s → 8s` cap).
     - On success: reset provider `consecutive_failures = 0`, `state = healthy`, break loop.
   - If deadline exhausted with no success: emit `voice_provider_retry_exhausted` ops alert, log usage (with accumulated `total_cost_usd_micros`), return `Provider Failed / Retry Exhausted`.
8. **Transcript Validation & Quality Guard (`REQ-VOICE-009`, `REQ-VOICE-010`):**
   - Normalize whitespace.
   - If empty, `< 2` characters, or flagged by `transcript_rules.py` as pure silence/noise/hallucinated single-word repetition → `outcome_status = "Needs Clarification"`, `transcript = ""`.
   - Else if `len(transcript) > stt_max_transcript_chars` (`3,000`) → log usage and return `Invalid Input / Limit Exceeded` (do not cache).
   - Else → `outcome_status = "Success"`.
9. **Atomic Persist (Single `UnitOfWork` Transaction):**
   - Upsert `stt_transcript_cache` (`ON CONFLICT (audio_media_id) DO NOTHING`) with `expires_at = now() + 30 days`.
   - Atomically increment `daily_voice_counters.stt_seconds_used` (by probed/returned `audio_duration_sec`), `stt_requests_count`, and `estimated_cost_usd_micros` (`total_cost_usd_micros`) on the pinned start `ist_date`.
   - Insert `voice_usage_logs` row.
   - Commit and return `SttEnvelope` echoing `turn_id` and `part_index`.

### 6.2 `GenerateVoiceUseCase` (`POST /v1/tts`)
1. **Kill Switch Check:** Read `tts_enabled` from `RuntimeConfigStore`. If `false`, log usage and return `Service Disabled`.
2. **Input & Persona Validation (`REQ-VOICE-019`, `REQ-VOICE-020`):**
   - Validate non-empty `text`, `language` in `supported_languages`, `priority` in `{"paid", "free"}`.
   - Enforce length cap: `4,000` (`extended_mode=false`) or `12,000` (`extended_mode=true`). Reject excess with `Invalid Input / Limit Exceeded`.
   - Load `PersonaProfile` (`persona_profile_id` or default `pandit_ji_v1`). If missing/inactive, return `Invalid Input / Limit Exceeded`.
3. **Upfront Daily TTS Budget & Paid-Priority Reserve Reservation (`REQ-VOICE-027`, `D-025`):**
   - Pin `ist_date = clock.today_ist()` and compute `reserved_chars = len(text)`.
   - Compute `free_cap = int(tts_daily_char_cap * (100 - tts_paid_reserve_pct) / 100)` (default: `70%` of `120,000` = `84,000` chars).
   - In a short `UnitOfWork` transaction (`INSERT ... ON CONFLICT (ist_date) DO NOTHING`, then `SELECT ... FOR UPDATE` on `daily_voice_counters` for `ist_date`):
     - If `priority == "free"` and `tts_chars_used_total + reserved_chars > free_cap` → emit `voice_budget_exceeded` alert, log usage, return `Budget Exceeded`.
     - If `priority == "paid"` and `tts_chars_used_total + reserved_chars > tts_daily_char_cap` → emit `voice_budget_exceeded` alert, log usage, return `Budget Exceeded`.
     - Otherwise **reserve upfront**: increment `tts_chars_used_total += reserved_chars` and `tts_chars_used_paid` (or `tts_chars_used_free`) `+= reserved_chars`, commit.
   - Wrap Steps 4–8 so that **any failure before Step 8 commit refunds `reserved_chars`** (decrementing the same pinned `ist_date` row, clamped `>= 0`) while still recording `estimated_cost_usd_micros` for any billable provider attempts that ran.
4. **Start Deadline Clock:** `deadline = monotonic() + tts_retry_window_sec` (default **`180s`**, `F-026`).
5. **Script Preparation (`REQ-VOICE-013`–`REQ-VOICE-018`, `D-025`):**
   - **Step 5a — Deterministic Non-Spoken Cleanup (`domain/script_prep.py`):**
     - Strip URLs, emojis, markdown bullets/symbols, internal system notes.
     - Convert short parenthetical remarks into natural spoken phrasing (e.g., *"yaani…"*).
   - **Step 5b — Hinglish → Spoken Devanagari Rewrite (`REQ-VOICE-015`–`REQ-VOICE-017`, `D-025`):**
     - Runs *after* non-spoken cleanup and *before* number/date verbalization so `meaning_guard` verifies exact digits/numbers before they are expanded into words.
     - Triggered when `language == "hinglish"` (or Hindi text containing Romanized Hindi segments).
     - Split cleaned text into `<= 1,200`-character paragraph chunks and rewrite concurrently with `asyncio.Semaphore(3)` (preserving paragraph order).
     - Each chunk calls `llm` `POST /v1/generate` with `task_type="script_rewrite"`, `execution_mode="Live"`, `expected_output_format="plain_text"`, `max_output_length=2500`, `allow_response_caching=True`, `source_tag="voice-speech"`, `custom_time_limit_sec=min(45, remaining_budget)` (HTTP client timeout `min(50, remaining_budget)`).
     - **Quality-First LLM Failure Rule (`REQ-VOICE-017`):** If `llm` returns any non-`Success` status (`Refused / Blocked by Provider`, `Invalid Input / Limit Exceeded`, `Budget Exceeded`, `Service Disabled`, `Formatting Error`, `All Providers Failed`) or times out, refund `reserved_chars`, emit `voice_script_rewrite_failed` ops alert, log usage, and **fail cleanly with `Provider Failed / Retry Exhausted`** (never fall back to degraded rule-only rewrite).
     - **Meaning-Preservation Verification (`domain/meaning_guard.py`, `REQ-VOICE-016`):** Verify each rewritten chunk preserves (1) exact numbers, (2) negations (*not/never/nahi/mat*), (3) uncertainty markers (*maybe/approx/lagbhag/shayad*), (4) any caller-supplied `protected_terms` (customer names/proper nouns passed in `POST /v1/tts`), and (5) question tone (`?`).
     - If verification fails: retry that chunk once with explicit mismatch feedback; if still failing, split chunk into individual sentences and rewrite + verify sentence-by-sentence; if any sentence still fails meaning verification, refund `reserved_chars` and fail cleanly with `Provider Failed / Retry Exhausted`.
   - **Step 5c — Verbalization & Pronunciation Rules (`domain/script_prep.py`):**
     - Verbalize numbers, years, dates/months, clock times (with morning/afternoon/evening/night phrasing), currency (`₹`/Rs), percentages, ordinals (`1st`, `2nd`, `5th house`), acronyms, and common astrology terms.
     - Apply `persona.pronunciation_dict_json` (e.g. *dharm → dharam*, *karm → karam*, *vivah → biyah*, *samay → samai*, *janm → janam*).
   - **Step 5d — Natural Pause Segmentation (`REQ-VOICE-018`):**
     - Split `final_spoken_script` into ordered `(segment_text, trailing_pause_sec)` tuples using `persona.pause_timings_json`: paragraph break `1.3s`, `?` `1.0s`, sentence end (`.` / `।` / `!`) `0.8s`, ellipsis `...` `0.65s`, long-clause comma `0.28s`.
6. **Provider Failover Loop (`<= remaining deadline`, `D-017`, `D-025`):**
   - Iterate healthy ordered TTS providers from `tts_provider_order` (skipping `bypassed_providers` and `manually_bypassed`/`unhealthy` providers per `voice_provider_health`).
   - Synthesize each segment with a **`30s` per-segment timeout** (`min(30.0, remaining_deadline)`), summing `estimated_cost_usd_micros` across **all billable attempts** (via `provider_pricing_usd_micros`).
   - Stitch segments via `AudioProcessor.concat_with_pauses` (or transcode native SSML output via `ffmpeg`) so the **final TTS audio is always transcoded to WhatsApp-native `audio/ogg; codecs=opus` (mono, 16 kHz / 24 kbps)** even when a provider supports native SSML (`D-017`).
   - On provider error/timeout/empty audio: update `voice_provider_health` (`consecutive_failures`), rotate to next healthy provider with jittered backoff until `deadline`.
   - If deadline exhausted: refund `reserved_chars`, emit `voice_provider_retry_exhausted` ops alert, log usage (with accumulated billable cost), return `Provider Failed / Retry Exhausted`.
7. **Upload Audio to `media-storage` (`REQ-VOICE-007`, `REQ-VOICE-025`, `D-025`):**
   - Mint one `upload_idempotency_key = f"tts-upload:{uuidv7()}"` per TTS job and reuse it on the 1 transient upload retry so duplicate blobs are never orphaned.
   - Wrap upload in `try ... finally: final_audio_bytes = b""` so local memory buffer is discarded immediately afterward.
   - Call `media-storage` `POST /v1/media` (multipart direct upload, `category="generated_voice_replies"`, `file_type="audio/ogg; codecs=opus"`, `X-Idempotency-Key: upload_idempotency_key`, default 30d TTL).
   - Map `media-storage` failures (refunding `reserved_chars`):
     - `Invalid File / Limit Exceeded` → return `Invalid Input / Limit Exceeded`.
     - `Service Disabled` → emit ops alert, return `Service Disabled`.
     - `Storage Unavailable` / network error → emit ops alert, return `Provider Failed / Retry Exhausted`.
8. **Atomic Usage & Budget Reconciliation Commit (Single `UnitOfWork` Transaction):**
   - Lock pinned start `ist_date`'s `daily_voice_counters` row (`SELECT ... FOR UPDATE`), reconcile `delta = len(final_spoken_script) - reserved_chars` onto `tts_chars_used_total` and `tts_chars_used_paid`/`tts_chars_used_free`, increment `tts_requests_count += 1`, and add accumulated `estimated_cost_usd_micros`.
   - Insert `voice_usage_logs` row (`chars_billed = len(final_spoken_script)`).
   - Commit and return `TtsEnvelope` (`audio_media_id`, `audio_duration_sec`, `final_spoken_script` if `include_final_script=true`, echoing `turn_id` and `part_index`).

### 6.3 Idempotency
- **`POST /v1/stt`:** Naturally idempotent via `stt_transcript_cache` keyed by `audio_media_id` (`REQ-VOICE-011`). Concurrent duplicate requests for the same `audio_media_id` serialize via the Postgres `stt_dedup_leases` lease table (`200s` TTL, `500ms` waiter poll) so only one provider call runs and waiters read the cached result without pinning DB connections (`D-025`).
- **`POST /v1/tts`:** Non-cached by default (fresh synthesis per request); callers propagate `X-Idempotency-Key` / `turn_id` + `part_index` for tracing, and `voice-speech` mints `tts-upload:<uuidv7>` per job reused on retry when uploading to `media-storage`.
- **Admin Config / Persona Mutations:** Idempotent `PATCH` / `PUT` inside a single `UnitOfWork` transaction.

---

## 7. State Machines

### 7.1 `VoiceProviderHealth.state` (`domain/state_machine.py`)

```mermaid
stateDiagram-v2
    [*] --> healthy
    healthy --> healthy : attempt succeeds (consecutive_failures = 0)
    healthy --> unhealthy : consecutive_failures >= 3 (set cooldown_until = now + 60s)
    unhealthy --> healthy : cooldown_until elapsed AND probe attempt succeeds
    unhealthy --> unhealthy : cooldown_until elapsed AND probe attempt fails (reset cooldown_until)
    healthy --> manually_bypassed : PATCH /v1/admin/config bypass=true
    unhealthy --> manually_bypassed : PATCH /v1/admin/config bypass=true
    manually_bypassed --> healthy : PATCH /v1/admin/config bypass=false
```

### 7.2 Hinglish `Script Rewrite` Verification Loop

```mermaid
stateDiagram-v2
    [*] --> paragraph_rewrite
    paragraph_rewrite --> verified : meaning_guard passes
    paragraph_rewrite --> paragraph_retry : meaning_guard fails (1st time)
    paragraph_rewrite --> failed_clean : llm error / timeout
    paragraph_retry --> verified : meaning_guard passes
    paragraph_retry --> sentence_split_rewrite : meaning_guard fails (2nd time)
    paragraph_retry --> failed_clean : llm error / timeout
    sentence_split_rewrite --> verified : all sentences pass meaning_guard
    sentence_split_rewrite --> failed_clean : any sentence fails or llm error
    verified --> [*]
    failed_clean --> [*] : return Provider Failed / Retry Exhausted
```

---

## 8. Events Published and Consumed

- **Consumed Events (v1):** None. All inbound invocations are synchronous REST (`POST /v1/stt`, `POST /v1/tts`, `/v1/admin/...`).
- **Published Events (v1):** Emits operational alerts via `libs/shared/alerts.py` (`ops.alert.emitted` — `StdoutJsonAlertSink` always enabled + optional `WebhookAlertSink` when `ALERT_WEBHOOK_URL` is set, `D-009`):
  - `voice_provider_retry_exhausted` (`severity: "error"`) — all STT or TTS providers failed across the 180s window.
  - `voice_script_rewrite_failed` (`severity: "warning"`) — `llm` `script_rewrite` failed or meaning verification exhausted.
  - `voice_budget_exceeded` (`severity: "warning"`) — daily STT minutes cap or TTS char cap (70% free reserve or 100% total) reached.
  - `media_storage_unavailable` (`severity: "error"`) — `media-storage` returned `Storage Unavailable` or `Service Disabled`.
- **Duplicate / Failure Handling:** Alert emission is best-effort for webhook delivery and synchronous to `stdout`; alert sink failures never fail an otherwise successful STT/TTS response.
- **Future Async Readiness (`REQ-VOICE-003`):** Both endpoints accept and echo `turn_id` and `part_index`, and all business logic lives in `application/` use cases so a future `worker/` can publish `voice.ready` / `voice.failed` signals with zero domain rewrite.

---

## 9. Dependencies, Timeouts, Retries & Fallbacks

| Dependency | Direction | Timeout | Retry Policy | Fallback When Down |
| :--- | :--- | :-: | :--- | :--- |
| `media-storage` (`http://media-storage:8007`) | Outbound (`POST /v1/media/{id}/temp-link`, `GET` temp URL, `POST /v1/media`) | `10s` (temp-link), `30s` (download/upload) | 1 immediate retry on transient network/5xx only | Map `Not Found`/`Expired` → `Invalid Input / Limit Exceeded`; `Service Disabled` → `Service Disabled` + ops alert; `Storage Unavailable`/timeout → `Provider Failed / Retry Exhausted` + ops alert |
| `llm` (`http://llm:8003`, `task_type="script_rewrite"` ONLY) | Outbound (`POST /v1/generate`) | `min(50s, remaining TTS budget)` (above `llm`'s `45s` interactive ceiling) | No vendor-level retry (`llm` owns its backup chain); semantic retry only on meaning-guard mismatch (1 paragraph retry + sentence split) | **Quality-first clean fail:** emit ops alert & return `Provider Failed / Retry Exhausted` (never degraded rule-only rewrite) so `conversation-brain` sends written text |
| External STT Providers (Navana / Bolna / Local) | Outbound | `30s` per attempt | Failover across ordered healthy providers up to **`180s`** (`stt_retry_window_sec`, `F-026`) with jittered backoff (`1s→2s→4s→8s`) & circuit-breaker cooldown (`3` failures → `60s`) | Emit ops alert & return `Provider Failed / Retry Exhausted` (`messaging-gateway` sends rate-limited 5m retry/type notice) |
| External TTS Providers (Navana / Bolna / Local) | Outbound | `30s` per segment | Failover across ordered healthy providers up to **`180s`** (`tts_retry_window_sec`, `F-026`) with jittered backoff & circuit-breaker cooldown (`3` failures → `60s`) | Emit ops alert & return `Provider Failed / Retry Exhausted` (`conversation-brain` falls back to written text for that part) |
| PostgreSQL (`db_voice`) | Local DB | `5s` query timeout | Pool reconnect via `asyncpg` | `/readyz` returns `503`; requests fail fast with `500` sanitized error |

---

## 10. Security and Privacy

- **Authentication (`D-007`):**
  - `/v1/stt`, `/v1/tts`: protected by shared `verify_internal_api_key` (`X-Internal-Api-Key` + `X-Caller-Service`).
  - `/v1/admin/...`: protected by shared `verify_admin_api_key` (`X-Admin-Api-Key` + mandatory `X-Operator-Id` recorded in `updated_by` and audit logs).
  - `/healthz`, `/readyz`: unauthenticated on internal Docker network.
- **Audio & Link Hygiene (`REQ-VOICE-006`, `REQ-VOICE-007`, `F-023`):**
  - Raw audio bytes are never written to local disk, never returned to callers, and always cleared from memory in `finally` blocks immediately after STT/TTS finishes.
  - Internal temporary download links from `media-storage` are never logged (URL/token redacted in `structlog`) and never returned in API responses.
- **PII Hygiene:**
  - `voice_usage_logs` and `stdout` structured logs never record raw user transcripts or full spoken scripts (metadata, lengths, durations, statuses, and `trace_id`/`turn_id` only).
  - `stt_transcript_cache` is purged automatically after 30 days (matching `User Voice Notes` TTL in `media-storage`).
- **Secrets:** Vendor API keys (`NAVANA_API_KEY`, `BOLNA_API_KEY`, etc.) are loaded strictly from environment variables (`.env`, gitignored) and never exposed in `/v1/admin/config` or error responses.

---

## 11. Performance Targets, Caching & Observability

- **Scale & Latency Targets (v1 Soft Launch — ~10 users / 2–3 concurrent chats):**
  - `POST /v1/stt` (cache hit): `< 50 ms` p95.
  - `POST /v1/stt` (cache miss, healthy primary): `< 5 s` p95 for typical 10–30s voice notes; hard ceiling `180s`.
  - `POST /v1/tts` (healthy primary, standard <=4,000 chars): `< 15 s` p95 (including `script_rewrite` when Hinglish); hard ceiling `180s` per part.
- **Caching:**
  - **STT Dedup Cache:** `stt_transcript_cache` in `db_voice`, keyed by `audio_media_id`, 30-day TTL (`REQ-VOICE-011`).
  - **Runtime Config & Default Persona Cache:** 30-second in-memory TTL, invalidated immediately on `PATCH /v1/admin/config` or `PUT /v1/admin/personas` (`D-009`).
- **Observability (`D-010`):**
  - `structlog` JSON logs to `stdout` on every request with `service="voice-speech"`, `trace_id`, `turn_id`, `part_index`, `operation`, `provider_id`, `status`, `from_cache`, `latency_ms`, `attempts_count`.
  - `GET /v1/admin/metrics` returns today's (`Asia/Kolkata`) STT minutes used/remaining, TTS chars used (paid/free/total), TTS free-tier reserve remaining, TTS total remaining, total estimated cost (`usd_micros`), STT cache hit rate, error counts by `VoiceStatus`, and per-provider health state.

---

## 12. Configuration and Environment Variables

### 12.1 Environment Variables (`.env`)
| Variable | Required | Default (Local Docker) | Description |
| :--- | :-: | :--- | :--- |
| `SERVICE_NAME` | No | `voice-speech` | Structured log service name |
| `PORT` | No | `8002` | HTTP listen port |
| `DATABASE_URL` | Yes | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_voice` | Logical DB connection |
| `INTERNAL_API_KEY` | Yes | — | Shared key for `/v1/stt`, `/v1/tts` and outbound internal calls |
| `ADMIN_API_KEY` | Yes | — | Key for `/v1/admin/...` |
| `MEDIA_STORAGE_BASE_URL` | No | `http://media-storage:8007` | Internal `media-storage` URL |
| `LLM_BASE_URL` | No | `http://llm:8003` | Internal `llm` URL |
| `ALERT_WEBHOOK_URL` | No | `""` (disabled) | Optional webhook alert sink (`D-009`) |
| `NAVANA_MODE` | No | `real` (`fake` in pytest) | `real` or `fake` (`D-009`) |
| `NAVANA_BASE_URL` | If `real` | `https://api.navana.ai` | Navana STT/TTS base URL (`D-016`) |
| `NAVANA_API_KEY` | If `real` | `""` | Navana vendor credential |
| `BOLNA_MODE` | No | `real` (`fake` in pytest) | `real` or `fake` (`D-009`) |
| `BOLNA_BASE_URL` | If `real` | `https://api.bolna.ai` | Bolna STT/TTS base URL (`D-016`) |
| `BOLNA_API_KEY` | If `real` | `""` | Bolna vendor credential |
| `LOCAL_VOICE_MODE` | No | `fake` | `real` or `fake` for local/self-hosted adapter |
| `LOCAL_VOICE_BASE_URL` | If `real` | `""` | Self-hosted STT/TTS server URL |

### 12.2 Runtime Configuration Keys (`service_config` in `db_voice`)
| Key | v1 Safe Default | Requirement |
| :--- | :--- | :--- |
| `stt_enabled` | `true` | `REQ-VOICE-026` |
| `tts_enabled` | `true` | `REQ-VOICE-026` |
| `stt_retry_window_sec` | `180` (3 min, `F-026`) | `REQ-VOICE-023` |
| `tts_retry_window_sec` | `180` (3 min/part, `F-026`) | `REQ-VOICE-023` |
| `provider_failure_threshold` | `3` | `REQ-VOICE-022` |
| `provider_cooldown_sec` | `60` | `REQ-VOICE-022` |
| `stt_provider_order` | `["navana_stt", "bolna_stt"]` (`local_stt` optional; extensible `ProviderRegistry` per `D-016`) | `REQ-VOICE-022` |
| `tts_provider_order` | `["navana_tts", "bolna_tts"]` (`local_tts` optional; extensible `ProviderRegistry` per `D-016`) | `REQ-VOICE-022` |
| `supported_languages` | `["hindi", "hinglish", "english"]` | `REQ-VOICE-008` |
| `stt_max_file_bytes` | `6291456` (6 MB) | `REQ-VOICE-009` |
| `stt_max_duration_sec` | `180` (3 min) | `REQ-VOICE-009` |
| `stt_max_transcript_chars` | `3000` | `REQ-VOICE-009` |
| `tts_max_chars_standard` | `4000` | `REQ-VOICE-019` |
| `tts_max_chars_extended` | `12000` | `REQ-VOICE-019` |
| `tts_daily_char_cap` | `120000` | `REQ-VOICE-027` |
| `tts_paid_reserve_pct` | `30` (free stops at 70% = `84,000`) | `REQ-VOICE-027` |
| `stt_daily_cap_minutes` | `1000` | `REQ-VOICE-028` |
| `bypassed_providers` | `[]` (list of provider IDs manually bypassed) | `REQ-VOICE-022` |
| `provider_models_json` | `{"navana_stt":"bodhi-v2","bolna_stt":"bolna-stt-v1","navana_tts":"navana-tts-v1","bolna_tts":"bolna-tts-v1"}` | `D-016` |
| `provider_pricing_usd_micros` | `{"navana_stt_per_min":10000,"bolna_stt_per_min":12000,"navana_tts_per_1k_chars":15000,"bolna_tts_per_1k_chars":18000,"local_stt_per_min":0,"local_tts_per_1k_chars":0}` | `REQ-VOICE-029`, `D-025` |

---

## 13. Acceptance Tests (Given / When / Then)

1. **`REQ-VOICE-001`, `REQ-VOICE-003`, `REQ-VOICE-004`, `REQ-VOICE-006` (STT Happy Path & Media ID Only):**
   - **Given** `med_019a` is a valid 8-second Hinglish voice note in `media-storage` and `stt_enabled=true`,
   - **When** `messaging-gateway` calls `POST /v1/stt` with `{"audio_media_id": "med_019a", "turn_id": "trn_01", "part_index": 0}`,
   - **Then** `voice-speech` fetches via internal temp link, discards bytes after transcription, returns HTTP `200`, `status="Success"`, clean `transcript`, `detected_language="hinglish"`, `from_cache=false`, and echoes `turn_id="trn_01"`, `part_index=0`.
2. **`REQ-VOICE-002`, `REQ-VOICE-005`, `REQ-VOICE-007` (TTS Happy Path & Media ID Only):**
   - **Given** a valid Hindi/Hinglish script (`<=4,000` chars) and `tts_enabled=true`,
   - **When** `conversation-brain` calls `POST /v1/tts` with `priority="paid"`, `include_final_script=true`, `turn_id="trn_02"`, `part_index=1`,
   - **Then** `voice-speech` prepares the script, synthesizes audio, uploads it to `media-storage` (`generated_voice_replies`), discards the local buffer, and returns HTTP `200`, `status="Success"`, `audio_media_id="med_..."`, `audio_duration_sec > 0`, `final_spoken_script`, and echoed correlation IDs.
3. **`REQ-VOICE-008` (Unsupported Language Rejection & Extensibility):**
   - **Given** `supported_languages=["hindi", "hinglish", "english"]`,
   - **When** a caller requests `language="french"`,
   - **Then** `voice-speech` returns HTTP `422` with `status="Invalid Input / Limit Exceeded"`. When `"marathi"` is added via `PATCH /v1/admin/config`, a request with `language="marathi"` is accepted without code changes.
4. **`REQ-VOICE-009` (STT Size, Duration & Transcript Limits):**
   - **Given** an audio file of `7 MB` (or duration `185s`, or provider transcript `3,050` chars),
   - **When** `POST /v1/stt` is called,
   - **Then** `voice-speech` rejects cleanly with HTTP `422`, `status="Invalid Input / Limit Exceeded"`, and never silently truncates.
5. **`REQ-VOICE-010`, `REQ-VOICE-012` (Unclear / Silent / Short Audio):**
   - **Given** a silent or noisy audio file returning `""` or `"a"` (`<2` chars) with provider noise filtering enabled,
   - **When** `POST /v1/stt` is called,
   - **Then** `voice-speech` returns HTTP `200`, `status="Needs Clarification"`, without hallucinating words.
6. **`REQ-VOICE-011` (STT Deduplication by `Media ID`):**
   - **Given** `med_019a` was already transcribed successfully,
   - **When** `POST /v1/stt` is called a second time with `audio_media_id="med_019a"`,
   - **Then** `voice-speech` returns the cached transcript with `from_cache=true`, makes **zero** external STT provider calls, and adds `0` to `daily_voice_counters.stt_seconds_used`.
7. **`REQ-VOICE-013`, `REQ-VOICE-014`, `REQ-VOICE-018` (Script Cleanup, Verbalization & Pauses):**
   - **Given** input text containing a URL, emojis, `"₹99"`, `"5th house"`, `"15/08/1995 07:30 AM"`, and paragraph/question breaks,
   - **When** `domain/script_prep.py` prepares the script under `pandit_ji_v1`,
   - **Then** URLs/emojis are stripped, numbers/money/dates/times/ordinals are verbalized naturally, pronunciation rules (`vivah → biyah`, `samay → samai`) are applied, and pause segments (`1.3s`, `1.0s`, `0.8s`, `0.65s`, `0.28s`) are emitted.
8. **`REQ-VOICE-015`, `REQ-VOICE-016` (Hinglish `Script Rewrite` & Meaning Preservation):**
   - **Given** Hinglish text `"Aapki shaadi 2027 mein nahi hogi, lagbhag 2028 mein ho sakti hai, kya aap samjhe Ramesh ji?"` with `protected_terms=["Ramesh"]`,
   - **When** `llm` `script_rewrite` drops `"nahi"` on attempt 1 (running before number verbalization),
   - **Then** `meaning_guard` detects the missing negation, retries the paragraph (or splits into sentences), and only succeeds once exact numbers (`2027`, `2028`), negation, uncertainty (`lagbhag`), protected name (`Ramesh`), and question tone are all preserved.
9. **`REQ-VOICE-017` (Quality-First Clean Fail on `llm` Failure):**
   - **Given** `llm` returns `All Providers Failed` (or `Budget Exceeded`) for `task_type="script_rewrite"`,
   - **When** `POST /v1/tts` runs for Hinglish text,
   - **Then** `voice-speech` does **not** fall back to a rule-only rewrite; it emits an ops alert and returns HTTP `503` with `status="Provider Failed / Retry Exhausted"`.
10. **`REQ-VOICE-019` (TTS Standard vs. Extended Length Limits):**
    - **Given** a `4,500`-character script,
    - **When** `POST /v1/tts` is called with `extended_mode=false`, it returns HTTP `422` (`Invalid Input / Limit Exceeded`); when called with `extended_mode=true`, it succeeds; a `12,001`-character script with `extended_mode=true` returns HTTP `422` (`Invalid Input / Limit Exceeded`).
11. **`REQ-VOICE-020`, `REQ-VOICE-021` (Separable Persona Profiles):**
    - **Given** default persona `pandit_ji_v1` (`0.85×` pace),
    - **When** an operator updates the pace to `0.90×` or registers `pandit_ji_v2` via `PUT /v1/admin/personas`,
    - **Then** subsequent `POST /v1/tts` calls apply the updated persona without changing any calling service or core code.
12. **`REQ-VOICE-022`, `REQ-VOICE-023`, `REQ-VOICE-024` (Provider Failover, Health Bypass & 180s Retry Window):**
    - **Given** primary provider fails 3 consecutive times,
    - **When** a request arrives during the failover window (`180s`),
    - **Then** primary is marked `unhealthy` (`60s` cooldown), traffic routes immediately to the healthy backup provider and returns `Success`; if all providers fail for the full `180s` window, `voice-speech` emits an ops alert and returns HTTP `503` (`Provider Failed / Retry Exhausted`).
13. **`REQ-VOICE-025` (`media-storage` Error Mapping):**
    - **Given** `media-storage` returns `Not Found` (or `Expired / Deleted`) on STT fetch,
    - **When** `POST /v1/stt` is called,
    - **Then** `voice-speech` returns HTTP `422` (`Invalid Input / Limit Exceeded`).
    - **Given** `media-storage` returns `Storage Unavailable` on TTS upload,
    - **When** `POST /v1/tts` is called,
    - **Then** `voice-speech` emits an ops alert and returns HTTP `503` (`Provider Failed / Retry Exhausted`).
14. **`REQ-VOICE-026` (Independent Kill Switches):**
    - **Given** `tts_enabled=false` and `stt_enabled=true` via `PATCH /v1/admin/config`,
    - **When** `POST /v1/tts` and `POST /v1/stt` are called,
    - **Then** `POST /v1/tts` returns HTTP `503` (`Service Disabled`) immediately, while `POST /v1/stt` continues to return `Success`.
15. **`REQ-VOICE-027`, `REQ-VOICE-028`, `REQ-VOICE-029`, `REQ-VOICE-030` (Daily Budgets, 30% Paid-Priority Reserve, STT Cap & Metrics):**
    - **Given** `tts_daily_char_cap=120000`, `tts_paid_reserve_pct=30`, and today's `Asia/Kolkata` usage is `83,500` chars,
    - **When** a `priority="free"` TTS request of `1,000` chars arrives,
    - **Then** it is rejected immediately with HTTP `429` (`Budget Exceeded`);
    - **When** a `priority="paid"` TTS request of `1,000` chars arrives,
    - **Then** it reserves upfront, succeeds (`Success`), reconciles to `len(final_spoken_script)` on `tts_chars_used_paid`, and `GET /v1/admin/metrics` reflects updated totals, remaining reserve, and cost.
    - **Given** `stt_daily_cap_minutes=1000` and `stt_seconds_used=60000`,
    - **When** a new uncached `POST /v1/stt` request arrives,
    - **Then** it is rejected immediately with HTTP `429` (`Budget Exceeded`) without calling external STT providers.

---

## 14. Open Questions

None — all decisions (`D-001`–`D-017`, `D-025`) and contracts (`voice-speech.yaml`) are approved and complete.
