# LLM Service (`llm`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

### Purpose
The **`llm`** microservice (`http://llm:8003`, logical DB `db_llm`) is the single centralized, provider-agnostic gateway for **every AI language model call** across ShubhManglam (`conversation-brain`, `voice-speech`, and `tools/eval-cli`). It:
- Routes requests strictly by **task type** (11 v1 task types) and **execution mode** (`Live` vs. `Offline`) across **5 external API providers** (**Anthropic**, **OpenAI**, **Google Gemini**, **Groq**, **Cerebras**).
- Enforces the **Zero-Leak Rule**: no calling service ever holds provider API keys, names a vendor or model, or parses vendor-specific errors.
- Provides ordered primary → backup failover, a Postgres-backed per-provider circuit breaker (`3` consecutive failures → `60s` cooldown), structured JSON output cleanup & targeted single retries, provider-level prompt reuse, optional 24-hour response caching, Fernet-encrypted API key storage, daily/monthly spend and call budgets (75%/90% alerts + hard stops), 3-level kill switches, and strictly PII-safe long-term usage/cost logging.
- Operates standalone in v1 with safe seeded defaults, a pluggable `AlertSink`, and `/v1/admin/...` management APIs (`F-001`, `D-009`).

### Explicitly Out of Scope (v1)
- Built-in / platform-bundled AI models (strictly external provider APIs only).
- Grok (xAI) or other providers beyond the 5 v1 providers (adapter interface remains extensible).
- Streaming responses, tool/function calling, multimodal/image/audio/document inputs, embeddings/semantic search, and live real-time voice-to-voice AI.
- Admin-only single-model / skip-backup testing overrides (deferred post-v1).
- Speech-to-Text, Text-to-Speech, and pronunciation/meaning checks (owned by `voice-speech`).
- Persona prompts, astrology rules, banned-claim checks, crisis/self-harm detection, user-facing fallback wording, and multi-attempt quality-driven retry loops (owned by calling services).
- Scheduling/batch triggers (owned by callers / `tools/eval-cli`).

---

## 2. Requirements Covered

Covers **`REQ-LLM-001` through `REQ-LLM-026`** (from `docs/tech/inventory.md` §3.3 and `prds/03-llm-service.md`):

| Requirement ID | Summary |
| :--- | :--- |
| `REQ-LLM-001` | Single provider-agnostic sync REST generation API (`POST /v1/generate`) |
| `REQ-LLM-002` | Strict internal Controller / Caller / Worker layering (`D-011`) |
| `REQ-LLM-003` | Zero-Leak Rule (no vendor names, model IDs, or API keys in callers; sanitized errors) |
| `REQ-LLM-004` | Uniform request/response envelope with 7-status `LlmStatus` vocabulary |
| `REQ-LLM-005` | 5 external API providers only (Anthropic, OpenAI, Google Gemini, Groq, Cerebras); zero platform AI |
| `REQ-LLM-006` | 11 active v1 task types (plus config-extensible post-v1 types) |
| `REQ-LLM-007` | Independent `Live` and `Offline` ordered backup chains per task type |
| `REQ-LLM-008` | Per-task defaults (timeout, max output length, variability, max input size, thinking effort) & CLI `Offline` support |
| `REQ-LLM-009` | Non-streaming, text-only v1 generation |
| `REQ-LLM-010` | Structured JSON output validation & automatic wrapper cleanup |
| `REQ-LLM-011` | Targeted single retries: retry once without unsupported structured/thinking option; retry once with increased output cap on empty response |
| `REQ-LLM-012` | Thinking / reasoning effort control (off or low by default where supported) |
| `REQ-LLM-013` | Provider-level prompt reuse (e.g., Anthropic prompt caching for repeated `instructions`) |
| `REQ-LLM-014` | Mandatory ordered fallback chain (`Primary → Backup 1 → Backup 2 → …`) on timeout, outage, rate limit, or unusable response |
| `REQ-LLM-015` | Per-provider circuit breaker (`3` consecutive failures → `60s` cooldown, configurable) |
| `REQ-LLM-016` | Task-appropriate timeouts (~12–25s interactive, ~45–80s readings) and loop/retry guards |
| `REQ-LLM-017` | Exhaustion returns `All Providers Failed` without inventing replies or messaging users |
| `REQ-LLM-018` | Daily & monthly spend and call-count budgets (global, per mode, per `source_tag`) |
| `REQ-LLM-019` | Configurable warning alerts (`75%`, `90%`) via pluggable `AlertSink` |
| `REQ-LLM-020` | Hard stop returning `Budget Exceeded` immediately when any applicable budget cap is reached |
| `REQ-LLM-021` | Optional per-task response caching with configurable TTL (default `24h`) |
| `REQ-LLM-022` | Complete PII-safe usage & cost tracking (zero raw prompt or output text in long-term logs, `F-023`) |
| `REQ-LLM-023` | Upfront input validation (reject empty, malformed, unknown task, or oversized inputs with `Invalid Input / Limit Exceeded`) |
| `REQ-LLM-024` | Transparent `Refused / Blocked by Provider` reporting without blind retries |
| `REQ-LLM-025` | Centralized Fernet-encrypted API key storage & hot rotation (`D-007`) |
| `REQ-LLM-026` | Standalone safe defaults + admin-ready config APIs & 3-level kill switches (global, offline mode, per-task) |

---

## 3. Stack

Follows `docs/tech/00-baseline.md` with **zero unapproved exceptions**:
- **Runtime & Web:** Python `3.13.x`, `uv` workspace, FastAPI `>= 0.168, < 0.169`, Uvicorn, Pydantic `>= 2.14, < 2.15`, `pydantic-settings` (`D-002`).
- **HTTP Client (Providers):** `httpx >= 0.28` async (`D-002`) with per-provider connection pools; direct REST calls to provider APIs behind `ports/providers.py`.
- **Database & Migrations:** PostgreSQL 18 (`postgres:18-alpine`), logical database `db_llm`, SQLAlchemy `>= 2.1, < 2.2` async + `asyncpg` + Alembic `>= 1.20` (`D-003`).
- **Cache & Circuit Breaker Store (v1):** PostgreSQL-backed `KeyValueStore` from `libs/shared/kv_store.py` (`D-004`, **no Redis container in v1**). Swapping to Redis later is a 1-file adapter replacement.
- **Encryption:** `cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256) using `LLM_KEY_ENCRYPTION_KEY` (`D-007`).
- **Observability & Quality:** `structlog` JSON logs, `AlertSink` (`StdoutJsonAlertSink` + optional `WebhookAlertSink`), `pytest`, `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` (`D-009`, `D-010`, `D-012`).

---

## 3a. Internal Architecture

Follows `docs/tech/01-code-architecture.md` (`D-011`, `D-012`) with strict inward dependency direction enforced by `import-linter`:

```text
services/llm/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
├── src/llm_service/
│   ├── main.py                         # FastAPI app factory, lifespan (seed defaults, start cleanup worker)
│   ├── bootstrap.py                    # Composition root: wires DB, KeyValueStore, Fernet, provider adapters, use cases
│   ├── settings.py                     # pydantic-settings env config + safe defaults
│   ├── api/                            # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py                   # POST /v1/generate
│   │   ├── admin_router.py             # GET/PATCH /v1/admin/config, PUT /v1/admin/provider-keys, GET /v1/admin/metrics
│   │   ├── health_router.py            # GET /healthz, GET /readyz
│   │   └── schemas.py                  # Pydantic v2 DTOs (ConfigDict(extra="ignore"))
│   ├── application/                    # CALLER / USE CASE LAYER
│   │   ├── generate_use_case.py        # End-to-end generation orchestration (validate → kill switch → budget → cache → failover → log)
│   │   ├── admin_config_use_case.py    # Read/update task profiles, budgets, circuit settings, kill switches
│   │   ├── manage_keys_use_case.py     # Encrypt, upsert, rotate, disable provider API keys
│   │   ├── metrics_use_case.py         # PII-safe aggregate metrics & provider health query
│   │   ├── cache_cleanup_use_case.py   # Prune expired Postgres KeyValueStore rows
│   │   └── dto.py                      # Internal frozen dataclasses
│   ├── domain/                         # PURE DOMAIN LAYER (zero I/O, zero FastAPI/SQLAlchemy/httpx)
│   │   ├── entities.py                 # TaskType, ExecutionMode, ProviderName, TaskProfile, BudgetPolicy, ProviderAttempt
│   │   ├── state_machine.py            # CircuitBreakerState (CLOSED/OPEN/HALF_OPEN) & pure transitions
│   │   ├── rules.py                    # Input validation, cache key hashing, JSON fence cleanup & schema validation, cost calc, budget threshold evaluation
│   │   └── errors.py                   # Subclasses of shared.DomainError mapped to the 7 LlmStatus values
│   ├── ports/                          # INTERFACES (Python Protocols)
│   │   ├── repositories.py             # TaskProfileRepo, ProviderKeyRepo, BudgetRepo, UsageLogRepo, LlmUnitOfWork
│   │   ├── crypto.py                   # SecretCipher Protocol (encrypt/decrypt)
│   │   └── providers.py                # LlmProviderAdapter Protocol + ProviderCallRequest/Response/Error types
│   ├── adapters/                       # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py               # SQLAlchemy 2.1 ORM models for db_llm
│   │   │   ├── repositories.py         # Async repository implementations
│   │   │   └── uow.py                  # Async SqlAlchemyUnitOfWork
│   │   ├── crypto/
│   │   │   └── fernet_cipher.py        # cryptography.fernet.Fernet implementation
│   │   └── providers/
│   │       ├── anthropic_adapter.py    # Anthropic Messages API + prompt cache_control breakpoints
│   │       ├── openai_adapter.py       # OpenAI Chat/Responses API + reasoning_effort + json_schema
│   │       ├── gemini_adapter.py       # Google Gemini generateContent API + responseMimeType/thinkingConfig
│   │       ├── groq_adapter.py         # Groq OpenAI-compatible API
│   │       ├── cerebras_adapter.py     # Cerebras OpenAI-compatible API
│   │       └── fake_provider.py        # Deterministic test adapter (success, timeout, refusal, malformed JSON, empty, unsupported option)
│   └── worker/                         # WORKER LAYER
│       ├── runner.py                   # Async loop running periodic expired KV cache cleanup (every 15m)
│       └── tasks.py                    # Calls cache_cleanup_use_case
└── tests/
    ├── unit/                           # Pure domain/ & application/ tests with FakeProviderAdapter & in-memory KeyValueStore
    ├── contract/                       # OpenAPI schema & GenerateEnvelope contract tests against llm.yaml
    └── integration/                    # Real Postgres db_llm tests (migrations, Fernet keys, budget atomicity, KV cache/circuit)
```

### Key Interfaces (`ports/`)
- **`LlmProviderAdapter` (`ports/providers.py`):**
  ```python
  class LlmProviderAdapter(Protocol):
      provider_name: ProviderName
      supports_prompt_reuse: bool
      supports_thinking_control: bool
      supports_structured_output: bool

      async def generate(
          self,
          request: ProviderCallRequest,
          api_key: str,
          timeout_sec: float,
      ) -> ProviderCallResponse: ...
  ```
  - Maps vendor-specific HTTP/JSON errors strictly into typed internal exceptions (`ProviderTimeoutError`, `ProviderRateLimitError`, `ProviderUnavailableError`, `ProviderRefusalError`, `ProviderUnsupportedOptionError`, `ProviderAuthError`) without ever surfacing raw vendor bodies or keys to callers.
- **`KeyValueStore` (`libs/shared/kv_store.py`, `D-004`):**
  - Used for both **24h response cache** (`llm:cache:<sha256>`) and **provider circuit breaker state** (`llm:cb:<provider_name>`).
- **`SecretCipher` (`ports/crypto.py`):**
  - `encrypt(plaintext: str) -> str` and `decrypt(ciphertext: str) -> str`, implemented by `FernetCipher` (`D-007`).

---

## 3b. Orchestration

Follows `docs/tech/02-orchestration.md` (`D-013`, `D-014`, `D-015`):
- **Role:** Pure synchronous leaf service. Joins flows initiated by `conversation-brain` (chat, triage, probing, free/paid readings + `SAAR`, quality judge, v1 scripture enrichment), `voice-speech` (`script_rewrite` for Hinglish→Devanagari), and `tools/eval-cli` (`evaluation` in `Offline` mode). Never calls other internal microservices.
- **State Owned:** `db_llm` exclusively — encrypted provider API keys, task profiles (Live/Offline chains), budget policies & atomic counters, PII-safe usage/cost logs, runtime `service_config`, and Postgres-backed `KeyValueStore` entries for 24h response cache and circuit breaker state.
- **Time Budgets:**
  - Interactive tasks (`chat`, `short_notice`, `context_empathy`, `live_agent`, `paid_probe`, `quality_judge`, `script_rewrite`): `12–25s` per attempt, total request ceiling `≤ 45s`.
  - Long-form tasks (`free_reading`, `paid_reading`, `scripture_remedy_enrichment`, `evaluation`): `45–80s` per attempt, total request ceiling `≤ 120s` (fits cleanly inside `conversation-brain`'s `240s` `2×120s` LLM budget and `60s` credit-hold heartbeat loop).
  - Caller-supplied `custom_time_limit_sec` is clamped to `[5, task_profile.max_timeout_sec]` so no caller can stall a worker indefinitely.
- **Single-Layer Retry & Compensation (`D-014`):**
  - `llm` is the **sole retry owner** for external AI vendor calls (targeted single retry on unsupported option or empty response + ordered backup chain failover + circuit breaker).
  - Callers do **not** wrap `llm` in blind retry loops for vendor outages. On `All Providers Failed` or `Budget Exceeded`, `conversation-brain` releases any active credit hold (`caller_release`) and sends a polite Pandit-ji apology; `voice-speech` fails TTS cleanly (`Provider Failed / Retry Exhausted`) so `conversation-brain` falls back to written text.

---

## 4. Data (`db_llm`)

All tables live in PostgreSQL 18 logical database `db_llm` (`D-003`), managed exclusively by `services/llm/alembic/versions/`. Timestamps are `TIMESTAMPTZ` (UTC); daily/monthly budget period keys are computed in `Asia/Kolkata` (`00:00 IST`, `D-008`).

### 4.1 `llm_provider_keys`
Stores Fernet-encrypted API keys for the 5 external providers (`REQ-LLM-025`, `D-007`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `provider_name` | `VARCHAR(32)` | `PRIMARY KEY` | `anthropic`, `openai`, `gemini`, `groq`, `cerebras` |
| `encrypted_api_key` | `TEXT` | `NOT NULL` | Fernet token (never logged or returned in API responses) |
| `key_fingerprint` | `VARCHAR(16)` | `NOT NULL` | Last 4 chars masked / SHA-256 prefix for operator visibility |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'active'` | `active` \| `disabled` |
| `rotated_at` | `TIMESTAMPTZ` | `NOT NULL` | Last rotation timestamp |
| `updated_by` | `VARCHAR(64)` | `NOT NULL` | `X-Operator-Id` or `system_seed` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |

### 4.2 `llm_task_profiles`
Stores routing and default execution parameters per task type (`REQ-LLM-006`–`REQ-LLM-008`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `task_type` | `VARCHAR(64)` | `PRIMARY KEY` | 11 v1 task types (extensible) |
| `is_enabled` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Level-3 kill switch |
| `live_chain_json` | `JSONB` | `NOT NULL` | Ordered array: `[{"provider": "anthropic", "model": "..."}, ...]` |
| `offline_chain_json` | `JSONB` | `NOT NULL` | Ordered array for `Offline` mode |
| `default_timeout_sec` | `INTEGER` | `NOT NULL` | Default per-attempt timeout |
| `max_timeout_sec` | `INTEGER` | `NOT NULL` | Upper clamp for `custom_time_limit_sec` |
| `default_max_output_tokens` | `INTEGER` | `NOT NULL` | Default output cap |
| `max_input_chars` | `INTEGER` | `NOT NULL` | Input size guard (aligned with model context window) |
| `default_variability` | `DOUBLE PRECISION` | `NOT NULL` | `0.0`–`1.0` (mapped to vendor temperature) |
| `thinking_effort` | `VARCHAR(16)` | `NOT NULL DEFAULT 'off'` | `off` \| `low` \| `medium` |
| `cache_enabled` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Enables response caching when caller sets `allow_response_caching=true` |
| `cache_ttl_sec` | `INTEGER` | `NOT NULL DEFAULT 86400` | Default 24 hours (`REQ-LLM-021`) |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |
| `updated_by` | `VARCHAR(64)` | `NOT NULL` | Operator or `system_seed` |

### 4.3 `llm_budget_policies`
Configurable daily/monthly spend and call-count budgets (`REQ-LLM-018`–`REQ-LLM-020`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `policy_id` | `VARCHAR(40)` | `PRIMARY KEY` | Prefixed UUIDv7 (`pol_...`) |
| `scope_type` | `VARCHAR(24)` | `NOT NULL` | `global` \| `execution_mode` \| `source_tag` |
| `scope_value` | `VARCHAR(64)` | `NOT NULL` | `*`, `Live`, `Offline`, `whatsapp`, `voice-speech`, `eval-cli`, etc. |
| `period_type` | `VARCHAR(16)` | `NOT NULL` | `daily` \| `monthly` (IST boundary) |
| `max_spend_usd_micros` | `BIGINT` | `NULL` | Hard stop spend cap in USD micros (`1 USD = 1_000_000`); `NULL` = unlimited |
| `max_call_count` | `INTEGER` | `NULL` | Hard stop call count cap; `NULL` = unlimited |
| `warn_threshold_1_pct` | `INTEGER` | `NOT NULL DEFAULT 75` | First alert threshold |
| `warn_threshold_2_pct` | `INTEGER` | `NOT NULL DEFAULT 90` | Second alert threshold |
| `is_enabled` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |

- **Unique Index:** `uq_budget_policy_scope_period (scope_type, scope_value, period_type)`.

### 4.4 `llm_budget_counters`
Atomic spend & call-count accumulator per policy and IST period (`REQ-LLM-018`–`REQ-LLM-020`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `policy_id` | `VARCHAR(40)` | `NOT NULL REFERENCES llm_budget_policies(policy_id)` | |
| `period_key` | `VARCHAR(16)` | `NOT NULL` | `YYYY-MM-DD` (daily IST) or `YYYY-MM` (monthly IST) |
| `spend_usd_micros` | `BIGINT` | `NOT NULL DEFAULT 0` | Atomically incremented via `ON CONFLICT DO UPDATE` |
| `call_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Excludes cache hits (`from_cache=true`) |
| `warn_1_alerted_at` | `TIMESTAMPTZ` | `NULL` | Deduplicates 75% alert per period |
| `warn_2_alerted_at` | `TIMESTAMPTZ` | `NULL` | Deduplicates 90% alert per period |
| `hard_stop_alerted_at` | `TIMESTAMPTZ` | `NULL` | Deduplicates 100% hard-stop alert per period |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |

- **Primary Key:** `(policy_id, period_key)`.

### 4.5 `llm_usage_logs` (Strictly PII-Safe — `REQ-LLM-022`, `F-023`)
Append-only operational telemetry. **NEVER stores raw `instructions`, `inputs`, `result_text`, or `result_json`.**

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `log_id` | `VARCHAR(40)` | `PRIMARY KEY` | Prefixed UUIDv7 (`llg_...`) |
| `trace_id` | `VARCHAR(64)` | `NOT NULL` | Propagated `X-Trace-Id` |
| `turn_id` | `VARCHAR(64)` | `NULL` | Propagated `X-Turn-Id` |
| `caller_service` | `VARCHAR(64)` | `NOT NULL` | `X-Caller-Service` |
| `task_type` | `VARCHAR(64)` | `NOT NULL` | |
| `execution_mode` | `VARCHAR(16)` | `NOT NULL` | `Live` \| `Offline` |
| `source_tag` | `VARCHAR(64)` | `NOT NULL` | e.g., `whatsapp`, `voice-speech`, `eval-cli` |
| `provider_used` | `VARCHAR(32)` | `NULL` | Final provider that answered (or `NULL` on pre-call/all-failed) |
| `model_used` | `VARCHAR(128)` | `NULL` | Internal log only; never returned to caller |
| `used_backup` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | `TRUE` if answered by Backup 1+ |
| `attempts_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Number of external provider attempts |
| `from_cache` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | |
| `status` | `VARCHAR(48)` | `NOT NULL` | Exact `LlmStatus` enum value |
| `failure_reason` | `VARCHAR(128)` | `NULL` | Sanitized internal code (zero secrets/PII) |
| `input_tokens` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `cached_input_tokens` | `INTEGER` | `NOT NULL DEFAULT 0` | Provider prompt-reuse tokens |
| `output_tokens` | `INTEGER` | `NOT NULL DEFAULT 0` | |
| `estimated_cost_usd_micros` | `BIGINT` | `NOT NULL DEFAULT 0` | Integer USD micros |
| `latency_ms` | `INTEGER` | `NOT NULL` | Total end-to-end latency |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |

- **Indexes:** `idx_usage_logs_created_at (created_at DESC)`, `idx_usage_logs_task_mode_created (task_type, execution_mode, created_at DESC)`, `idx_usage_logs_trace_id (trace_id)`.
- **Retention:** 90 days default (configurable; PII-free metadata only).

### 4.6 `kv_store` (Postgres-Backed `KeyValueStore` — `D-004`)
Backs both **24h Response Cache** (`llm:cache:<sha256>`) and **Provider Circuit Breaker State** (`llm:cb:<provider_name>`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `key` | `VARCHAR(255)` | `PRIMARY KEY` | Namespaced key (`llm:cache:...` or `llm:cb:...`) |
| `value_json` | `JSONB` | `NOT NULL` | Cached response payload OR circuit state JSON |
| `expires_at` | `TIMESTAMPTZ` | `NULL` | `NOT NULL` for response cache (default `now() + 24h`); `NULL` for circuit breaker |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | UTC |

- **Index:** `idx_kv_store_expires_at (expires_at) WHERE expires_at IS NOT NULL`.
- **Retention / Expiry:** Read queries ignore rows where `expires_at <= now()`; `worker/` deletes expired rows every 15 minutes (`DELETE FROM kv_store WHERE expires_at IS NOT NULL AND expires_at <= now()`).

### 4.7 `service_config` (`D-009`)
Standard runtime config table (`key VARCHAR(128) PK`, `value_json JSONB NOT NULL`, `updated_at TIMESTAMPTZ NOT NULL`, `updated_by VARCHAR(64) NOT NULL`), seeded on startup and cached in memory for 30s (invalidated immediately on `PATCH /v1/admin/config`). Holds:
- `global_enabled` (`true`), `offline_mode_enabled` (`true`)
- `disabled_providers` (`[]`)
- `circuit_breaker_failure_threshold` (`3`), `circuit_breaker_cooldown_sec` (`60`)
- `model_pricing_usd_per_1m_tokens` (map of `provider/model → {input_micros, cached_input_micros, output_micros}`)

### 4.8 Migrations & Startup Seed
- Alembic runs `alembic upgrade head` automatically in container entrypoint before Uvicorn starts (`D-010`).
- `bootstrap.py` runs an idempotent seed on startup: inserts default `service_config`, all 11 `llm_task_profiles`, default `llm_budget_policies`, and seeds `llm_provider_keys` from `.env` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `CEREBRAS_API_KEY`) if present and not already stored in DB.

---

## 5. API

Authoritative OpenAPI 3.1 contract: [`docs/tech/contracts/api/llm.yaml`](../contracts/api/llm.yaml).
All endpoints wrap responses in the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`, `D-006`, `D-008`) and propagate `X-Trace-Id` / `X-Turn-Id`.

### 5.1 `POST /v1/generate`
- **Auth:** `X-Internal-Api-Key` + `X-Caller-Service` (`libs/shared/auth.py`, `D-007`).
- **Request Body (`GenerateRequest`, `extra="ignore"`):**
  - `task_type` (required, enum of 11 v1 types: `chat`, `short_notice`, `context_empathy`, `live_agent`, `free_reading`, `paid_probe`, `paid_reading`, `quality_judge`, `script_rewrite`, `scripture_remedy_enrichment`, `evaluation`)
  - `execution_mode` (optional, `Live` | `Offline`, default `Live`)
  - `instructions` (required, non-empty trimmed string)
  - `inputs` (required, non-empty array of `{role: "user"|"assistant"|"system", content: string}`)
  - `expected_output_format` (optional, `plain_text` | `structured_json`, default `plain_text`)
  - `output_schema` (optional JSON Schema object; required when `expected_output_format == "structured_json"`)
  - `variability` (optional float `[0.0, 1.0]`, defaults to task profile)
  - `max_output_length` (optional int `> 0`, defaults to task profile)
  - `custom_time_limit_sec` (optional int `> 0`, clamped to `[5, task_profile.max_timeout_sec]`)
  - `allow_response_caching` (optional bool, default `false`)
  - `source_tag` (optional string, default `whatsapp`)
- **Validation:** Rejects empty `instructions`, empty `inputs`, empty message content, missing `output_schema` for `structured_json`, unknown `task_type`, or total character count `> task_profile.max_input_chars` with `Invalid Input / Limit Exceeded`.
- **Response (`GenerateEnvelope`):**
  - `data` (non-null on `Success`): `result_text` (or `null`), `result_json` (or `null`), `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms`. Never includes provider name, model ID, or API key (`REQ-LLM-003`).
- **HTTP Status & `LlmStatus` Mapping (`D-006`, `D-012`):**

| `status` (`LlmStatus`) | HTTP Code | Meaning |
| :--- | :-: | :--- |
| `Success` | `200` | Plain text or validated JSON returned in `data` |
| `Invalid Input / Limit Exceeded` | `422` | Empty/malformed payload, unknown task, or exceeds `max_input_chars` |
| `Refused / Blocked by Provider` | `422` | Provider safety filter declined generation (no blind retry) |
| `Budget Exceeded` | `429` | Any applicable daily/monthly spend or call hard stop reached |
| `Formatting Error` | `502` | Structured JSON failed parse/schema validation after cleanup + targeted retry |
| `Service Disabled` | `503` | Global kill switch, `Offline` kill switch, or task-level kill switch active |
| `All Providers Failed` | `503` | Every provider in the ordered chain failed, timed out, or was circuit-open/unconfigured |

### 5.2 `GET /v1/admin/config` & `PATCH /v1/admin/config`
- **Auth:** `X-Admin-Api-Key` + `X-Operator-Id` (`D-007`).
- **GET:** Returns current `service_config`, all `llm_task_profiles`, all `llm_budget_policies`, and key metadata (`provider_name`, `key_fingerprint`, `status`, `rotated_at` — **never** decrypted keys).
- **PATCH:** Partial update of kill switches, `disabled_providers`, circuit breaker threshold/cooldown, task profiles (Live/Offline chains, timeouts, caching), budget policies, or pricing table. Validates that every provider in a chain is one of the 5 supported providers and chain is non-empty. Invalidates 30s in-memory config cache immediately.

### 5.3 `PUT /v1/admin/provider-keys`
- **Auth:** `X-Admin-Api-Key` + `X-Operator-Id` (`D-007`).
- **Request:** `{ "provider_name": "anthropic"|"openai"|"gemini"|"groq"|"cerebras", "api_key": "<secret or null if disabling>", "status": "active"|"disabled" }`.
- **Behavior:** Encrypts `api_key` with Fernet, upserts `llm_provider_keys`, returns `{ provider_name, key_fingerprint, status, rotated_at }` (never echoes plaintext key).

### 5.4 `GET /v1/admin/metrics`
- **Auth:** `X-Admin-Api-Key` (`D-007`).
- **Query Params:** Optional `window_hours` (default `24`, max `720`).
- **Response:** PII-safe aggregates from `llm_usage_logs`, `llm_budget_counters`, and `KeyValueStore` circuit states: calls & spend by `task_type`, `execution_mode`, `source_tag`, and `provider_used`; cache hit rate; backup failover rate; p50/p95 `latency_ms`; error counts by `LlmStatus`; live circuit breaker state per provider.

### 5.5 `GET /healthz` & `GET /readyz`
- **Auth:** None (`D-010`).
- `/healthz`: Returns `200` if process is alive.
- `/readyz`: Executes `SELECT 1` against `db_llm` and verifies Fernet cipher is initialized; returns `200` or `503`.

---

## 6. Logic

### 6.1 `GenerateUseCase.execute` (`POST /v1/generate`)
1. **Load Config & Task Profile** (30s in-memory cache backed by `db_llm`).
2. **Validate Input (`domain/rules.py`):** Check non-empty `instructions`/`inputs`, `output_schema` presence if `structured_json`, total input chars `<= task_profile.max_input_chars`. On failure → log PII-safe `Invalid Input / Limit Exceeded` and raise `InvalidInputError` (`422`).
3. **Check 3-Level Kill Switches:**
   - Level 1: `global_enabled == False` → log & raise `ServiceDisabledError` (`503`).
   - Level 2: `execution_mode == "Offline"` and `offline_mode_enabled == False` → log & raise `ServiceDisabledError` (`503`).
   - Level 3: `task_profile.is_enabled == False` → log & raise `ServiceDisabledError` (`503`).
4. **Check Response Cache (`D-004`, `REQ-LLM-021`):**
   - If `request.allow_response_caching` AND `task_profile.cache_enabled`:
     - Compute deterministic SHA-256 cache key over `(task_type, execution_mode, instructions, inputs, expected_output_format, canonical_json(output_schema), effective_variability, effective_max_output_tokens)`.
     - Read `kv_store.get("llm:cache:<sha256>")`.
     - On cache hit (not expired): write PII-safe `llm_usage_logs` (`from_cache=True`, `estimated_cost_usd_micros=0`, `status="Success"`) without touching budget counters, and return `200 Success`.
5. **Pre-Call Budget Hard-Stop Check (`REQ-LLM-018`–`REQ-LLM-020`):**
   - Resolve all enabled `llm_budget_policies` matching `(global, *)`, `(execution_mode, request.execution_mode)`, and `(source_tag, request.source_tag)` for current IST `daily` (`YYYY-MM-DD`) and `monthly` (`YYYY-MM`) period keys.
   - If any matching counter already has `spend_usd_micros >= max_spend_usd_micros` OR `call_count >= max_call_count`:
     - Emit `ops.alert.emitted` (`severity="critical"`, `category="llm_budget_exceeded"`) if `hard_stop_alerted_at` is null (atomically stamp it).
     - Write `llm_usage_logs` (`status="Budget Exceeded"`) and raise `BudgetExceededError` (`429`).
6. **Ordered Provider Failover Loop (`REQ-LLM-014`–`REQ-LLM-017`):**
   - Select `live_chain_json` (if `Live`) or `offline_chain_json` (if `Offline`).
   - Filter out globally `disabled_providers`, providers without an `active` row in `llm_provider_keys`, and providers whose circuit breaker (`kv_store.get("llm:cb:<provider>")`) is `OPEN` with `open_until > now()`.
   - Track remaining total request time budget (`request_ceiling_sec = min(default_ceiling_sec, request.custom_time_limit_sec)` if `custom_time_limit_sec` is supplied, else `45s` interactive / `120s` long-form; `deadline = monotonic() + request_ceiling_sec`).
   - For each `(idx, target)` in remaining chain:
     - Decrypt API key via `FernetCipher` (in memory only, never logged).
     - Compute `attempt_timeout = min(effective_timeout_sec, remaining_deadline)`. If `attempt_timeout < 2s`, stop loop.
     - Invoke `adapter.generate(...)` with `thinking_effort` and Anthropic prompt-reuse breakpoints if supported (`REQ-LLM-012`, `REQ-LLM-013`).
     - **Targeted Single Retry (`REQ-LLM-011`):**
       - On `ProviderUnsupportedOptionError` (e.g., model rejects `response_format` or `thinking_effort`): retry **once** on the same provider with the unsupported option stripped.
       - On empty response text: retry **once** on the same provider with `max_output_tokens = min(int(effective_max_output * 1.5), 16384)`.
     - **Structured Output Cleanup & Validation (`REQ-LLM-010`):**
       - If `expected_output_format == "structured_json"`: strip markdown code fences (` ```json ... ``` `) and leading/trailing prose around outermost `{...}` / `[...]`, parse JSON, validate against `output_schema`.
       - If invalid after targeted retry: do not trip circuit breaker; if another backup exists in chain, continue to next backup; if last provider fails formatting, return `Formatting Error` (`502`).
     - **Provider Safety Refusal (`REQ-LLM-024`):**
       - On `ProviderRefusalError`: do **not** trip circuit breaker and do **not** blindly retry next provider; log `Refused / Blocked by Provider` and raise `ProviderRefusedError` (`422`).
     - **Retryable Vendor Failure (`ProviderTimeoutError`, `ProviderRateLimitError`, `ProviderUnavailableError`, `ProviderAuthError`):**
       - Update circuit breaker in `kv_store` (increment `consecutive_failures`; if `>= threshold` or state was `HALF_OPEN`, transition to `OPEN` for `cooldown_sec` and emit `ops.alert.emitted` `severity="warning"`, `category="llm_circuit_open"`).
       - Continue to next provider in chain.
     - **Success:**
       - Reset circuit breaker to `CLOSED` (`consecutive_failures = 0`).
       - Break loop with result.
   - If loop finishes with no success: emit `ops.alert.emitted` (`severity="critical"`, `category="llm_all_providers_failed"`), write `llm_usage_logs` (`status="All Providers Failed"`), raise `AllProvidersFailedError` (`503`).
7. **Post-Call Accounting, Cache Write & Alerts (Single DB Transaction for Logs + Budgets):**
   - Calculate `estimated_cost_usd_micros` from `input_tokens`, `cached_input_tokens`, `output_tokens`, and `model_pricing_usd_per_1m_tokens`.
   - Open `async with uow:`:
     - Insert `llm_usage_logs` row (zero raw prompt/output text).
     - Atomically upsert `llm_budget_counters` (`spend_usd_micros += cost`, `call_count += 1`) for all matching policies (`daily` + `monthly`).
     - Check if any policy crossed `warn_threshold_1_pct` (75%) or `warn_threshold_2_pct` (90%) with null `warn_*_alerted_at`; stamp timestamp and queue `ops.alert.emitted` after commit.
     - If `allow_response_caching` and `task_profile.cache_enabled`: upsert `kv_store` key `llm:cache:<sha256>` with `expires_at = now() + task_profile.cache_ttl_sec`.
   - Commit `uow`, emit any queued threshold alerts via `AlertSink`, and return `200 Success`.

### 6.2 `ManageKeysUseCase.upsert_key` (`PUT /v1/admin/provider-keys`)
- Validates `provider_name` ∈ 5 supported providers.
- If `status == "active"`, requires non-empty `api_key`, encrypts via `FernetCipher`, computes `key_fingerprint` (e.g., `...<last4>`), and upserts `llm_provider_keys` in one `uow` transaction.
- If `status == "disabled"`, updates `status = 'disabled'` without requiring a new key.
- Idempotent by `provider_name`.

### 6.3 `AdminConfigUseCase` (`GET/PATCH /v1/admin/config`)
- `PATCH` validates all referenced providers/models/thresholds, applies all updates atomically in one `uow` transaction, and invalidates the 30s in-memory config cache immediately.

### 6.4 Idempotency
- `POST /v1/generate` is naturally stateless/idempotent when `allow_response_caching=true` (identical inputs within 24h return cached result with zero vendor cost). Non-cached generations execute fresh per call; callers (`conversation-brain`, `voice-speech`) own turn-level idempotency.
- `PUT /v1/admin/provider-keys` and `PATCH /v1/admin/config` are idempotent upserts.

---

## 7. State Machines

### 7.1 Per-Provider Circuit Breaker (`llm:cb:<provider_name>` in `KeyValueStore`)

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> CLOSED : Success (consecutive_failures = 0)
    CLOSED --> CLOSED : Failure (consecutive_failures < threshold [3])
    CLOSED --> OPEN : Failure (consecutive_failures >= threshold [3], open_until = now + 60s)
    OPEN --> HALF_OPEN : now() >= open_until (allow single probe)
    HALF_OPEN --> CLOSED : Probe Success (consecutive_failures = 0)
    HALF_OPEN --> OPEN : Probe Failure (open_until = now + 60s)
```

- **Note:** `ProviderRefusalError` and `Invalid Input / Limit Exceeded` never increment `consecutive_failures`.

### 7.2 Provider Key Lifecycle (`llm_provider_keys.status`)
- `active` ↔ `disabled` (toggled via `PUT /v1/admin/provider-keys`; rotating an active key replaces `encrypted_api_key` atomically while remaining `active`).

### 7.3 Kill-Switch Hierarchy
- Evaluated strictly top-down: `global_enabled (L1)` → `offline_mode_enabled (L2, Offline only)` → `task_profile.is_enabled (L3)`. Any `False` immediately returns `Service Disabled` (`503`).

---

## 8. Events Published and Consumed

- **Consumed:** None (synchronous REST leaf service in v1, `D-006`).
- **Published (`ops.alert.emitted` via `libs/shared/alerts.py` `AlertSink`, `D-009`):**

| Alert `category` | `severity` | Trigger | Dedup / Failure Handling |
| :--- | :--- | :--- | :--- |
| `llm_circuit_open` | `warning` | Provider transitions `CLOSED/HALF_OPEN → OPEN` | Emitted once per state transition |
| `llm_all_providers_failed` | `critical` | Entire backup chain exhausted | Logged per failed request with `trace_id` |
| `llm_budget_warning_75` | `warning` | Policy crosses `warn_threshold_1_pct` | Deduped once per `(policy_id, period_key)` via `warn_1_alerted_at` |
| `llm_budget_warning_90` | `critical` | Policy crosses `warn_threshold_2_pct` | Deduped once per `(policy_id, period_key)` via `warn_2_alerted_at` |
| `llm_budget_exceeded` | `critical` | Policy hits 100% hard stop | Deduped once per `(policy_id, period_key)` via `hard_stop_alerted_at` |
| `llm_provider_auth_error` | `critical` | Provider returns HTTP 401/403 (bad/revoked key) | Emitted on auth failure; fails over to next backup |

- **Webhook Alert Failure:** `StdoutJsonAlertSink` always succeeds synchronously; optional `WebhookAlertSink` is fire-and-forget with a 3s timeout and never fails a `/v1/generate` response.

---

## 9. Dependencies, Timeouts, Retries & Fallbacks

| Dependency | Timeout | Retry Policy | Fallback When Down |
| :--- | :--- | :--- | :--- |
| **Anthropic Messages API** | Task default (`12–80s`) | 1 targeted retry (unsupported option / empty output) only; no blind retries | Trip circuit after 3 failures (`60s`), failover to next backup in chain |
| **OpenAI API** | Task default (`12–80s`) | Same as above | Trip circuit after 3 failures (`60s`), failover to next backup |
| **Google Gemini API** | Task default (`12–80s`) | Same as above | Trip circuit after 3 failures (`60s`), failover to next backup |
| **Groq API** | Task default (`12–80s`) | Same as above | Trip circuit after 3 failures (`60s`), failover to next backup |
| **Cerebras API** | Task default (`12–80s`) | Same as above | Trip circuit after 3 failures (`60s`), failover to next backup |
| **PostgreSQL (`db_llm`)** | `5s` connect / `3s` query | None on request path | `/readyz` returns `503`; `/v1/generate` returns `503` (cannot verify budgets/keys safely) |
| **Alert Webhook (`ALERT_WEBHOOK_URL`)** | `3s` | None (fire-and-forget) | Always logged via `StdoutJsonAlertSink` |

---

## 10. Security and Privacy

- **Authentication (`D-007`):**
  - `/v1/generate` requires `X-Internal-Api-Key` + `X-Caller-Service` (validated via `libs/shared/auth.py`).
  - `/v1/admin/*` requires separate `X-Admin-Api-Key` + `X-Operator-Id` (for audit columns `updated_by`).
- **API Key Protection (`REQ-LLM-025`, `D-007`):**
  - All 5 external provider keys are encrypted at rest in `llm_provider_keys` using Fernet (`LLM_KEY_ENCRYPTION_KEY`).
  - Plaintext keys are decrypted strictly in memory for the duration of the outbound `httpx` call and are never written to `structlog`, DB logs, or HTTP responses.
- **Zero-Leak Rule (`REQ-LLM-003`):**
  - Raw provider error payloads, headers, model names, and vendor names are stripped before returning `GenerateEnvelope` to callers.
- **PII Hygiene (`REQ-LLM-022`, `F-023`):**
  - `llm_usage_logs` and `structlog` stdout logs **never** record `instructions`, `inputs`, `result_text`, or `result_json`.
  - Response cache entries in `kv_store` are opt-in (`allow_response_caching=true` AND `task_profile.cache_enabled=true`), keyed by SHA-256 hash, and hard-expire after `cache_ttl_sec` (default 24h) with automatic background deletion every 15 minutes.

---

## 11. Performance Targets, Caching & Observability

- **Overhead Target:** Service-internal overhead (validation + kill switch + cache/budget check + logging, excluding external vendor RTT) **< 35 ms p95** at v1 scale (10 users / 2–3 concurrent chats).
- **Prompt Reuse (`REQ-LLM-013`):** Anthropic adapter automatically attaches `cache_control: {"type": "ephemeral"}` to `instructions` when `len(instructions) >= 1024` chars to cut repeated prompt cost and latency.
- **Response Caching (`REQ-LLM-021`, `D-004`):** Postgres `KeyValueStore` with 24h default TTL; enabled by default for `short_notice` and `script_rewrite`, disabled by default for conversational/reading tasks.
- **Observability (`D-010`):**
  - `structlog` JSON logs on every request: `service="llm"`, `trace_id`, `turn_id`, `caller_service`, `task_type`, `execution_mode`, `source_tag`, `status`, `from_cache`, `used_backup`, `attempts_count`, `latency_ms`, `estimated_cost_usd_micros` (zero raw text).
  - `/v1/admin/metrics` exposes call volume, spend (USD micros), cache hit rate, failover rate, p50/p95 latency, error breakdown, and per-provider circuit breaker status.

---

## 12. Configuration and Environment Variables

| Env Var | Required | Default | Description |
| :--- | :-: | :--- | :--- |
| `DATABASE_URL` | Yes | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_llm` | `db_llm` connection string |
| `INTERNAL_API_KEY` | Yes | — | Shared internal service-to-service key (`D-007`) |
| `ADMIN_API_KEY` | Yes | — | Separate admin endpoint key (`D-007`) |
| `LLM_KEY_ENCRYPTION_KEY` | Yes | — | URL-safe base64 32-byte Fernet key (`D-007`) |
| `ANTHROPIC_API_KEY` | No | `""` | Optional startup seed for Anthropic key |
| `OPENAI_API_KEY` | No | `""` | Optional startup seed for OpenAI key |
| `GEMINI_API_KEY` | No | `""` | Optional startup seed for Google Gemini key |
| `GROQ_API_KEY` | No | `""` | Optional startup seed for Groq key |
| `CEREBRAS_API_KEY` | No | `""` | Optional startup seed for Cerebras key |
| `LLM_PROVIDER_MODE` | No | `real` | `real` (Docker default) or `fake` (unit tests / offline dev, `D-009`) |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional ops alert webhook; disabled when unset (`D-009`) |
| `LOG_LEVEL` | No | `INFO` | `structlog` level |
| `PORT` | No | `8003` | Uvicorn listen port |

### Default Seeded Task Profiles (`REQ-LLM-006`–`REQ-LLM-008`)
*(All editable at runtime via `PATCH /v1/admin/config` without restart)*:

| `task_type` | Default Timeout / Max | Default Max Output | Variability | Thinking | Cache Enabled |
| :--- | :-: | :-: | :-: | :-: | :-: |
| `chat` | `20s` / `35s` | `600` | `0.7` | `off` | `false` |
| `short_notice` | `15s` / `25s` | `300` | `0.3` | `off` | `true` |
| `context_empathy` | `25s` / `45s` | `800` | `0.2` | `off` | `false` |
| `live_agent` | `16s` / `30s` | `700` | `0.3` | `off` | `false` |
| `free_reading` | `50s` / `90s` | `1800` | `0.6` | `off` | `false` |
| `paid_probe` | `20s` / `35s` | `400` | `0.5` | `off` | `false` |
| `paid_reading` | `80s` / `120s` | `3500` | `0.6` | `low` | `false` |
| `quality_judge` | `20s` / `35s` | `500` | `0.1` | `off` | `false` |
| `script_rewrite` | `20s` / `35s` | `1500` | `0.1` | `off` | `true` |
| `scripture_remedy_enrichment` | `45s` / `80s` | `1500` | `0.4` | `off` | `false` |
| `evaluation` | `60s` / `120s` | `2000` | `0.1` | `off` | `false` |

---

## 13. Acceptance Tests

| Test ID | Requirement(s) | Given / When / Then |
| :--- | :--- | :--- |
| `AT-LLM-01` | `REQ-LLM-001`, `003`, `004`, `009` | **Given** a valid `chat` request with `X-Internal-Api-Key`, **When** `POST /v1/generate` is called, **Then** it returns `200` with `GenerateEnvelope(status="Success")`, `result_text`, token/cost/latency metrics, and zero vendor/model/key fields in the response. |
| `AT-LLM-02` | `REQ-LLM-002`, `005` | **Given** `import-linter` and provider registry, **When** CI runs `make lint` and `make test`, **Then** `domain/` has zero I/O/adapter imports and only the 5 external providers (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`) are registered (zero platform AI). |
| `AT-LLM-03` | `REQ-LLM-006`, `007`, `008` | **Given** `evaluation` configured with `Live` chain `[anthropic, openai]` and `Offline` chain `[groq, cerebras]`, **When** called with `execution_mode="Offline"`, **Then** it routes to `groq` (Offline chain) and logs spend under `Offline` mode without touching `Live` budgets. |
| `AT-LLM-04` | `REQ-LLM-010`, `011`, `012` | **Given** a `structured_json` request where the primary provider returns ` ```json {"ok": true} ``` ` or rejects `thinking_effort` once, **When** `POST /v1/generate` runs, **Then** it strips wrappers or retries once without the unsupported option and returns `200 Success` with validated `result_json`; if still invalid JSON across all backups, it returns `502 Formatting Error`. |
| `AT-LLM-05` | `REQ-LLM-011` | **Given** a provider returns an empty string on attempt 1 and valid text on attempt 2 with higher `max_output_tokens`, **When** `POST /v1/generate` runs, **Then** it performs exactly 1 targeted retry and returns `200 Success`. |
| `AT-LLM-06` | `REQ-LLM-013` | **Given** a request routed to `anthropic` with `instructions` ≥ 1024 chars, **When** the adapter builds the payload, **Then** it attaches `cache_control: {"type": "ephemeral"}` and records `cached_input_tokens` in `llm_usage_logs`. |
| `AT-LLM-07` | `REQ-LLM-014`, `016`, `017` | **Given** Primary times out after `default_timeout_sec` and Backup 1 returns HTTP 503, **When** Backup 2 succeeds, **Then** `POST /v1/generate` returns `200 Success` with `used_backup=True`; **When** Backup 2 also fails, **Then** it returns `503 All Providers Failed` and emits `llm_all_providers_failed` alert. |
| `AT-LLM-08` | `REQ-LLM-015` | **Given** Primary fails 3 consecutive calls, **When** a 4th call arrives within 60s, **Then** Primary's `KeyValueStore` circuit is `OPEN`, Primary is skipped immediately (0ms wait) in favor of Backup 1, and after 60s a single `HALF_OPEN` probe is allowed. |
| `AT-LLM-09` | `REQ-LLM-018`, `019`, `020` | **Given** a daily `source_tag="whatsapp"` spend policy of `$1.00`, **When** spend crosses `$0.75` and `$0.90`, **Then** `llm_budget_warning_75` and `llm_budget_warning_90` alerts fire once each; **When** spend reaches `$1.00`, **Then** the next call immediately returns `429 Budget Exceeded` with zero external provider calls. |
| `AT-LLM-10` | `REQ-LLM-021` | **Given** `script_rewrite` has `cache_enabled=true` and `allow_response_caching=true`, **When** two identical requests arrive within 24h, **Then** the second returns `200 Success` with `from_cache=true`, `estimated_cost_usd_micros=0`, and zero external calls; after TTL expiry, it calls the provider again. |
| `AT-LLM-11` | `REQ-LLM-022` | **Given** a successful `paid_reading` call containing user birth details in `inputs`, **When** inspecting `llm_usage_logs` and `stdout` logs, **Then** zero raw prompt or output text appears anywhere in long-term logs or `stdout`. |
| `AT-LLM-12` | `REQ-LLM-023`, `024` | **Given** an input exceeding `max_input_chars`, **When** submitted, **Then** it returns `422 Invalid Input / Limit Exceeded` before calling any provider; **Given** a provider returns a safety refusal, **Then** it returns `422 Refused / Blocked by Provider` without tripping the circuit breaker or retrying backups. |
| `AT-LLM-13` | `REQ-LLM-025`, `026` | **Given** an operator calls `PUT /v1/admin/provider-keys` with a new OpenAI key and `PATCH /v1/admin/config` to disable `evaluation`, **Then** the key is stored Fernet-encrypted in `db_llm` (plaintext never returned), takes effect immediately, and `evaluation` calls return `503 Service Disabled` while `chat` continues succeeding. |

---

## 14. Open Questions

*(None — all architectural, storage, encryption, caching, circuit-breaker, budget, and API details are resolved by approved decisions `D-001`–`D-015` and `docs/tech/contracts/api/llm.yaml`.)*
