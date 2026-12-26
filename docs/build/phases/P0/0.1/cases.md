# Task 0.1 — Test Cases: Workspace, Docker Compose & Postgres 18 Init

*Designed strictly from `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/BUILD.md`, and `docs/build/phases/P0/card.md`.*

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `infra#1` | `AT infra#1`, `BUILD.md` Task 0.1, `00-baseline.md` §3, `D-003`, `P0/card.md` | `integration` | `docker-compose.yml` and `infra/postgres/init-dbs.sql` exist and Docker daemon is running | Run `docker compose up -d postgres` and wait for healthcheck | Postgres server version is `18.x` (`server_version_num >= 180000`), all 7 logical databases (`db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`) exist in `pg_database`, and each accepts a connection (`SELECT 1`) |
| `infra#1b` | `02-orchestration.md` §6, `D-003` | `integration` | Postgres container is running with all 7 logical databases initialized | Run `docker compose restart postgres` and wait for healthcheck | All 7 logical databases remain present and accept connections without startup or init-script errors |
| `infra#1c` | `BUILD.md` Task 0.1, `00-baseline.md` §2–§3, §7, `D-003`, `D-004` | `unit` | `docker-compose.yml` is loaded as YAML | Inspect `services.postgres` and top-level `volumes` | `postgres` uses `postgres:18-alpine`, defines a `healthcheck`, mounts `./infra/postgres/init-dbs.sql` into `/docker-entrypoint-initdb.d/`, and declares named volumes for Postgres data and shared `/data/media` storage (`media_data`) |
| `infra#2` | `AT infra#2`, `BUILD.md` Task 0.1, `00-baseline.md` §7, `01-code-architecture.md` §5, `D-010`, `D-012` | `integration` | Root `pyproject.toml` and `Makefile` exist in the workspace | Run `make lint` | Command exits `0` with zero errors across `ruff check`, `ruff format --check`, `mypy --strict`, and `import-linter` |
| `infra#3` | `00-baseline.md` §2, §7, `01-code-architecture.md` §1, §3, §5, `D-002`, `D-012` | `unit` | Root `pyproject.toml` is loaded as TOML | Inspect `[project]` and `[tool.*]` sections | `requires-python` pins Python `3.13` (`>=3.13,<3.14`), `[tool.uv.workspace]` includes `libs/*`, `services/*`, `tools/*`, `[tool.ruff]` is configured, `[tool.mypy]` sets `strict = true`, `[tool.importlinter]` is present, and `[tool.pytest.ini_options]` configures `asyncio_mode = "auto"` |
| `infra#4` | `00-baseline.md` §5, §6, `01-code-architecture.md` §1, `D-007`, `D-009` | `unit` | `.env.example` exists at repo root | Parse all `KEY=VALUE` lines | Required baseline keys are documented (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`, `INTERNAL_API_KEY`, `ADMIN_API_KEY`, `ALERT_WEBHOOK_URL`, `LLM_KEY_ENCRYPTION_KEY`, and provider `*_MODE` toggles), `ALERT_WEBHOOK_URL` is empty by default, and no value matches live vendor secret prefixes (`sk-`, `AIza`, `gsk_`, `rzp_live_`, `EAAG`) |
| `infra#5` | `00-baseline.md` §7, `01-code-architecture.md` §1, `BUILD.md` Task 0.1 | `unit` | `Makefile` exists at repo root | Inspect target definitions | Targets `up`, `down`, `lint`, `test`, and `migrate` exist; `lint` runs `ruff`, `mypy`, and `import-linter`; `test` runs `pytest` |
| `infra#6` | `00-baseline.md` §7, `BUILD.md` Task 0.1, `D-010` | `unit` | `.github/workflows/ci.yml` is loaded as YAML | Inspect workflow triggers and steps | Triggers on `push` and `pull_request`, configures Python `3.13` and `uv`, and executes `make lint` and `make test` |

## Human Checks
None (per `docs/build/phases/P0/card.md`).

## Locked Test Files
- `infra/tests/unit/test_scaffold.py` (`infra#1c`, `infra#3`, `infra#4`, `infra#5`, `infra#6`)
- `infra/tests/integration/test_infra_integration.py` (`infra#1`, `infra#1b`, `infra#2`)
