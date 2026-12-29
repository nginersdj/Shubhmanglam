# System Technical Baseline (v1.0)

*Every rule in this document cites its approved decision ID from [DECISIONS.md](./DECISIONS.md). Build sessions must follow this baseline without guessing; any exception requires a new approved decision.*

---

## 1. System Scope & Constraints
- **v1 Target:** Greenfield build (`D-NA-02`), WhatsApp-only channel (`D-NA-01`; Web Form & Mobile App out of scope), soft-launch scale of **~10 users / 2–3 concurrent chats**, built Docker-first so local dev and future deployment use identical container images (`D-001`, `D-010`).
- **Standalone Operations:** No Admin UI service in v1 (`F-001`). Every service boots with safe local defaults, persists runtime settings in its own database, exposes `/v1/admin/...` endpoints, and emits operational alerts via a pluggable alert sink (`D-009`).

---

## 2. Technology Stack (Exact Versions)

| Layer | Choice | Version / Pin | Decision |
| :--- | :--- | :--- | :---: |
| Language & Package Manager | Python + `uv` workspace | Python `3.13.x`, `uv >= 0.5` | `D-002` |
| Web / API Framework | FastAPI + Uvicorn | `fastapi >= 0.168, < 0.169`, `uvicorn[standard]` | `D-002` |
| Validation & Settings | Pydantic + `pydantic-settings` | `pydantic >= 2.14, < 2.15` | `D-002` |
| HTTP Client | `httpx` (async) | `httpx >= 0.28` | `D-002` |
| Primary Database | PostgreSQL (Docker) | `postgres:18-alpine` | `D-003` |
| ORM, Driver & Migrations | SQLAlchemy async + `asyncpg` + Alembic | `sqlalchemy[asyncio] >= 2.1, < 2.2`, `alembic >= 1.20` | `D-003` |
| Cache & Locks (v1) | PostgreSQL-backed `KeyValueStore` / `LockStore` interface (Redis-ready adapter) | — (no Redis container in v1) | `D-004` |
| Binary Media Storage (v1) | Local Docker Volume behind `StorageAdapter` (S3/R2-ready) | — | `D-004` |
| Vedic Ephemeris & Charts | `pyswisseph` (behind `AstrologyCalculationEngine`) + `Pillow` (bundled fonts) | Latest stable wheel on Py3.13 | `D-005` |
| Key Encryption | `cryptography` (Fernet AES-128-CBC + HMAC-SHA256) | Latest stable | `D-007` |
| Logging | `structlog` (JSON to `stdout`) | Latest stable | `D-010` |
| Testing & Quality | `pytest`, `pytest-asyncio`, `ruff`, `mypy --strict`, `import-linter` | Latest stable | `D-010`, `D-012` |

---

## 3. Service Boundaries & Data Ownership (`D-001`, `D-003`)

Single PostgreSQL 18 instance in local Docker Compose with **7 isolated logical databases** (zero cross-database queries or foreign keys). Each service owns its own Alembic migration history.

| # | Service | Port (Local) | Logical DB | Data Owned |
| :-: | :--- | :-: | :--- | :--- |
| 1 | `messaging-gateway` | `8001` | `db_gateway` | Blocklist, allowlist/testers, gateway config, 24h window & 15m session state, burst buffer, inbound dedup, outbound delivery state, notice cooldowns |
| 2 | `voice-speech` | `8002` | `db_voice` | Persona profiles, voice config/kill switches, STT dedup cache (`Media ID`), daily STT/TTS usage counters & cost logs, provider health |
| 3 | `llm` | `8003` | `db_llm` | Encrypted provider API keys, circuit-breaker state, task-type profiles (Live/Offline), budget policies & counters, 24h response cache, PII-safe usage/cost logs |
| 4 | `conversation-brain` | `8004` | `db_brain` | Canonical `user_id` mapping, consent/opt-out/abuse state, preferences, birth profiles (`Kundli ID` + `Media ID`), conversation state & turn queue, lasting memory (~14 facts), chat history, shadow logs, 30m crisis check-ins |
| 5 | `astrology-kundli` | `8005` | `db_astrology` | Immutable `Kundli` snapshots (fingerprint + `Kundli ID`, linked `Media ID`), bundled Indian gazetteer JSON, global daily transit cache, astrology config & metrics |
| 6 | `orders-payments` | `8006` | `db_orders` | Unified catalog (packs + actions), discount rules, user wallets, credit lots, immutable credit ledger, credit holds, payment orders, manual UPI claims (unique UTR + 72h tokens), service orders, idempotency & webhook dedup |
| 7 | `media-storage` | `8007` | `db_media` | Media records (`Media ID`, category, metadata, TTL, storage key), active sliding temp links (0..1 per `Media ID`), category/storage config, metrics + Local Docker Volume `/data/media` |

---

## 4. Communication, API & Event Conventions (`D-006`, `D-008`)

- **Protocol:** Synchronous REST JSON over HTTP (`/v1/...`), defined in OpenAPI 3.1 contracts (`docs/tech/contracts/api/<service>.yaml`). No message broker in v1; strict `Controller / Caller / Worker` layering enables async migration later (`D-006`, `D-011`).
- **Transport-Neutral Envelope & Headers:**
  - HTTP headers propagated on every internal call: `X-Trace-Id`, `X-Turn-Id` (when turn-scoped), `X-Idempotency-Key` (mandatory on all mutations), `X-Caller-Service`, `X-Internal-Api-Key`.
  - Uniform JSON response envelope:
    ```json
    {
      "schema_version": "1.0",
      "status": "Success",
      "data": {},
      "error": null,
      "trace_id": "trc_019..."
    }
    ```
  - `status` carries the **exact PRD domain status vocabulary** of the called service (e.g., `Insufficient Credits`, `Hold Already Active`, `Window Closed`, `Budget Exceeded`, `All Providers Failed`).
  - HTTP status codes map naturally (`200` OK, `201` Created, `400`/`422` Invalid Input, `401`/`403` Auth, `404` Not Found, `409` Conflict / Hold Already Active / Duplicate UTR, `429` Budget/Quota Exceeded, `503` Service Disabled / Provider Unavailable).
- **Additive-Only Evolution (`/v1/`):** New fields are always optional with defaults; all Pydantic response/request DTOs on callers use `ConfigDict(extra="ignore")` so services upgrade independently without breaking each other (`D-008`).
- **IDs:** Prefixed UUIDv7 strings (`usr_`, `knd_`, `med_`, `hld_`, `ord_`, `srv_`, `clm_`, `trn_`, `msg_`, `evt_`, `trc_`) (`D-008`).
- **Time:** UTC ISO-8601 (`TIMESTAMPTZ`) in all DBs and APIs; explicit `timezone` field (`Asia/Kolkata`) for Vedic math, `00:00 IST` daily budget resets, and user display (`D-008`).
- **Money & Credits:** Structured money object `{"amount_minor": 9900, "currency": "INR"}` (integer paise, never floats); integer `credits` (`D-008`).
- **Pagination:** Cursor-based (`limit`, `cursor`, `next_cursor`, `has_more`) (`D-008`).

---

## 5. Auth, Secrets & Privacy (`D-007`)

- **Internal Service Auth:** `X-Internal-Api-Key` + `X-Caller-Service` validated by one shared FastAPI dependency in `libs/shared/auth.py` (easily swapped to JWT/mTLS later).
- **Admin-Ready Endpoints (`/v1/admin/...`):** Separate `X-Admin-Api-Key` + `X-Operator-Id` (mandatory for audit logs on manual approvals, refunds, adjustments, and config mutations).
- **External Webhooks:** HMAC-SHA256 verification on WhatsApp (`X-Hub-Signature-256`) and Razorpay (`X-Razorpay-Signature`).
- **Secrets:** Loaded from `.env` (gitignored; `.env.example` committed). `llm` encrypts all 5 external provider API keys at rest in `db_llm` using Fernet (`LLM_KEY_ENCRYPTION_KEY`).
- **Privacy & PII Hygiene (`F-023`):**
  - Zero user PII in `astrology-kundli` and `media-storage`.
  - Zero raw user prompts or LLM outputs in `llm` long-term usage/cost logs.
  - Temporary media links are strictly internal and never exposed to end users; callers discard downloaded bytes from memory immediately.
  - Manual user deletion in v1 preserves anonymized financial ledger records in `orders-payments`.

---

## 6. Runtime Configuration, Providers & Alerting (`D-009`)

- **Runtime Config:** Every service owns a `service_config` table (`key`, `value_json`, `updated_at`, `updated_by`) seeded from safe code/`.env` defaults on startup, cached in memory for 30s, and invalidated immediately on `PATCH /v1/admin/config`.
- **Provider Adapters:** Every external vendor (WhatsApp, Navana/Bolna, Anthropic/OpenAI/Gemini/Groq/Cerebras, Prokerala, Razorpay, Storage) is behind a Python `Protocol` in `ports/`. Real providers are the default in Docker Compose for accuracy; fake adapters are required for `pytest` and optionally selectable per provider via `<PROVIDER>_MODE=real|fake`.
- **Pluggable Alert Sink:** Shared `AlertSink` protocol in `libs/shared/alerts.py`:
  - `StdoutJsonAlertSink` (always enabled in v1).
  - `WebhookAlertSink` (enabled automatically if `ALERT_WEBHOOK_URL` is set; disabled by default when unset).

---

## 7. Observability, Testing & Local Dev (`D-010`)

- **Logging & Tracing:** `structlog` JSON logs to `stdout` on every service with `service`, `trace_id`, `turn_id`, `user_id` (where applicable), `latency_ms`, and `status`.
- **Health & Metrics:** Every service exposes `GET /healthz` (liveness), `GET /readyz` (Postgres connectivity), and `GET /v1/admin/metrics` (PRD-specified operational counters).
- **Testing:** `pytest` + `pytest-asyncio` + `httpx.AsyncClient` (`ASGITransport`). Minimum **80% coverage** on `domain/` and `application/` (Vedic math parity, credit ledger/holds, safety/crisis gates, burst settling).
- **Local Dev & CI:**
  - `docker-compose.yml` launches `postgres:18-alpine` (with init script creating all 7 DBs) + all 7 service containers (each API service running Alembic migrations on startup), plus a dedicated `conversation-brain-worker` container (`conversation_brain.worker_main`, `stop_grace_period: 40s`) starting via `depends_on: conversation-brain (condition: service_healthy)` without re-running Alembic alongside the `conversation-brain` API container (`ENABLE_WORKERS=false`) (`D-082`, `D-083`).
  - `Makefile` targets: `make up`, `make down`, `make lint` (`ruff` + `mypy --strict` + `import-linter`), `make test`.
  - GitHub Actions runs `make lint` and `make test` on every PR/push.
