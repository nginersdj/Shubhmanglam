# Task 1.3a — Implementation Plan (`llm` Schema, Fernet Keys, 5 Provider Adapters & Core Generation)

## 1. Files to Create or Change (by Layer)

### Shared & Workspace Wiring (`libs/shared/`, `pyproject.toml`, `uv.lock`)
- `libs/shared/src/shared/ids.py`: add `"pol_"` and `"llg_"` to `ALLOWED_PREFIXES` (`D-036`).
- `libs/shared/tests/unit/test_ids.py`: unlock, add assertions for `"pol_"` and `"llg_"` prefixes, and re-lock during test-writing (`D-036`).
- `pyproject.toml`:
  - Add `llm-service` (`[tool.uv.sources] llm-service = { workspace = true }`) and `types-jsonschema>=4.23` to `[dependency-groups] dev` (`D-036`).
  - Add `"llm_service"` to `[tool.importlinter] root_packages` and add two `[[tool.importlinter.contracts]]` rules enforcing `llm_service.domain` and `llm_service.application` purity (`REQ-LLM-002`, `AT-LLM-02`, `D-011`).
- `uv.lock`: updated via `uv sync` after adding `services/llm/` and `jsonschema`/`cryptography`/`types-jsonschema`.

### Service Packaging & Migrations (`services/llm/`)
- `services/llm/pyproject.toml`: package `llm-service` (`src/llm_service`), dependencies: `alembic>=1.14`, `cryptography>=44.0`, `jsonschema>=4.23`, `pydantic-settings>=2.7`, `shared`, `uvicorn>=0.34`.
- `services/llm/alembic.ini` & `services/llm/alembic/env.py`: async SQLAlchemy 2.1 Alembic runner targeting `db_llm`.
- `services/llm/alembic/versions/0001_initial_llm_tables.py`: creates all 7 `db_llm` tables and indexes (`llm.md` §4.1–4.7).

### Domain Layer (`services/llm/src/llm_service/domain/` — zero I/O, zero FastAPI/SQLAlchemy/httpx)
- `entities.py`: `ProviderName` enum (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`), `ExecutionMode` (`Live`, `Offline`), `OutputFormat` (`plain_text`, `structured_json`), `ThinkingEffort` (`off`, `low`, `medium`), `KeyStatus` (`active`, `disabled`), `LlmStatus` (exact 7-status vocabulary), frozen dataclasses (`ChainTarget`, `TaskProfile`, `ProviderKeyRecord`, `BudgetPolicy`, `UsageLogEntry`, `ModelPricing`, `InputMessage`).
- `errors.py`: subclasses of `shared.DomainError` mapped to exact `LlmStatus` and HTTP codes (`InvalidInputError` `422`, `ProviderRefusedError` `422`, `BudgetExceededError` `429`, `FormattingError` `502`, `ServiceDisabledError` `503`, `AllProvidersFailedError` `503`, `KeyNotFoundError` `404`), plus internal sanitized provider errors (`ProviderTimeoutError`, `ProviderRateLimitError`, `ProviderUnavailableError`, `ProviderRefusalError`, `ProviderUnsupportedOptionError`, `ProviderAuthError`).
- `rules.py`:
  - Upfront input validation (`validate_generate_request`: non-empty `instructions`/`inputs`/message content, `output_schema` required for `structured_json`, known `task_type`, `total_chars <= max_input_chars`).
  - Effective request ceiling & per-attempt timeout clamping (`[5, task_profile.request_ceiling_sec]`, `min(default_timeout_sec, remaining_deadline)`, `< 2s` stop guard).
  - Structured JSON fence/prose extraction (outermost `{...}` or `[...]`) + `jsonschema` validation against `output_schema` (`REQ-LLM-010`, `D-025`, `D-036`).
  - Token-to-USD-micros cost calculator + multi-attempt accumulator + unpriced-model detection (`llm.md` §6.1, §12).
  - Key fingerprint formatter (`...<last4>`).
  - Seed definitions for all 11 v1 task profiles, 4 default budget policies, default `service_config`, and default `model_pricing_usd_per_1m_tokens` (`llm.md` §12).

### Ports Layer (`services/llm/src/llm_service/ports/`)
- `crypto.py`: `SecretCipher` Protocol (`encrypt`, `decrypt`).
- `providers.py`: `LlmProviderAdapter` Protocol, `ProviderCallRequest`, `ProviderCallResponse`, `ProviderRegistry` (strictly 5 external providers).
- `repositories.py`: `TaskProfileRepo`, `ProviderKeyRepo`, `BudgetPolicyRepo`, `UsageLogRepo`, `LlmUnitOfWork` Protocols.

### Application Layer (`services/llm/src/llm_service/application/` — no FastAPI/SQLAlchemy/httpx)
- `dto.py`: `GenerateCommand`, `GenerateResult`, `UpsertProviderKeyCommand`, `ProviderKeyMetadataResult`.
- `manage_keys_use_case.py`: `ManageKeysUseCase.upsert_key` (encrypt via `SecretCipher`, compute `...<last4>`, upsert/rotate active key, disable existing key, `404` when disabling missing provider).
- `generate_use_case.py`: `GenerateUseCase.execute`:
  - Loads task profile & pricing config (via `RuntimeConfigStore` + `TaskProfileRepo`).
  - Validates input upfront (logs PII-safe `Invalid Input / Limit Exceeded` and raises `422` on failure).
  - Selects `live_chain_json` or `offline_chain_json` primary active provider, applies profile defaults & ceiling clamping, decrypts API key in memory only.
  - Invokes provider adapter with `thinking_effort` and prompt reuse (`REQ-LLM-012`, `REQ-LLM-013`).
  - Executes targeted single retries: `ProviderUnsupportedOptionError` strip once, empty output `min(int(max_out * 1.5), 16384)` once, and 1 same-provider JSON-fix retry on structured output parse/schema failure (`REQ-LLM-010`, `REQ-LLM-011`, `D-025`).
  - On `ProviderRefusalError`: no blind retry, logs `Refused / Blocked by Provider`, raises `422`.
  - Sums billable tokens/cost across all attempts, emits `llm_unpriced_model` alert via `AlertSink` if model unpriced, persists PII-safe `llm_usage_logs` row (`llg_...`) in `LlmUnitOfWork`, emits PII-safe `structlog` JSON completion log, and returns `GenerateResult` (zero provider/model/key fields).

### Adapters Layer (`services/llm/src/llm_service/adapters/`)
- `crypto/fernet_cipher.py`: `FernetCipher` using `cryptography.fernet.Fernet`.
- `db/models.py`: SQLAlchemy 2.1 ORM models for all 7 tables in `db_llm`.
- `db/repositories.py`: async SQLAlchemy repository implementations (`TaskProfileRepo`, `ProviderKeyRepo`, `BudgetPolicyRepo`, `UsageLogRepo`).
- `db/uow.py`: async `SqlAlchemyLlmUnitOfWork`.
- `db/seed.py`: idempotent startup seeder for `service_config`, 11 `llm_task_profiles`, 4 `llm_budget_policies`, and optional env-var provider keys (encrypted via `FernetCipher`).
- `providers/anthropic_adapter.py`: Anthropic Messages API (`httpx.AsyncClient`), attaches `cache_control: {"type": "ephemeral"}` when `len(instructions) >= 1024`, parses `cache_read_input_tokens`, maps errors strictly to internal provider exceptions.
- `providers/openai_adapter.py`: OpenAI Chat Completions API (`response_format` JSON schema, `reasoning_effort`, `stream=False`).
- `providers/gemini_adapter.py`: Google Gemini `generateContent` API (`responseMimeType`, `responseSchema`, `thinkingConfig`).
- `providers/groq_adapter.py`: Groq OpenAI-compatible API (`stream=False`).
- `providers/cerebras_adapter.py`: Cerebras OpenAI-compatible API (`stream=False`).
- `providers/fake_provider.py`: deterministic `FakeProviderAdapter` supporting scripted responses (success, fenced/invalid JSON, empty output, refusal, unsupported option, timeout, rate limit, auth error, 5xx) and call recording.

### API Layer & Composition Root (`services/llm/src/llm_service/`)
- `settings.py`: `LlmSettings` (`pydantic-settings`) matching `llm.md` §12 env vars.
- `api/schemas.py`: Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) matching `docs/tech/contracts/api/llm.yaml` (`GenerateRequest`, `GenerateData`, `InputMessageDTO`).
- `api/router.py`: `POST /v1/generate` with `verify_internal_api_key`, `X-Caller-Service`, `X-Trace-Id`, `X-Turn-Id` binding and uniform `ApiResponse` envelope.
- `api/health_router.py`: `GET /healthz` and `GET /readyz` (`SELECT 1` on `db_llm` + Fernet cipher readiness check).
- `bootstrap.py`: composition root wiring engine, session factory, `RuntimeConfigStore`, `AlertSink`, `FernetCipher`, `ProviderRegistry` (`real` vs `fake` per `LLM_PROVIDER_MODE`), idempotent startup seed, and use cases.
- `main.py`: FastAPI app factory, lifespan, `register_exception_handlers`, router registration.

### Tests (`services/llm/tests/`)
- `unit/`: tests for `1.3a#1`–`1.3a#13` (domain rules, Fernet/keys, provider registry, all 5 adapters via `httpx.MockTransport`, `GenerateUseCase` with `FakeProviderAdapter`).
- `contract/`: tests for `1.3a#14`–`1.3a#17` (`POST /v1/generate` envelope/auth/status codes, `/healthz`/`/readyz`, `import-linter`).
- `integration/`: tests for `1.3a#18`–`1.3a#19` (Alembic `upgrade -> downgrade -> upgrade`, idempotent startup seed, real `db_llm` round-trip; fixture cleans up and re-seeds `db_llm` on teardown).

---

## 2. Contracts, Tables & Migrations Involved

- **API Contract:** `docs/tech/contracts/api/llm.yaml` (`POST /v1/generate`, `GET /healthz`, `GET /readyz`, `GenerateEnvelope`, `ErrorEnvelope`, `LlmStatus`, `ProviderName`).
- **Ownership Contract:** `docs/tech/contracts/ownership.md` (`db_llm` exclusive ownership).
- **Database & Migration:** `db_llm` (`0001_initial_llm_tables.py`) creating all 7 tables:
  1. `llm_provider_keys`
  2. `llm_task_profiles`
  3. `llm_budget_policies` (+ unique index `uq_budget_policy_scope_period`)
  4. `llm_budget_counters`
  5. `llm_usage_logs` (+ 3 indexes)
  6. `kv_store` (+ partial index `idx_kv_store_expires_at`, aligned with `D-030`)
  7. `service_config`

---

## 3. Order of Work

1. Update `libs/shared/src/shared/ids.py` (`pol_`, `llg_`), create `services/llm/pyproject.toml`, update root `pyproject.toml` (`llm-service`, `types-jsonschema`, `import-linter` contracts), and run `uv sync`.
2. Implement `domain/` (`entities.py`, `errors.py`, `rules.py`) and `ports/` (`crypto.py`, `providers.py`, `repositories.py`).
3. Implement `adapters/crypto/fernet_cipher.py` and `adapters/providers/*` (all 5 real adapters + `fake_provider.py`).
4. Implement `adapters/db/` (`models.py`, `repositories.py`, `uow.py`, `seed.py`) and Alembic migration `0001_initial_llm_tables.py`.
5. Implement `application/` (`dto.py`, `manage_keys_use_case.py`, `generate_use_case.py`).
6. Implement `settings.py`, `api/` (`schemas.py`, `router.py`, `health_router.py`), `bootstrap.py`, and `main.py`.
7. Run test loop (`test-runner` subagent, up to 3 rounds), `make lint`, coverage check (`>=80%` on `domain/` & `application/`), and `quality-reviewer`.

---

## 4. Open Questions

*(None — `D-036` resolved `pol_`/`llg_` ID prefixes, `1.3a.folders`, and `jsonschema` + `types-jsonschema`.)*

---

## 5. Deliberately Not Being Done in `1.3a` (Deferred to `1.3b` & `1.4`)

- Multi-provider backup failover loop (`Primary → Backup 1 → Backup 2`) and `All Providers Failed` exhaustion handling (`REQ-LLM-014`, `016`, `017`, `AT-LLM-07` → `1.3b`).
- Per-provider circuit breaker (`3` failures → `60s` cooldown, atomic `OPEN → HALF_OPEN` SQL lease, `ProviderAuthError` immediate trip) (`REQ-LLM-015`, `AT-LLM-08` → `1.3b`).
- Daily/monthly budget policy enforcement, upfront `call_count` reservation, 75%/90% alerts, and `429 Budget Exceeded` hard stop (`REQ-LLM-018`–`020`, `AT-LLM-09` → `1.3b`).
- 24h `KeyValueStore` response caching (`from_cache=true`) and 15m expired-KV cleanup worker (`REQ-LLM-021`, `AT-LLM-10`, `worker/` → `1.3b`).
- Admin HTTP endpoints (`GET/PATCH /v1/admin/config`, `PUT /v1/admin/provider-keys`, `GET /v1/admin/metrics`) and 3-level kill switches (`REQ-LLM-026`, `AT-LLM-13` → `1.3b`).
- `services/llm/Dockerfile` and `docker-compose.yml` service entry (`1.3b`).
- `tools/eval-cli/` offline evaluation CLI (`1.4`).
