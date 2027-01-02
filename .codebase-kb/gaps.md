---
doc: gaps
title: Known Gaps, Unknowns, and Cross-Module Open Questions
kind: gaps
covers:
  - pyproject.toml
verified: true
---

# Known Gaps, Unknowns, and Cross-Module Open Questions

## 1. Uncovered files (`stale.py`)
NOT_IN_CODE: No uncovered source or test files reported. searched: `python3 .codebase-kb/tools/stale.py` (no `UNCOVERED` line; it did list docs as `STALE`, pending re-verification or re-indexing).

## 2. Cross-module questions and configuration drift
UNKNOWN: `.env.example` sets `NAVANA_MODE=fake` and `BOLNA_MODE=fake`, while `VoiceSpeechSettings` and `docker-compose.yml` default both to `"real"`; deployment intent for default voice mode is not settled in code alone.
UNKNOWN: `.env.example` defines `VOICE_PROVIDER_MODE=real` and `STORAGE_MODE=real`, neither of which is read by any `BaseSettings` class or wired in `docker-compose.yml`.
UNKNOWN: `media-storage` uses `MEDIA_INTERNAL_BASE_URL`, while callers split between `MEDIA_STORAGE_URL` (`messaging-gateway`, `conversation-brain`) and `MEDIA_STORAGE_BASE_URL` (`astrology-kundli`, `voice-speech`).
UNKNOWN: `LOG_LEVEL` is declared across service `BaseSettings` classes and `docker-compose.yml`, yet `shared.logging.configure_logging` takes no `log_level` parameter and filters at `logging.INFO`.
UNKNOWN: Static `wiring.py` omits external-caller webhook routes such as `messaging-gateway` `/v1/webhooks/whatsapp` (it only matches internal client URL strings to route decorators).
UNKNOWN: `voice-speech` declares `navana_base_url` on `VoiceSpeechSettings` with no references inside `services/voice-speech/src` (STT and TTS use `navana_stt_base_url` and `navana_tts_base_url`).
UNKNOWN: `astrology-kundli` passes `float(DEFAULT_RUNTIME_CONFIG["prokerala_timeout_seconds"])` to `ProkeralaEngine` at startup rather than reading live updates from `config_store`.
UNKNOWN: `astrology-kundli` `RefreshDailyTransitsUseCase.execute` does not check `service_enabled` or `transits_module_enabled` (unlike `GetTransitsUseCase`); whether callers gate it externally is unsettled.

## 3. Notable unknowns from module PRDs
UNKNOWN: `astrology-kundli` — runtime contents of bundled gazetteer JSON, Swiss Ephemeris files, and `kundli_assets` binary files are outside the Python shard docs.
UNKNOWN: `astrology-kundli` — no direct unit tests were found for `seconds_until_next_run`, `run_daily_transit_refresh`, or `daily_transit_worker_loop`.
UNKNOWN: `astrology-kundli` — external library behaviour of `swisseph` (`calc_ut`, `houses_ex`, `julday`).
UNKNOWN: `conversation-brain` — individual column definitions and foreign-key constraints inside `0001_initial_brain_schema.py` were not documented line-by-line in the adapter shard.
UNKNOWN: `conversation-brain` — SQLAlchemy `AsyncSession` / `async_sessionmaker` pooling and isolation-level runtime settings depend on the composition root wiring.
UNKNOWN: `conversation-brain` — `GOAL_GUIDED` and `GOAL_GUIDED_OUTPUT_SCHEMA` are defined in `schemas.py` and mapped in `registry.py`, but omitted from `prompts/__init__.py` `__all__`.
UNKNOWN: `conversation-brain` — no `hindi` or `english` translations are populated in `gates.json`, `payments.json`, `probing.json`, or 33 of 38 keys of `birth.json` (runtime falls back to `hinglish`).
UNKNOWN: `conversation-brain` — client, provider, and repository `Protocol` ports do not specify HTTP paths, timeouts, retry policies, locking, or lease semantics (defined in adapter implementations).
UNKNOWN: `orders-payments` — runtime discount evaluation logic is absent in v1 (`DiscountEngine` docstring cites `D-021`).
UNKNOWN: `orders-payments` — default expiry duration and secret source for approval tokens are passed in by callers rather than enforced inside `approval_token.py`.
UNKNOWN: `orders-payments` — absolute hold ceiling value is passed in by callers rather than defined inside `ledger_rules.py`.
UNKNOWN: `voice-speech` — exact vendor request/response schemas and SLA semantics for Navana, Bolna, and self-hosted endpoints beyond what HTTP adapters construct and parse.
UNKNOWN: `voice-speech` — runtime `ffmpeg`/`ffprobe` binary version and codec availability in the deployment image (invoked via subprocess without version checks).
UNKNOWN: `libs/shared` — no retry, backoff, circuit-breaker, or rate-limiting logic exists in `libs/shared/src` (each service implements its own resilience policies).
UNKNOWN: `platform` — runtime environment values supplied via `.env` or CI secrets outside `docker-compose.yml` defaults.
UNKNOWN: `platform` — `shared` and `eval_cli` are not listed in `tool.importlinter.root_packages` and have no `import-linter` contracts in `pyproject.toml`.
UNKNOWN: `platform` — CI does not run database migrations (`make migrate` / `alembic`) and defines no deploy, publish, or release job.
UNKNOWN: Third-party library internals (`fastapi`, `pydantic`, `sqlalchemy`, `httpx`, `structlog`, `uv`, `ruff`, `mypy`, `import-linter`, `pytest`) beyond the arguments passed at call sites.
