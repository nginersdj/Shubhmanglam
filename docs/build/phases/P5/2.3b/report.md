# Task Report — `2.3b` (`voice-speech` Script Prep, Meaning Guard, Pause Stitching, Persona & TTS Core)

## Summary
- **Task:** `2.3b` — `voice-speech` Script Prep, Meaning Guard, Pause Stitching, Persona & TTS Core
- **Result:**
  - **Unit + Contract + Coverage (`voice-speech`):** PASSED — `uv run pytest services/voice-speech/tests/unit services/voice-speech/tests/contract --cov=voice_speech.domain --cov=voice_speech.application --cov-fail-under=80 -v` (`37 passed in 0.88s`, `88.40%` coverage >= `80%`)
  - **Integration (DB-free `ffmpeg`/`ffprobe`):** PASSED — `uv run pytest services/voice-speech/tests/integration/test_audio_probe_integration.py services/voice-speech/tests/integration/test_tts_integration.py::test_2_3b_15_ffmpeg_concat_with_pauses_produces_mono_ogg_opus -v` (`2 passed in 1.04s`)
  - **Integration (Postgres `2.3b#16`, `2.3b#17`):** NOT RUN in sandbox (Postgres `localhost:5433` unreachable in sandbox; Main Coordinator will run on host before commit)
  - **Lint / Format / Types / Architecture:** PASSED — `make lint` (`ruff check .`: all passed; `ruff format --check .`: 402 files formatted; `mypy .`: 0 issues in 286 files; `lint-imports`: 8 kept, 0 broken)
  - **Earlier-Phase Regression (Unit + Contract):** PASSED — `uv run pytest libs/shared/tests/unit services/media-storage/tests/unit services/media-storage/tests/contract services/llm/tests/unit services/llm/tests/contract services/orders-payments/tests/unit services/orders-payments/tests/contract tools/eval-cli/tests/unit tools/eval-cli/tests/contract -q` (`161 passed in 1.72s`)
- **Rounds:**
  - **Round 1 (FAIL):** `generate_id('')` raised `ValueError` across 10 TTS unit/contract tests; `AlertPayload` had unexpected `trace_id` kwarg in `mypy --strict`; 15 `ruff` errors + 4 format diffs in `src/`; 25 `ruff` errors + 2 `mypy` errors in 3 locked `2.3b` test files. Fixed `generate_id('trc_').removeprefix('trc_')`, moved `trace_id` into `AlertPayload.context`, and fixed `src/` ruff/format.
  - **Round 2 (PARTIAL):** 37/37 unit+contract passed (`90%` coverage), `2.3b#15` passed, `mypy --strict src` passed; 1 remaining `E501` in `meaning_guard.py:68` fixed. Per user approval (Option 1 / D-046 on main), unlocked the 3 `2.3b` test files, fixed only ruff/format and `_probe_audio` return annotation (zero assertion changes), and re-locked all 3 with `tests_lock.py lock`.
  - **Quality Review + Round 3 (PASS):** Applied behaviour-preserving / future-saving fixes `#3` (single upload retry owner), `#4` (`asyncio.TaskGroup` sibling chunk cancellation), `#5` (decimal period guard + single-sentence >1,200 char word split), `#7` (`asyncio.to_thread` for `concat_with_pauses`), `#8` (release `audio_segments` + `concat_result` before upload), `#9` (`_post_envelope` deduplication, explicit `llm_client` param, removed dead `LlmClientError` & unused `GenerateVoiceResult` fields), and `#10` (`README.md`). Post-cleanup `test-runner` Round 3 passed all checks.
- **Human Checks:**
  1. `2.3b#H1` (optional): Run `POST /v1/tts` against a real TTS provider (`pandit_ji_v1`, `0.85×`) with a 2-paragraph Hinglish reading containing a question and numbers, download the returned `audio_media_id` via `media-storage` temp link, and verify native OGG/Opus voice-note playback with audible pauses (`1.3s` paragraph, `1.0s` question, `0.8s` sentence).
- **Changed Files:** (`git status` unavailable in worktree sandbox; tracked files created/modified in `services/voice-speech/` and `docs/build/`)
  - Created:
    - `services/voice-speech/src/voice_speech/adapters/providers/_http_tts.py`
    - `services/voice-speech/src/voice_speech/adapters/providers/navana_tts.py`
    - `services/voice-speech/src/voice_speech/adapters/providers/bolna_tts.py`
    - `services/voice-speech/src/voice_speech/adapters/providers/local_tts.py`
    - `services/voice-speech/src/voice_speech/application/generate_voice_use_case.py`
    - `docs/build/phases/P5/2.3b/report.md`
  - Modified:
    - `services/voice-speech/src/voice_speech/domain/script_prep.py`
    - `services/voice-speech/src/voice_speech/domain/meaning_guard.py`
    - `services/voice-speech/src/voice_speech/ports/clients.py`
    - `services/voice-speech/src/voice_speech/application/dto.py`
    - `services/voice-speech/src/voice_speech/adapters/clients/llm_client.py`
    - `services/voice-speech/src/voice_speech/adapters/clients/fake_llm.py`
    - `services/voice-speech/src/voice_speech/adapters/clients/media_storage_client.py`
    - `services/voice-speech/src/voice_speech/adapters/providers/audio_processor.py`
    - `services/voice-speech/src/voice_speech/adapters/providers/registry.py`
    - `services/voice-speech/src/voice_speech/adapters/db/repositories.py`
    - `services/voice-speech/src/voice_speech/api/schemas.py`
    - `services/voice-speech/src/voice_speech/api/router.py`
    - `services/voice-speech/src/voice_speech/bootstrap.py`
    - `services/voice-speech/src/voice_speech/main.py`
    - `services/voice-speech/README.md`
    - `services/voice-speech/tests/integration/test_tts_integration.py` (unlocked & re-locked per Option 1 / D-046: ruff/format & `_probe_audio` typing only)
    - `services/voice-speech/tests/unit/test_script_prep_and_guard.py` (unlocked & re-locked per Option 1 / D-046: ruff/format only)
    - `services/voice-speech/tests/unit/test_tts_core.py` (unlocked & re-locked per Option 1 / D-046: ruff/format only)
    - `docs/build/test-lock.json`
    - `docs/build/state.json`
- **Changed Tests:** `python3 .agents/scripts/tests_lock.py check` → `OK: 77 locked test file(s) unchanged`
- **Not Done:**
  - `2.3b#16` and `2.3b#17` Postgres integration tests (to be run on host against `localhost:5433` by Main Coordinator before commit).
  - Optional human audio check `2.3b#H1`.
  - Deferred to `2.3c`: 180s multi-provider TTS failover/circuit breaker, upfront TTS budget reservation + 30% Paid-Priority Reserve, `/v1/admin/*`, `02:30 IST` cleanup worker, `Dockerfile` / `docker-compose.yml` wiring, and quality risk items `#1` (in-memory ffmpeg pipe), `#2` (TTS pricing fallback), `#6` (narrowing `_call_llm` / alert error logging).
- **Commit Message:** `feat(voice-speech): implement script prep, meaning guard, pause stitching, persona & TTS core (2.3b)`

## Host Verification Update (User-Confirmed)
- `uv run pytest services/voice-speech/tests/integration/test_tts_integration.py -k "2_3b_16 or 2_3b_17" -v`: **PASSED (`2 passed, 1 deselected in 1.87s`)** against host Postgres `localhost:5433` (after unlocking, making `test_2_3b_17` self-contained with dummy `llm_provider_keys` snapshot/restore, and re-locking `test_tts_integration.py`).
- Real Navana vendor adapters wired per `https://docs.navana.ai/api-reference/synthesize/` (`POST https://tts.navana.ai/tts/bytes`, `X-API-Key`, PCM16→WAV wrapper) and user's STT curl (`POST https://stt.navana.ai/api/transcribe`, `X-Api-Key`). Host smoke test returned `HTTP/2 200` (`66,560` bytes PCM16, `16000 Hz`, `0.85×`, `2080ms`).
- Local checks after Navana adapter update: `make lint` **PASSED** (`ruff`, `mypy .` 0/286, `lint-imports` 8/8 kept), `37 passed` unit+contract tests, `tests_lock.py check` **OK: 77 locked test file(s) unchanged**.
- Note: `.env.example` also updated with `NAVANA_STT_BASE_URL`, `NAVANA_TTS_BASE_URL`, `NAVANA_STT_MODEL`, `NAVANA_API_KEY`, `BOLNA_*`, `LOCAL_VOICE_*` placeholders.
