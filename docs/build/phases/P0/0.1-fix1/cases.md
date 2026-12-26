# Task 0.1-fix1 — Test Cases: Start Postgres 18 Explicitly in GitHub Actions CI

*Designed strictly from `docs/tech/00-baseline.md`, `docs/tech/DECISIONS.md` (`D-003`, `D-010`, `D-028`, `D-031`), `docs/build/phases/P0/card.md`, and `docs/build/phases/P0/verify.md`.*

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `infra#6` | `AT infra#6`, `00-baseline.md` §3 & §7, `D-003`, `D-010`, `D-031`, `P0/verify.md` Finding #3 | `unit` | `.github/workflows/ci.yml` is loaded as YAML | Inspect the job that runs `make test` and its ordered `steps` list | A step **before** the `make test` step explicitly starts Postgres via Docker Compose (`docker compose up -d` targeting `postgres` with `--wait` or explicit readiness wait) so CI does not rely on alphabetical pytest ordering and does not conflict with `infra/tests/integration/test_infra_integration.py` on port `5433`; existing `infra#6` assertions (`push`/`pull_request` triggers, Python `3.13`, `uv`, `make lint`, `make test`) remain satisfied |
| `infra#6b` | `D-031`, `D-028`, `00-baseline.md` §3, `P0/verify.md` Finding #3 | `integration` | Docker daemon is running and `postgres` is stopped (`docker compose stop postgres`) | Execute the Postgres startup command declared in `.github/workflows/ci.yml` before `make test`, then run `uv run pytest libs/shared/tests/integration` in isolation (without running `infra/tests/integration` first) | Postgres 18 is healthy and accepting connections on `127.0.0.1:${POSTGRES_PORT:-5433}` with all 7 logical databases ready, and `libs/shared/tests/integration` exits `0` standalone |

## Human Checks
1. After committing and pushing `.github/workflows/ci.yml` to GitHub, open the repository's **Actions** tab and verify that the CI workflow run completes green across both `make lint` and `make test` (per `P0/verify.md` §Not Checked, GitHub Actions remote execution cannot be run locally).

## Locked Test Files
- `infra/tests/unit/test_ci_postgres.py` (`infra#6`)
- `infra/tests/integration/test_ci_postgres_integration.py` (`infra#6b`)
- Existing locked tests from `0.1` remain untouched.
