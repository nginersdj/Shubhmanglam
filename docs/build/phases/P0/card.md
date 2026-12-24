# Phase P0 — Monorepo Scaffold & Shared Library

## Scope
- Root `uv` workspace (`pyproject.toml`), `ruff`, `mypy --strict`, `import-linter`, `Makefile`, `.env.example`, GitHub Actions CI.
- `docker-compose.yml` with `postgres:18-alpine` + init script creating all 7 logical databases (`db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`) and `/data/media` volume.
- `libs/shared/` cross-cutting utilities (`envelope.py`, `ids.py`, `errors.py`, `auth.py`, `logging.py`, `alerts.py`, `kv_store.py`, `config_store.py`, `http_client.py`).

## Out of Scope
- Any domain logic or individual microservice code.

## Tasks (in order)
1. **0.1** — Workspace, Docker Compose & Postgres 18 Init
2. **0.2** — `libs/shared` Cross-Cutting Utilities

## Contracts Used & Produced
- **Produced:** Shared HTTP/signal envelope (`D-006`, `D-008`), prefixed UUIDv7 generator, `DomainError` FastAPI handler (`D-012`), internal/admin/HMAC auth dependencies (`D-007`), `KeyValueStore`/`LockStore` (`D-004`), `RuntimeConfigStore` & `AlertSink` (`D-009`).

## Test Strategy
- **Unit:** `libs/shared` tests for UUIDv7 prefixes, envelope serialization, HMAC verification, `KeyValueStore` TTL expiry, `RuntimeConfigStore` 30s cache & invalidation, `AlertSink`.
- **Integration:** `docker compose up -d postgres` verifying all 7 logical DBs exist and accept connections.
- **Lint/Type:** `make lint` (`ruff` + `mypy --strict` + `import-linter`).
- **Human:** None.

## Integration Points with Earlier Phases
- None (foundational phase).

## Done Criteria
- `0.1` and `0.2` committed and `done`.
- `docker compose up -d postgres` cleanly initializes all 7 databases.
- `make lint` and `libs/shared` unit tests pass with zero warnings.
