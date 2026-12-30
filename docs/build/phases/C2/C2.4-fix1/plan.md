# Task C2.4-fix1 Implementation Plan

**Phase:** `C2` (`CHG-002`)
**Task:** `C2.4-fix1` — Fix terminal send status skip, real ReadingBulkhead test, language/env/pool hygiene & re-verify DB/E2E
**Base cases:** `docs/build/phases/C2/C2.4-fix1/cases.md`

---

## Files to Change (by layer)

### 1. Application (`services/conversation-brain/src/conversation_brain/application/`)
- `outbound_notification_use_case.py`
  - Update `_render_notification_text(notification, *, language: str | None = None)` to pass `language=language` to `render_reply(...)` (preserving Hinglish fallback).
  - In `_process_one(row)`: capture `user_language = user.language if user is not None else None` when reading `user`, pass it to `_render_notification_text(row, language=user_language)`.
  - In `_process_one(row)`: add terminal unreachable status check before `_handle_failure`:
    ```python
    if result.status in ("Window Closed", "Blocked", "Disallowed"):
        await self._mark_skipped(row, now)
        return
    ```

### 2. Config & Infra (repo root)
- `.env.example`
  - Add `STRICT_STAGE_TRANSITIONS=false` under the `# conversation-brain Worker Split & Concurrency` section.
- `docker-compose.yml`
  - On `conversation-brain` (API container, `ENABLE_WORKERS: "false"`), change:
    - `DB_POOL_SIZE: ${API_DB_POOL_SIZE:-5}`
    - `DB_MAX_OVERFLOW: ${API_DB_MAX_OVERFLOW:-5}`
  - Leave `conversation-brain-worker` at `DB_POOL_SIZE: ${DB_POOL_SIZE:-20}`, `DB_MAX_OVERFLOW: ${DB_MAX_OVERFLOW:-10}`, `stop_grace_period: 40s`, and `depends_on: conversation-brain (service_healthy)`.

### 3. Tests (after approval, in `test-design` Step 2)
- Unlock, edit, and re-lock `services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py`:
  - Replace `test_c2_4_11_worker_runner_reading_bulkhead_prevents_starvation` with a real async concurrency/starvation test verifying `peak_readings <= reading_concurrency` and fast non-reading turns finish while heavy readings are held inside `runner.reading_bulkhead`.
  - Add `test_c2_4_fix1_1_terminal_send_status_marks_skipped_without_retry` (parametrized for `"Window Closed"`, `"Blocked"`, `"Disallowed"`).
  - Add `test_c2_4_fix1_4_renders_notification_with_user_language`.
- Unlock, edit, and re-lock `services/conversation-brain/tests/contract/test_workers_ingress_notifications_contract.py` (or add a focused `test_c2_4_fix1_6_...` test inside it):
  - Assert `STRICT_STAGE_TRANSITIONS` is documented in `.env.example`.
  - Assert `conversation-brain` API container in `docker-compose.yml` uses a right-sized `DB_POOL_SIZE` default `< 20` (`API_DB_POOL_SIZE:-5`) while `conversation-brain-worker` retains `DB_POOL_SIZE:-20` / `DB_MAX_OVERFLOW:-10`.

---

## Contracts, Tables & Migrations
- **Tables / migrations:** None. No schema changes.
- **HTTP / OpenAPI contracts:** None. No contract changes.
- **Decisions honoured:** `D-014` (`Uncertain` 0-retry), `D-056`/`D-057` (`notified_released_holds` bidirectional dedup), `D-082`, `D-083`.

---

## Order of Work
1. User approves `cases.md` + `plan.md` (and locked test edit to `test_workers_ingress_notifications_unit.py` / `test_workers_ingress_notifications_contract.py`).
2. `test-design` Step 2: unlock, update/add the approved tests, run them to confirm new assertions fail for the right reason, re-lock with `tests_lock.py lock`.
3. `build-phase` Implement: apply the 3 minimal edits (`outbound_notification_use_case.py`, `.env.example`, `docker-compose.yml`).
4. Run `test-runner` (unit, contract, `make lint`, `tests_lock.py check`, `check_dag.py`). Attempt Postgres integration tests if `127.0.0.1:5433` is reachable; otherwise record them and Compose E2E as human checks (honestly NOT RUN).
5. `quality-reviewer` + report.

---

## Deliberately Not Doing
- Not refactoring `domain/flows/nodes/*.py` or shrinking `process_turn_use_case.py` / `reading_orchestrator.py` (optional LOW item outside `C2.4-fix1`).
- Not removing unused `gateway_client` parameters on `PaymentConfirmedUseCase.__init__` / `CreditsReleasedUseCase.__init__` (avoids churning unrelated callers/locked tests).
- Not touching `services/messaging-gateway/` (`C1.2-fix2`) or `services/voice-speech/` (`2.3c-fix2`).
- Not changing `tests/e2e/docker-compose.e2e.yml` worker defaults (`20`/`10`).
