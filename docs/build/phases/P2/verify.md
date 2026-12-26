# Phase P2 Verification Report (Round 2)

**Phase P2: VERIFIED**

All Phase P2 regression checks (`make lint`, `tests_lock.py check`, `check_dag.py`, full monorepo `164/164` pytest suite with `LLM_TEST_DATABASE_URL` unset), `>=80%` coverage gates, empty-DB Alembic `upgrade -> downgrade -> upgrade` roundtrip, live `db_llm` preservation check, and Docker Compose health/contract/freshness checks PASS. All 4 findings from the prior P2 verification (`1.4-fix1`, commit `1b55e33cf5afc8426dc69216accf2b8062ef3c9b`, `D-038`) are confirmed fixed, including inside the rebuilt `shubhmanglam-start-llm-1` container.

## Requirement & Acceptance Test Coverage

| Requirement / AT | Test | Result |
| --- | --- | --- |
| `REQ-LLM-001` (uniform sync REST `POST /v1/generate`) | `test_1_3a_14_generate_success_envelope_zero_leak_and_extra_ignore`, `test_1_3a_19_postgres_manage_keys_and_end_to_end_generate` | PASS |
| `REQ-LLM-002` (Controller/Caller/Worker layering) | `test_1_3a_17_import_linter_enforces_llm_service_layer_boundaries`, `make lint` (`lint-imports`: 4/4 kept, 121 files, 521 deps) | PASS |
| `REQ-LLM-003` (Zero-Leak Rule) | `test_1_3a_13_zero_leak_dto_and_pii_zero_logs`, `test_1_3a_14_*`, `test_1_3b_13_*`, `test_1_4_3_*`, `test_1_4_8_*` | PASS |
| `REQ-LLM-004` (7-status `LlmStatus` vocabulary + envelope) | `test_1_3a_15_*`, `test_1_3b_13_*`, `test_1_4_5_non_200_contract_statuses_surfaced_cleanly` (all 8 cases) | PASS |
| `REQ-LLM-005` (5 external providers only) | `test_1_3a_6_default_provider_registry_contains_strictly_five_providers`, `test_1_3a_7_*`, `test_1_3a_8_*` | PASS |
| `REQ-LLM-006` (11 seeded v1 task types + extensible) | `test_1_3a_9_*`, `test_1_3a_18_alembic_schema_roundtrip_and_idempotent_seed`, live `GET /v1/admin/config` (`11` profiles) | PASS |
| `REQ-LLM-007` (independent `Live`/`Offline` chains + `eval-cli`) | `test_1_3a_9_*`, `test_1_3a_19_*`, `test_1_4_1_*`, `test_1_4_2_*`, `test_1_4_8_eval_cli_offline_chain_budget_isolation_and_pii_zero` | PASS |
| `REQ-LLM-008` (per-task defaults & `custom_time_limit_sec` clamping) | `test_1_3a_4_ceiling_and_attempt_timeout_clamping`, `test_1_3a_9_*`, `test_1_4_1_*`, `test_1_4_2_*` | PASS |
| `REQ-LLM-009` (non-streaming, text-only v1) | `test_1_3a_8_*` (`stream=False`), `test_1_3a_14_*` | PASS |
| `REQ-LLM-010` (structured JSON cleanup, validation & retry) | `test_1_3a_2_*`, `test_1_3a_11_*`, `test_1_3a_15_*`, `test_1_4_2_*`, `test_1_4_fix1_7_structured_json_empty_retry_skips_json_fix` | PASS |
| `REQ-LLM-011` (targeted single retries: unsupported option / empty output) | `test_1_3a_10_targeted_single_retries_unsupported_option_and_empty_text`, `test_1_4_fix1_7_structured_json_empty_retry_skips_json_fix` | PASS |
| `REQ-LLM-012` (thinking effort control) | `test_1_3a_7_*`, `test_1_3a_8_*`, `test_1_3a_10_*` | PASS |
| `REQ-LLM-013` (Anthropic prompt reuse `cache_control`) | `test_1_3a_7_anthropic_adapter_prompt_reuse_and_error_mapping`, `test_1_3a_19_*` | PASS |
| `REQ-LLM-014` (ordered failover chain) | `test_1_3b_4_ordered_3_provider_failover_and_all_failed_exhaustion`, `test_1_3b_5_*` | PASS |
| `REQ-LLM-015` (circuit breaker 3→60s + atomic `HALF_OPEN` lease) | `test_1_3b_1_*`, `test_1_3b_6_*`, `test_1_3b_17_postgres_atomic_half_open_lease_and_expiry_reclaim` | PASS |
| `REQ-LLM-016` (task timeouts & loop/retry guards) | `test_1_3a_4_*`, `test_1_3b_4_*`, `test_1_3b_5_*`, `test_1_4_6_*` (`D-014` single HTTP attempt) | PASS |
| `REQ-LLM-017` (`All Providers Failed` + alert) | `test_1_3b_4_*`, `test_1_3b_13_*`, `test_1_4_fix1_7_*` | PASS |
| `REQ-LLM-018` (daily/monthly spend & call budgets, cached-token cost math) | `test_1_3b_2_*`, `test_1_3b_3_*`, `test_1_3b_8_*`, `test_1_3b_18_*`, `test_1_4_fix1_2_openai_compat_cached_tokens_not_double_billed` (openai/groq/cerebras), `test_1_4_fix1_3_gemini_cached_tokens_not_double_billed` | PASS |
| `REQ-LLM-019` (75%/90% alerts, deduped per period) | `test_1_3b_3_*`, `test_1_3b_8_*` | PASS |
| `REQ-LLM-020` (hard stop `429 Budget Exceeded`) | `test_1_3b_3_*`, `test_1_3b_8_*`, `test_1_3b_13_*`, `test_1_3b_18_*` | PASS |
| `REQ-LLM-021` (24h response cache + 15m cleanup worker) | `test_1_3b_2_*`, `test_1_3b_9_*`, `test_1_3b_12_*`, `test_1_3b_19_*` | PASS |
| `REQ-LLM-022` (PII-zero usage logs & stdout logs) | `test_1_3a_13_*`, `test_1_3a_19_*`, `test_1_3b_10_*`, `test_1_3b_16_*`, `test_1_3b_19_*`, `test_1_4_7_*`, `test_1_4_8_*`, live `db_llm.llm_usage_logs` + container logs | PASS |
| `REQ-LLM-023` (upfront input validation `422`) | `test_1_3a_1_*`, `test_1_3a_15_*`, `test_1_4_4_*`, `test_1_4_fix1_5_generate_rejects_empty_or_whitespace_source_tag` (`""`, `"   "`), live `:8003` `422 Invalid Input / Limit Exceeded` | PASS |
| `REQ-LLM-024` (safety refusal `422`, no retry/trip) | `test_1_3a_12_*`, `test_1_3a_15_*` | PASS |
| `REQ-LLM-025` (Fernet-encrypted key store & rotation) | `test_1_3a_5_*`, `test_1_3a_18_*`, `test_1_3a_19_*`, `test_1_3b_14_*`, `test_1_3b_15_*` | PASS |
| `REQ-LLM-026` (safe defaults, `/v1/admin/*`, kill switches, contract alignment) | `test_1_3b_7_*`, `test_1_3b_11_*`, `test_1_3b_13_*`, `test_1_3b_14_*`, `test_1_3b_15_*`, `test_1_4_9_*`, `test_1_4_fix1_4_*`, `test_1_4_fix1_6_*` (16 invalid patches → `422`), live `:8003` admin checks | PASS |
| `AT-LLM-01` (`chat` `200 Success`, zero leak) | `test_1_3a_13_*`, `test_1_3a_14_*`, `test_1_3a_19_*` | PASS |
| `AT-LLM-02` (pure `domain/` + 5 providers only) | `test_1_3a_6_*`, `test_1_3a_17_*`, `make lint` | PASS |
| `AT-LLM-03` (`evaluation` `Offline` routing & budget isolation) | `test_1_3a_9_*`, `test_1_3a_19_*`, `test_1_4_1_*`, `test_1_4_8_*` | PASS |
| `AT-LLM-04` (JSON fence strip, unsupported retry, `502` fallback) | `test_1_3a_2_*`, `test_1_3a_10_*`, `test_1_3a_11_*`, `test_1_3a_15_*`, `test_1_3b_5_*` | PASS |
| `AT-LLM-05` (empty response 1x retry w/ bumped cap) | `test_1_3a_10_*`, `test_1_4_fix1_7_*` | PASS |
| `AT-LLM-06` (Anthropic `>=1024` `cache_control` + `cached_input_tokens`) | `test_1_3a_7_*`, `test_1_3a_19_*` | PASS |
| `AT-LLM-07` (timeout + `503` → Backup 2 / `All Providers Failed`) | `test_1_3b_4_*`, `test_1_3b_13_*` | PASS |
| `AT-LLM-08` (3 failures → `OPEN` skip → 60s `HALF_OPEN` probe) | `test_1_3b_1_*`, `test_1_3b_6_*`, `test_1_3b_17_*` | PASS |
| `AT-LLM-09` (75%/90% alerts once, `429` at `$1.00`) | `test_1_3b_3_*`, `test_1_3b_8_*`, `test_1_3b_18_*` | PASS |
| `AT-LLM-10` (`script_rewrite` 24h cache hit/expiry) | `test_1_3b_9_*`, `test_1_3b_19_*` | PASS |
| `AT-LLM-11` (`paid_reading` PII-zero logs & stdout) | `test_1_3b_10_*`, `test_1_3b_19_*` | PASS |
| `AT-LLM-12` (oversized `422` pre-call; refusal `422` no retry/trip) | `test_1_3a_1_*`, `test_1_3a_12_*`, `test_1_3a_15_*` | PASS |
| `AT-LLM-13` (rotate OpenAI key + disable `evaluation` live) | `test_1_3b_7_*`, `test_1_3b_11_*`, `test_1_3b_15_*` | PASS |
| `llm#fix1` (`1.4-fix1#1`–`#8`: DB isolation, cached cost math, `X-Operator-Id`/metrics alignment, `source_tag`, `422` bounds, empty-retry guard, gates) | `test_1_4_fix1_1_*`, `test_1_4_fix1_2_*`, `test_1_4_fix1_3_*`, `test_1_4_fix1_4_*`, `test_1_4_fix1_5_*`, `test_1_4_fix1_6_*`, `test_1_4_fix1_7_*`, `test_1_4_fix1_8_*` | PASS |
| Regression: `tests_lock.py check` & `check_dag.py` | `python3 .agents/scripts/tests_lock.py check && python3 .agents/scripts/check_dag.py` | PASS (`52 locked test file(s) unchanged`; DAG `OK`) |
| Regression: `make lint` | `ruff check .`, `ruff format --check .` (192 files), `mypy .` (162 files strict), `lint-imports` (4/4 kept, 121 files, 521 deps) | PASS |
| Regression: Full monorepo pytest (`LLM_TEST_DATABASE_URL` unset) | `env -u LLM_TEST_DATABASE_URL LLM_PROVIDER_MODE=fake STORAGE_MODE=fake MEDIA_TEST_DATABASE_URL=.../_verify_p2r2_media uv run pytest -v` | PASS (`164 passed in 33.72s`, 0 failed, 0 skipped; live `db_llm` identical before/after: `keys:2`, `cfg:6`, `logs:3`, `prof:11`; 0 leftover test/verify DBs) |
| Coverage gates (`>=80%`) | `pytest --cov=... --cov-fail-under=80` | PASS (`llm_service.domain`+`application` `95.11%`, 45 passed; `eval_cli` `86.35%`, 15 passed; `media_storage.domain`+`application` `93.01%`, 41 passed) |
| Empty-DB Alembic migration roundtrip | `upgrade head -> downgrade base -> upgrade head` on fresh `_verify_p2r2_mig` (dropped afterward) | PASS (8 tables incl. `alembic_version`, 13 indexes incl. `uq_budget_policy_scope_period`, `idx_kv_store_expires_at`, 3 usage-log indexes, `version_num=0001_initial_llm_tables`) |
| Docker Compose health, container freshness & `eval-cli` CLI | `docker compose ps`, `docker inspect`, `curl /healthz` & `/readyz` on `:8003` & `:8007`, in-container `1.4-fix1` code checks, `uv run eval-cli --help` | PASS (all 3 containers healthy; `llm` rebuilt at `2026-12-26T04:56:13+05:30` with `openai_sub=True`, `gemini_sub=True`, `source_tag MinLen(1)`, `parse_strict_int=True`; startup Alembic + `Application startup complete`; live `:8003` `401`/`403`/`422`/`200` exact) |

## Integration findings
- **LOW (carried forward from P1 — `media-storage` test-DB isolation & `db_media`):** `db_media.service_config` still has `0` rows (from P1 truncation), and `services/media-storage/tests/integration/` does not yet have an isolating `conftest.py` like P2 (`services/llm/tests/integration/conftest.py` and `tools/eval-cli/tests/integration/conftest.py`). Plain `make test` without `MEDIA_TEST_DATABASE_URL` still targets live `db_media` (live `db_llm` is now protected). Does not block P2.
- **LOW (non-blocking residuals from `P2/verify.md` & `1.4-fix1`):**
  - `AdminConfigUseCase.patch_config` (`services/llm/src/llm_service/application/admin_config_use_case.py`) commits `task_profiles`/`budget_policies` via `uow.commit()` before `config_store.patch(...)` on a separate connection (non-atomic across both stores if `config_store.patch` fails).
  - Circuit-breaker failure-count update in `generate_use_case.py` uses read-modify-write JSON state (concurrent failures could drop an increment or emit `llm_circuit_open` twice; `HALF_OPEN` single-probe lease itself is atomic SQL). Low impact at v1 2–3 concurrent chats.
  - Upfront `call_count` reservation (`D-025`) stays incremented even when every provider in the chain is skipped pre-call.
  - Timeout ordering (`default_timeout_sec <= max_timeout_sec <= request_ceiling_sec`) is not validated in `resolve_task_profile` (deferred `1.4-fix1` quality finding `#8`).
  - `_pg_base_url` / `_create_test_database` / `_drop_test_database` / `_targets_live_db_llm` are duplicated across `services/llm/tests/integration/conftest.py` and `tools/eval-cli/tests/integration/conftest.py` (deferred `1.4-fix1` quality finding `#2`).
  - `docker-compose.yml` defaults `LLM_KEY_ENCRYPTION_KEY` to `""` and `.env.example` has a non-Fernet placeholder, so fresh setups fail fast in `FernetCipher` until `.env` sets a real Fernet key.
  - `AnthropicAdapter` sets `supports_structured_output=False` without injecting schema instructions; callers using `structured_json` must include schema guidance in `instructions`/`inputs`.
- **INFO (`.gitignore` masks `docs/build/` artifacts):** `.gitignore:13` contains unanchored `build/`, which silently ignores new files under `docs/build/` (e.g., `docs/build/phases/P2/verify.md`, `docs/build/phases/P2/1.4-fix1/report.md`). Existing `dag.json`, `state.json`, and `card.md` are tracked only because they were added previously. Consider anchoring to `/build/` if build docs should be version-controlled.
- **INFO (live stack state & uncommitted `state.json`):** `shubhmanglam-start-llm-1` is currently running with **`LLM_PROVIDER_MODE=real`** (matching `docker-compose.yml` default per `D-009`), with `db_llm` holding `gemini | ...fTSg | active` (`system_seed`), `groq | ...-key | active` (`op_smoke`), `6` `service_config` rows (`global_enabled=true`, `offline_mode_enabled=true`, 7 pricing models matching `llm.md` §12 verbatim incl. `cerebras/llama3.3-70b`), `11` task profiles, `4` budget policies, and `3` PII-safe `llg_` usage logs.
- **INFO (cross-service contract alignment):** `llm.yaml`, `tools/eval-cli/src/eval_cli/client.py`, `docs/tech/services/voice-speech.md` (`script_rewrite`, `Live`, `source_tag="voice-speech"`, `max_output_length=2500`, `custom_time_limit_sec<=45`, HTTP timeout `<=50s`), and `docs/tech/services/conversation-brain.md` (`50s`/`130s` above `45s`/`120s` ceilings) align cleanly. Live `GET /v1/admin/metrics` returned the exact 10 `llm.yaml` fields; `GET /v1/admin/config` and `GET /v1/admin/metrics` returned `401` (no key) and `403` (no `X-Operator-Id`); `POST /v1/generate` returned `401` (no key) and `422 Invalid Input / Limit Exceeded` (empty `source_tag`, pre-call).

## Unapproved choices
- All `1.4-fix1` changes match `D-038` verbatim.
- Carried over from round 1 (minor workspace tooling consistent with `D-029`/`D-037`, no dedicated `D-` entry): root `pyproject.toml` `llm-service` entry in `[dependency-groups] dev` / `[tool.uv.sources]`, plus `explicit_package_bases = true`, `namespace_packages = true`, `mypy_path`, and `addopts = ["--import-mode=importlib"]`. No new unapproved dependencies, behaviors, or design choices found.

## Not checked
- Valid `POST /v1/generate` against live `shubhmanglam-start-llm-1` (intentionally skipped because the running container is in `LLM_PROVIDER_MODE=real` and automated verification never touches real external providers).
- Real external provider API calls (`anthropic`, `openai`, `gemini`, `groq`, `cerebras`).
- Real `ALERT_WEBHOOK_URL` webhook delivery (`ALERT_WEBHOOK_URL` unset; `StdoutJsonAlertSink` verified).
- Clean-volume `docker compose down -v && docker compose up -d --build` (skipped to preserve live `db_llm` data including `gemini ...fTSg` and `groq ...-key`).
- Plain `make test` without `MEDIA_TEST_DATABASE_URL` override (avoided because P1 `media-storage` integration tests still truncate live `db_media`).
- Downstream calls from `voice-speech` (P5) and `conversation-brain` (P6–P8) (not built yet; verified against specs and `llm.yaml` only).
- `1.3a#20` live provider smoke check (human check).

## Human checks
1. Confirm `shubhmanglam-start-llm-1` is intentionally running with `LLM_PROVIDER_MODE=real` and note whether `gemini | ...fTSg` (`system_seed`) is a real API key (and `groq | ...-key` is a smoke-test placeholder that should be replaced or disabled before running `Offline` real calls).
2. Optional real-provider smoke check (`1.3a#20`): against running `llm` (`LLM_PROVIDER_MODE=real`), send a single `POST http://127.0.0.1:8003/v1/generate` with `task_type="chat"`, `X-Internal-Api-Key`, and `X-Caller-Service`, verifying HTTP `200 Success`, positive token counts, exact non-double-billed cost on cached calls, and zero provider/model/key leaks in response or stdout logs.
3. Optional clean-volume Compose bootstrap check (only on a disposable environment, as `down -v` deletes stored DB keys): ensure `.env` sets a valid Fernet `LLM_KEY_ENCRYPTION_KEY`, run `docker compose up -d --build postgres media-storage llm`, verify `/readyz` `200` on `:8003` and `:8007`, and verify `SELECT count(*) FROM service_config;` returns `6` in `db_llm` and `10` in `db_media`.
4. Commit pending `docs/build/state.json` (plus `docs/build/phases/P2/verify.md` and `P2` phase status update once approved). Optionally anchor `build/` → `/build/` in `.gitignore` if you want `docs/build/phases/**` tracked in git.

## Proposed DAG changes
- None required for Phase P2 (ready to mark P2 `verified` upon user approval).
- Optional future hygiene (not blocking P2): add a `conftest.py` isolated test-DB guard to `services/media-storage/tests/integration/` (matching `1.4-fix1`) — could be folded into P10 or a standalone P1 maintenance task so plain `make test` never truncates live `db_media`.
- Tasks to mark `stale`: none.
