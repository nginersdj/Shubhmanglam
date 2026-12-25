# `llm` Service

Centralized, provider-agnostic LLM Gateway microservice (`:8003`, `db_llm`) for Shubhmanglam v1. Routes requests strictly by `task_type` and `execution_mode` (`Live` vs. `Offline`) across 5 external API providers (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`), enforcing the Zero-Leak Rule (no provider name, model ID, or API key returned to callers) and PII-safe logging.

## Scope

### Implemented in Phase P2 (`1.3a`, `1.3b`, `1.4`, `1.4-fix1`)
- Alembic schema (`db_llm`, `0001_initial_llm_tables.py`): `llm_provider_keys`, `llm_task_profiles`, `llm_budget_policies` (`uq_budget_policy_scope_period`), `llm_budget_counters`, `llm_usage_logs` (3 indexes), `kv_store` (partial expiry index), and `service_config`.
- Idempotent startup seeding (`seed_defaults`): `service_config` (including `model_pricing_usd_per_1m_tokens`), all 11 v1 `llm_task_profiles`, 4 default `llm_budget_policies`, and optional env-var provider API keys encrypted with Fernet (`LLM_KEY_ENCRYPTION_KEY`).
- `FernetCipher` (`cryptography.fernet.Fernet`) + `ManageKeysUseCase` (encrypt, upsert, rotate, disable existing key, `404` when disabling a missing provider).
- 5 external provider adapters (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`) behind `LlmProviderAdapter` + deterministic `FakeProviderAdapter` for tests (`LLM_PROVIDER_MODE=fake`). OpenAI-compatible and Gemini adapters subtract cached prompt tokens from total prompt tokens so cached tokens are never double-billed.
- Full `GenerateUseCase` (`POST /v1/generate`): upfront validation (including non-empty/non-blank `source_tag`), 3-level kill switches (`global_enabled` → `offline_mode_enabled` → `task_profile.is_enabled`), optional 24h `KeyValueStore` response cache (`from_cache=true`, zero cost, bypasses budgets), atomic pre-call budget hard-stop & upfront `call_count` reservation (`SELECT ... FOR UPDATE`), ordered multi-provider failover (`Primary → Backup 1 → Backup 2`), Postgres-backed per-provider circuit breaker (`3` failures → `60s` cooldown, atomic `OPEN → HALF_OPEN` 90s probe lease, immediate trip on `ProviderAuthError`), `custom_time_limit_sec` ceiling clamping (`[5, request_ceiling_sec]`, `< 2s` stop guard), Anthropic `cache_control` prompt reuse (`len(instructions) >= 1024`), targeted single retries (unsupported option stripped once, empty output `1.5x` cap up to `16384` with immediate failover if still empty), structured JSON fence/prose cleanup + `jsonschema` validation + 1 same-provider JSON-fix retry (`502 Formatting Error` precedence over `503 All Providers Failed`), safety refusal mapping (`422`, no blind retry), multi-attempt integer USD-micros cost calculation + 75%/90% budget warnings, and PII-safe `llm_usage_logs` (`llg_...`) + `structlog` JSON logs.
- Admin HTTP routes (`GET/PATCH /v1/admin/config`, `PUT /v1/admin/provider-keys`, `GET /v1/admin/metrics`) protected by `X-Admin-Api-Key` + `X-Operator-Id`, with immediate 30s `RuntimeConfigStore` cache invalidation and strict numeric/type validation (`422`, never `500`).
- 15-minute background `CacheCleanupWorker` (`worker/`) pruning expired `kv_store` cache rows while preserving non-expiring circuit breaker rows (`expires_at IS NULL`).
- `GET /healthz` and `GET /readyz` (verifies Fernet encrypt/decrypt round-trip and `SELECT 1` on `db_llm`).
- `services/llm/Dockerfile` and root `docker-compose.yml` service (`llm` on `127.0.0.1:${LLM_PORT:-8003}:8003` with `/readyz` healthcheck).
- `import-linter` contracts enforcing `llm_service.domain` and `llm_service.application` layer boundaries.
- Offline evaluation CLI client lives in `tools/eval-cli/` (`uv run eval-cli --help`).

## Endpoints

Internal `/v1/generate` requires `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). Admin `/v1/admin/*` routes require `X-Admin-Api-Key` (`401`) and `X-Operator-Id` (`403`). `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/generate` | Internal | `application/json` (`GenerateRequest`, `extra="ignore"`): `task_type`, `execution_mode` (`Live` \| `Offline`), `instructions`, `inputs`, optional `expected_output_format` (`plain_text` \| `structured_json`), `output_schema` (required for `structured_json`), `variability` (`[0.0, 1.0]`), `max_output_length` (`>= 1`), `custom_time_limit_sec` (`>= 1`), `allow_response_caching`, `source_tag` (non-empty/non-blank, default `"whatsapp"`). Returns `ApiResponse[GenerateData]` with `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms` (zero provider/model/key fields). |
| `GET /v1/admin/config` | Admin | Returns `service_config`, `task_profiles`, `budget_policies`, and masked `provider_keys` (`key_fingerprint` only, zero plaintext keys). |
| `PATCH /v1/admin/config` | Admin | Updates kill switches, `disabled_providers`, circuit breaker threshold/cooldown, `task_profiles`, `budget_policies`, and `model_pricing_usd_per_1m_tokens`, invalidating the 30s config cache immediately. Upserts individual `task_profiles` / `budget_policies` entries and merges `model_pricing_usd_per_1m_tokens` keys into the existing map; invalid providers, empty chains, non-numeric/boolean values, negative/zero bounds (`default_timeout_sec`/`max_timeout_sec`/`default_max_output_tokens`/`max_input_chars`/`cache_ttl_sec >= 1`, `request_ceiling_sec >= 5`, `default_variability` in `[0.0, 1.0]`, `max_spend_usd_micros`/`max_call_count >= 0`), or bad `warn_threshold_*_pct` (`1 <= warn_1 < warn_2 <= 99`) return `422 Invalid Input / Limit Exceeded`. |
| `PUT /v1/admin/provider-keys` | Admin | Adds, rotates, or disables an encrypted provider API key (`404` when disabling a non-existent provider with `api_key: null`; `422` when activating with blank `api_key`). |
| `GET /v1/admin/metrics` | Admin | Query param `window_hours` (`1..720`, default `24`). Returns PII-safe call volume, spend, cache hit rate, backup failover rate, p50/p95 latency, `by_task_type`, `by_status`, and live `circuit_breakers`. |
| `GET /healthz` | None | Process liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe verifying Fernet cipher round-trip and `db_llm` connectivity (`200 {"status": "ready"}` or `503 {"status": "unavailable"}`). |

`LlmStatus` HTTP mapping (uniform `ApiResponse` envelope): `Success` (`200`), `Invalid Input / Limit Exceeded` (`422`), `Refused / Blocked by Provider` (`422`), `Budget Exceeded` (`429`), `Formatting Error` (`502`), `Service Disabled` (`503`), `All Providers Failed` (`503`). Validation errors strip raw `input` values so prompts/secrets are never echoed.

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm` | Async Postgres DSN for `db_llm` (host default per `D-028`; Docker Compose builds it from `POSTGRES_USER` and `POSTGRES_PASSWORD` targeting `postgres:5432/db_llm`) |
| `POSTGRES_USER` | `postgres` | Docker Compose and integration test fixture: Postgres user |
| `POSTGRES_PASSWORD` | `postgres` | Docker Compose and integration test fixture: Postgres password |
| `LLM_PORT` | `8003` | Docker Compose only: host port bound on `127.0.0.1` forwarding to container port `8003` |
| `INTERNAL_API_KEY` | `""` (`change-me-internal-api-key` in Compose) | Shared internal service key — read directly from `os.environ` by `shared.auth` |
| `ADMIN_API_KEY` | `""` (`change-me-admin-api-key` in Compose) | Separate admin API key for `/v1/admin/*` — read directly from `os.environ` by `shared.auth` |
| `LLM_KEY_ENCRYPTION_KEY` | `""` *(required)* | Required URL-safe base64 32-byte Fernet key used to encrypt/decrypt `llm_provider_keys`. Must be exported or set in `.env` (empty string or placeholder from `.env.example` fails startup in `FernetCipher`) |
| `ANTHROPIC_API_KEY` | `""` | Optional startup seed for Anthropic (encrypted at rest; ignored if row already exists) |
| `OPENAI_API_KEY` | `""` | Optional startup seed for OpenAI |
| `GEMINI_API_KEY` | `""` | Optional startup seed for Google Gemini |
| `GROQ_API_KEY` | `""` | Optional startup seed for Groq |
| `CEREBRAS_API_KEY` | `""` | Optional startup seed for Cerebras |
| `LLM_PROVIDER_MODE` | `real` | `real` (external REST APIs) or `fake` (`FakeProviderAdapter` for offline dev/tests); unknown values fail fast |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Reserved in `LlmSettings` (currently `shared.logging.configure_logging` logs at `INFO`) |
| `PORT` | `8003` | Reserved in `LlmSettings` (`services/llm/Dockerfile` passes `--port 8003` directly to `uvicorn`) |
| `LLM_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for Postgres integration tests. When unset, `tests/integration/conftest.py` creates and drops an isolated `db_llm_test_<pid>_<hex>` database on `POSTGRES_HOST`:`POSTGRES_PORT` (default `localhost:5433`) so live `db_llm` is never truncated. Refuses `db_llm` unless `ALLOW_LIVE_DB_LLM_TESTS=1`. |

## Migrate

Requires PostgreSQL 18 with `db_llm` created (e.g., `make up` from the repo root):

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm \
  uv run --directory services/llm alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run

### Local (uvicorn)

`llm_service.main` exposes factory entrypoints (`create_app` and `app`), so pass `--factory` to `uvicorn`. Lifespan runs `seed_defaults()` and starts the `CacheCleanupWorker` (which sleeps `900s` / 15m before its first cleanup run). Run migrations first:

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
LLM_KEY_ENCRYPTION_KEY="$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm \
LLM_PROVIDER_MODE=fake \
  uv run uvicorn --factory llm_service.main:app --host 0.0.0.0 --port 8003
```

### Docker Compose

Builds `services/llm/Dockerfile`, runs `alembic upgrade head` on startup, and binds `127.0.0.1:${LLM_PORT:-8003}:8003` (loopback only on the host). Ensure `LLM_KEY_ENCRYPTION_KEY` is set to a valid Fernet key in `.env` or exported in the shell:

```bash
export LLM_KEY_ENCRYPTION_KEY="$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
docker compose up -d --build postgres llm
docker compose ps llm
curl -sf http://localhost:8003/healthz
curl -sf http://localhost:8003/readyz
docker compose logs --tail=50 llm
```

## Test & Lint

Run from the monorepo root:

```bash
# DB-free unit, contract, and import-linter tests
uv run pytest services/llm/tests/unit services/llm/tests/contract -v

# Coverage gate (>=80% on domain/ and application/)
uv run pytest --cov=llm_service.domain --cov=llm_service.application --cov-fail-under=80 services/llm/tests/unit services/llm/tests/contract

# Shared ID prefix unit tests (incl. pol_, llg_)
uv run pytest libs/shared/tests/unit/test_ids.py -v

# Full llm suite (requires Postgres 18 on POSTGRES_PORT, default 5433, with CREATE/DROP DATABASE privilege; uses isolated temp DB via conftest.py)
uv run pytest services/llm/tests -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
