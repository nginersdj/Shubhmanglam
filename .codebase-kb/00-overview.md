---
doc: 00-overview
title: Shubhmanglam v1 System Overview
kind: overview
covers:
  - pyproject.toml
  - Makefile
  - docker-compose.yml
  - .github/workflows/ci.yml
  - infra/postgres/init-dbs.sql
verified: true
---

# Shubhmanglam v1 System Overview

## 1. System purpose
`shubhmanglam` is a Python `3.13` microservices monorepo (`version = "0.1.0"`) described in `pyproject.toml` as `"Shubhmanglam v1 microservices monorepo"`. [pyproject.toml:1-5]
The workspace groups shared libraries under `libs/*`, seven FastAPI microservices under `services/*`, and evaluation tooling under `tools/*`. [pyproject.toml:41-46]
PostgreSQL initialization provisions seven isolated logical databases: `db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, and `db_media`. [infra/postgres/init-dbs.sql:1-8]
In local Docker Compose, each microservice exposes a health endpoint at `/readyz` on its own port (`8001`–`8007`) and runs on the `shubhmanglam_net` bridge network, while `conversation-brain-worker` runs as a separate background worker container. [docker-compose.yml:23-52] [docker-compose.yml:244-273] [docker-compose.yml:280-283]

## 2. Architecture map
| Area | Port / DB | One-line responsibility | Module PRDs | Cite |
| :--- | :--- | :--- | :--- | :--- |
| `messaging-gateway` | `8001` / `db_gateway` | Channel-neutral Messaging Gateway (adapter-registered webhooks, burst buffering, outbound delivery, voice relay) | [entry](modules/messaging-gateway-entry.md), [app](modules/messaging-gateway-application.md), [domain](modules/messaging-gateway-domain.md), [adapters](modules/messaging-gateway-adapters.md) | [docker-compose.yml:275-289] |
| `voice-speech` | `8002` / `db_voice` | STT transcription (POST /v1/stt) and TTS voice synthesis (POST /v1/tts) with provider failover, caching, and cleanup worker | [entry](modules/voice-speech-entry.md), [app](modules/voice-speech-application.md), [domain](modules/voice-speech-domain.md), [adapters](modules/voice-speech-adapters.md) | [docker-compose.yml:157-170] |
| `llm` | `8003` / `db_llm` | Unified non-streaming LLM generation (POST /v1/generate) with encrypted provider keys, failover, caching, and budget policies | [entry](modules/llm-entry.md), [app](modules/llm-application.md), [domain](modules/llm-domain.md), [adapters](modules/llm-adapters.md) | [docker-compose.yml:54-65] |
| `conversation-brain` | `8004` / `db_brain` | Core orchestrator API (`ENABLE_WORKERS: "false"`) plus separate `conversation-brain-worker` container (`ENABLE_WORKERS: "true"`) for turns, safety gates, readings, paywall, and callbacks | [entry](modules/conversation-brain-entry.md), [app-1](modules/conversation-brain-application-1.md), [app-2](modules/conversation-brain-application-2.md), [app-3](modules/conversation-brain-application-3.md), [domain-1](modules/conversation-brain-domain-1.md), [domain-1a](modules/conversation-brain-domain-1-models-gates.md), [domain-1b](modules/conversation-brain-domain-1-rules-flows.md), [domain-2](modules/conversation-brain-domain-2.md), [domain-3](modules/conversation-brain-domain-3.md), [adapters-1](modules/conversation-brain-adapters-1.md), [adapters-2](modules/conversation-brain-adapters-2.md) | [docker-compose.yml:199-273] |
| `astrology-kundli` | `8005` / `db_astrology` | Location resolution, Kundli snapshot calculation (Prokerala + Swiss Ephemeris backup), daily transits, and chart PNG rendering | [entry](modules/astrology-kundli-entry.md), [app](modules/astrology-kundli-application.md), [domain](modules/astrology-kundli-domain.md), [adapters](modules/astrology-kundli-adapters.md) | [docker-compose.yml:121-139] |
| `orders-payments` | `8006` / `db_orders` | Catalog offers, entitlements, FIFO credit holds/ledger, Razorpay/manual UPI payments, webhooks, and callback outbox | [entry](modules/orders-payments-entry.md), [app-1](modules/orders-payments-application-1.md), [app-2](modules/orders-payments-application-2.md), [domain](modules/orders-payments-domain.md), [adapters-1](modules/orders-payments-adapters-1.md), [adapters-2](modules/orders-payments-adapters-2.md) | [docker-compose.yml:87-108] |
| `media-storage` | `8007` / `db_media` | Media blob storage (`local_volume`), metadata, temp download links, batch delete, and cleanup runs | [entry](modules/media-storage-entry.md), [app](modules/media-storage-application.md), [domain](modules/media-storage-domain.md), [adapters](modules/media-storage-adapters.md) | [docker-compose.yml:23-41] |
| `libs/shared` | library | Cross-cutting UUIDv7 IDs, ApiResponse envelopes, error handlers, auth helpers, logging, alerts, KV/lock stores, config store, HTTP client | [shared](modules/shared.md) | [pyproject.toml:38-45] |
| `tools/eval-cli` | CLI | Offline evaluation CLI calling llm POST /v1/generate | [eval-cli](modules/eval-cli.md) | [tools/eval-cli/src/eval_cli/client.py:64-64] |
| platform | infra | Workspace config, import-linter contracts, Makefile, docker-compose.yml, Postgres init SQL, and CI workflow | [platform](modules/platform.md) | [pyproject.toml:41-95] |

## 3. Main end-to-end runtime flows

### Inbound channel webhook to turn orchestration
1. External channel webhook requests hit GET /v1/webhooks/{channel} (verification) and POST /v1/webhooks/{channel} (inbound webhook) in messaging-gateway. [services/messaging-gateway/src/messaging_gateway/api/router.py:27-42]
2. For voice messages, messaging-gateway stores raw media via POST /v1/media on media-storage and transcribes via POST /v1/stt on voice-speech. [services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py:46-46] [services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py:41-41]
3. conversation-brain receives turns at POST /v1/turns and orchestrates replies through `llm`, `astrology-kundli`, `orders-payments`, `voice-speech`, and `media-storage`. [services/conversation-brain/src/conversation_brain/api/router.py:73-74] [docker-compose.yml:210-215]
4. Outbound replies are dispatched via messaging-gateway POST /v1/messages, typing indicators via POST /v1/activity/typing, and reachability checks via GET /v1/users/{channel}/{channel_user_id}/reachability. [services/conversation-brain/src/conversation_brain/adapters/clients/gateway_client.py:54-111]

### Kundli calculation and chart image flow
1. conversation-brain calls POST /v1/locations/resolve, POST /v1/kundlis, GET /v1/kundlis/{kundli_id}, GET /v1/kundlis/{kundli_id}/transits, and POST /v1/kundlis/{kundli_id}/chart-image on astrology-kundli. [services/conversation-brain/src/conversation_brain/adapters/clients/astrology_client.py:60-275]
2. astrology-kundli uploads rendered chart images to media-storage via POST /v1/media. [services/astrology-kundli/src/astrology_kundli/adapters/clients/media_storage_client.py:31-31]

### Voice generation and transcription flow
1. conversation-brain calls voice-speech POST /v1/tts to synthesize voice replies. [services/conversation-brain/src/conversation_brain/adapters/clients/voice_client.py:44-44]
2. voice-speech calls llm POST /v1/generate, stores audio via media-storage POST /v1/media, and requests temp links via `POST /v1/media/{media_id}/temp-link`. [services/voice-speech/src/voice_speech/adapters/clients/llm_client.py:41-41] [services/voice-speech/src/voice_speech/adapters/clients/media_storage_client.py:164-268]

### Credits, payments, and async callbacks flow
1. conversation-brain calls orders-payments endpoints for entitlements, catalog offers, balance history, direct spends, holds (reserve, heartbeat, commit, release), payments start, and manual claims. [services/conversation-brain/src/conversation_brain/adapters/clients/orders_client.py:120-388]
2. orders-payments delivers asynchronous callbacks back to conversation-brain at POST /v1/callbacks/payment-confirmed and POST /v1/callbacks/credits-released. [services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py:41-47]

### Offline LLM evaluation flow
1. `tools/eval-cli` calls POST /v1/generate on llm. [tools/eval-cli/src/eval_cli/client.py:64-64]

## 4. Tech stack (from manifests)
| Component | Declared version / constraint | Source |
| :--- | :--- | :--- |
| Python | `>=3.13,<3.14` | [pyproject.toml:5-5] |
| Database | `postgres:18-alpine` | [docker-compose.yml:2-3] |
| Web framework | `fastapi>=0.168,<0.169` | [libs/shared/pyproject.toml:6-13] |
| ORM / DB driver | `sqlalchemy[asyncio]>=2.1,<2.2`, `asyncpg>=0.30` | [libs/shared/pyproject.toml:6-13] |
| Validation | `pydantic>=2.14,<2.15` | [libs/shared/pyproject.toml:6-13] |
| HTTP client | `httpx>=0.28` | [libs/shared/pyproject.toml:6-13] |
| Structured logging | `structlog>=24.4` | [libs/shared/pyproject.toml:6-13] |
| Lint / Format | `ruff>=0.9` | [pyproject.toml:23-23] |
| Type checking | `mypy>=1.14` (`strict = true`) | [pyproject.toml:17-17] [pyproject.toml:68-70] |
| Architecture boundaries | `import-linter>=2.1` | [pyproject.toml:13-13] [pyproject.toml:93-95] |
| Test runner | `pytest>=8.3`, `pytest-asyncio>=0.25`, `pytest-cov>=6.0` | [pyproject.toml:19-21] |
| Build backend | `hatchling` (in `libs/shared`) | [libs/shared/pyproject.toml:5-20] |
| CI runtime | actions/checkout@v4, astral-sh/setup-uv@v5 (`python-version: "3.13"`) | [.github/workflows/ci.yml:15-21] |

## 5. How to build, run, lint, migrate, and test
- Start the full local stack: make `up` (`docker compose up -d`). [Makefile:3-4]
- Stop the local stack: make `down` (`docker compose down`). [Makefile:6-7]
- Install locked workspace dependencies in CI: `uv sync --locked --all-groups`. [.github/workflows/ci.yml:23-24]
- Run lint, format, strict mypy, and `import-linter`: make `lint`. [Makefile:9-17]
- Run database migrations across all services with `alembic.ini`: make `migrate`. [Makefile:22-28]
- Start Postgres for tests: `docker compose up -d --wait --wait-timeout 90 postgres`. [.github/workflows/ci.yml:29-30]
- Run tests: make `test` (`uv run pytest`). [Makefile:19-20]

## 6. Cross-cutting docs and gaps
- [API surface](cross-cutting/api-surface.md) — all HTTP routes across the 7 services. [services/conversation-brain/src/conversation_brain/api/router.py:73-74]
- [Data model](cross-cutting/data-model.md) — all 62 PostgreSQL tables across 7 logical databases. [infra/postgres/init-dbs.sql:1-8]
- [Configuration & environment](cross-cutting/config-env.md) — env vars, BaseSettings models, and .env.example. [.env.example:1-83]
- [Authentication & security](cross-cutting/auth.md) — API keys, operator/caller headers, and HMAC webhook verification. [libs/shared/src/shared/auth.py:14-96]
- [Errors, logging & alerts](cross-cutting/errors-logging.md) — ApiResponse error envelopes, structlog, and alert sinks. [libs/shared/src/shared/errors.py:157-162]
- [Build, test & deploy](cross-cutting/build-test-deploy.md) — Makefile, `import-linter` contracts, CI workflow, and Compose topology. [Makefile:1-28]
- [Known gaps & unknowns](gaps.md) — aggregated unknowns and cross-module open questions. [.codebase-kb/config.json:1-17]
- [Glossary](glossary.md) — domain/Hinglish term mappings to code identifiers. [services/astrology-kundli/src/astrology_kundli/domain/dasha.py:45-45]
