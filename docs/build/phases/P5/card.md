# Phase P5 — `voice-speech` Service

## Scope
- Complete `services/voice-speech/` (`:8002`, `db_voice`): Alembic migrations, `ProviderRegistry` (Navana → Bolna → Local + Fake adapters), `AudioProcessor` (`ffmpeg`/`ffprobe` OGG/Opus + persona silence-pause stitching per `D-017`), `POST /v1/stt` (6MB/180s/3,000-char limits, `Needs Clarification`, STT dedup by `Media ID`), `script_prep.py` + `meaning_guard.py` + `llm` (`script_rewrite`) paragraph chunking before number verbalization (`D-025`), separable `PersonaProfile` (Pandit-ji 0.85×), `POST /v1/tts` (4k/12k limits, `Media ID`-only exchange), 180s failover/health bypass, upfront TTS char reservation (`120k/day` w/ 30% paid reserve, `1,000` STT min/day), independent kill switches, `/v1/admin/*`, `02:30 IST` cleanup worker, `Dockerfile` (w/ `ffmpeg`) & Docker Compose wiring.

## Out of Scope
- Raw audio bytes to/from callers, caller UX apologies/fallbacks, WhatsApp delivery, pre-recorded clips.

## Tasks (in order)
1. **2.3a** — Schema, Provider Registry, Audio Probe & STT Core
2. **2.3b** — Script Prep, Meaning Guard, Pause Stitching, Persona & TTS Core
3. **2.3c** — 180s Failover, Daily Budgets, Kill Switches, Admin & Cleanup Worker

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`), `media-storage.yaml` (`P1`), `llm.yaml` (`P2`).
- **Produced:** `docs/tech/contracts/api/voice-speech.yaml` (`POST /v1/stt`, `POST /v1/tts`, `/v1/admin/*`, `/healthz`, `/readyz`).

## Test Strategy
- **Unit:** Script cleanup/verbalization, `meaning_guard` retry & clean fail on `llm` error, budget reservation & 30% paid reserve, 180s failover, kill switches (`voice-speech#1`–`#15` with fake speech/LLM/media adapters).
- **Contract:** 6-status vocabulary and `Media ID`-only schemas against `voice-speech.yaml`.
- **Integration:** Real Postgres (`db_voice`) + real `ffmpeg`/`ffprobe` OGG/Opus stitching + `media-storage` (`P1`) temp-link/upload + `llm` (`P2`) `script_rewrite`.
- **Human:** Optional audio playback check of stitched OGG/Opus voice note with Pandit-ji pauses.

## Integration Points with Earlier Phases
- Integrates with `P1` (`media-storage`) for temp-link audio fetch and TTS OGG/Opus upload, and `P2` (`llm`) for `script_rewrite`.

## Done Criteria
- `2.3a`, `2.3b`, `2.3c` committed and `done`.
- `voice-speech#1` through `voice-speech#15` passing; `voice-speech` container healthy in Docker Compose.
