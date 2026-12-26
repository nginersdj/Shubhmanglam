# Task 0.1-fix1 — Implementation Plan: Start Postgres 18 Explicitly in GitHub Actions CI

*Task: `0.1-fix1` (Phase `P0`) | Sources: `docs/tech/00-baseline.md`, `docs/tech/DECISIONS.md` (`D-003`, `D-010`, `D-028`, `D-031`), `docs/build/phases/P0/verify.md` Finding #3, `docs/build/phases/P0/0.1-fix1/cases.md`.*

## Files to Create or Change (by Layer)

- **CI / Infrastructure (`.github/workflows/`):**
  - `.github/workflows/ci.yml` — Add an explicit step (`Start Postgres 18`) running `docker compose up -d --wait postgres` immediately before the `Run tests` (`make test`) step in the `ci` job.
- **Tests (`infra/tests/` — written in `test-design` Step 2 before implementation):**
  - `infra/tests/unit/test_ci_postgres.py` — Unit test (`infra#6`) asserting that `.github/workflows/ci.yml` defines a Postgres startup step (`docker compose up -d ... postgres` with `--wait`) ordered before `make test` in the same job.
  - `infra/tests/integration/test_ci_postgres_integration.py` — Integration test (`infra#6b`) stopping `postgres`, executing the Postgres startup command extracted from `.github/workflows/ci.yml`, verifying Postgres 18 readiness on `127.0.0.1:${POSTGRES_PORT:-5433}`, and running `uv run pytest libs/shared/tests/integration` standalone.

## Contracts, Tables & Migrations Involved

- None. Reuses the existing `docker-compose.yml` (`postgres:18-alpine`, `healthcheck`, `127.0.0.1:${POSTGRES_PORT:-5433}:5432`, `./infra/postgres/init-dbs.sql` creating all 7 logical DBs) without modifying any schema, contract, or migration.

## Order of Work

1. After approval of `cases.md` and `plan.md`, write and lock `infra/tests/unit/test_ci_postgres.py` and `infra/tests/integration/test_ci_postgres_integration.py` in a new `test-design` chat (confirming they fail against the current `.github/workflows/ci.yml`).
2. In a new `build-phase` chat, add the `Start Postgres 18` step (`docker compose up -d --wait postgres`) to `.github/workflows/ci.yml` right before `make test`.
3. Run the `test-runner` subagent (`make lint` and `make test`, including the new `0.1-fix1` unit and integration tests and all existing P0 tests).
4. Run `quality-reviewer` and produce `report.md`.

## Open Questions

None. Using `docker compose up -d --wait postgres` (rather than a GitHub Actions `services:` container) reuses `docker-compose.yml`'s `postgres:18-alpine` image, healthcheck, and `init-dbs.sql` 7-DB bootstrap while avoiding any port `5433` collision when `infra/tests/integration/test_infra_integration.py` invokes `docker compose up -d postgres` / `docker compose restart postgres`.

## Deliberately Not Being Done

- Not modifying `infra/tests/unit/test_scaffold.py` or `infra/tests/integration/test_infra_integration.py` (Task `0.1` locked tests remain unchanged).
- Not changing `docker-compose.yml`, `Makefile`, or `infra/postgres/init-dbs.sql`.
- Not adding a separate GitHub Actions `services: postgres:` container (would collide on port `5433` with `test_infra_integration.py` and skip `init-dbs.sql`).
- Not adding extra CI jobs, caching changes, or deployment workflows beyond `D-031`.
