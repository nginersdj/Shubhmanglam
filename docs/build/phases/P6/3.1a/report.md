# Task 3.1a — Build Report

## Round 1 (`test-runner`) — FAIL

- **Test lock integrity:** PASS (`OK: 73 locked test file(s) unchanged`)
- **Ruff lint:** FAIL (2 errors: `B008` in `api/router.py:27`, `E501` in `application/receive_turn_use_case.py:286`)
- **Ruff format:** FAIL (1 file unformatted: `adapters/db/models.py`)
- **Type check (`mypy --strict`):** FAIL (2 errors: `adapters/db/repositories.py:623` `rowcount` on `Result`, `api/router.py:66` unused `type: ignore`)
- **Import linter:** PASS (`8 kept, 0 broken`)
- **Unit & contract tests:** FAIL (`24 passed, 1 failed` — `test_3_1a_7` failed because `ReceiveTurnUseCase` checked `active_turn_locked_until >= now` instead of `active_turn_id is not None and active_turn_is_paid`)
- **Integration tests (Postgres 18):** ERROR (4 setup errors — Postgres 18 unreachable on `localhost:5433` inside sandbox)
- **Coverage (`domain/` + `application/`):** `94%` (`>= 80%`)

## Round 2 (`test-runner`) — FAIL

- **Test lock integrity:** PASS (`OK: 73 locked test file(s) unchanged`)
- **Ruff lint & format:** PASS (`All checks passed!`, `380 files already formatted`)
- **Type check (`mypy --strict`):** PASS (`Success: no issues found in 267 source files`)
- **Import linter:** PASS (`8 kept, 0 broken`)
- **Task 3.1a tests (real Postgres 18 on `localhost:5433`):** FAIL (`28 passed, 1 failed`; coverage `94%` on `domain/` + `application/`)
  - **Failure:** `test_3_1a_16_postgres_crisis_bypass_atomicity_and_dedup` failed with `StringDataRightTruncationError: value too long for type character varying(40)` when inserting `chat_messages.id = 'cmsg_<36-char-uuidv7>'` (`41` chars > `VARCHAR(40)`). Same 41-char overflow affects `compacted_summaries.id` (`csum_`), `compacted_summaries.compacted_through_message_id` (`cmsg_`), and `delayed_flow_jobs.job_id` (`djob_`), all declared `VARCHAR(40)` in `docs/tech/services/conversation-brain.md` §4.6/§4.8.
- **Full suite:** `253 passed, 4 failed` (`test_3_1a_16` + 3 `infra` Docker Compose tests blocked because another container already binds `127.0.0.1:5433`).

## Round 3 (`test-runner`) — PASS

- **Test lock integrity:** PASS (`OK: 73 locked test file(s) unchanged`)
- **Ruff lint & format:** PASS (`All checks passed!`, `380 files already formatted`)
- **Type check (`mypy --strict`):** PASS (`Success: no issues found in 267 source files`)
- **Import linter:** PASS (`Contracts: 8 kept, 0 broken.`)
- **Task 3.1a unit + contract + integration (real Postgres 18 on `localhost:5433`):** PASS (`29 passed in 1.87s`; combined coverage `94%` on `domain/` + `application/`, 674 stmts, 39 miss)
- **Repo non-infra regression suite:** PASS (`247 passed in 22.25s`, `--ignore=infra/tests`)
- **Fix applied between Round 2 and Round 3:** Widened the 4 5-char-prefix UUIDv7 columns (`chat_messages.id`, `compacted_summaries.id`, `compacted_summaries.compacted_through_message_id`, `delayed_flow_jobs.job_id`) from `VARCHAR(40)` to `VARCHAR(48)` in `models.py` and `0001_initial_brain_schema.py` per user approval.

## Quality Review & Post-Quality Verification — PASS

Applied behaviour-preserving cleanups `#7`–`#10`:
- `#7`: Removed duplicate `conversation_states` mutation from `SqlAlchemyTurnQueueRepository.claim_next_due` (ownership stays in `ProcessTurnUseCase`) and synced `_InMemoryTurnQueueRepo.claim_next_due` with the live-processing check.
- `#8`: Extracted private helpers in `ReceiveTurnUseCase`, `CrisisCheckInUseCase`, and `HoldSettlementOutboxUseCase`.
- `#9`: Deduplicated `safe_json` into `adapters/clients/_json.py`, added guarded `@property` accessors to `SqlAlchemyBrainUnitOfWork`, and added the `shared.auth` env-var note in `settings.py`.
- `#10`: Added `services/conversation-brain/README.md`.

### Final Verification Summary
- **Task:** `3.1a` — `conversation-brain` Schema, Pre-Queue Crisis Gate, Turn Queue, Outbox & 30m Check-In
- **Unit & Contract:** PASS (`uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v` → `25 passed in 0.35s`)
- **Integration (Postgres 18 on `localhost:5433`):** PASS (`uv run pytest services/conversation-brain/tests/integration -v` → `4 passed in 1.70s`)
- **Coverage (`domain/` + `application/`):** PASS (`95%`, 669 stmts, 32 miss, `>= 80%`)
- **Lint / Format / Types / Boundaries:** PASS (`ruff check .`, `ruff format --check .`, `mypy --strict .`, `lint-imports` 8/8 kept)
- **Repo non-infra regression suite:** PASS (`uv run pytest --ignore=infra/tests` → `247 passed in 23.20s`)
- **Changed tests:** `OK: 73 locked test file(s) unchanged`
- **Not run:** `infra/tests` (host port `5433` already occupied by existing Postgres 18 container)
- **Deferred quality-review risks (`#1`–`#6`) & doc alignment:** `enable_workers` default / `Dockerfile` env, post-commit crisis/wait-notice send error handling, `CrisisCheckInUseCase` status check & alert sink usage, `ON CONFLICT DO NOTHING` first-turn provisioning, atomic outbox attempt increment, stale-lease wait-notice check (`test_3_1a_7`), and updating `VARCHAR(40)` → `VARCHAR(48)` for the 4 5-char-prefix ID columns in `docs/tech/services/conversation-brain.md` §4.6/§4.8.
- **Suggested commit message:** `feat(conversation-brain): scaffold db_brain schema, crisis gate, turn queue, outbox, and 30m check-in`
