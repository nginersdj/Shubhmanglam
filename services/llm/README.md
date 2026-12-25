# `llm` Service

Centralized, provider-agnostic LLM Gateway microservice (`:8003`, `db_llm`) for Shubhmanglam v1. Routes requests strictly by `task_type` and `execution_mode` (`Live` vs. `Offline`) across 5 external API providers (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`), enforcing the Zero-Leak Rule (no provider name, model ID, or API key returned to callers) and PII-safe logging.

## Scope

### Implemented in Phase P2 — Task `1.3a`
- Alembic schema (`db_llm`, `0001_initial_llm_tables.py`): `llm_provider_keys`, `llm_task_profiles`, `llm_budget_policies` (`uq_budget_policy_scope_period`), `llm_budget_counters`, `llm_usage_logs` (3 indexes), `kv_store` (partial expiry index), and `service_config`.
- Idempotent startup seeding (`seed_defaults`): `service_config` (including `model_pricing_usd_per_1m_tokens`), all 11 v1 `llm_task_profiles`, 4 default `llm_budget_policies`, and optional env-var provider API keys encrypted with Fernet (`LLM_KEY_ENCRYPTION_KEY`).
- `FernetCipher` (`cryptography.fernet.Fernet`) + `ManageKeysUseCase` (encrypt, upsert, rotate, disable existing key, `404` when disabling a missing provider).
- 5 external provider adapters (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`) behind `LlmProviderAdapter` + deterministic `FakeProviderAdapter` for tests (`LLM_PROVIDER_MODE=fake`).
- Core `GenerateUseCase` (`POST /v1/generate`): upfront validation, `Live`/`Offline` chain selection (primary active keyed target), `custom_time_limit_sec` ceiling clamping (`[5, request_ceiling_sec]`, `< 2s` stop guard), Anthropic `cache_control` prompt reuse (`len(instructions) >= 1024`), targeted single retries (unsupported option stripped once, empty output `1.5x` cap up to `16384`), structured JSON fence/prose cleanup + `jsonschema` validation + 1 same-provider JSON-fix retry, safety refusal mapping (`422`, no blind retry), multi-attempt integer USD-micros cost calculation (`llm_unpriced_model` alert if unpriced), and PII-safe `llm_usage_logs` (`llg_...`) + `structlog` JSON logs.
- `GET /healthz` and `GET /readyz` (verifies Fernet encrypt/decrypt round-trip and `SELECT 1` on `db_llm`).
- `import-linter` contracts enforcing `llm_service.domain` and `llm_service.application` layer boundaries.

### Deferred to Tasks `1.3b` & `1.4`
- Ordered multi-provider failover loop (`Primary -> Backup 1 -> Backup 2`) and `All Providers Failed` exhaustion alerts (`1.3b`).
- Postgres `KeyValueStore` circuit breaker (`3` failures -> `60s` cooldown, atomic `OPEN -> HALF_OPEN` lease, immediate trip on `ProviderAuthError`) (`1.3b`).
- Daily/monthly budget enforcement, upfront `call_count` reservation, 75%/90% alerts, and `429 Budget Exceeded` hard stop (`1.3b`).
- Optional 24h response caching (`from_cache=true`) and 15-minute expired-KV cleanup worker (`worker/`) (`1.3b`).
- Admin HTTP routes (`GET/PATCH /v1/admin/config`, `PUT /v1/admin/provider-keys`, `GET /v1/admin/metrics`) and 3-level kill switches (`1.3b`).
- `services/llm/Dockerfile` and `docker-compose.yml` service entry (`1.3b`).
- `tools/eval-cli/` offline evaluation CLI (`1.4`).

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` (echoed on envelopes; mints `trc_...` if omitted) and `X-Turn-Id` (bound to structured logs) are optional.

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/generate` | Internal | `application/json` (`GenerateRequest`, `extra="ignore"`): `task_type`, `execution_mode` (`Live` \| `Offline`), `instructions`, `inputs`, optional `expected_output_format` (`plain_text` \| `structured_json`), `output_schema` (required for `structured_json`), `variability` (`[0.0, 1.0]`), `max_output_length` (`>= 1`), `custom_time_limit_sec` (`>= 1`), `allow_response_caching`, `source_tag` (default `"whatsapp"`). Returns `ApiResponse[GenerateData]` with `result_text`, `result_json`, `from_cache`, `input_tokens`, `output_tokens`, `estimated_cost_usd_micros`, `latency_ms` (zero provider/model/key fields). |
| `GET /healthz` | None | Process liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe verifying Fernet cipher round-trip and `db_llm` connectivity (`200 {"status": "ready"}` or `503 {"status": "unavailable"}`). |

`LlmStatus` HTTP mapping (uniform `ApiResponse` envelope): `Success` (`200`), `Invalid Input / Limit Exceeded` (`422`), `Refused / Blocked by Provider` (`422`), `Budget Exceeded` (`429`), `Formatting Error` (`502`), `Service Disabled` (`503`), `All Providers Failed` (`503`). Validation errors strip raw `input` values so prompts/secrets are never echoed.

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm` | Async Postgres DSN for `db_llm` (host default per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal service key — read directly from `os.environ` by `shared.auth` |
| `ADMIN_API_KEY` | `""` | Separate admin API key (reserved for `/v1/admin/*` in `1.3b`) — read directly from `os.environ` by `shared.auth` |
| `LLM_KEY_ENCRYPTION_KEY` | `""` | Required URL-safe base64 32-byte Fernet key used to encrypt/decrypt `llm_provider_keys` |
| `ANTHROPIC_API_KEY` | `""` | Optional startup seed for Anthropic (encrypted at rest; ignored if row already exists) |
| `OPENAI_API_KEY` | `""` | Optional startup seed for OpenAI |
| `GEMINI_API_KEY` | `""` | Optional startup seed for Google Gemini |
| `GROQ_API_KEY` | `""` | Optional startup seed for Groq |
| `CEREBRAS_API_KEY` | `""` | Optional startup seed for Cerebras |
| `LLM_PROVIDER_MODE` | `real` | `real` (external REST APIs) or `fake` (`FakeProviderAdapter` for offline dev/tests); unknown values fail fast |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Reserved in `LlmSettings` (currently `shared.logging.configure_logging` logs at `INFO`) |
| `PORT` | `8003` | Uvicorn listen port |
| `LLM_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for Postgres integration tests (otherwise built from `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` defaulting to `localhost:5433`) |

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

`llm_service.main` exposes a factory (`create_app`), so pass `--factory` to `uvicorn`. Lifespan runs `seed_defaults()` against `db_llm`. Run migrations first:

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
LLM_KEY_ENCRYPTION_KEY="$(uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm \
LLM_PROVIDER_MODE=fake \
  uv run uvicorn --factory llm_service.main:create_app --host 0.0.0.0 --port 8003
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

# Full llm suite (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest services/llm/tests -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
