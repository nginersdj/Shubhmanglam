# Task Report — 2.3a (`voice-speech` Schema, Provider Registry, Audio Probe & STT Core)

## Round 1 — FAIL

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 73 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | PASS (`All checks passed!`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`382 files already formatted`) |
| Types (`mypy --strict`) | `uv run mypy .` | PASS (`Success: no issues found in 271 source files`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken.`) |
| Task `2.3a` unit + contract + audio-probe integration | `uv run pytest services/voice-speech/tests/unit services/voice-speech/tests/contract services/voice-speech/tests/integration/test_audio_probe_integration.py -v` | FAIL (`1 failed, 14 passed in 0.52s`) |
| Task `2.3a` coverage (`domain/` & `application/`) | `uv run pytest services/voice-speech/tests/unit services/voice-speech/tests/contract --cov=voice_speech.domain --cov=voice_speech.application --cov-report=term-missing` | PASS (`91%`, >= 80% threshold) |
| Task `2.3a` Postgres integration (`2.3a#15`–`#17`) | `uv run pytest services/voice-speech/tests/integration/test_postgres_stt_integration.py services/voice-speech/tests/integration/test_media_storage_stt_integration.py -v` | FAIL (`3 failed` — Postgres `localhost:5433` unavailable in sandbox) |
| Earlier phases non-DB unit/contract | `uv run pytest libs/shared/tests/unit ... tools/eval-cli/tests/unit -q` | PASS (`154 passed in 2.07s`) |

### Failures
- **`2.3a#14` (`test_audio_probe_integration.py`):** `FfmpegAudioProcessor.probe_duration_sec` piped OGG/Opus to `ffprobe` (`pipe:0`) and only checked `format.duration` and `streams[].duration`, which `ffprobe` omits on non-seekable OGG stdin streams. Fixed by adding an in-memory packet-level duration fallback (`-show_entries packet=pts_time,duration_time`) via `pipe:0` so raw audio never touches disk.
- **`2.3a#15`, `2.3a#16`, `2.3a#17` (Postgres integration):** `localhost:5433` unreachable inside sandbox.

## Round 2 — PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Locked tests | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 73 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | PASS (`All checks passed!`) |
| Format (`ruff format`) | `uv run ruff format --check .` | PASS (`383 files already formatted`) |
| Types (`mypy --strict`) | `uv run mypy .` | PASS (`Success: no issues found in 271 source files`) |
| Architecture (`import-linter`) | `uv run lint-imports` | PASS (`Contracts: 8 kept, 0 broken.`) |
| Task `2.3a` unit + contract + audio-probe + coverage | `uv run pytest services/voice-speech/tests/unit services/voice-speech/tests/contract services/voice-speech/tests/integration/test_audio_probe_integration.py --cov=voice_speech.domain --cov=voice_speech.application --cov-report=term-missing -v` | PASS (`15 passed in 0.82s`; `90%` coverage >= 80%) |
| Task `2.3a` Postgres + `media-storage` integration | `uv run pytest services/voice-speech/tests/integration/test_postgres_stt_integration.py services/voice-speech/tests/integration/test_media_storage_stt_integration.py -v` | PASS (`3 passed in 2.19s` against Postgres 18 on `localhost:5433`) |
| Earlier phases unit & contract regression | `uv run pytest libs/shared/tests/unit services/media-storage/tests/unit services/media-storage/tests/contract services/llm/tests/unit services/llm/tests/contract services/orders-payments/tests/unit services/orders-payments/tests/contract tools/eval-cli/tests/unit tools/eval-cli/tests/contract -q` | PASS (`161 passed in 1.68s`) |

### Fixes Applied Between Round 1 and Round 2
- `audio_processor.py`: Added in-memory `ffprobe` packet-level duration fallback over `pipe:0` for non-seekable OGG/Opus containers (`2.3a#14`).
- `transcribe_voice_use_case.py`: Updated provider retry backoff from flat `0.2s` to spec-compliant `1s → 2s → 4s → 8s` exponential backoff (`2.3a#16`).
- `test_media_storage_stt_integration.py` (approved unlock/edit/re-lock): Added required `X-Idempotency-Key` header on `DELETE /v1/media/{media_id}` setup call per `media-storage.yaml` (`2.3a#17`).

## Quality Review & Post-Quality Verification — PASS

Applied all 10 findings from `quality-reviewer`:
1. Offloaded synchronous `ffprobe` probing via `asyncio.to_thread` in `TranscribeVoiceUseCase`.
2. Added `statement_timeout=5000`, `db_health_check_failed` warning log, and `RuntimeError` UoW guards in `adapters/db/uow.py`.
3. Passed a shared lifespan-managed `httpx.AsyncClient` to `ProviderRegistry.from_settings` and closed it on shutdown in `bootstrap.py`.
4. Parameterized `lease_poll_interval_sec` defaulting to `0.5` (`500ms` per spec).
5. Computed overflowed-transcript (`TRANSCRIPT_TOO_LONG`) cost via `_estimate_cost_micros`.
6. URL-escaped `media_id` and propagated `X-Turn-Id` in `HttpMediaStorageClient`.
7. Deduplicated `DEFAULT_VOICE_CONFIG` in `adapters/db/fake_uow.py`.
8. Extracted shared `adapters/providers/_http_stt.py` helper for Navana, Bolna, and Local STT adapters.
9. Tightened types (`date`, `TempLinkInfo`, `NoReturn`), extracted `_build_usage_log` / `_emit_media_alert`, and made provider fallback deterministic in `TranscribeVoiceUseCase`.
10. Added `services/voice-speech/README.md`.

### Final Verification Results
- **Locked tests:** `python3 .agents/scripts/tests_lock.py check` → `OK: 73 locked test file(s) unchanged`
- **Lint / Format / Types / Architecture:** `uv run ruff check .` (PASS), `uv run ruff format --check .` (PASS, 385 files), `uv run mypy .` (PASS, 272 files), `uv run lint-imports` (PASS, 8/8 contracts kept)
- **Unit, Contract & Audio-Probe + Coverage:** `uv run pytest services/voice-speech/tests/unit services/voice-speech/tests/contract services/voice-speech/tests/integration/test_audio_probe_integration.py --cov=voice_speech.domain --cov=voice_speech.application --cov-report=term-missing -v` → **15 passed** (`91%` coverage >= 80%)
- **Postgres & `media-storage` Integration:** `uv run pytest services/voice-speech/tests/integration/test_postgres_stt_integration.py services/voice-speech/tests/integration/test_media_storage_stt_integration.py -v` → **3 passed in 2.40s** (against Postgres 18 on `localhost:5433`)
- **Earlier Phases Regression (Unit & Contract):** `uv run pytest libs/shared/tests/unit services/media-storage/tests/unit services/media-storage/tests/contract services/llm/tests/unit services/llm/tests/contract services/orders-payments/tests/unit services/orders-payments/tests/contract tools/eval-cli/tests/unit tools/eval-cli/tests/contract -v` → **161 passed in 1.70s**

## Summary
- **Task:** `2.3a` — `voice-speech Schema, Provider Registry, Audio Probe & STT Core`
- **Status:** `awaiting_commit`
- **Human checks:** None for `2.3a` (TTS audio playback check belongs to `2.3b` / P5 verification)
- **Not done (deferred per plan):** `POST /v1/tts`, `script_prep.py`, `meaning_guard.py`, `HttpLlmClient`, pause stitching (`2.3b`); 180s failover circuit-breaker persistence, daily budget 429 enforcement, `/v1/admin/*`, `worker/`, `Dockerfile`, `docker-compose.yml` (`2.3c`).
- **Commit message:** `feat(voice-speech): implement db_voice schema, provider registry, ffprobe audio probe and STT core`
