# Phase P6 — `conversation-brain` Part 1: Safety, Priority Gates & Turn Queue

## Scope
- `services/conversation-brain/` foundation (`:8004`, `db_brain`): Alembic migrations for all 14 tables, channel-neutral `POST /v1/turns`, pure deterministic 0-LLM pre-queue `crisis_gate.py` (`14416`, `112`/`181`, overriding all 4 gates & releasing `active_hold_id` with `suppress_delivery=true` per `D-018`), per-user Postgres turn queue worker (`1s` poll, `120s` lease renewed every `60s`), `hold_settlement_outbox` worker (`5s` poll, 20 attempts, `404`/`400` → `dead_letter`), 30m `crisis_checkin_jobs` worker (`30s` poll, reachability-gated), `priority_gates.py` (2-strike abuse + handover notice, opt-out & immediate auto-resume, reply-mode command, sexual advances, hard refusals per `D-019`), explicit consent + decline re-prompt + `held_first_message` replay, `<18` self-service block & `<12` child-safe flag, `/v1/admin/*` (resume, routing, user deletion cascade skipping shared `chart_media_id`).

## Out of Scope
- Birth collection, astrology readings, probing, credit holds during readings, Legacy/Conv v2/Agent Trial flows (`P7`–`P8`).

## Tasks (in order)
1. **3.1a** — Schema, Pre-Queue Crisis Gate, Turn Queue, Outbox & 30m Check-In
2. **3.1b** — Priority Gates, Consent, Age Guards & Admin Controls

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`), `orders-payments.yaml` (`P3` hold release), `messaging-gateway.yaml` (fake in P6), `media-storage.yaml` (`P1` batch-delete on user deletion).
- **Produced:** `POST /v1/turns` and `/v1/admin/*` in `docs/tech/contracts/api/conversation-brain.yaml`.

## Test Strategy
- **Unit:** Deterministic crisis detection (including obfuscated inputs, zero LLM calls), gate priority order, 2-strike abuse, opt-out/auto-resume, consent/age guards (`conversation-brain#1`–`#6`, `#19`–`#23`, `#25`).
- **Contract:** Channel-neutral turn ingress (`user.turn.received`) and admin endpoint schemas.
- **Integration:** Real Postgres (`db_brain`) verifying per-user queue serialization, crisis bypass during active hold, outbox retries, and 30m check-in persistence.
- **Human:** None.

## Integration Points with Earlier Phases
- Integrates with `P3` (`orders-payments`) hold release contract and `P1` (`media-storage`) batch-delete on user deletion.

## Done Criteria
- `3.1a` and `3.1b` committed and `done`.
- `conversation-brain#1`–`#6`, `#19`–`#23`, `#25` passing with ≥80% coverage on safety/gate domain rules.
