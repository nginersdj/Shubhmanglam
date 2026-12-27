# Task `5.1-fix1` — Report

**Status:** `awaiting_commit` (Round 1 — all checks passing)

## Summary
Closed every E2E gap from `docs/build/phases/P10/verify.md` (`D-073`) and fixed two genuine cross-service bugs uncovered by running the real flows end to end (`D-074`, `D-075`).

## Changes
### Production & Infra
- [fake_whatsapp_adapter.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/src/messaging_gateway/adapters/providers/fake_whatsapp_adapter.py), [settings.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/src/messaging_gateway/settings.py), [bootstrap.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/src/messaging_gateway/bootstrap.py) — added optional `WHATSAPP_FAKE_MEDIA_BASE_URL` so normal voice media IDs resolve to the fake media fixture server while `force_media_fetch_error_*` IDs remain unreachable.
- [fake_provider.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/llm/src/llm_service/adapters/providers/fake_provider.py) — synthesize schema-valid JSON when `ExpectedOutputFormat.STRUCTURED_JSON` is requested without a queued override.
- [docker-compose.yml](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/docker-compose.yml) — switched `voice-speech` healthcheck from `/healthz` to `/readyz` (matching the other 6 services).
- [reading_orchestrator.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py) (`D-075`) — call `check_entitlement` before `reserve_hold` on `initial_overview` so `orders-payments` lazily grants welcome credits (previously failed with `Insufficient Credits` and silently reset to `probing`).
- [fake_tts.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/voice-speech/src/voice_speech/adapters/providers/fake_tts.py) (`D-075`) — return a real minimal valid 1s mono OGG/Opus clip instead of `b"OggS" + b"\x00"*128` (previously failed `ffmpeg` concat with CRC mismatch HTTP `500`).

### E2E Fixture & Test Suite
- Added `tests/e2e/fixtures/crisis.ogg` (651 bytes valid OGG/Opus, `1.0065s`) and `tests/e2e/fixtures/media_server.py`.
- Updated `tests/e2e/docker-compose.e2e.yml` to run `e2e-media-fixture` on `:8089` and pass `WHATSAPP_FAKE_MEDIA_BASE_URL`.
- Updated & re-locked `tests/e2e/conftest.py`, `test_e2e_flow1_voice_crisis.py`, `test_e2e_flow2_onboarding_kundli.py`, `test_e2e_flow3_payments_and_readings.py`, and `test_e2e_flow4_recovery_and_hygiene.py`.
- Added & locked unit tests: [test_fake_whatsapp_media_url.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py) and [test_fake_provider_structured_json.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/llm/tests/unit/test_fake_provider_structured_json.py).
- Recorded `D-074` (re-encrypt stale `gemini` row in `db_llm.llm_provider_keys` via admin API) and `D-075` (expand `5.1-fix1.folders` for `services/conversation-brain/` and `services/voice-speech/`).

## Verification
- `uv run pytest tests/e2e/ -v --tb=short` (live fake-mode Docker Compose stack): **10 passed in 89.58s**
- `uv run pytest services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py services/llm/tests/unit/test_fake_provider_structured_json.py -v`: **5 passed in 0.49s**
- `uv run pytest services/conversation-brain/tests/unit/ services/voice-speech/tests/unit/ -q`: **184 passed in 2.48s**
- `make lint`: **PASS** (`ruff check .`, `ruff format --check .` 750 files, `mypy .` 543 files, `lint-imports` 14/14 contracts)
- `python3 .agents/scripts/tests_lock.py check`: **PASS** (`OK: 160 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: **PASS** (`OK`)

## Suggested commit message
```
fix(e2e): close P10 E2E gaps and fix welcome-credit and fake TTS bugs (5.1-fix1)
```
