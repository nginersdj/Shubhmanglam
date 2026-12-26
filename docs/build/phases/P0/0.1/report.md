# Task 0.1 — Test & Build Report

## Round 1 — FAIL (Environment Port 5432 Conflict)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 2 locked test file(s) unchanged`) |
| Lint & types | `make lint` | PASS (`ruff check .`, `ruff format --check .`, `mypy .`; `lint-imports` skipped until `[[tool.importlinter.contracts]]` exist) |
| Unit tests | `uv run pytest infra/tests/unit/test_scaffold.py -v` | PASS (5 passed in 0.01s) |
| Integration tests (default env) | `uv run pytest infra/tests/integration/test_infra_integration.py -v` (`BypassSandbox=true`) | FAIL (1 passed, 2 failed — host port `5432` already in use by native PostgreSQL 16) |
| Integration tests (diagnostic `POSTGRES_PORT=5433`) | `POSTGRES_PORT=5433 uv run pytest infra/tests/integration/test_infra_integration.py -v` (`BypassSandbox=true`) | PASS (3 passed in 15.00s) |
| Full suite (default env) | `make test` (`BypassSandbox=true`) | FAIL (6 passed, 2 failed) |

### Failure Details
- `test_infra_1_postgres_18_all_7_logical_dbs` and `test_infra_1b_postgres_restart_preserves_all_7_dbs` failed on `docker compose up -d postgres` with:
  `failed to bind host port 0.0.0.0:5432/tcp: address already in use`
- **Root cause:** Native PostgreSQL 16 is running on the host (`127.0.0.1:5432` and `[::1]:5432`), colliding with the approved `plan.md` default `${POSTGRES_PORT:-5432}:5432` in `docker-compose.yml`.
- **Diagnostic verification:** Running the same integration tests with `POSTGRES_PORT=5433` passed all 3 integration tests (`infra#1`, `infra#1b`, `infra#2`), confirming Postgres 18.x boots cleanly with all 7 logical databases (`db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`) and persists them across `docker compose restart postgres`.

### Blocked Pending User Decision
Status set to `blocked` because resolving the host port `5432` conflict requires either amending `plan.md` / `docker-compose.yml` / `.env.example` (defaulting host port to `5433`), creating a local gitignored `.env` (outside Task 0.1 `folders`), or stopping host PostgreSQL 16.

## Round 2 — PASS (After `D-028` Port Default `5433`)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 2 locked test file(s) unchanged`) |
| Lint & types | `make lint` | PASS (`ruff check .`, `ruff format --check .`, `mypy .`; `lint-imports` skipped until `[[tool.importlinter.contracts]]` exist) |
| Unit tests | `uv run pytest infra/tests/unit/test_scaffold.py -v` | PASS (`5 passed in 0.01s`) |
| Integration tests (default env) | `uv run pytest infra/tests/integration/test_infra_integration.py -v` (`BypassSandbox=true`) | PASS (`3 passed in 15.08s`) |
| Full test suite (default env) | `make test` (`BypassSandbox=true`) | PASS (`8 passed in 9.00s`) |

Failures: None.

## Post-Quality Verification — PASS (Findings #1, #2, #3, #4, #5, #6, #8 Applied; #7 Skipped)

| Check | Command | Result |
| :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 2 locked test file(s) unchanged`) |
| Lockfile sync | `uv lock --check` | PASS (`Resolved 23 packages in 2ms`) |
| Lint & types | `make lint` | PASS (`ruff check .`, `ruff format --check .`, `mypy .`; `lint-imports: skipped (no import-linter contracts configured yet)`) |
| Unit tests | `uv run pytest infra/tests/unit/test_scaffold.py -v` | PASS (`5 passed in 0.02s`) |
| Integration tests (default env, fresh `pg_data`) | `uv run pytest infra/tests/integration/test_infra_integration.py -v` (`BypassSandbox=true`) | PASS (`3 passed in 14.96s`; `127.0.0.1:5433->5432/tcp` healthy) |
| Full test suite (default env) | `make test` (`BypassSandbox=true`) | PASS (`8 passed in 9.32s`) |

Failures: None.

---

## Final Task Report

```text
Task:           0.1 — Workspace, Docker Compose & Postgres 18 Init
Result:         Unit: PASS (`uv run pytest infra/tests/unit/test_scaffold.py -v` — 5 passed)
                Integration: PASS (`uv run pytest infra/tests/integration/test_infra_integration.py -v` — 3 passed)
                Full suite: PASS (`make test` — 8 passed)
                Lint/Types: PASS (`make lint` — ruff check, ruff format --check, mypy --strict; lint-imports skipped until contracts exist)
                Lockfile: PASS (`uv lock --check` — 23 packages)
                Coverage: NOT RUN (`pytest-cov` not installed; Task 0.1 has no `domain/` or `application/` code yet)
Rounds:         Round 1 FAIL on `infra#1`/`infra#1b` (host port 5432 in use by native Postgres 16) → resolved via approved decision `D-028` (default host port `5433` in `docker-compose.yml` and `.env.example`).
                Round 2 PASS (8/8 tests, `make lint` PASS).
                Quality review applied findings #1 (`set -e` in `Makefile` `migrate`), #2 (removed unused `psycopg[binary]` from `pyproject.toml`/`uv.lock`), #3 (`tomllib`/`.importlinter` check + skip message in `Makefile` `lint`), #4 (`127.0.0.1` loopback binding in `docker-compose.yml`), #5 (`uv sync --locked --all-groups` in `.github/workflows/ci.yml`), #6 (`POSTGRES_DB=postgres` in `.env.example`), #8 (idempotent `\gexec` guards in `infra/postgres/init-dbs.sql`). Post-quality `test-runner` PASS (8/8 tests on fresh `pg_data`, `make lint` PASS).
Human checks:   None (per `docs/build/phases/P0/card.md`).
Changed files:  M docs/build/dag.json
                M docs/build/state.json
                M docs/tech/DECISIONS.md
                ?? .env.example
                ?? .github/
                ?? .gitignore
                ?? Makefile
                ?? docker-compose.yml
                ?? infra/
                ?? pyproject.toml
                ?? uv.lock
                (Pre-existing untracked repo files outside Task 0.1: `.agents/`, `AGENTS.md`, `prds/`)
Changed tests:  OK: 2 locked test file(s) unchanged
Not done:       - Quality finding #7 (`README.md`) skipped per user selection.
                - `uv run lint-imports` skipped cleanly until `[[tool.importlinter.contracts]]` are added with `libs/`/`services/` packages in later tasks.
                - Coverage reporting (`pytest-cov`) deferred until `domain/`/`application/` code exists.
Commit message: chore(infra): scaffold uv workspace, postgres 18 compose, lint and ci
```
