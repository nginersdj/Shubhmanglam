# Cross-Service Orchestration Standard (v1.0)

*Defines flow ownership, concurrency, probing/billing lifecycle, retry ownership, time budgets, and restart-safe scheduled jobs (`D-013`, `D-014`, `D-015`).*

---

## 1. Flow Ownership & Coordination (`D-013`)

| Responsibility | Single Owner | State Owned |
| :--- | :--- | :--- |
| Inbound gating, dedup, burst settling, **inbound voice → STT**, outbound delivery, 24h window | `messaging-gateway` | Burst buffers, dedup IDs, 24h window, delivery records, notice cooldowns |
| All user conversation flows (Legacy, Conversational v2, Agent Trial), **pre-queue deterministic Crisis Gate**, per-user turn queue, probing workflow, reading assembly, hold heartbeats, 30m crisis check-in, sole user speaker | `conversation-brain` | User state, birth profiles, probing state, turn queue, memory, chat history, crisis check-in jobs |
| Payment link creation, Razorpay webhooks, Manual UPI claims & 72h expiry, credit wallet/ledger, 10m orphan hold auto-release, outbound `Payment Confirmed` / `Credits Released` signals | `orders-payments` | Wallets, ledger, holds, payment orders, manual claims, callback retry queue |
| Daily media TTL cleanup & sliding temporary links | `media-storage` | Media metadata, active temp links, cleanup schedule |
| Global daily transit cache refresh | `astrology-kundli` | Daily transit cache, immutable `Kundli` snapshots |

**Sync vs. Async in v1 (`D-006`, `D-013`):**
- All service-to-service calls are **synchronous REST JSON** in v1.
- External WhatsApp & Razorpay inputs are **webhooks** (returning HTTP `200` fast after persisting to Postgres and handing off to the service's `worker/`).
- Callbacks from `messaging-gateway` (`Delivery Status`) and `orders-payments` (`Payment Confirmed`, `Credits Released`) to `conversation-brain` are sync REST calls with durable Postgres retry in the sender's `worker/`.

---

## 2. Per-User Concurrency & Pre-Queue Crisis Bypass (`D-013`)

```mermaid
flowchart TD
    WA["WhatsApp Webhook"] --> GW["messaging-gateway: Dedup, Gate, Store Voice"]
    GW --> BURST["Burst Settle (6-34s; max 60s / 5 items)"]
    BURST --> HASV{"Contains Voice?"}
    HASV -- Yes --> STT["Parallel voice-speech.Transcribe (<=180s)"]
    STT -- Fail/Unclear --> GWERR["Gateway sends rate-limited retry notice (5m cooldown)"]
    STT -- OK --> FWD["POST conversation-brain /v1/turns (Text + modality metadata)"]
    HASV -- No --> FWD
    FWD --> CRISIS{"Pure Deterministic Crisis/Self-Harm Check (0 LLM, 0 Voice)"}
    CRISIS -- CRISIS! --> BYPASS["BYPASS QUEUE: Send helpline text + Urgent Alert + Schedule 30m check-in (0 credits)"]
    CRISIS -- Normal --> LOCK{"User has active turn?"}
    LOCK -- No --> RUN["Acquire per-user Postgres lock & Process Turn"]
    LOCK -- Yes --> ENQ["Persist Turn 2 in per-user Postgres queue"]
    ENQ --> PAIDCHK{"Turn 1 is Paid Reading?"}
    PAIDCHK -- Yes --> WAIT["Send 1 rate-limited 'Pandit ji is preparing...' notice"]
    PAIDCHK -- No --> DONE["Wait for Worker to dequeue after Turn 1"]
```

- Because `messaging-gateway` runs parallel STT **before** calling `conversation-brain`, Brain always receives text and never stalls on transcription (`D-013`).
- `conversation-brain`'s pre-queue Crisis/Self-Harm gate uses **pure local deterministic rules** (zero LLM, zero voice, zero external calls), guaranteeing instant helpline delivery even during a slow paid reading or LLM outage (`D-013`, `REQ-CONV-007`).

---

## 3. Probing Workflow & Credit-Deduction Lifecycle (`D-014`)

```mermaid
sequenceDiagram
    participant U as User (WhatsApp)
    participant GW as messaging-gateway
    participant BR as conversation-brain
    participant OP as orders-payments
    participant AS as astrology-kundli
    participant LLM as llm
    participant VS as voice-speech

    U->>GW: Asks astrology question
    GW->>BR: POST /v1/turns (transcribed text)
    Note over BR: Probing state persisted in db_brain.<br/>Waits 10s to 24h+ with ZERO credit hold.
    BR->>GW: Send probing question (if needed)
    U->>GW: Replies to probe (or asks new astrology topic)
    GW->>BR: POST /v1/turns
    alt Follow-up answerable from already-fetched chart context
        BR->>LLM: Generate answer (0 credits)
        BR->>GW: Send reply
    else New astrology reading / new genre requiring fresh astrology analysis
        BR->>OP: POST /v1/entitlements/check (lazy welcome credits if new)
        alt New paid genre (not initial welcome overview)
            BR->>GW: Precautionary notice ("This will deduct N credits — proceed?")
            U->>GW: Confirms
            GW->>BR: POST /v1/turns
        end
        BR->>OP: POST /v1/holds (idempotency_key=turn_id)
        loop Every 60s while healthy (max 15m ceiling)
            BR->>OP: POST /v1/holds/{hold_id}/heartbeat
        end
        BR->>AS: Get/Create Chart + Transits + Chart Image
        BR->>LLM: Generate Reading (+ SAAR)
        BR->>VS: Generate TTS per self-contained part (<=4000 chars, <=180s/part)
        BR->>OP: Verify hold still active
        BR->>GW: Send Part 1 (+ Chart Image if overview)
        alt Part 1 Accepted or Uncertain
            BR->>OP: POST /v1/holds/{hold_id}/commit (idempotency_key)
            Note over BR: Uncertain also emits Ops Alert. Part 2+ & SAAR best-effort (retry/text fallback).
        else Pre-send Failure or Window Closed
            BR->>OP: POST /v1/holds/{hold_id}/release (idempotency_key)
        end
    end
```

---

## 4. Single-Layer Retry Ownership & Compensation (`D-014`)

| Failure Point | Retry Owner | Policy | Compensation / Fallback |
| :--- | :--- | :--- | :--- |
| Inbound voice download (`Store Media`) | `media-storage` | 30s timeout, transient network/5xx retry only | `messaging-gateway` sends rate-limited (5m) retry/type notice + Ops alert |
| Inbound STT (`voice-speech`) | `voice-speech` | Failover across STT providers up to **180s** | `messaging-gateway` sends rate-limited (5m) *"couldn't hear"* notice |
| Prokerala astrology fetch | `astrology-kundli` | **15s** timeout → instant fallback to `pyswisseph` | Ops alert on fallback; chart returned invisibly to caller |
| Chart image upload (`media-storage`) | `astrology-kundli` | No long retry | Return `Image Storage Failed` + Ops alert; `conversation-brain` proceeds with text/voice without blocking chart |
| LLM generation | `llm` | Ordered backup chain + circuit breaker (**3 failures → 60s**) + 1 targeted retry | `conversation-brain` compacts/retries once on `Invalid Input / Limit Exceeded`; else releases hold & apologizes |
| Outbound TTS (`voice-speech`) | `voice-speech` | Failover across TTS providers up to **180s/part** (fails cleanly if `Script Rewrite` fails) | `conversation-brain` falls back to written text for that part |
| Outbound WhatsApp send (`Uncertain`) | **NONE** | **Never blindly auto-retry** (`REQ-MSG-025`) | `conversation-brain` commits hold optimistically + emits Ops alert |
| Outbound Part 2+ / `SAAR` failure | `conversation-brain` | Up to 2 retries on `Failed`, then text fallback | Credits already committed on Part 1 `Accepted`; Ops alert if text also fails |
| Razorpay webhook credit grant failure | `orders-payments` (`worker/`) | Persist webhook atomically; exponential backoff retry | Ops alert until crediting succeeds |
| `Payment Confirmed` / `Credits Released` callback to Brain | `orders-payments` (`worker/`) | Exponential backoff retry in Postgres outbox/job table | Brain deduplicates by `event_id`; calls `Check Reachability` before messaging user |
| Crashed `conversation-brain` mid-reading | `orders-payments` (`worker/`) | Orphan hold sweep every 30s | Auto-releases hold after **10 min** without heartbeat + emits `Credits Released` (`timeout_auto_release`) |

---

## 5. Worst-Case Time Budgets (User-Facing Flows)

### Flow A: Inbound Voice Burst → Turn Delivered to Brain
| Step | Owner | Worst-Case Budget |
| :--- | :--- | :-: |
| Webhook verify + `Store Media` (source download) | `messaging-gateway` → `media-storage` | `30s` |
| Burst settling cap (max 60s or 5 items) | `messaging-gateway` | `60s` |
| Parallel STT across burst voice notes | `messaging-gateway` → `voice-speech` | `180s` |
| Forward transcribed turn to Brain | `messaging-gateway` → `conversation-brain` | `5s` |
| **Total worst-case** | | **`275s` (~4.6 min)** |

### Flow B: Paid Astrology Reading (Post-Probe, Post-Confirmation)
| Step | Owner | Worst-Case Budget |
| :--- | :--- | :-: |
| `Reserve Hold` | `conversation-brain` → `orders-payments` | `3s` |
| `Get/Create Chart` + `Transits` + `Chart Image` (Prokerala 15s + backup + 2s transits + 5s PNG) | `conversation-brain` → `astrology-kundli` | `27s` |
| Optional `Scripture / Remedy Enrichment` (soft cap) | `conversation-brain` → `llm` | `50s` |
| `LLM` Paid Reading + `SAAR` (2 calls × `120s` ceiling) | `conversation-brain` → `llm` | `240s` |
| **Mandatory parallel** `TTS` across 2–3 self-contained parts (`≤180s`/part + `5s` overhead) | `conversation-brain` → `voice-speech` | `185s` |
| `Send Message` Part 1 + `Commit Hold` | `conversation-brain` → `gateway` + `orders` | `15s` |
| **Total worst-case** | **Hold heartbeated every 60s (15m = `900s` hard ceiling)** | **`520s` (≤ `900s` ceiling)** |

---

## 6. Durable Scheduled & Delayed Jobs (`D-015`, `D-082`)

Every service runs an async `worker/` loop polling its own Postgres tables with `SELECT ... FOR UPDATE SKIP LOCKED` (survives Docker restarts). `conversation-brain` runs its background loops in a dedicated `conversation-brain-worker` process (`conversation_brain.worker_main`, with API `ENABLE_WORKERS=false`) using a bounded concurrent turn pool (`TURN_WORKER_CONCURRENCY=20`), a separate reading bulkhead (`READING_CONCURRENCY=5`), adaptive polling (`0.1s`→`1.0s`), DB pool `20 + 10` (`pool_pre_ping=True`), and `30s` graceful `SIGTERM` drain with lease release on timeout (`D-082`):

| Service | Job / Timer | Poll / Schedule | Restart Recovery |
| :--- | :--- | :--- | :--- |
| `messaging-gateway` | Inbound voice `Store Media` fetch + burst settling flush (`run_at`) | `1s` poll | Resumes overdue voice fetches & bursts immediately on restart |
| `messaging-gateway` | 6-min stuck-voice safety sweep & `callback_outbox` dispatch | `15s` / `2s` poll | Resumes stuck-voice checks & pending Brain callbacks |
| `messaging-gateway` | Daily dedup (7d), completed bursts (30d), `callback_outbox` (30d) & `outbound_messages` (90d) pruning | Daily `03:00 IST` | Idempotent prune |
| `conversation-brain-worker` | Per-user turn queue dequeue (concurrent pool `N=20`, reading bulkhead `N=5`, strict per-user `SKIP LOCKED`) | Adaptive `0.1s`–`1.0s` (zero-delay drain when busy) | Graceful `30s` `SIGTERM` drain + lease release on timeout; releases stale locks (`locked_until < now()`) and resumes queued turns |
| `conversation-brain-worker` | `outbound_notifications` (atomic `payment-confirmed` / `credits-released` notices) | `2s` poll | Exponential backoff; checks `Check Reachability` & opt-out before idempotent send |
| `conversation-brain-worker` | `hold_settlement_outbox` (`commit`/`release` retry) | `5s` poll | Guarantees committed/released holds never get lost on transient `orders-payments` outage |
| `conversation-brain-worker` | `delayed_flow_jobs` (90s post-payment settle / 120s paid probe) | `15s` poll | Resumes pending timers; cancelled if user replied |
| `conversation-brain-worker` | 30-min self-harm care check-in | `30s` poll | Persisted `run_at`; checks `Check Reachability` before sending |
| `orders-payments` | 10-min orphan credit hold auto-release | `30s` poll | Releases holds where `last_heartbeat_at < now() - 10m` & enqueues callback |
| `orders-payments` | 72-hr manual UPI claim expiry + stale `AWAITING_PAYMENT` order expiry (`link_expires_at` / `72h`) | `5m` poll | Expires unverified pending claims & stale unpaid orders |
| `orders-payments` | Daily `credit_grants` lot expiry sweep (`ExpireCreditLotsUseCase`) | Daily `00:05 IST` | Decrements expired lots & appends `EXPIRY` ledger entries |
| `orders-payments` | Webhook credit retry & Brain callback outbox | `5s` poll | Exponential backoff until acknowledged (permanent `4xx` → dead-letter + alert) |
| `media-storage` | Daily TTL media cleanup (30d voice notes/replies) | Daily `02:00 IST` | Deletes expired files from storage adapter & marks records `Expired` |
| `astrology-kundli` | Daily slow-planet transit cache warm | Daily `00:05 IST` | Refreshes global daily transit row (falls back to `pyswisseph`) |
| `llm` | Expired `kv_store` 24h cache cleanup | `15m` poll | Deletes expired cache entries |
| `voice-speech` | Expired `stt_transcript_cache` (30d), `voice_usage_logs` (90d) & `daily_voice_counters` (365d) cleanup | Daily `02:30 IST` | Deletes expired transcript cache & aged usage rows |
