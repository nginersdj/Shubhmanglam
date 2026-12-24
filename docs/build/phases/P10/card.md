# Phase P10 — Full-Stack Docker Compose E2E Verification

## Scope
- Automated full-stack E2E test suite (`tests/e2e/`) spinning up PostgreSQL 18 + all 7 service containers via `docker compose up` (using test doubles for external providers per team rules) and verifying all 4 critical cross-service journeys plus crash/restart recovery and full-monorepo `make lint`.

## Out of Scope
- Real external vendor calls (WhatsApp Cloud, Razorpay live, Prokerala live, Navana/Bolna live, live LLM APIs — those are manual human checks).

## Tasks (in order)
1. **5.1** — End-to-End Integration Suite (`docker compose up`)

## Contracts Used & Produced
- **Used:** All 7 service OpenAPI contracts (`docs/tech/contracts/api/*.yaml`), `docs/tech/contracts/events.md`, `docs/tech/contracts/flows.md`.
- **Produced:** Automated E2E regression suite under `tests/e2e/`.

## Test Strategy
- **E2E (4 flows):**
  1. Inbound voice burst → `media-storage` → parallel `voice-speech` STT → pre-queue Crisis bypass (`14416`) while paid reading is active (hold released, delivery suppressed).
  2. Onboarding consent → birth collection → `astrology-kundli` gazetteer + chart + `1080×1350` PNG → durable probing → lazy welcome credit hold → free overview + chart image delivery.
  3. In-context follow-up (0 credits) → new paid astrology genre → precautionary notice → paywall link → Razorpay webhook & Manual UPI UTR approval → `payment.confirmed` → paid reading + 60s heartbeat + TTS split + `SAAR` + commit on Part 1 `Accepted`.
  4. Restart recovery: kill container mid-burst / mid-30m-crisis-job / mid-active-hold → verify clean recovery & 10m orphan auto-release.
- **Lint/Type:** `make lint` (`ruff` + `mypy --strict` + `import-linter`) across the entire monorepo.
- **Human:** Live external-provider smoke checklist (WhatsApp, Razorpay sandbox, Prokerala, Navana/Bolna, LLM keys) run manually by the user after E2E passes.

## Integration Points with Earlier Phases
- Integrates and verifies all phases `P0`–`P9` running together as containers.

## Done Criteria
- `5.1` committed and `done`.
- All 4 E2E flows and full-monorepo `make lint` pass cleanly against `docker compose up`.
