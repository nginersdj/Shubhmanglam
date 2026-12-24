# System Inventory (v1.0)

*Generated from the 7 finalized product PRDs in `prds/` (`01`, `02`, `03`, `04`, `05`, `11`, `16`) and `prds/PRD_FINALIZATION_LOG.md` (`F-001`–`F-028`).*

---

## 1. Proposed Service List & Boundaries

| # | Service ID | Service Name | Product PRD | Core Responsibility (Owns) | Explicitly Out of Scope (v1) |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | `messaging-gateway` | Messaging Gateway Service | `prds/01-messaging-gateway-service.md` | Channel-neutral front/exit door (WhatsApp full v1; extensible adapters), channel gating DB (blocklist, allowlist, testers, global pause, 15m active session, 24h window), inbound dedup, per-user burst settling (6/12/18/34s; max 60s/5 items), stuck-voice 6m timer, delivery tracking (`Accepted`/`Delivered`/`Read`/`Failed`/`Uncertain`), ephemeral media relay. | STT/TTS, keyword scanning, persona/text splitting, payment screenshots/QR images, WhatsApp templates outside 24h, Mobile App channel. |
| 2 | `voice-speech` | Voice & Speech Service | `prds/02-voice-and-speech-service.md` | Channel-agnostic STT & TTS via `Media ID` only (no raw bytes to/from callers), provider abstraction/failover (Navana, Bolna, local/self-hosted; 180s retry window), script prep + Hinglish→Devanagari via `llm` (`Script Rewrite`), separable Persona profiles (Pandit-ji 0.85×), STT dedup by `Media ID`, daily budgets (120k TTS chars w/ 30% paid reserve; 1,000 STT min), independent kill switches. | Pre-recorded clips, caller UX fallbacks/apologies, channel delivery, raw audio exchange with callers, business/astrology logic. |
| 3 | `llm` | LLM Service | `prds/03-llm-service.md` | Centralized provider-agnostic sync text & structured generation for 5 external API providers (Anthropic, OpenAI, Google Gemini, Groq, Cerebras), 11 v1 task-type profiles (separate Live/Offline ordered backup chains), per-provider circuit breaker (3 failures → 60s), prompt reuse, optional 24h response cache, encrypted API keys, daily/monthly spend & call budgets (75%/90% alerts + hard stop), PII-safe usage/cost logs. | Platform-bundled AI, streaming, tool calling, multimodal/audio, embeddings, persona/safety/astrology rules, business retry loops. |
| 4 | `conversation-brain` | Conversation & Pandit Brain Service | `prds/04-conversation-and-pandit-brain-service.md` | Channel-neutral conversation orchestrator (Legacy Structured, Conversational v2, Agent Trial/Shadow), priority gates (Takeover/Abuse, Opt-Out, Reply Mode, Safety/Crisis/Hard Refusals + 30m self-harm check-in), onboarding/consent, birth collection, probing, free & paid readings + `SAAR`, sole speaker to users, per-user turn serialization, context compaction (60%), canonical `user_id` mapping, birth profiles (`Kundli ID` + `Media ID`), lasting memory (~14 facts), chat history. | Channel gating/24h window, STT/TTS, LLM vendor routing, planetary math, pricing/wallet/payment verification, binary media storage. |
| 5 | `astrology-kundli` | Astrology & Kundli Service | `prds/05-astrology-and-kundli-service.md` | User-agnostic Vedic astrology engine: bundled Indian city gazetteer (`Asia/Kolkata`, zero external geocoding), Prokerala primary + built-in Vedic backup (`≤0.01°` lon, `≤1 day` Dasha), permanent deduplicated `Kundli ID` snapshots, D1/D9/Vimshottari Dasha/24 Yogas & Doshas, shared daily slow-planet transit cache, 30m/48m timing windows, internal `1080×1350` parchment Kundli chart rendering & upload to `media-storage`. | User profiles/PII, astrological prose/remedies, Kundli Milan, Panchang/Rashifal, worldwide locations, non-Lahiri ayanamsas. |
| 6 | `orders-payments` | Orders, Payments & Credits Service | `prds/11-orders-payments-and-credits-service.md` | Sole authority for unified catalog (credit packs + billable actions), discount engine (time/user rules, selective stacking, floor), universal credit wallet & immutable ledger, lazy welcome credits, free-edit allowance (1 free post-confirm edit), family profile unlocks, idempotent single-active-hold lifecycle (`Reserve`, `Heartbeat`, `Commit`, `Release`, 10m orphan auto-release), Razorpay payment links (30m reuse) + webhooks, Manual UPI deep links + unique-UTR claims (72h expiry/approval link), real-money & service orders, admin-ready reporting/refunds. | Conversation/probing/UX, direct user messaging, chart generation, media storage, QR images, screenshots/OCR, subscriptions/passes (extension point only), downloadable reports. |
| 7 | `media-storage` | Media & Storage Service | `prds/16-media-and-storage-service.md` | Sole durable binary store via opaque `Media ID`s (`Store Media` direct upload or external source-link fetch w/ 30s timeout, `Retrieve Temporary Access Link`, `Check Media Info`, `Delete Media`), single active internal temp link per `Media ID` (5m base, +3m sliding), pluggable storage adapter, v1 categories (`User Voice Notes` 30d, `Generated Voice Replies` 30d, `Chart Images` No Expiry), daily cleanup worker, maintenance toggle. | Per-user auth/ownership, exposing temp links to end users, audio/image processing, multi-part grouping, v1 file-size limits. |

---

## 2. Services Referenced Without a PRD (Missing / Deferred / External)

| Referenced Component | Where Referenced | v1 Disposition (per `PRD_FINALIZATION_LOG.md`) | Action Needed in `tech-baseline` |
| :--- | :--- | :--- | :--- |
| **Admin Service / Admin UI** | All 7 PRDs | **Not built in v1 (`F-001`).** All 7 services run standalone with safe defaults + admin-ready REST config/monitoring endpoints. | Approve internal auth/access model for admin-ready endpoints & runtime config storage. |
| **Pluggable Alert Sink / Ops Alerting** | All 7 PRDs | **Required operational sink** (logging/webhook) for crisis alerts, payment/UTR alerts, provider failovers, budget warnings, `Uncertain` sends. | Approve concrete v1 alert sink adapter (e.g., structured logs + webhook/Slack/Telegram). |
| **Scripture & Knowledge Service** | `04`, `05`, `03` | **Post-v1 (`F-004`).** Clean internal contract inside `conversation-brain`, fulfilled in v1 via `llm` (`Scripture / Remedy Enrichment`). | Record stub/internal contract interface in `docs/tech/contracts/`. |
| **Web Form (Birth-Detail Form)** | `04` (§4.1.A, §4.4) | Mentioned alongside WhatsApp in-chat form; no frontend/web service exists in v1. | Confirm **out of scope for v1** (WhatsApp in-chat form only) or define stub. |
| **Internal Evaluation CLI / Scripts** | `03` (§1, §3, §5) | Minimal internal CLI/script contract calling `llm` in `Offline` mode (`F-007`). | Confirm CLI auth & inclusion in repo. |
| **Deferred Post-v1 Services** | `01`, `03`, `04`, `05`, `11`, `16` | **Cut from v1 (`F-002`, `F-005`–`F-007`):** Mobile App, Identity & Access, Follow-ups/Nudges, Reports, Daily Content & Panchang. | Keep config/catalog/adapter extension points; no v1 implementation. |

---

## 3. Requirements Inventory

### 3.1 Messaging Gateway (`01-messaging-gateway-service.md`)
- `REQ-MSG-001` (§1, §2, §5): Channel-neutral front/exit door; full WhatsApp v1, extensible channel adapters.
- `REQ-MSG-002` (§1, §4.3, §4.4, §6): Zero conversation meaning, keyword scanning, persona, or text splitting.
- `REQ-MSG-003` (§1, §7): Standalone operation with safe defaults, pluggable alert sink, admin-ready config APIs.
- `REQ-MSG-004` (§3): 6 sync REST capabilities with Controller/Caller/Worker layering & `turn_id`/`message_id`; WhatsApp webhook-driven inbound & delivery callbacks to `conversation-brain`.
- `REQ-MSG-005` (§3.1): `Receive User Turn` — ordered list of ≥1 items (text, voice `Media ID`, interactive) with timestamps & burst flag.
- `REQ-MSG-006` (§3.2): `Send Message` — text, voice (`Media ID` + optional fallback), image (`Media ID` + caption), interactive; sync status (`Accepted`, `Window Closed`, `Failed`, `Uncertain`).
- `REQ-MSG-007` (§3.3, §4.5, §5): `Show Activity / Typing` — read receipt + typing indicator; optional per caller.
- `REQ-MSG-008` (§3.4, §4.6): `Check Reachability` — check if user is within WhatsApp 24h window.
- `REQ-MSG-009` (§3.5, §4.4, §5): `Report Delivery Status` — callback (`Accepted`, `Delivered`, `Read`, `Failed`, `Uncertain`) by `message_id`.
- `REQ-MSG-010` (§3.6, §4.2, §9): `Acknowledge Turn / Voice Processed` — clears 6m stuck-voice timer.
- `REQ-MSG-011` (§4.1, §8.1, §9): Uniform blocklist (highest priority; silent drop).
- `REQ-MSG-012` (§4.1, §7, §9): Access mode (`Open to Everyone` vs `Approved List Only` + testers; silent drop).
- `REQ-MSG-013` (§4.1, §7, §9): Global Pause Mode (polite notice for new users; allow active 15m sessions, testers, and in-flight outbound).
- `REQ-MSG-014` (§4.2, §7): Inbound text max 3,000 chars; polite notice on excess, not forwarded.
- `REQ-MSG-015` (§4.2): Inbound voice → immediate `Store Media` in `media-storage`; on error, rate-limited (5m) notice + ops alert.
- `REQ-MSG-016` (§4.2, §7, §9): 6-minute stuck-voice safety timer started after burst forwarding; rate-limited (5m) notice on expiry.
- `REQ-MSG-017` (§4.2): Capture and forward interactive replies (buttons, lists, in-chat forms).
- `REQ-MSG-018` (§4.2, §6, §8, §9): Polite notice on unsupported media (images/docs/video/location); silent ignore stickers/reactions; no quotes/captions in v1; extensible schema.
- `REQ-MSG-019` (§4.2, §9): Inbound provider message deduplication.
- `REQ-MSG-020` (§4.3, §5, §7, §8, §9): Per-user burst settling (6s/12s/18s/34s quiet windows; max 60s or 5 items; toggleable).
- `REQ-MSG-021` (§4.4): Outbound verbatim text; reject >4,096 chars (no silent truncation).
- `REQ-MSG-022` (§4.4): Outbound voice via temp link → memory → send → discard; optional text fallback + ops alert on storage error.
- `REQ-MSG-023` (§4.4): Outbound image via temp link → memory → send → discard; caption ≤1,024 chars; ops alert on storage error.
- `REQ-MSG-024` (§4.4, §5): Outbound interactive prompts (≤3 buttons, ≤10 list items, clickable links, in-chat forms).
- `REQ-MSG-025` (§4.4, §8.5, §9): Delivery tracking; never blindly auto-resend on `Uncertain`; alert ops.
- `REQ-MSG-026` (§4.6, §6, §8.4, §9): Strict WhatsApp 24h customer service window; return `Window Closed`; no templates in v1.
- `REQ-MSG-027` (§7): Standalone defaults + admin-ready config APIs for gating, pause, burst, and notice controls.

### 3.2 Voice & Speech (`02-voice-and-speech-service.md`)
- `REQ-VOICE-001`–`003` (§1, §3, §5, §8): Sync REST STT & TTS, strict `Media ID` exchange (no raw bytes to/from callers), Controller/Caller/Worker layering, echo `turn_id`/`part_index`.
- `REQ-VOICE-004`–`005` (§3.1, §3.2): STT (`Audio Media ID`, optional language hint → status, transcript, language, duration) and TTS (`text`, language, persona, priority `paid`/`free` → status, `Audio Media ID`, duration, optional final script).
- `REQ-VOICE-006`–`007` (§3): Fetch temp link from `media-storage` into memory for STT retry window then discard; upload TTS output via `Store Media` then discard.
- `REQ-VOICE-008` (§4.1, §6, §8): Hindi, Hinglish, English in v1; config-extensible languages.
- `REQ-VOICE-009`–`012` (§4.1, §6, §7): STT limits (6 MB, 180s, 3,000 chars → `Invalid Input / Limit Exceeded`); `Needs Clarification` for silent/noisy/<2-char transcripts; STT deduplication by `Media ID`; provider noise filtering.
- `REQ-VOICE-013`–`018` (§4.2, §7, §8): Script preparation (strip non-spoken, verbalize numbers/dates/times/money/astrology terms), Hinglish→Devanagari via `llm` (`Script Rewrite`) with meaning preservation (retry/sentence-split; quality-first clean fail with `Provider Failed / Retry Exhausted` on LLM failure — never degraded rule-only fallback), natural pause segmentation (1.3s/1.0s/0.8s/0.65s/0.28s).
- `REQ-VOICE-019` (§4.2, §6, §7): TTS script limits (4,000 chars standard / 12,000 extended → `Invalid Input / Limit Exceeded`).
- `REQ-VOICE-020`–`021` (§2, §4.3, §6, §8): Separable Persona profiles; default Pandit-ji (0.85× pace, rural-friendly Hindi pronunciation rules).
- `REQ-VOICE-022`–`025` (§2, §4.4, §6, §8): Provider abstraction (Navana, Bolna, local/self-hosted), 180s retry/failover window for STT & TTS, 6-status vocabulary, `media-storage` error mapping + ops alert.
- `REQ-VOICE-026`–`030` (§1, §4.5, §6, §7): Independent STT/TTS kill switches, 120k TTS chars/day cap with 30% Paid-Priority Reserve (free stops at 70%), 1,000 STT min/day cap, usage/cost logging, standalone defaults + admin-ready APIs.

### 3.3 LLM Service (`03-llm-service.md`)
- `REQ-LLM-001`–`004` (§1–§3, §6, §10): Single provider-agnostic sync REST generation API, Controller/Caller/Worker layering, Zero-Leak Rule, uniform request/response with 7-status vocabulary and sanitized errors.
- `REQ-LLM-005` (§2, §4.1, §10): 5 external API providers (Anthropic, OpenAI, Google Gemini, Groq, Cerebras); zero platform-bundled AI; extensible.
- `REQ-LLM-006`–`008` (§2, §4.2, §5, §8, §9): 11 active v1 task types (plus extensible post-v1 types), separate Live/Offline ordered backup chains, per-task timeout/output/variability/max-input/thinking defaults.
- `REQ-LLM-009`–`013` (§2, §4.1, §4.3, §9): Non-streaming text-only v1, structured output cleanup/validation, targeted single retries (unsupported setting / empty response), thinking effort control, provider-level prompt reuse.
- `REQ-LLM-014`–`017` (§2, §4.4, §6, §8–§10): Ordered fallback chain, per-provider circuit breaker (3 consecutive failures → 60s cooldown), task timeouts (~12–25s interactive, ~45–80s readings) + loop guards, return `All Providers Failed` on exhaustion.
- `REQ-LLM-018`–`022` (§1, §2, §4.5, §8–§10): Daily/monthly spend & call-count budgets (global, mode, `source_tag`), 75%/90% alerts via pluggable sink, hard stop (`Budget Exceeded`), optional per-task response caching (24h TTL), PII-safe usage/cost logs (no raw prompt/output text).
- `REQ-LLM-023`–`026` (§1, §2, §4.6, §6, §8): Input validation, transparent `Refused / Blocked by Provider`, encrypted rotatable API keys, standalone defaults + admin-ready config & 3-level kill switches.

### 3.4 Conversation & Pandit Brain (`04-conversation-and-pandit-brain-service.md`)
- `REQ-CONV-001`–`002` (§1–§3, §4.1, §7, §9): 100% channel-neutral orchestration; Legacy Structured, Conversational v2, and pluggable Agent Trial / Shadow flows.
- `REQ-CONV-003`–`005` (§4.1.A–C): Full Legacy 6-stage + Mind Pass baseline; Conversational v2 post-consent/pre-overview flow with anti-hallucination verification & automatic Legacy fallback; Agent Trial/Shadow flow (Shadow/Live/Lead modes, guardrails, Mind Pass fallback).
- `REQ-CONV-006`–`007` (§4.2, §7, §9): Strict priority gates (Human Takeover [v1: 2nd-strike abuse pauses automation; polite human request alerts ops without pausing], Opt-Out & Auto-Resume, Reply-Mode Command, Safety/Crisis/Hard Refusals bypassing consent & turn queue, never charging; Tele-MANAS `14416` + internal 30m check-in, DV `112`/`181`, 2-strike abuse, hard refusals).
- `REQ-CONV-008`–`009` (§2, §4.3, §4.7, §7, §9): Explicit-yes consent (24h decline cooldown); 18+ self-service block; <12 child-safe topic filtering.
- `REQ-CONV-010`–`012` (§4.4, §7, §8): Birth-detail collection (conversational + in-chat form), 5 uncertainty rules, India birthplace disambiguation via `astrology-kundli`, read-back/auto-confirm after 2 read-backs; post-confirm edits via `orders-payments` entitlement; multi-person family profiles with atomic `(profile_unlock + reading)` hold on first reading.
- `REQ-CONV-013`–`015` (§1, §3, §4.1.A, §4.5, §7–§9): Intent/emotion/urgency & side-talk; sliding chat history compacted at 60% of model context window + ~14-fact long-term memory in Brain's DB; per-user turn serialization (queue Turn 2, rate-limited paid-reading wait notice, crisis bypass).
- `REQ-CONV-016`–`018` (§4.1.A, §4.6, §4.7, §7, §8): Free & optional Paid probing (120s timeout); Free readings (2–3 msgs + chart image); Paid readings (90s post-payment settle, 6–7 min / 850–1,000+ words across 8 parts + `SAAR`, strict chart grounding, grief/body/minor overrides).
- `REQ-CONV-019`–`021` (§3, §4.6–§4.8, §7–§9): Uniform `Check Entitlement → Reserve Hold (post-probe) → Heartbeat → Commit (Part 1 Accepted/Uncertain) / Release Hold` with `idempotency_key`; clickable payment links & anti-spam paywall (3/day, 6h gap) + UTR side-flow; Sole Speaker rule + `Check Reachability` before async replies (`Payment Confirmed`, `Credits Released`, 30m check-in).
- `REQ-CONV-022`–`026` (§1, §3, §4.9, §7–§9): Pandit-ji persona & smart language switching (Hinglish default; 2 consecutive msgs auto-switch button); modality & self-contained voice splitting (>4,000 chars), 180s voice-to-text fallback, parallel multi-voice STT + `Acknowledge Turn / Voice Processed`; reusable Kundli `Media ID` lifecycle; standalone config + admin-ready APIs + Controller/Caller/Worker layering; complete downstream failure fallback matrix.

### 3.5 Astrology & Kundli (`05-astrology-and-kundli-service.md`)
- `REQ-ASTRO-001`–`004` (§1–§3, §4.1, §4.4, §4.5, §7, §9): 5 independent sync REST capabilities with Controller/Caller/Worker layering; strict user-agnosticism (zero PII); isolation of core chart, transits, and image rendering; standalone defaults + pluggable alert sink + admin-ready APIs.
- `REQ-ASTRO-005`–`006` (§2, §3.5, §4.6, §9): Bundled Indian birthplace gazetteer (`Asia/Kolkata`, zero external geocoding), disambiguation candidates, reject state-only/out-of-India.
- `REQ-ASTRO-007`–`010` (§2, §3.1, §3.2, §4.1, §8): Birth-input fingerprint deduplication to immutable permanent `Kundli ID`; zero external calls on repeat/lookup; edits create new `Kundli ID`; optional `reference_date` evaluation.
- `REQ-ASTRO-011`–`014` (§1, §2, §4.1, §4.2, §7–§9): Prokerala primary (minimal Lagna + 9 grahas, 15s timeout) + automatic built-in Vedic backup (`≤0.01°` lon, `≤1 day` Dasha, Lahiri, Whole-Sign, Mean Node Rahu/Ketu) + ops fallback alert.
- `REQ-ASTRO-015`–`018` (§2, §4.3A–D): D1 attributes/dignities/aspects/combustion/Darakaraka; Navamsa (D9) + Vargottama; 2-level Vimshottari Dasha (120y, 365.2425 d/y, next 8 Antardashas); all 24 classical Yogas & Doshas.
- `REQ-ASTRO-019`–`021` (§3.3, §4.1, §4.4): Shared global daily slow-planet transit cache; 30-month Jupiter/Saturn windows; 48-month top-2 marriage timing windows.
- `REQ-ASTRO-022`–`024` (§1, §3.4, §4.5, §8, §9): Internal `1080×1350` North Indian parchment chart rendering (zero external image API), upload to `media-storage` (`Chart Images`, No Expiry), link/reuse `Media ID`, `Image Storage Failed` isolation.
- `REQ-ASTRO-025`–`029` (§2, §3.1, §4.6, §4.7, §7–§9): `Exact`/`Approximate` flag; India bounds validation; sign-cusp/stationary `pass-with-caution` (`Success` + internal `boundaryCaution: true`); 9-status vocabulary; configurable quotas/alerts/toggles.

### 3.6 Orders, Payments & Credits (`11-orders-payments-and-credits-service.md`)
- `REQ-PAY-001`–`003` (§1, §3, §4.2, §6, §7, §9): Sole financial authority; channel/payment-mode-agnostic sync REST with Controller/Caller/Worker layering; standalone defaults + pluggable alert sink + admin-ready APIs.
- `REQ-PAY-004`–`005` (§2, §4.1, §8): Unified catalog (credit packs + billable actions, config-extensible); price updates don't affect active quotes or completed orders.
- `REQ-PAY-006`–`011` (§1–§3, §4.2, §4.3, §7, §9): Universal credit wallet + immutable append-only ledger; expiry-ready FIFO consumption (non-expiring v1); pass-ready entitlement pipeline; lazy welcome credits (1 overview equiv); 1 free post-confirm birth edit; atomic `(profile_unlock + reading)` hold on first family-profile reading.
- `REQ-PAY-012`–`014` (§2, §4.4, §4.8, §7, §8): Discount engine (time-based & user-focused, selective stacking, safety floor ≥ 0, audit snapshot on order).
- `REQ-PAY-015`–`019` (§2, §3, §4.5, §4.6, §7, §8): Razorpay payment links (30m reuse) + idempotent webhooks w/ failed-credit retry + ops alert; Manual UPI deep links + unique-UTR claims (72h expiry & approval link; cross-user duplicate → `Duplicate Claim / UTR` + alert); Razorpay→Manual fallback toggle (default OFF); atomic credit grant + `Payment Confirmed Signal` strictly to `conversation-brain`.
- `REQ-PAY-020`–`024` (§2, §3, §4.7–§4.9, §7, §8): Mandatory `idempotency_key` on all credit mutations; Single Active Hold Protection (`Hold Already Active`); `Reserve → Heartbeat → Commit / Release` + 10m orphan auto-release; `Credits Released / Refunded Signal` (`hold_id`, `release_reason`, `event_id`) to `conversation-brain` only; admin refunds/adjustments with mandatory reason.
- `REQ-PAY-025`–`028` (§3, §4.7–§4.9, §9): Dual order lifecycles (real-money & credit-spent), customer balance/history & admin reporting, 8-status vocabulary, anonymized financial ledger retention on manual user deletion.

### 3.7 Media & Storage (`16-media-and-storage-service.md`)
- `REQ-MEDIA-001`–`005` (§1–§3, §4.2, §4.6, §4.7, §7): Sync REST + Controller/Caller/Worker layering; `Store Media` (direct upload or external source link w/ optional auth); server-side source download; validate non-empty/uncorrupted files; lifecycle metadata organization.
- `REQ-MEDIA-006`–`010` (§1–§3, §4.3, §5, §6–§8): `Retrieve Temporary Access Link` — single active internal link per `Media ID`, 5m base + 3m sliding extension (`max(existing, now+3m)`), immediate expiry enforcement, strictly internal (never exposed to users).
- `REQ-MEDIA-011`–`012` (§1–§3, §4.3, §4.5): `Check Media Info` and single/batch `Delete Media` (immediately invalidating active links).
- `REQ-MEDIA-013`–`017` (§1, §2, §4.1, §4.4–§4.6, §6–§8): 3 v1 categories (`User Voice Notes` 30d, `Generated Voice Replies` 30d, `Chart Images` No Expiry) + config-extensible categories/formats; pluggable storage adapter (zero caller impact on migration); daily background cleanup worker; unlimited file size in v1 (configurable per-category limits ready).
- `REQ-MEDIA-018`–`023` (§1, §3, §4.5, §4.7, §4.8, §6–§8): 7-status vocabulary, 30s source-fetch timeout + retries (`Source Download Failed`), storage metrics, pluggable capacity/error alert sink, maintenance/write-pause toggle (`Service Disabled`), standalone defaults + admin-ready APIs.

---

## 4. Data Ownership Matrix (Single Owner per Entity)

| Owning Service | Data Entities Owned |
| :--- | :--- |
| `messaging-gateway` | Blocklist, Allowlist/Testers, Gateway Config, User Reachability & 24h Window State, 15m Active-Session State, Burst Buffer, Inbound Dedup Records, Outbound Delivery State, Stuck-Voice Timers, Notice Cooldowns |
| `voice-speech` | Persona Profiles, Voice Config/Kill Switches, STT Transcript Dedup Cache (by `Media ID`), Daily STT/TTS Usage Counters & Cost Logs, Provider Health State |
| `llm` | Encrypted Provider API Keys, Provider Circuit-Breaker State, Task-Type Profiles (Live/Offline), Budget Policies & Counters, 24h Response Cache, PII-Safe Usage/Cost Logs, Kill Switches |
| `conversation-brain` | Canonical `user_id` & Channel Mapping, Consent/Opt-Out/Abuse-Strike State, Preferences (Language, Reply Mode), Birth Profiles (`Kundli ID` + `Media ID` refs), Conversation State & Turn Queue, Long-Term Memory (~14 facts), Chat History (sliding + compacted), Shadow Trial Logs, Scheduled 30m Crisis Check-Ins, Brain Config |
| `astrology-kundli` | Immutable `Kundli` Birth Charts (keyed by fingerprint & `Kundli ID`, linked `Media ID`), Bundled Indian Gazetteer, Global Daily Transit Cache, Astrology Config & Usage Metrics |
| `orders-payments` | Unified Product Catalog (Packs + Actions), Discount Rules, User Credit Wallets, Credit Grants/Lots, Immutable Credit Ledger, Active/Historical Credit Holds, Real-Money Payment Orders, Manual UPI Claims (unique UTR + 72h approval tokens), Credit-Spent Service Orders, Idempotency & Webhook Dedup Records, Billing Config |
| `media-storage` | Media Records (`Media ID`, category, metadata, TTL, storage key), Active Temporary Access Links (0..1 per `Media ID`), Category & Storage Config, Storage Metrics |

---

## 5. Cross-Service Flows & Time Budgets

1. **Inbound Turn & Voice Burst (`D-013`):** `WhatsApp → messaging-gateway` (dedup, gate, async `media-storage.StoreMedia` for voice, burst settle ≤60s/5 items, parallel `voice-speech.Transcribe` ≤180s with 6m stuck-voice safety) → `conversation-brain.ReceiveUserTurn` (text + modality metadata; pre-queue deterministic Crisis Gate).
2. **Birth Collection & Kundli Generation:** `conversation-brain` → `astrology-kundli.ResolveBirthplace` (local gazetteer) → `astrology-kundli.GetOrCreateChart` (Prokerala ≤15s or built-in backup) → `astrology-kundli.GenerateChartImage` → `media-storage.StoreMedia` → returns `Kundli ID` + `Media ID`.
3. **Paid / Free Reading & Credit Hold:** `conversation-brain` → `orders-payments.CheckEntitlement` → (optional probe ≤120s) → `orders-payments.ReserveHold` (with `idempotency_key`; 10m orphan auto-release, heartbeated during healthy work) → `astrology-kundli.GetChart/Transits` + `llm.Generate` (12–80s; scripture enrichment via `llm` in v1) → `voice-speech.GenerateTTS` (≤180s/part; calls `llm.ScriptRewrite` & `media-storage.StoreMedia`) → `messaging-gateway.SendMessage` (fetches temp link from `media-storage`) → on Part 1 `Accepted` or `Uncertain`: `orders-payments.CommitHold`; on pre-send failure / `Window Closed`: `orders-payments.ReleaseHold`.
4. **Payment & Manual UPI Verification:** `conversation-brain` → `orders-payments.StartPaymentFlow` (Razorpay link 30m reuse or UPI deep link) → Razorpay Webhook OR `SubmitManualClaim` (unique UTR) + operator approval (72h link) → atomic credit grant → `Payment Confirmed Signal` → `conversation-brain` → `messaging-gateway.CheckReachability` → if open, wait 90s for question & deliver reading.
5. **Crisis / Self-Harm Check-In:** `conversation-brain` (bypasses turn queue & consent, zero credits) → immediate helpline reply + urgent alert sink → schedule 30m internal check-in → `messaging-gateway.CheckReachability` → send check-in if window open.

---

## 6. Scale, Security, Privacy & Compliance Signals

- **Soft-Launch Budget Caps:** 120,000 TTS chars/day (30% paid reserve), 1,000 STT min/day, configurable Prokerala daily/monthly caps, configurable LLM daily/monthly spend & call caps.
- **Privacy & PII (Pending Legal Review):** Voice audio TTL 30d (daily cleanup); Chart Images No Expiry; zero raw prompt/output text in `llm` long-term logs; zero user PII in `astrology-kundli` and `media-storage`; manual user deletion in v1 keeps anonymized `orders-payments` financial ledger; temporary media links strictly internal and never exposed to end users.
- **Safety & Legal Compliance (India):** Explicit consent gate, 18+ self-use, <12 child-safe filter, legal refusal of pre-natal sex determination, medical/gambling/financial refusals, India helplines (`14416`, `112`, `181`), India-only gazetteer (`Asia/Kolkata`), strict WhatsApp 24h window.
- **Third-Party Providers:** WhatsApp Business Platform, Razorpay + UPI, Prokerala (+ built-in Vedic backup), Navana / Bolna / self-hosted STT+TTS, Anthropic / OpenAI / Google Gemini / Groq / Cerebras.

---

## 7. Contradictions & Spec Gaps to Resolve in Decisions / Contracts

1. **Free-Overview Hold Timing (`04` §5 Mermaid vs §4.6/§4.8):** Mermaid shows `Hold Credit` before Free Probing, while §4.6/§4.8 require holding *after* probing. → Resolve in `02-orchestration.md` (hold after probing completes).
2. **Voice Retry Window Typo (`02` §7 #3–#4 vs §4.4/§6):** §7 still mentions "5-minute window" while `F-026` lowered TTS/STT retry to **3 minutes (180s)**. → Standardize on **180s** in `02-orchestration.md`.
3. **Web Form (`04` §4.1.A/§4.4):** Referenced without a web frontend service. → Confirm WhatsApp in-chat form only in v1.
4. **Turn-2 Queue vs. STT & Crisis Bypass (`F-027`):** Decide exact lock placement (whether STT + Crisis Gate run before the per-user serialization queue) in `02-orchestration.md`.
5. **Hold Heartbeat Cadence & Max Hold Cap (`F-028` / `T-005`):** Decide heartbeat interval and max ceiling in `02-orchestration.md`.
6. **Canonical `user_id` & Delivery/Signal Routing:** Confirm `conversation-brain` mints `user_id`, passes it to `orders-payments`, and receives all delivery/payment/release callbacks.
7. **Free Post-Confirm Edit Counter & Profile Unlock Authority:** Confirm `orders-payments` is authoritative for edit counts (per-user vs per-profile) and profile unlock status.
8. **Sade Sati / 30m–48m Transits Source (`05`):** Confirm built-in Vedic engine computes historical/future transit windows and Sade Sati fallback so §3.2 keeps its zero-external-call guarantee.
9. **Admin-Ready API Auth, Alert Sink Target & Retention Windows:** Decide in `00-baseline.md`.
