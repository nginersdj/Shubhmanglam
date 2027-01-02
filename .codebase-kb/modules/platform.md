---
doc: modules/platform
title: Platform, Workspace, Compose, and CI
kind: module
covers:
  - "*"
  - "infra/**"
  - ".github/**"
verified: true
---

# Platform, Workspace, Compose, and CI

## 1. Purpose
This shard defines the monorepo Python workspace configuration, linting/typing/architecture-boundary tooling, local Docker Compose orchestration for Postgres, the 7 application services, and `conversation-brain-worker`, Postgres logical database initialization SQL, Makefile developer tasks, and GitHub Actions CI workflow. [pyproject.toml:1-46] [docker-compose.yml:1-21] [docker-compose.yml:244-273] [infra/postgres/init-dbs.sql:1-8] [Makefile:1-28] [.github/workflows/ci.yml:1-37]

## 2. Responsibilities and behaviour
- The root project `shubhmanglam` declares version `0.1.0`, `requires-python = ">=3.13,<3.14"`, and an empty runtime `dependencies` list. [pyproject.toml:1-6]
- The `uv` workspace includes members matching `libs/*`, `services/*`, and `tools/*`, and resolves 9 packages as `{ workspace = true }` sources. [pyproject.toml:30-46]
- The `dev` dependency group installs all 9 workspace packages alongside `import-linter`, `mypy`, `pytest`, `pytest-asyncio`, `pytest-cov`, `pyyaml`, `ruff`, `types-PyYAML`, and `types-jsonschema`. [pyproject.toml:8-28]
- Ruff targets `py313` with `line-length = 88`, `quote-style = "preserve"`, and lint rule sets `E`, `F`, `I`, `UP`, `B`, `SIM`, and `RUF`. [pyproject.toml:48-66]
- Ruff excludes `.agents`, `.claude`, `.codebase-kb`, `.git`, `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, and `.venv`. [pyproject.toml:51-60]
- Mypy runs with `python_version = "3.13"`, `strict = true`, `explicit_package_bases = true`, `namespace_packages = true`, and adds all 9 package `src` directories to `mypy_path`. [pyproject.toml:68-84]
- Mypy excludes `.agents/`, `.venv/`, `services/[^/]+/alembic/`, `local-terminal-chat/`, and conftest.py files. [pyproject.toml:85-91]
- Import Linter configures `root_packages` for the 7 services (`media_storage`, `llm_service`, `orders_payments`, `astrology_kundli`, `voice_speech`, `conversation_brain`, `messaging_gateway`) with `include_external_packages = true`. [pyproject.toml:93-95]
- Each of the 7 services has 2 `forbidden` Import Linter contracts (14 total): `.domain` forbids `.api`, `.adapters`, `.worker`, `fastapi`, `sqlalchemy`, and `httpx`; `.application` forbids `.adapters`, `fastapi`, `sqlalchemy`, and `httpx`. [pyproject.toml:97-123] [pyproject.toml:125-151] [pyproject.toml:153-179] [pyproject.toml:181-207] [pyproject.toml:209-235] [pyproject.toml:237-263] [pyproject.toml:265-291]
- An additional `forbidden` Import Linter contract with `allow_indirect_imports = true` isolates `messaging_gateway.adapters.providers.whatsapp` from `messaging_gateway.api`, `messaging_gateway.application`, `messaging_gateway.domain`, `messaging_gateway.ports`, `messaging_gateway.settings`, `messaging_gateway.main`, `messaging_gateway.worker`, `messaging_gateway.adapters.db`, `messaging_gateway.adapters.clients`, and `messaging_gateway.adapters.providers.registry`. [pyproject.toml:293-311]
- Pytest uses `addopts = ["--import-mode=importlib"]`, `asyncio_mode = "auto"`, and `asyncio_default_fixture_loop_scope = "function"`, skipping `.agents`, `.git`, caches, `.venv`, `docs`, and `prds`. [pyproject.toml:313-326]
- The SQL script `infra/postgres/init-dbs.sql` creates 7 logical databases (`db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`) only if each `datname` does not already exist in `pg_database`. Comment states: "Initialize all 7 isolated logical databases for Shubhmanglam v1 (D-003)." [infra/postgres/init-dbs.sql:1-8]
- Docker Compose mounts `infra/postgres/init-dbs.sql` read-only at `/docker-entrypoint-initdb.d/01-init-dbs.sql` in the `postgres:18-alpine` container and binds port `5432` to `127.0.0.1:${POSTGRES_PORT:-5433}`. [docker-compose.yml:2-13]
- Every application HTTP service container builds from context `.` using its own Dockerfile under services, sets `restart: unless-stopped`, binds its port on `127.0.0.1`, joins `shubhmanglam_net`, and defines a `/readyz` healthcheck via Python `urllib.request.urlopen` with `timeout=3`. [docker-compose.yml:23-52] [docker-compose.yml:54-85] [docker-compose.yml:87-119] [docker-compose.yml:121-155] [docker-compose.yml:157-197] [docker-compose.yml:199-242] [docker-compose.yml:275-317]
- The `conversation-brain-worker` container builds from context `.` using `services/conversation-brain/Dockerfile`, runs `["python", "-m", "conversation_brain.worker_main"]`, sets `restart: unless-stopped` and `stop_grace_period: 40s`, sets `ENABLE_WORKERS: "true"`, joins `shubhmanglam_net`, and declares no port bindings or healthcheck. [docker-compose.yml:244-273]
- The Makefile defines phony targets `up`, `down`, `lint`, `test`, and `migrate`. [Makefile:1-28]
- The `lint` target runs `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and conditionally runs `uv run lint-imports` when `.importlinter` exists or `pyproject.toml` defines non-empty `tool.importlinter.contracts`. [Makefile:9-17]
- The `migrate` target iterates over `services/*` and executes `uv run --directory "$$svc" alembic upgrade head` for each directory containing `alembic.ini`. [Makefile:22-28]
- GitHub Actions workflow `CI` runs on `push` and `pull_request` with `contents: read` permission and `timeout-minutes: 15` on `ubuntu-latest`. [.github/workflows/ci.yml:1-13]
- The `ci` job checks out the repo, installs `uv` and Python `3.13`, runs `uv sync --locked --all-groups`, runs `make lint`, starts only the `postgres` compose service with `--wait --wait-timeout 90`, runs `make test`, and dumps `postgres` logs if any step fails. [.github/workflows/ci.yml:11-37]

### Root-level notes and operator commands
- `BRAIN_RESPONSE_CHANGES.md` is a running change-notes file for conversation-brain replies in the `goal_guided` flow, not a spec; its header states no code was edited and directs later implementation through `/change`. [BRAIN_RESPONSE_CHANGES.md:1-5]
- Its topics are JSON-driven interactive buttons, a mandatory birth-details read-back, a stuck `PENDING_CONFIRM` state, a loop that never triggers the free reading, and a recommended fix plan. Its "Current State" and root-cause statements are the notes' own and were not re-checked against code here. [BRAIN_RESPONSE_CHANGES.md:9-27] [BRAIN_RESPONSE_CHANGES.md:69-82] [BRAIN_RESPONSE_CHANGES.md:90-101] [BRAIN_RESPONSE_CHANGES.md:113-124] [BRAIN_RESPONSE_CHANGES.md:132-140]
- `CONVERSATION_WALKTHROUGH.md` is a turn-by-turn map of a new Hinglish user's `goal_guided` conversation, naming the prompt or JSON template to edit for each reply, plus replies observed in the running app; it contains chat data from a real session. [CONVERSATION_WALKTHROUGH.md:1-4] [CONVERSATION_WALKTHROUGH.md:122-124]
- `mycommands.txt` is an operator command scratchpad: `psql` queries on `db_brain` (`user_accounts` recent users and `consent_status`/`flow_override` for `channel_user_id = '8'`), `DELETE` `/v1/admin/users/` and `PATCH` `/v1/admin/users/$USER_ID/routing` / `/v1/admin/config` calls on port `8004` setting `goal_guided`, `local-terminal-chat/chat.sh up`, `docker compose` rebuild and log commands, and sourcing `.env`. [mycommands.txt:1-31]

## 3. Public interface

### Makefile targets
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `up` | make target | `up:` | Runs `docker compose up -d`. | [Makefile:3-4] |
| `down` | make target | `down:` | Runs `docker compose down`. | [Makefile:6-7] |
| `lint` | make target | `lint:` | Runs `ruff check .`, `ruff format --check .`, `mypy .`, and conditionally `lint-imports`. | [Makefile:9-17] |
| `test` | make target | `test:` | Runs `uv run pytest`. | [Makefile:19-20] |
| `migrate` | make target | `migrate:` | Runs `alembic upgrade head` in each `services/*` directory with `alembic.ini`. | [Makefile:22-28] |

### Docker Compose services
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `postgres` | compose service | `127.0.0.1:${POSTGRES_PORT:-5433}:5432` | Runs `postgres:18-alpine`, initializes 7 DBs via `01-init-dbs.sql`, healthchecks with `pg_isready`. | [docker-compose.yml:2-21] |
| `media-storage` | compose service | `127.0.0.1:${MEDIA_STORAGE_PORT:-8007}:8007` | Uses `db_media`, mounts `media_data` at `/data/media`, waits on `postgres`. | [docker-compose.yml:23-52] |
| `llm` | compose service | `127.0.0.1:${LLM_PORT:-8003}:8003` | Uses `db_llm`, waits on `postgres`. | [docker-compose.yml:54-85] |
| `orders-payments` | compose service | `127.0.0.1:${ORDERS_PAYMENTS_PORT:-8006}:8006` | Uses `db_orders`, waits on `postgres`. | [docker-compose.yml:87-119] |
| `astrology-kundli` | compose service | `127.0.0.1:${ASTROLOGY_KUNDLI_PORT:-8005}:8005` | Uses `db_astrology`, waits on `postgres` and `media-storage`. | [docker-compose.yml:121-155] |
| `voice-speech` | compose service | `127.0.0.1:${VOICE_SPEECH_PORT:-8002}:8002` | Uses `db_voice`, waits on `postgres`, `media-storage`, and `llm`. | [docker-compose.yml:157-197] |
| `conversation-brain` | compose service | `127.0.0.1:${CONVERSATION_BRAIN_PORT:-8004}:8004` | Uses `db_brain` with `ENABLE_WORKERS: "false"`, waits on `postgres`, `media-storage`, `llm`, `orders-payments`, `astrology-kundli`, and `voice-speech`. | [docker-compose.yml:199-242] |
| `conversation-brain-worker` | compose service | `python -m conversation_brain.worker_main` | Uses `db_brain` with `ENABLE_WORKERS: "true"`, `stop_grace_period: 40s`, waits on `conversation-brain`. | [docker-compose.yml:244-273] |
| `messaging-gateway` | compose service | `127.0.0.1:${MESSAGING_GATEWAY_PORT:-8001}:8001` | Uses `db_gateway`, waits on `postgres`, `media-storage`, `voice-speech`, and `conversation-brain`. | [docker-compose.yml:275-317] |

## 4. Data and state
- Named Docker volume `pg_data` persists Postgres data at `/var/lib/postgresql`. [docker-compose.yml:11-12] [docker-compose.yml:319-320]
- Named Docker volume `media_data` persists media storage at `/data/media`. [docker-compose.yml:40-41] [docker-compose.yml:319-321]
- Docker bridge network `shubhmanglam_net` connects all 9 compose services. [docker-compose.yml:20-21] [docker-compose.yml:51-52] [docker-compose.yml:84-85] [docker-compose.yml:118-119] [docker-compose.yml:154-155] [docker-compose.yml:196-197] [docker-compose.yml:241-242] [docker-compose.yml:272-273] [docker-compose.yml:316-317] [docker-compose.yml:323-325]
- Logical Postgres databases created by `infra/postgres/init-dbs.sql`: `db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`. [infra/postgres/init-dbs.sql:2-8]

## 5. Key flows

### CI pipeline flow
1. Triggered on `push` or `pull_request` on `ubuntu-latest` with `timeout-minutes: 15`. [.github/workflows/ci.yml:3-13]
2. Checks out code via actions/checkout@v4 and sets up `uv` with Python `3.13` via astral-sh/setup-uv@v5. [.github/workflows/ci.yml:15-21]
3. Runs `uv sync --locked --all-groups`. [.github/workflows/ci.yml:23-24]
4. Runs `make lint`. [.github/workflows/ci.yml:26-27]
5. Starts Postgres via `docker compose up -d --wait --wait-timeout 90 postgres`. [.github/workflows/ci.yml:29-30]
6. Runs `make test`. [.github/workflows/ci.yml:32-33]
7. Error branch: on `failure()`, runs `docker compose logs postgres`. [.github/workflows/ci.yml:35-37]

### Compose service startup dependency order
1. `postgres` starts first and passes `pg_isready`. [docker-compose.yml:2-19]
2. `media-storage`, `llm`, and `orders-payments` start once `postgres` is `service_healthy`. [docker-compose.yml:23-23] [docker-compose.yml:42-44] [docker-compose.yml:54-54] [docker-compose.yml:75-77] [docker-compose.yml:87-87] [docker-compose.yml:109-111]
3. `astrology-kundli` waits for `postgres` and `media-storage` (`service_healthy`). [docker-compose.yml:121-121] [docker-compose.yml:143-147]
4. `voice-speech` waits for `postgres`, `media-storage`, and `llm` (`service_healthy`). [docker-compose.yml:157-157] [docker-compose.yml:183-189]
5. `conversation-brain` waits for `postgres`, `media-storage`, `llm`, `orders-payments`, `astrology-kundli`, and `voice-speech` (`service_healthy`). [docker-compose.yml:199-199] [docker-compose.yml:222-234]
6. `conversation-brain-worker` waits for `conversation-brain` (`service_healthy`). [docker-compose.yml:244-244] [docker-compose.yml:269-271]
7. `messaging-gateway` waits for `postgres`, `media-storage`, `voice-speech`, and `conversation-brain` (`service_healthy`). [docker-compose.yml:275-275] [docker-compose.yml:301-309]

### `make lint` import-linter check
1. Runs `ruff check .`, `ruff format --check .`, and `mypy .`. [Makefile:10-12]
2. Checks if `.importlinter` exists or if `pyproject.toml` has truthy `tool.importlinter.contracts`. [Makefile:13]
3. If true, runs `uv run lint-imports`; otherwise echoes `"lint-imports: skipped (no import-linter contracts configured yet)"`. [Makefile:14-17]

## 6. Dependencies
- Internal workspace packages wired in `pyproject.toml`: `astrology-kundli`, `conversation-brain`, `eval-cli`, `llm-service`, `media-storage`, `messaging-gateway`, `orders-payments`, `shared`, `voice-speech`. [pyproject.toml:30-39]
- Internal Dockerfiles referenced by `docker-compose.yml`: `services/media-storage/Dockerfile`, `services/llm/Dockerfile`, `services/orders-payments/Dockerfile`, `services/astrology-kundli/Dockerfile`, `services/voice-speech/Dockerfile`, `services/conversation-brain/Dockerfile` (used by both `conversation-brain` and `conversation-brain-worker`), `services/messaging-gateway/Dockerfile`. [docker-compose.yml:26] [docker-compose.yml:57] [docker-compose.yml:90] [docker-compose.yml:124] [docker-compose.yml:160] [docker-compose.yml:199] [docker-compose.yml:202] [docker-compose.yml:244] [docker-compose.yml:247] [docker-compose.yml:278]
- External dev dependencies: `import-linter>=2.1`, `mypy>=1.14`, `pytest>=8.3`, `pytest-asyncio>=0.25`, `pytest-cov>=6.0`, `pyyaml>=6.0`, `ruff>=0.9`, `types-PyYAML>=6.0`, `types-jsonschema>=4.23`. [pyproject.toml:13-26]
- External container image: `postgres:18-alpine`. [docker-compose.yml:3]
- External GitHub Actions: actions/checkout@v4, astral-sh/setup-uv@v5. [.github/workflows/ci.yml:16] [.github/workflows/ci.yml:19]

## 7. Configuration

### Shared / Postgres / Port variables
| Variable | Default | Used by | Source |
|---|---|---|---|
| `POSTGRES_USER` | `postgres` | `postgres` and service `DATABASE_URL` values | [docker-compose.yml:6] [docker-compose.yml:31] |
| `POSTGRES_PASSWORD` | `postgres` | `postgres` and service `DATABASE_URL` values | [docker-compose.yml:7] [docker-compose.yml:31] |
| `POSTGRES_DB` | `postgres` | `postgres` | [docker-compose.yml:8] |
| `POSTGRES_PORT` | `5433` | `postgres` host port | [docker-compose.yml:10] |
| `INTERNAL_API_KEY` | `change-me-internal-api-key` | All 7 services + `conversation-brain-worker` | [docker-compose.yml:36] [docker-compose.yml:63] [docker-compose.yml:96] [docker-compose.yml:130] [docker-compose.yml:166] [docker-compose.yml:208] [docker-compose.yml:244] [docker-compose.yml:253] [docker-compose.yml:284] |
| `ADMIN_API_KEY` | `change-me-admin-api-key` | All 7 services + `conversation-brain-worker` | [docker-compose.yml:37] [docker-compose.yml:64] [docker-compose.yml:97] [docker-compose.yml:131] [docker-compose.yml:167] [docker-compose.yml:209] [docker-compose.yml:244] [docker-compose.yml:254] [docker-compose.yml:285] |
| `ALERT_WEBHOOK_URL` | empty | All 7 services + `conversation-brain-worker` | [docker-compose.yml:38] [docker-compose.yml:72] [docker-compose.yml:106] [docker-compose.yml:140] [docker-compose.yml:180] [docker-compose.yml:219] [docker-compose.yml:244] [docker-compose.yml:267] [docker-compose.yml:298] |
| `LOG_LEVEL` | `INFO` | All 7 services + `conversation-brain-worker` | [docker-compose.yml:39] [docker-compose.yml:73] [docker-compose.yml:107] [docker-compose.yml:141] [docker-compose.yml:181] [docker-compose.yml:220] [docker-compose.yml:244] [docker-compose.yml:268] [docker-compose.yml:299] |

### Service-specific Compose environment variables
- `media-storage`: `MEDIA_STORAGE_PORT` (`8007`), `MEDIA_STORAGE_BACKEND` (`local_volume`), `MEDIA_STORAGE_ROOT` (`/data/media`), `MEDIA_INTERNAL_BASE_URL` (`http://media-storage:8007`), `MEDIA_ALLOW_PRIVATE_SOURCE_URLS` (`false`). [docker-compose.yml:23] [docker-compose.yml:29-35]
- `llm`: `LLM_PORT` (`8003`), `LLM_KEY_ENCRYPTION_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `CEREBRAS_API_KEY` (all empty), `LLM_PROVIDER_MODE` (`real`). [docker-compose.yml:54] [docker-compose.yml:60-71]
- `orders-payments`: `ORDERS_PAYMENTS_PORT` (`8006`), `CONVERSATION_BRAIN_BASE_URL` (`http://conversation-brain:8004`), `RAZORPAY_MODE` (`real`), `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (empty), `APPROVAL_TOKEN_SECRET` (`change-me-approval-token-secret`), `ANONYMIZATION_SALT` (`change-me-anonymization-salt`), `PUBLIC_ADMIN_BASE_URL` (`http://127.0.0.1:8006`). [docker-compose.yml:87] [docker-compose.yml:93-105]
- `astrology-kundli`: `ASTROLOGY_KUNDLI_PORT` (`8005`), `MEDIA_STORAGE_BASE_URL` (`http://media-storage:8007`), `PROKERALA_MODE` (`real`), `PROKERALA_CLIENT_ID`, `PROKERALA_CLIENT_SECRET` (empty), `PROKERALA_BASE_URL` (`https://api.prokerala.com`), plus hardcoded container paths `SWISSEPH_EPHE_PATH`, `GAZETTEER_PATH`, and `FONTS_DIR`. [docker-compose.yml:121] [docker-compose.yml:127-139]
- `voice-speech`: `VOICE_SPEECH_PORT` (`8002`), `MEDIA_STORAGE_BASE_URL` (`http://media-storage:8007`), `LLM_BASE_URL` (`http://llm:8003`), `NAVANA_MODE` (`real`), `NAVANA_API_KEY` (empty), `NAVANA_STT_BASE_URL` (`https://stt.navana.ai`), `NAVANA_TTS_BASE_URL` (`https://tts.navana.ai`), `NAVANA_STT_MODEL` (`hi-banking-v2-8khz`), `BOLNA_MODE` (`real`), `BOLNA_API_KEY` (empty), `BOLNA_BASE_URL` (`https://api.bolna.ai`), `LOCAL_VOICE_MODE` (`fake`), `LOCAL_VOICE_BASE_URL` (empty). [docker-compose.yml:157] [docker-compose.yml:163-179]
- `conversation-brain`: `CONVERSATION_BRAIN_PORT` (`8004`), `MEDIA_STORAGE_URL` (`http://media-storage:8007`), `LLM_SERVICE_URL` (`http://llm:8003`), `ORDERS_PAYMENTS_URL` (`http://orders-payments:8006`), `ASTROLOGY_KUNDLI_URL` (`http://astrology-kundli:8005`), `VOICE_SPEECH_URL` (`http://voice-speech:8002`), `MESSAGING_GATEWAY_URL` (`http://messaging-gateway:8001`), `ENABLE_WORKERS` (`"false"`), `DB_POOL_SIZE` (from `API_DB_POOL_SIZE`, default `5`), `DB_MAX_OVERFLOW` (from `API_DB_MAX_OVERFLOW`, default `5`). [docker-compose.yml:199] [docker-compose.yml:205-221]
- `conversation-brain-worker`: `MEDIA_STORAGE_URL` (`http://media-storage:8007`), `LLM_SERVICE_URL` (`http://llm:8003`), `ORDERS_PAYMENTS_URL` (`http://orders-payments:8006`), `ASTROLOGY_KUNDLI_URL` (`http://astrology-kundli:8005`), `VOICE_SPEECH_URL` (`http://voice-speech:8002`), `MESSAGING_GATEWAY_URL` (`http://messaging-gateway:8001`), `ENABLE_WORKERS` (`"true"`), `TURN_WORKER_CONCURRENCY` (`20`), `READING_CONCURRENCY` (`5`), `DB_POOL_SIZE` (`20`), `DB_MAX_OVERFLOW` (`10`), `WORKER_SHUTDOWN_DRAIN_SEC` (`30`). [docker-compose.yml:244] [docker-compose.yml:255-266]
- `messaging-gateway`: `MESSAGING_GATEWAY_PORT` (`8001`), `MEDIA_STORAGE_URL` (`http://media-storage:8007`), `VOICE_SPEECH_URL` (`http://voice-speech:8002`), `CONVERSATION_BRAIN_URL` (`http://conversation-brain:8004`), `DEFAULT_CHANNEL` (`whatsapp`), `GATEWAY_WHATSAPP__MODE` (`real`), `GATEWAY_WHATSAPP__APP_SECRET`, `GATEWAY_WHATSAPP__ACCESS_TOKEN`, `GATEWAY_WHATSAPP__PHONE_NUMBER_ID`, `GATEWAY_WHATSAPP__VERIFY_TOKEN`, `GATEWAY_WHATSAPP__API_BASE_URL` (`https://graph.facebook.com`), `GATEWAY_WHATSAPP__API_VERSION` (`v21.0`), `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL` (empty). [docker-compose.yml:275] [docker-compose.yml:281-297]

## 8. Errors and edge cases handled
- The SQL script `infra/postgres/init-dbs.sql` guards every `CREATE DATABASE` with `WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = ...)` so re-running the script is conditional on database absence. [infra/postgres/init-dbs.sql:2-8]
- The Makefile `migrate` target sets `set -e` so migration iteration stops on the first failing service. [Makefile:22-28]
- The Makefile `lint` target skips `uv run lint-imports` if neither `.importlinter` nor `tool.importlinter.contracts` is present. [Makefile:13-17]
- CI dumps `docker compose logs postgres` on `failure()`. [.github/workflows/ci.yml:35-37]
- Postgres and the 7 HTTP application services configure `healthcheck` retries (`retries: 10` for `postgres`, `retries: 5` for application services), and compose services set `restart: unless-stopped`. [docker-compose.yml:4-19] [docker-compose.yml:27-50] [docker-compose.yml:248]
- `conversation-brain-worker` sets `stop_grace_period: 40s` and `WORKER_SHUTDOWN_DRAIN_SEC` defaulting to `30`. [docker-compose.yml:244] [docker-compose.yml:250] [docker-compose.yml:266]

## 9. Tests
- `infra/tests/integration/test_ci_postgres_integration.py`: `test_infra_6b_ci_postgres_startup_runs_shared_integration_standalone`. [infra/tests/integration/test_ci_postgres_integration.py:100-100]
- `infra/tests/integration/test_infra_integration.py`: `test_infra_1_postgres_18_all_7_logical_dbs`, `test_infra_1b_postgres_restart_preserves_all_7_dbs`, `test_infra_2_make_lint_passes`. [infra/tests/integration/test_infra_integration.py:92-92] [infra/tests/integration/test_infra_integration.py:116-116] [infra/tests/integration/test_infra_integration.py:137-137]
- `infra/tests/unit/test_ci_postgres.py`: `test_infra_6_ci_starts_postgres_before_make_test`. [infra/tests/unit/test_ci_postgres.py:35-35]
- `infra/tests/unit/test_scaffold.py`: `test_infra_1c_docker_compose_postgres_and_volumes`, `test_infra_3_pyproject_toml_workspace_and_tooling`, `test_infra_4_env_example_keys_and_no_live_secrets`, `test_infra_5_makefile_targets`, `test_infra_6_github_actions_ci_workflow`. [infra/tests/unit/test_scaffold.py:83-83] [infra/tests/unit/test_scaffold.py:155-155] [infra/tests/unit/test_scaffold.py:204-204] [infra/tests/unit/test_scaffold.py:230-230] [infra/tests/unit/test_scaffold.py:252-252]

## 10. Unknowns and gaps
- NOT_IN_CODE: no deploy, publish, or release job exists in `.github/workflows/ci.yml`. searched: `grep "deploy|publish|release" --path .github/workflows/ci.yml`
- NOT_IN_CODE: CI does not run database migrations (`make migrate` / `alembic`). searched: `grep "migrate|alembic" --path .github/workflows/ci.yml`
- NOT_IN_CODE: `shared` and `eval_cli` are not listed in `tool.importlinter.root_packages` and have no import-linter contracts in `pyproject.toml`. [pyproject.toml:93-95] searched: `grep "root_packages.*(shared|eval_cli)" --path pyproject.toml`
- UNKNOWN: runtime environment values supplied via `.env` or CI secrets (not read here) and whether `docker-compose.yml` defaults are overridden in deployment environments. [docker-compose.yml:6-10] [docker-compose.yml:298]
- UNKNOWN: internal behavior of each service's Dockerfile and `/readyz` endpoint (documented in their respective service shards). [docker-compose.yml:26] [docker-compose.yml:46]
- UNKNOWN: exact third-party behavior of actions/checkout@v4, astral-sh/setup-uv@v5, `uv`, `ruff`, `mypy`, `import-linter`, and `pytest`. [.github/workflows/ci.yml:16-24] [pyproject.toml:13-26]
