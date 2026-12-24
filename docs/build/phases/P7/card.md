# Phase P7 — `conversation-brain` Part 2: Birth, Probing, Readings & Hold Orchestrator

## Scope
- Core astrology & billing orchestration inside `services/conversation-brain/`: `birth_rules.py` (5 uncertainty rules, configurable midpoints per `D-023`, gazetteer disambiguation, read-back/auto-confirm, post-confirm edit order per `D-022`), multi-person family profiles (`profile_unlock_and_reading`), `language_rules.py` (2-turn auto-switch button), `compaction_rules.py` (60% threshold), reusable `chart_media_id` expiry check (`MediaClient`), `ReadingOrchestrator` (durable probing w/ 0 hold, in-context follow-up classifier + `max_free_followups_per_reading` cap per `D-022`, precautionary notice, 60s hold heartbeat w/ 15m ceiling, chart-first best-effort + commit on Part 1 `Accepted`/`Uncertain` per `D-023`, 8-part paid reading + non-fatal `SAAR`, grief/body/minor overrides, `ScriptureKnowledgePort` via `LlmScriptureAdapter`), `script_splitter.py` (`<=4,000` chars) + TTS-to-text fallback, `paywall_rules.py` (3/day, 6h gap) + UTR side-flow, all `/v1/callbacks/*` handlers (`payment-confirmed`, `credits-released`, `delivery-status`), and `delayed_flow_jobs` worker (`90s` post-payment settle, `120s` paid probe).

## Out of Scope
- Conversational v2 & Agent Trial/Shadow flow engines (`P8`), WhatsApp webhook ingestion (`P9`).

## Tasks (in order)
1. **3.2a** — Birth Collection, Family Profiles, Language, Chart Reuse & Compaction
2. **3.2b** — Probing, Reading & Hold Lifecycle Orchestrator
3. **3.2c** — TTS Split/Fallback, Paywall/UTR, Callbacks & Delayed Flow Worker

## Contracts Used & Produced
- **Used:** `P1` (`media-storage`), `P2` (`llm`), `P3` (`orders-payments`), `P4` (`astrology-kundli`), `P5` (`voice-speech`), `P6` (`conversation-brain` safety/queue).
- **Produced:** `/v1/callbacks/payment-confirmed`, `/v1/callbacks/credits-released`, `/v1/callbacks/delivery-status` in `docs/tech/contracts/api/conversation-brain.yaml`.

## Test Strategy
- **Unit:** Birth uncertainty/midpoints, compaction, paywall anti-spam, script splitter, hold commit/release state transitions (`conversation-brain#7`–`#14`, `#16`, `#18`, `#24` using fake HTTP clients).
- **Contract:** Callback deduplication (`ProcessedEvent`) and `notified_released_holds` race prevention (`D-025`).
- **Integration:** Real Postgres (`db_brain`) + integration against verified `P1`–`P5` contracts.
- **Human:** None.

## Integration Points with Earlier Phases
- Wires `P6` queue/gates to `P1`–`P5` services (tested with fakes in unit tests and verified against real containers in phase verification).

## Done Criteria
- `3.2a`, `3.2b`, `3.2c` committed and `done`.
- `conversation-brain#7`–`#14`, `#16`, `#18`, `#24` passing with zero double-charging or unhandled downstream failure modes.
