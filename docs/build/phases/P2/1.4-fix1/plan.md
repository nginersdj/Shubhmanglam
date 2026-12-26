# Task 1.4-fix1 — Implementation Plan

Task: `1.4-fix1` — `llm` Test-DB Isolation, Cached-Token Cost Math, Contract Alignment & Validation Hygiene
Phase: `P2` (`llm` Service & Offline Eval CLI)
Decision: `D-038`
Cases: [cases.md](file:///media/jaindev/Extreme%20SSD1/PROJECTS/shubhmanglam-start/docs/build/phases/P2/1.4-fix1/cases.md)

## Files to Create or Change (by Layer)

### Contracts & Service Docs (`docs/tech/`)
- `docs/tech/contracts/api/llm.yaml` — Change `GET /v1/admin/config` and `GET /v1/admin/metrics` parameter from `OperatorIdHeader` (`required: false`) to `OperatorIdHeaderRequired` (`required: true`), matching `D-007`, `D-038`, `shared/auth.py`, and locked `test_1_3b_14`.
- `docs/tech/services/llm.md` — Update §5.4 (`GET /v1/admin/metrics`) to document `X-Admin-Api-Key` + `X-Operator-Id` and align the v1 response breakdown list with `llm.yaml` (`by_task_type`, `by_status`, `circuit_breakers`; note `by_execution_mode`/`by_source_tag`/`by_provider_used` deferred post-v1 per `D-038`).

### `services/llm/` — `domain/`
- `services/llm/src/llm_service/domain/rules.py`
  - Add whitespace/empty `source_tag` validation in `validate_generate_command` (raises `InvalidInputError` → `422 Invalid Input / Limit Exceeded`).
  - Strengthen `validate_admin_config_patch_values` (and add a pure helper `validate_task_profile_patch_fields`) to strictly validate integer/float types (rejecting booleans and non-numeric strings with `InvalidInputError` instead of uncaught `ValueError`/`TypeError` → `500`), enforce positive bounds (`default_timeout_sec >= 1`, `max_timeout_sec >= 1`, `request_ceiling_sec >= 5`, `default_max_output_tokens >= 1`, `max_input_chars >= 1`, `cache_ttl_sec >= 1`), `default_variability` in `[0.0, 1.0]`, `max_spend_usd_micros >= 0`, `max_call_count >= 0`, and `warn_threshold_1_pct` / `warn_threshold_2_pct` in `1..99` with `warn_threshold_1_pct < warn_threshold_2_pct`.

### `services/llm/` — `application/`
- `services/llm/src/llm_service/application/admin_config_use_case.py`
  - Route task-profile and budget-policy numeric parsing through the strict `domain/rules.py` validators so invalid types/bounds always raise `InvalidInputError` (`422`), never `500`.
- `services/llm/src/llm_service/application/generate_use_case.py`
  - In `_try_provider`, after the single bumped empty-output retry, if `response.text` is still empty/whitespace-only, raise `ProviderUnavailableError` immediately instead of passing `""` into `_validate_or_retry_structured_json` (prevents a 3rd same-provider JSON-fix retry on `""` and avoids misclassifying empty output as `502 Formatting Error`).

### `services/llm/` — `api/`
- `services/llm/src/llm_service/api/schemas.py`
  - Enforce `min_length=1` on `GenerateRequest.source_tag` (`Field(default="whatsapp", min_length=1)`), matching `llm.yaml:48`.

### `services/llm/` — `adapters/`
- `services/llm/src/llm_service/adapters/providers/_openai_compat.py`
  - Subtract `cached_tokens` from `prompt_tokens`: `input_tokens = max(0, total_prompt_tokens - cached_tokens)` so OpenAI/Groq/Cerebras cached prompt tokens are never double-billed by `calculate_attempts_cost_micros`.
- `services/llm/src/llm_service/adapters/providers/gemini_adapter.py`
  - Subtract `cached_input_tokens` from `promptTokenCount`: `input_tokens = max(0, total_prompt_tokens - cached_input_tokens)` so Gemini cached prompt tokens are never double-billed.

### Test-DB Isolation Fixtures (`services/llm/tests/` & `tools/eval-cli/tests/`)
- `services/llm/tests/integration/conftest.py` (new) — Session-scoped `autouse=True` fixture that creates an isolated Postgres test database (`db_llm_test`) on the local Postgres instance whenever `LLM_TEST_DATABASE_URL` is unset (or refuses to run against `db_llm` unless explicitly opted in), sets `LLM_TEST_DATABASE_URL` to that isolated DB for the session, and drops the temporary DB + restores env in teardown. Leaves all 3 locked integration test files untouched.
- `tools/eval-cli/tests/integration/conftest.py` (new) — Same isolated `db_llm_test` session fixture so running `tools/eval-cli/tests/integration/` standalone or via `make test` never truncates live `db_llm`.

### New Locked Tests (written in Step 2 `test-design`, new chat)
- `services/llm/tests/unit/test_cached_cost_and_empty_retry.py` (`1.4-fix1#2`, `1.4-fix1#3`, `1.4-fix1#7`)
- `services/llm/tests/contract/test_llm_fix1_contract.py` (`1.4-fix1#4`, `1.4-fix1#5`, `1.4-fix1#6`)
- `services/llm/tests/integration/test_db_isolation_integration.py` (`1.4-fix1#1`, `1.4-fix1#8`)

## Contracts, Tables & Migrations Involved
- **Contracts:** `docs/tech/contracts/api/llm.yaml` (`X-Operator-Id` required on admin GETs), `docs/tech/services/llm.md` §5.4 (align auth + v1 metrics breakdowns).
- **Tables / Migrations:** None (no schema or Alembic migration changes).

## Order of Work
1. **Test writing (`test-design` Step 2, new chat):** Write and lock the new unit, contract, and integration tests for `1.4-fix1#1`–`1.4-fix1#8`; confirm they fail for missing fixes before implementation.
2. **Contract & doc alignment:** Update `docs/tech/contracts/api/llm.yaml` and `docs/tech/services/llm.md` §5.4.
3. **Adapter cost math fixes:** Update `_openai_compat.py` and `gemini_adapter.py` cached-token subtraction.
4. **Domain, API & application validation/retry hygiene:** Update `domain/rules.py`, `api/schemas.py`, `application/admin_config_use_case.py`, and `application/generate_use_case.py`.
5. **Test-DB isolation fixtures:** Add `services/llm/tests/integration/conftest.py` and `tools/eval-cli/tests/integration/conftest.py`.
6. **Verify:** Run `test-runner` (full P2 suite + coverage `>=80%` + `make lint` + `tests_lock.py check` + verify live `db_llm` untouched), then `quality-reviewer`.

## Open Questions
None — all design decisions are settled in `D-038`.

## Deliberately Not Done (Out of Scope for `1.4-fix1`)
- Unlocking or refactoring the 3 existing locked P2 integration test files (deferred per `D-038`; `conftest.py` isolates them without modifying locked tests).
- Adding `by_execution_mode`, `by_source_tag`, `by_provider_used` to `GET /v1/admin/metrics` (deferred post-v1 per `D-038`).
- Isolating `services/media-storage/` `db_media` tests (outside `1.4-fix1` folders; track in P10 or a separate `media-storage` follow-up).
- Other LOW items from `verify.md` (`PATCH /v1/admin/config` cross-connection atomicity, circuit-breaker concurrent increment race, upfront `call_count` rollback when all providers skipped, `.env.example` Fernet placeholder).
