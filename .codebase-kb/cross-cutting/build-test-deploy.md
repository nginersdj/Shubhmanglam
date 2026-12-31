---
doc: cross-cutting/build-test-deploy
title: Build, Test, Lint, and Local Deployment
kind: cross-cutting
covers:
  - pyproject.toml
  - Makefile
  - docker-compose.yml
  - .github/workflows/ci.yml
verified: true
---

# Build, Test, Lint, and Local Deployment

## 1. Purpose
The repository uses a `uv` workspace targeting Python `>=3.13,<3.14` with Makefile targets for Compose, linting, typing, import boundaries, migrations, and `pytest`, mirrored by GitHub Actions CI. [pyproject.toml:1-5] [Makefile:1-28] [.github/workflows/ci.yml:1-37]

## 2. Developer & CI commands
| Command | Action | Source |
| :--- | :--- | :--- |
| make `up` | `docker compose up -d` | [Makefile:3-4] |
| make `down` | `docker compose down` | [Makefile:6-7] |
| make `lint` | Runs `ruff check .`, `ruff format --check .`, `mypy .`, and `lint-imports` (if contracts exist) | [Makefile:9-17] |
| make `test` | `uv run pytest` | [Makefile:19-20] |
| make `migrate` | Loops over `services/*` and runs `uv run --directory "$svc" alembic upgrade head` when `alembic.ini` exists | [Makefile:22-28] |
| `uv sync --locked --all-groups` | Installs locked workspace dependencies in CI | [.github/workflows/ci.yml:23-24] |
| `docker compose up -d --wait --wait-timeout 90 postgres` | Starts Postgres 18 for CI tests | [.github/workflows/ci.yml:29-30] |

## 3. Quality gates and architecture contracts
| Tool | Key configuration | Source |
| :--- | :--- | :--- |
| `ruff` | `target-version = "py313"`, `line-length = 88`, `select = ["E", "F", "I", "UP", "B", "SIM", "RUF"]` | [pyproject.toml:48-62] |
| `mypy` | `python_version = "3.13"`, `strict = true`, `explicit_package_bases = true`, `namespace_packages = true` | [pyproject.toml:67-72] |
| `importlinter` | Two `forbidden` contracts per service across all 7 packages (`domain` pure; `application` isolated from adapters and frameworks), plus WhatsApp provider isolation in `messaging_gateway` | [pyproject.toml:91-309] |
| `pytest` | `addopts = ["--import-mode=importlib"]`, `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`, `norecursedirs` excludes `.agents`, `docs`, `prds`, caches | [pyproject.toml:311-324] |

## 4. Docker Compose topology
| Service | Host port | Container port | Healthcheck | Dependencies | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `postgres` | `127.0.0.1:${POSTGRES_PORT:-5433}` | `5432` | `pg_isready` | none | [docker-compose.yml:2-19] |
| `media-storage` | `127.0.0.1:${MEDIA_STORAGE_PORT:-8007}` | `8007` | `/readyz` | `postgres` | [docker-compose.yml:23-50] |
| `llm` | `127.0.0.1:${LLM_PORT:-8003}` | `8003` | `/readyz` | `postgres` | [docker-compose.yml:54-83] |
| `orders-payments` | `127.0.0.1:${ORDERS_PAYMENTS_PORT:-8006}` | `8006` | `/readyz` | `postgres` | [docker-compose.yml:87-117] |
| `astrology-kundli` | `127.0.0.1:${ASTROLOGY_KUNDLI_PORT:-8005}` | `8005` | `/readyz` | `postgres`, `media-storage` | [docker-compose.yml:121-153] |
| `voice-speech` | `127.0.0.1:${VOICE_SPEECH_PORT:-8002}` | `8002` | `/readyz` | `postgres`, `media-storage`, `llm` | [docker-compose.yml:157-195] |
| `conversation-brain` | `127.0.0.1:${CONVERSATION_BRAIN_PORT:-8004}` | `8004` | `/readyz` | `postgres`, `media-storage`, `llm`, `orders-payments`, `astrology-kundli`, `voice-speech` | [docker-compose.yml:199-242] |
| `conversation-brain-worker` | none (`worker_main`) | none | none (`stop_grace_period: 40s`) | `conversation-brain` | [docker-compose.yml:244-273] |
| `messaging-gateway` | `127.0.0.1:${MESSAGING_GATEWAY_PORT:-8001}` | `8001` | `/readyz` | `postgres`, `media-storage`, `voice-speech`, `conversation-brain` | [docker-compose.yml:275-314] |

## 5. CI workflow
- Triggered on `push` and `pull_request`, with `permissions: contents: read` and `timeout-minutes: 15`. [.github/workflows/ci.yml:3-13]
- Steps run checkout, `setup-uv`, `uv sync --locked --all-groups`, `make lint`, Postgres startup, `make test`, and Postgres log dump on failure. [.github/workflows/ci.yml:15-37]
