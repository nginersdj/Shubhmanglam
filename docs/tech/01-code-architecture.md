# Code Architecture Standard (v1.0)

*Applies uniformly to all 7 services (`D-001`, `D-011`, `D-012`). Rules are enforced by `ruff`, `mypy --strict`, and `import-linter`.*

---

## 1. Monorepo Layout (`D-001`, `D-002`)

```text
shubhmanglam/
├── pyproject.toml                 # uv workspace root, ruff, mypy, import-linter config
├── uv.lock
├── docker-compose.yml             # postgres:18 + 7 services + shared media volume
├── Makefile                       # up, down, lint, test, migrate
├── .env.example                   # documented env vars (no real secrets)
├── docs/tech/                     # baseline, contracts, service PRDs, BUILD.md
├── libs/
│   └── shared/                    # ONLY cross-cutting utilities; NEVER domain logic
│       ├── pyproject.toml
│       └── src/shared/
│           ├── envelope.py        # ApiResponse, ErrorDetail, PaginationCursor, Money
│           ├── ids.py             # Prefixed UUIDv7 generator (usr_, knd_, med_, ...)
│           ├── errors.py          # DomainError base + FastAPI exception handler
│           ├── auth.py            # FastAPI Depends: internal key, admin key, HMAC verify
│           ├── logging.py         # structlog JSON setup + trace/turn contextvars
│           ├── alerts.py          # AlertSink Protocol, StdoutJsonAlertSink, WebhookAlertSink
│           ├── kv_store.py        # KeyValueStore & LockStore Protocols + Postgres impl
│           ├── config_store.py    # RuntimeConfigStore (service_config table + 30s cache)
│           └── http_client.py     # Shared httpx wrapper propagating X-Trace-Id / X-Turn-Id
├── services/
│   ├── messaging-gateway/
│   ├── voice-speech/
│   ├── llm/
│   ├── conversation-brain/
│   ├── astrology-kundli/
│   ├── orders-payments/
│   └── media-storage/
└── tools/
    └── eval-cli/                  # Offline LLM evaluation CLI (REQ-LLM-008, F-007)
```

**Shared Library Rule (`D-001`):** `libs/shared/` may ONLY contain transport envelopes, IDs, auth dependencies, logging, alerting, `KeyValueStore`/`LockStore`, runtime config helpers, and typed cross-service DTOs. It must **never** contain business rules, SQLAlchemy domain tables, or service-specific logic.

---

## 2. Single-Service Folder Tree (`D-011`)

Every service in `services/<service-name>/` follows this exact layout:

```text
services/<service-name>/
├── Dockerfile                     # Multi-stage Python 3.13 + uv slim image
├── pyproject.toml                 # Service dependencies + workspace ref to shared
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/                  # Service-owned migrations ONLY
├── src/<service_pkg>/
│   ├── main.py                    # FastAPI app factory, lifespan (starts worker when ENABLE_WORKERS=true), routes
│   ├── worker_main.py             # Optional dedicated worker entrypoint (used by conversation-brain-worker, D-082)
│   ├── bootstrap.py               # Composition root: wires settings, DB, adapters, use cases
│   ├── settings.py                # pydantic-settings env config + safe defaults
│   ├── api/                       # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py              # /v1/... endpoints
│   │   ├── admin_router.py        # /v1/admin/... config, metrics, operator endpoints
│   │   ├── health_router.py       # /healthz, /readyz
│   │   └── schemas.py             # Pydantic request/response DTOs (extra="ignore")
│   ├── application/               # CALLER / USE CASE LAYER
│   │   ├── <feature>_use_case.py  # Orchestrates domain + ports + UnitOfWork transactions
│   │   └── dto.py                 # Internal command/result dataclasses
│   ├── domain/                    # PURE DOMAIN LAYER (zero network/DB I/O, zero FastAPI/SQLAlchemy; services like conversation-brain may organize prompts/, copy/, flows/nodes/ and load bundled read-only templates via importlib.resources, D-082/D-083)
│   │   ├── entities.py            # Dataclasses / domain models
│   │   ├── state_machine.py       # Explicit status enums & allowed transitions
│   │   ├── rules.py               # Pure business rules (e.g. Vedic math, discount calc)
│   │   └── errors.py              # Service-specific subclasses of shared.DomainError
│   ├── ports/                     # INTERFACES (Python Protocols)
│   │   ├── repositories.py        # DB repository & UnitOfWork protocols
│   │   ├── clients.py             # Internal service HTTP client protocols
│   │   └── providers.py           # External vendor adapter protocols
│   ├── adapters/                  # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py          # SQLAlchemy 2.1 ORM models
│   │   │   ├── repositories.py    # Async repository implementations
│   │   │   └── uow.py             # Async SqlAlchemyUnitOfWork
│   │   ├── clients/               # httpx clients to other internal services
│   │   └── providers/             # Real vendor adapters + fake_*.py test adapters
│   └── worker/                    # WORKER LAYER (background/scheduled loops)
│       ├── runner.py              # Lifecycle loop polling Postgres job/timer tables
│       └── tasks.py               # Thin task handlers calling application/ use cases
└── tests/
    ├── unit/                      # Pure domain/ & application/ tests with fake ports
    ├── contract/                  # OpenAPI schema & envelope contract tests
    └── integration/               # Tests against real Postgres in Docker
```

---

## 3. Layer Responsibilities & Dependency Direction (`D-011`)

```mermaid
flowchart LR
    API["api/ (Controller)"] --> APP["application/ (Caller / Use Cases)"]
    WRK["worker/ (Worker)"] --> APP
    APP --> DOM["domain/ (Pure Rules & State)"]
    APP --> PRT["ports/ (Protocols)"]
    ADP["adapters/ (DB, HTTP, Vendors)"] --> PRT
    ADP --> DOM
    BOOT["bootstrap.py (Composition Root)"] --> API
    BOOT --> WRK
    BOOT --> APP
    BOOT --> ADP
```

| Layer | May Do | Must NOT Do |
| :--- | :--- | :--- |
| `api/` (Controller) | Parse/validate Pydantic DTOs, check auth `Depends`, call `application/` use case, wrap result in `ApiResponse` | Contain business logic, query DB directly, call external APIs, raise raw `HTTPException` for domain errors |
| `worker/` (Worker) | Poll Postgres scheduled/job tables (`FOR UPDATE SKIP LOCKED`), call `application/` use cases, handle worker backoff | Duplicate business logic from `application/`, bypass `UnitOfWork` |
| `application/` (Caller) | Coordinate `domain/` rules + `ports/`, enforce `idempotency_key`, manage `UnitOfWork` transaction boundaries, emit alerts | Import FastAPI, SQLAlchemy ORM models, or `httpx` directly |
| `domain/` | Pure Python entities, state machines, calculations, validation, raising `DomainError`, loading bundled read-only package data via `importlib.resources` (`D-083`) | Import FastAPI, SQLAlchemy, `httpx`, `os.environ`, or perform network/DB/filesystem-write I/O |
| `ports/` | Define `typing.Protocol` interfaces | Contain implementations |
| `adapters/` | Implement `ports/` using SQLAlchemy, `httpx`, vendor SDKs, `pyswisseph`, `Pillow`, filesystem | Contain cross-entity business orchestration |

**Linter Enforcement (`D-012`):** `import-linter` contracts in `pyproject.toml` fail CI if `domain/` imports `adapters/` or `api/`, or if `application/` imports `adapters/` or `fastapi`.

---

## 4. Request Lifecycle Example (Through Every Layer)

Example: `POST /v1/holds` in `orders-payments` (`Reserve Hold`):
1. **`api/router.py` (Controller):** Validates `X-Internal-Api-Key` & `X-Idempotency-Key` via FastAPI `Depends`, parses `ReserveHoldRequest` Pydantic model, injects `ReserveHoldUseCase` from `bootstrap.py`.
2. **`application/reserve_hold_use_case.py` (Caller):** Opens `async with uow:`; checks `idempotency_repo.get(key)` (replays if already executed); loads `wallet` & `active_hold`; calls `domain/rules.py` (`validate_hold_eligibility`) which checks single-active-hold and balance; writes `CreditHold` + `CreditLedgerEntry` via `ports/repositories.py`; commits `uow`.
3. **`domain/rules.py` (Domain):** Pure check — if active hold exists, raises `HoldAlreadyActiveError(http_status=409, domain_status="Hold Already Active")`; if balance insufficient, raises `InsufficientCreditsError(http_status=409, domain_status="Insufficient Credits")`.
4. **`adapters/db/repositories.py` (Adapter):** Executes parameterized SQLAlchemy 2.1 queries (`SELECT ... FOR UPDATE` on `user_wallets`).
5. **`libs/shared/errors.py` (Error Handler):** If `DomainError` is raised, maps it automatically to HTTP status + `ApiResponse(status=err.domain_status, error=..., trace_id=...)`. Otherwise `api/router.py` returns `ApiResponse(status="Success", data=ReserveHoldResponse(...))`.

---

## 5. Error Model, Transactions, Tests & Hygiene (`D-012`)

- **Error Model:** All business/operational failures raise subclasses of `shared.DomainError(http_status, domain_status, message, details)`. Unhandled exceptions are caught by the global FastAPI handler, logged with full stack trace via `structlog`, and returned as HTTP `500` with sanitized message (never leaking vendor secrets or stack traces).
- **Database & Transactions:** Async SQLAlchemy 2.1 sessions wrapped in `UnitOfWork`. Every state mutation + idempotency record + scheduled job insert happens in **one atomic DB transaction**. Migrations live in each service's `alembic/versions/` and run automatically on container startup.
- **Testing & Fakes:** Every `ports/providers.py` protocol has a matching `adapters/providers/fake_<vendor>.py` used in `tests/unit/` and `tests/contract/`.
- **Code Style & Commits:** `ruff check` + `ruff format --check` + `mypy --strict` + `import-linter` must pass before merge. Use conventional commits (`feat(orders): ...`, `fix(astrology): ...`).
