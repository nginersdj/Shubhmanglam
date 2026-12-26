# Task Report — 2.3c (`voice-speech` 180s Failover, Daily Budgets, Kill Switches, Admin & Cleanup Worker)

## Round 1 — FAIL (`test-runner` `644040b3-9ae4-4974-b067-954ca19e4956`)

- **Test lock:** PASS (`OK: 80 locked test file(s) unchanged`)
- **Import-linter:** PASS (`Contracts: 8 kept, 0 broken.`)
- **Ruff lint / format:** FAIL (`51` lint errors, `7` unformatted files)
- **Mypy strict:** FAIL (`6` errors in `3` files)
- **Task 2.3c tests:** `9 passed, 9 failed`
  - Unit (`test_failover_budgets_admin.py`): 8 passed (`2.3c#1` stt & tts, `#5`, `#6`, `#7`, `#8`, `#11`, `#12`), 5 failed (`#2`, `#3`, `#4`, `#9`, `#10`).
  - Contract (`test_admin_and_deploy_contract.py`): 1 passed (`#17`), 1 failed (`#13`).
  - Integration (`test_budgets_admin_cleanup_integration.py`): 0 passed, 3 failed (`#14`, `#15`, `#16` — Postgres unreachable on `127.0.0.1:5433` in sandbox).
- **Full unit + contract suite:** `199 passed, 6 failed` (0 regressions in earlier tasks/phases; all 6 failures are in `2.3c`).
- **Coverage (`voice_speech.domain` + `voice_speech.application`, unit+contract):** `87%`.

### Root Causes & Status
1. `ManageConfigUseCase.patch_config` called `.update()` instead of `RuntimeConfigStore.patch()` — **fixed in code**; **locked test** `test_failover_budgets_admin.py:506,822` also calls `.update()` and needs approval to fix.
2. Retry loop exited 2s early when `backoff_sec >= remaining_after` (`178s < 180s`) — **fixed in code** (clamped sleep to `min(backoff_sec, remaining_after)`).
3. `test_2_3c_13` expects `422` for missing `X-Operator-Id`, whereas `shared.auth.verify_admin_api_key` returns `403 Forbidden` (consistent with `media-storage`, `llm`, `orders-payments`, and `voice-speech.yaml`) — **needs user decision / locked test approval**.
4. Postgres on `127.0.0.1:5433` unavailable in sandbox (`2.3c#14`–`#16`) — **environment blocker**.

## Round 2 — Unit/Contract/Lint/Mypy PASS (`test-runner` `ca733d93-1137-446f-98bc-6e073fb45978`)

- **Test lock:** PASS (`OK: 80 locked test file(s) unchanged`)
- **Ruff check / format:** PASS (`All checks passed!`, `415 files already formatted`)
- **Import-linter:** PASS (`Contracts: 8 kept, 0 broken.`)
- **Mypy strict:** FAIL on 1 annotation in `test_admin_and_deploy_contract.py:88` (`bad_patch: dict[str, object]`) → **fixed** with `bad_patches: list[dict[str, object]]`, re-locked, and re-verified (`Success: no issues found in 296 source files`).
- **2.3c unit & contract tests:** PASS (`15 passed in 0.52s`)
- **Full unit + contract suite:** PASS (`213 passed in 2.24s`)
- **Coverage (`voice_speech.domain` + `voice_speech.application`):** PASS (`92%` vs `80%` threshold)
- **2.3c integration tests (`2.3c#14`–`#16`):** **deferred-to-host** (Postgres `127.0.0.1:5433` is up on host per coordinator, blocked only by worktree sandbox).

## Quality Review (`quality-reviewer` `9d9d1e65-437a-4413-b582-c3945a08c38a`)

No files were modified during review. 9 findings identified for user/coordinator triage (none applied automatically):
1. **risk** — `docker-compose.yml` passes `NAVANA_BASE_URL` (ignored by `ProviderRegistry.from_settings`) and empty `BOLNA_BASE_URL` default overrides `https://api.bolna.ai`; omits `NAVANA_STT_BASE_URL`, `NAVANA_TTS_BASE_URL`, `NAVANA_STT_MODEL`.
2. **risk** — Failed-attempt billable provider costs accumulated during retry exhaustion are not written to `voice_usage_logs` / `daily_voice_counters` when `VoiceProviderFailedError` is raised.
3. **risk** — `worker/runner.py:46` logs `error=str(exc)` (could leak DB DSN/SQL); switch to `error_type=type(exc).__name__`.
4. **risk** — `ManageConfigUseCase.patch_config` updates `service_config` and `voice_provider_health` in two transactions and infers operation via `pid.endswith("_stt")`.
5. **risk** — `admin_router.py` requires `X-Operator-Id` on GETs via `verify_admin_api_key` while `voice-speech.yaml` marks it optional; duplicate `Header(...)` on PATCH/PUT.
6. **cleanup** — `worker/tasks.py` imports `sqlalchemy.delete`, `AsyncEngine`, and ORM models directly instead of delegating through an application use case.
7. **cleanup** — Duplicated failover/circuit-breaker/backoff logic across STT and TTS use cases; STT alert sink emits are unsuppressed (unlike TTS).
8. **cleanup** — Dead `BudgetCounterRepo.record_tts_usage` method remains unused after `2.3c`.
9. **docs** — `services/voice-speech/README.md` is stale at `2.3a`–`2.3b` (full replacement proposed in quality-reviewer message).

## Quality Fixes Applied (Approved Plan)

Applied findings `#1`, `#2`, `#3`, `#5b`, `#7`, `#8`, and `#9` (deferred `#4`, `#5a`, `#6`). Zero locked tests modified.
Re-verified:
- `tests_lock.py check`: PASS (`OK: 80 locked test file(s) unchanged`)
- `ruff check .`: PASS (`All checks passed!`)
- `ruff format --check .`: PASS (`416 files already formatted`)
- `mypy .`: PASS (`Success: no issues found in 297 source files`)
- `lint-imports`: PASS (`Contracts: 8 kept, 0 broken.`)
- Full unit + contract suite: PASS (`213 passed in 2.21s`)
- Coverage (`voice_speech.domain` + `voice_speech.application`): PASS (`91.84%`, `_failover.py` `97%`)

## Human & Host Verification

User confirmed all human checks (`2.3c#H1`) and host verification steps passed. Task `2.3c` is ready for commit (`awaiting_commit`).
