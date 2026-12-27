# Task `5.1-fix1` — Implementation Plan

## Production & Infra Changes (Minimal, Scoped to `5.1-fix1.folders`)
1. `services/messaging-gateway/src/messaging_gateway/adapters/providers/fake_whatsapp_adapter.py` (+ wiring in `config.py` / `main.py` where `FakeWhatsAppAdapter` is constructed):
   - Add optional `fake_media_base_url: str | None = None` constructor parameter (sourced from `WHATSAPP_FAKE_MEDIA_BASE_URL` env var).
   - For normal `provider_media_id` values when `fake_media_base_url` is set, return `{fake_media_base_url.rstrip('/')}/{provider_media_id}`.
   - Keep `https://fake.whatsapp.test/media/{provider_media_id}` for `force_media_fetch_error_*` IDs (or when unset) so `e2e#1b` and existing unit tests keep working unchanged.
2. `services/llm/src/llm_service/adapters/providers/fake_provider.py`:
   - Inspect `request.output_format` / `request.output_schema`: when structured JSON is requested and no queued response exists, return a schema-valid JSON string (matching `properties` / `required` keys with safe typed defaults, including `is_in_context_followup`/`detected_topic` for `context_empathy` and `remedies`/arrays where required).
   - Keep `"Namaste! Aapka din shubh ho."` for plain-text generations.
3. `docker-compose.yml`:
   - Line 191 (`voice-speech` healthcheck): change `/healthz` to `/readyz` to match all other 6 services.

## Unit Tests
4. `services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py` (`e2e#fix1-1`)
5. `services/llm/tests/unit/test_fake_provider_structured_json.py` (`e2e#fix1-2`)

## E2E Suite Upgrades (`tests/e2e/`)
6. `tests/e2e/docker-compose.e2e.yml` & `tests/e2e/conftest.py`:
   - Add a real minimal valid OGG/Opus fixture generated/committed under `tests/e2e/fixtures/` (or served by a tiny helper HTTP server / compose service reachable from `media-storage` via `WHATSAPP_FAKE_MEDIA_BASE_URL`).
   - Pass `WHATSAPP_FAKE_MEDIA_BASE_URL` to `messaging-gateway` in `docker-compose.e2e.yml`.
7. `tests/e2e/test_e2e_flow1_voice_crisis.py` (`e2e#fix1-3`, `e2e#fix1-4`):
   - Drive `e2e#1` through the real WhatsApp webhook → `media-storage` → `voice-speech` `POST /v1/stt` (assert `200`, non-empty transcript, `db_voice.voice_usage_logs` `stt` row) → `conversation-brain` crisis bypass (`14416`, `crisis_self_harm` urgent alert, `safety_turn` release note).
   - In `e2e#1b`, also assert the rate-limited `voice_store_error` notice in `db_gateway.outbound_messages`.
8. `tests/e2e/test_e2e_flow2_onboarding_kundli.py` (`e2e#fix1-5`):
   - Complete probing (`max_free_probes=2`), wait deterministically on `r5` so it cannot race into `e2e#4a`, and assert welcome credit grant, `llm` `free_reading` call, `image` chart delivery, Part 1 `Accepted`, and `COMMITTED` hold.
9. `tests/e2e/test_e2e_flow3_payments_and_readings.py` (`e2e#fix1-6`, `e2e#fix1-7`):
   - Open a 24h WhatsApp window before Razorpay & Manual UPI confirmations so `payment.confirmed` is processed as reachable.
   - Verify 0-credit follow-up, paid genre precautionary notice, paywall link, Razorpay webhook, `llm` `paid_reading` + `SAAR`, `voice-speech` TTS, hold commit, and duplicate-UTR `critical` alert.
10. `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py` (`e2e#fix1-8`, `e2e#fix1-9`):
    - Seed overdue `db_gateway.burst_buffers` row + item before container restart and verify flush → `completed` → `conversation-brain` delivery.
    - Assert exact expected terminal status on `crisis_checkin_jobs`.
    - Inspect actual `db_llm.llm_usage_logs` rows (after `llm` served real fake-mode generation calls) and `llm` container logs for zero PII / raw prompts.

## Verification
1. Unit tests: `uv run pytest services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py services/llm/tests/unit/test_fake_provider_structured_json.py -v`
2. Rebuild & restart fake-mode stack: `docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build`
3. Run full E2E suite: `uv run pytest tests/e2e/ -v --tb=short`
4. `make lint`, `python3 .agents/scripts/tests_lock.py check`, `python3 .agents/scripts/check_dag.py`
