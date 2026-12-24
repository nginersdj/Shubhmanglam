# PRD Consistency Report

_Last updated: 2026-12-22 · Mode: incremental (`05-astrology-and-kundli-service.md` — amendments applied)_

## Summary
- PRDs reviewed: 7 (`01-messaging-gateway-service.md`, `02-voice-and-speech-service.md`, `03-llm-service.md`, `04-conversation-and-pandit-brain-service.md`, `05-astrology-and-kundli-service.md`, `11-orders-payments-and-credits-service.md`, `16-media-and-storage-service.md`)
- Open issues: 0 Blocker · 0 Major · 0 Minor · 27 Resolved · 2 Deferred (`ISS-017`, `ISS-023`)
- Changes since last run: Applied approved amendments for `ISS-025`–`ISS-029` across `04-brain` and `05-astrology` (keeping Compatibility Matching out of scope for v1, storing & reusing both `Kundli ID` and chart `Media ID`, adding explicit `05-astrology` status caller responses & `Release Hold` wording in `04-brain`, removing Daily Rashifal/Vrat from `05-astrology` §2 Future Scope, and setting a 15-second default Prokerala timeout + Draft dependency note).
- Recommended next action: Finalize `05-astrology-and-kundli-service.md` and `16-media-and-storage-service.md` (and update provisional dependency headers in finalized PRDs), then draft `Admin, Settings & Monitoring Service` and `Identity & Access Service`.

## Services and aliases
| Service (as named in its PRD) | PRD file | Version / Status | Aliases seen in other PRDs |
| :--- | :--- | :--- | :--- |
| **Messaging Gateway Service** | `01-messaging-gateway-service.md` | v1.0 / Finalized | Messaging Gateway, Messaging, Messaging Gateway & Media Services (lumped in `11-orders` §6) |
| **Voice & Speech Service** | `02-voice-and-speech-service.md` | v1.0 / Finalized | Speech, Speech / Conversation (lumped in `01-gateway` §6), Voice & Speech |
| **LLM Service** | `03-llm-service.md` | v1.0 / Finalized | LLM Service |
| **Conversation & Pandit Brain Service** | `04-conversation-and-pandit-brain-service.md` | v1.0 / Finalized | Conversation, Conversation / Dialogue, Conversation / Safety, Brain, Brain Service, Onboarding (listed separately in `01-gateway` §1 & `02-voice` §1), Reading Engine (listed separately in `03-llm` §1) |
| **Astrology & Kundli Service** | `05-astrology-and-kundli-service.md` | v1.0 / Draft | Astrology & Kundli, Astrology & Kundli / Brain / Reports Services (lumped in `11-orders` §6) |
| **Orders, Payments & Credits Service** | `11-orders-payments-and-credits-service.md` | v1.0 / Finalized | Billing (`01-gateway` §1), Payments, Orders & Payments, Orders, Payments & Credits |
| **Media & Storage Service** | `16-media-and-storage-service.md` | v1.0 / Draft | Media & Storage, Media & Storage Services (`04-brain` §6), Media Services (lumped in `11-orders` §6) |

_Referenced but not yet written (8 services):_ `Identity & Access Service`, `Chat History Service`, `Admin, Settings & Monitoring Service`, `Places & Location Service`, `Scripture & Knowledge Service`, `Follow-ups, Nudges & Recovery Service`, `Daily Content & Panchang Service`, `Reports Service`.

## Open issues

_(None — all actionable issues are resolved and amended in the PRDs; `ISS-017` and `ISS-023` are deferred.)_

## Resolved / accepted / deferred

### ISS-001 · Inbound payment screenshots vs Messaging Gateway out-of-scope
- **Decision:** Removed payment screenshot upload completely from `11-orders` v1; manual UPI claims use **"I have paid" + UTR** only. `01-gateway` keeps inbound images out of scope. Amended `11-orders` §2, §3 #7, §4.6.B, §5, §8, §9 #7 and `04-brain` §4.8. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-002 · Timeout chain: Gateway stuck-voice threshold (4 min) vs Voice & Speech retry window (5 min)
- **Decision:** Option (b) — raised `01-gateway` stuck-voice threshold to **6 minutes** (configurable strictly above Voice & Speech's 5-min retry window). Amended `01-gateway` §4.2, §7. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-003 · Timeout chain: Paid reading worst-case duration vs 10-min credit hold auto-release
- **Decision:** Option (b) — kept 10-min credit hold auto-release in `11-orders`; added latency-budget alignment notes in `02-voice` §4.4, `03-llm` §4.4, and `04-brain` §4.6. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-004 · Credit commit timing: "prepared" vs "delivered"
- **Decision:** Option (a) — commit held credits on Gateway `Accepted`/`Delivered` confirmation; release on `Failed`/`Window Closed`. Amended `04-brain` §3, §4.8, §5. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-005 · Raw audio vs Media ID-only interface
- **Decision:** Dedicated `Media & Storage Service` handles storing media and sharing `Media ID`s; `01-gateway` and `02-voice` exchange `Media ID`s (not raw bytes). Amended `01-gateway` §3 #1–2, §4.2, §4.4, §6. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-006 · Manual UPI payment claims ("I have paid" / UTR) routing path in Brain
- **Decision:** Added lightweight, non-interrupting UTR collection side-flow in `04-brain` §3, §4.8 forwarding `Submit Manual Payment Claim` to `11-orders` (which creates the Admin verification incident). · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-007 · Welcome-credit hold flow, family profile unlock fee & Release Hold terminology
- **Decision:** Aligned `04-brain` §3, §4.4, §4.8, §5 to `11-orders`'s uniform `Check Entitlement → Reserve Hold → Commit / Release Hold` flow and `Release Hold` wording. Family profile one-time unlock + reading credit deduct inline when delivering the first reading + Kundli chart image (no extra turn unless credits are insufficient). Amended `04-brain` and `11-orders` §4.3. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-008 · `Credits Released / Refunded Signal` & sole-speaker ownership
- **Decision:** `11-orders` emits `Credits Released / Refunded Signal` **only to `04-brain`** (never messaging users directly); `04-brain` is the **sole speaker** in Pandit-ji's tone and ignores duplicates. Amended `04-brain` §3, §4.8 and `11-orders` §3 Outbound #2, §4.7. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-009 · Free post-confirmation birth-detail edit allowance (default `1`) configured in both Brain and Orders
- **Decision:** Option (a) — `11-orders` exclusively owns the configurable free post-confirmation birth-edit count (default `1`). Amended `04-brain` §4.4, §7. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-010 · Paid reading length (>4,000 chars) vs Voice & Speech standard limit
- **Decision:** `04-brain` splits long paid readings (>4,000 chars) cleanly at natural sentence/paragraph boundaries into multi-part voice notes to fit `02-voice`'s 4,000-char limit. Amended `04-brain` §4.9, §5. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-011 · Unmirrored `Voice & Speech → LLM` (`Script Rewrite`) and async `Voice Ready / Voice Failed Signal`
- **Decision:** Verified `02-voice` calls `03-llm` **only** for `Script Rewrite` (Hinglish→Devanagari); documented this outbound call and async `Voice Ready / Voice Failed Signal` in `02-voice` §3, §4.2. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-012 · Missing caller responses for downstream status codes
- **Decision:** Option (a) — added caller-response mappings in `04-brain` §3, §8 and `02-voice` §4.2 for `Window Closed`, delivery `Failed`/`Uncertain`, `Refused`, `Limit Exceeded`, `Budget Exceeded`, `Service Disabled`, and `Formatting Error`. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-013 · Messaging Gateway checking user's "text-only delivery mode"
- **Decision:** Option (a) — `04-brain` exclusively owns user modality (`text/voice/both`); removed "if the user's delivery mode is text-only" from `01-gateway` §4.4 (text fallback strictly for channel voice-delivery failure). · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-014 · Pre-recorded clip caching assigned to Voice & Speech in Brain §6
- **Decision:** Option (a) — removed "pre-recorded clip caching" from `04-brain` §6 row 2. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-015 · English TTS included in Voice & Speech v1 vs deferred in Brain v1
- **Decision:** Option (a) — marked English TTS in `04-brain` §4.9 as supported by Voice & Speech v1, disabled by default in Brain configuration. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-016 · Payment prompt wording ownership & Global Pause "active session" check
- **Decision:** Option (a) — `11-orders` §3 #5 returns structured offer/link/QR data while `04-brain` renders Pandit-ji tone/language; verified `01-gateway` already tracks last inbound timestamp & delivery state (§4.4, §4.6). · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-017 · Lumped and inconsistent names for unwritten services and aliases
- **Decision:** Service naming/aliases will be standardized later. · **Date:** 2026-12-21 · **Status:** Deferred

### ISS-018 · All 5 PRDs marked "Finalized" while depending on 10 unwritten PRDs
- **Decision:** Option (a) — added provisional dependency notes under `Status: Finalized` in all 5 PRDs. · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-019 · Small internal count/terminology drifts inside individual PRDs
- **Decision:** Option (a) — fixed all listed internal drifts across all 5 PRDs (`Accepted` vs `Sent`, unified 6-status vocabulary in `02-voice`, 18 vs 16 rows & `Context / Empathy Reading` in `03-llm`, 2 probes default / up to 3 & 2 attempts / 1 retry in `04-brain`, 72h manual claim expiry matching 3-day approval link in `11-orders`). · **Date:** 2026-12-21 · **Status:** Resolved

### ISS-020 · Reusable Kundli chart image (and permanent assets) vs. Media TTL expiry
- **Decision:** Only `Media & Storage` persists files long-term (`Chart Images`, `Paid Report Files & Report Audio`, and `Static & Operational Images` default to **No Expiry**); `04-brain` remembers only the `Media ID` and `01-gateway` fetches a fresh temporary internal link into local memory and discards it on each reshare (regenerating only if birth details change or the `Media ID` was expired/deleted). Amended `16-media` §4.5, §6 and `04-brain` §4.9, §8. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-021 · Missing caller responses for `Media & Storage` failure statuses in `01-gateway` and `02-voice`
- **Decision:** Added explicit `Store Media` / `Retrieve Temporary Access Link` local-memory fetch-and-discard rules and failure-status mappings in `01-gateway` §4.2, §4.4 and `02-voice` §3, §4.4, aligned with `16-media`. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-022 · Unregistered "Mobile App Gateway" service overlapping `Messaging Gateway Service`
- **Decision:** Only `Messaging Gateway` communicates for messaging channels (channel-neutral; nothing specific to WhatsApp or a separate Mobile App Gateway). Removed `Mobile App Gateway` references from `16-media` §1, §3.2, §4.2, §5. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-023 · Payment QR image storage & `Media ID` handoff between `11-orders` and `16-media`
- **Decision:** Deferred / not to be implemented per user. · **Date:** 2026-12-22 · **Status:** Deferred

### ISS-024 · Terminology drift ("signed URLs") & missing fetch-timeout default
- **Decision:** Aligned `04-brain` §6 to *"temporary internal links"* and added 30-second default source-link fetch timeout in `16-media` §6. *(Provisional dependency headers in `01`, `02`, `04`, `11` will be updated once `16-media` moves from Draft to Finalized.)* · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-025 · Compatibility Matching (Kundli Milan) in v1 vs. Future Scope
- **Decision:** Option (a) — kept Compatibility Matching out of scope for v1. Amended `04-brain` §3, §4.4, §6 to defer two-chart compatibility matching to Future Scope while retaining multi-person/partner profiles for individual chart readings. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-026 · `Kundli ID` reference lifecycle missing from Brain
- **Decision:** Store both `Kundli ID` and chart `Media ID` against each birth profile and call Astrology & Kundli by `Kundli ID` whenever chart data is already present (repeat lookups, transits, chart image generation/`force regenerate`), updating both on birth-detail edits. Amended `04-brain` §3, §4.4, §4.9, §8, §9. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-027 · Missing caller responses in Brain for `05-astrology` status codes & `Release Hold` wording
- **Decision:** Added explicit caller-response mappings in `04-brain` §4.4, §8 for `Needs Location / Boundary Review` (v1 India bounds & sign-cusp guard), `Invalid Input`, `Not Found`, `Partial Result`, `Image Storage Failed`, `Quota / Budget Exceeded`, `Service Disabled`, and `All Providers Failed`, and aligned `Release Hold` wording in §8 and §9. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-028 · `Panchang, Muhurat, Vrat & Daily Rashifal` scope split in `05-astrology` §2 vs §6
- **Decision:** Moved `Daily Rashifal, Vrat & Moonrise` to Out of Scope in `05-astrology` §2 (matching §6 and `04-brain` §6) and clarified that future `Panchang & Muhurat` ownership will be finalized with `Daily Content & Panchang Service`. · **Date:** 2026-12-22 · **Status:** Resolved

### ISS-029 · Missing default primary-provider timeout in `05-astrology` & Draft dependency note
- **Decision:** Set default primary-provider (Prokerala) timeout to **15 seconds** (configurable) before automatic built-in backup fallback in `05-astrology` §4.2 and §7, and noted `Media & Storage Service [Draft]` in the provisional dependency header. · **Date:** 2026-12-22 · **Status:** Resolved

## Suggested order
1. `Admin, Settings & Monitoring Service` _(unwritten foundation — needs nothing)_
2. `Media & Storage Service` (`16`, Draft) _(needs: Admin/Settings)_
3. `Identity & Access Service` _(unwritten foundation — needs nothing)_
4. `LLM Service` (`03`) _(needs: Admin/Settings)_
5. `Messaging Gateway Service` (`01`) _(needs: Admin/Settings, Media & Storage)_
6. `Voice & Speech Service` (`02`) _(needs: LLM Service, Media & Storage, Admin/Settings)_
7. `Astrology & Kundli Service` (`05`, Draft) _(needs: Admin/Settings, Media & Storage)_ & `Places & Location Service`, `Scripture & Knowledge Service`, `Chat History Service` _(unwritten domain/storage)_
8. `Orders, Payments & Credits Service` (`11`) _(needs: Identity & Access, Admin/Settings, Media & Storage; signals Brain)_
9. `Conversation & Pandit Brain Service` (`04`) _(needs: all services above)_
10. `Follow-ups, Nudges & Recovery Service`, `Daily Content & Panchang Service`, `Reports Service` _(unwritten)_

_PRDs not yet written (8): `Identity & Access`, `Chat History`, `Admin, Settings & Monitoring`, `Places & Location`, `Scripture & Knowledge`, `Follow-ups, Nudges & Recovery`, `Daily Content & Panchang`, `Reports`._

## Service map
| Service | Purpose | Capabilities owned | Concepts owned | Claims others own | Principles stated |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Messaging Gateway Service** (`01`) | Single front/exit door for chat channels | Access gating (blocklist/allowlist/pause), inbound handling, ordered burst combining, outbound translation, typing/read receipts, 24h window check, delivery status tracking | Channel adapters, burst quiet windows, 24h window state, uniform delivery vocabulary | STT, text splitting/persona, keyword/safety detection, payment screenshot detection, templates (out), push notifications (out) | Channel-neutral; 100% unaware of conversation meaning / keyword-unaware |
| **Voice & Speech Service** (`02`) | Listening (STT) and speaking (TTS) | STT, TTS, script preparation (cleanup, numbers/dates, Hinglish→Devanagari meaning protection, pauses), provider retries/fallback (5 min), separable persona profile, daily budget & kill switch | Media ID audio interface, speaking persona/pace/pronunciation, STT/TTS status codes | Fallback decisions, channel delivery, raw audio bytes, delay/apology messages, business rules/billing/astrology | Caller & channel neutral; provider & model neutral; Media ID only; no caller-side decisions |
| **LLM Service** (`03`) | Centralized external AI language calls | 5 external API providers, task-type routing, Live vs Offline modes, plain text & structured output cleanup, ordered backup plans, prompt reuse & caching, budgets/alerts/hard stops, encrypted API keys | Task-type profiles, LLM status vocabulary, usage/cost logs | Built-in AI (excluded), STT/TTS & pronunciation rules, persona/banned claims/crisis detection, quality retry loops, scheduling | Caller & channel neutral; provider & model agnostic; strictly operational & unaware of business meaning; zero-leak rule |
| **Conversation & Pandit Brain Service** (`04`) | Core conversation orchestrator & Pandit persona | Multi-flow (Legacy, Conversational v2, Agent Trial/Shadow), safety/crisis/policy gates, onboarding & explicit consent, birth-detail collection & family profiles, intent/emotion/memory, probing, free & paid readings + `SAAR`, smart language switching, modality & reusable chart image | Pandit Vishnu Dwivedi Ji persona, conversation state/flows, safety gates, reading structure | Gateway gating/24h window, STT/TTS, LLM providers/keys, chart math/rendering, scripture, places, pricing/credits/payments, nudges, daily content, reports, auth, archives/media, Admin UI | 100% channel-neutral; orchestrator not plumbing; configurable & extensible |
| **Astrology & Kundli Service** (`05`, Draft) | Authoritative source of Vedic birth-chart details & branded Kundli chart visuals | Core D1 chart via Prokerala (minimal calls) + built-in Lahiri/whole-sign/mean-node backup, permanent deduplication & `Kundli ID`, Navamsa D9, Vimshottari Dasha (2 levels + 8 upcoming), 24 classical Yogas/Doshas, modular shared daily transits + 30m/48m timing windows, internal North Indian parchment chart rendering → `Media ID`, approx-time & cusp/India boundary guards | `Kundli ID`, Vedic chart & 24 Yoga/Dosha rules, transit/timing windows, North Indian chart visual spec, astrology status vocabulary | Birth-detail confirmation cards (`Brain`), birthplace search/geocoding/timezone (`Places`), astrological prose/remedies (`Scripture` & `Brain`), user profiles/PII (`Identity` & `Chat History`), daily rashifal/vrat (`Daily Content`), compatibility/Panchang/D10/worldwide (Future) | 100% provider-agnostic; 100% user-agnostic & `Kundli ID`-driven; modular & isolated; zero external image-API cost |
| **Orders, Payments & Credits Service** (`11`) | Authoritative home for money, pricing, discounts, orders & credits | Unified catalog & pricing, universal credit wallet & ledger, welcome credits, discount engine (selective stacking), non-expiring default (expiry-ready), payment links/QR (Razorpay & Manual UPI), verification, holds/commit/auto-release/refunds, order & payment history | Credit balance/ledger, pricing/discounts, payment modes, order lifecycles, hold/release/refund rules | Conversation/safety/probing, readings/charts/reports, messaging/media delivery, archives/auth, nudges, Admin UI, live bookings (out), OCR/auto-UTR (out), subscriptions (out) | Single source of truth for credits; universal credit currency (hybrid-ready); payment-mode agnostic & channel-neutral; fully configurable |
| **Media & Storage Service** (`16`, Draft) | Single neutral home for storing, organizing, serving, and expiring all media files | Store media (direct upload or fetch from temporary source link) & issue `Media ID`, single active temporary internal link (5 min + 3 min sliding extension), check media info, explicit delete, pluggable storage backends (local v1 → Cloudflare R2/cloud), category TTL & auto-cleanup, extensible categories & future limits | `Media ID`, temporary internal links, media categories, category TTLs, storage status vocabulary | Legacy WhatsApp audio fetch (out), per-user ownership/auth (`Identity & Access` / callers), exposing raw links to end users (out), audio/image processing (`Voice & Speech`, `Astrology & Kundli`, `Reports`), multi-part grouping (`Brain` / `Messaging Gateway`), conversation/profiles/chat history | Caller & channel neutral; storage-backend neutral; strictly internal temporary links (never exposed to end users) |

## Handshake matrix
| From | To | Request / signal | In sender PRD | In receiver PRD | Match? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Messaging Gateway (`01`) | Brain (`04`) | Standardized User Turn (ordered items, Media IDs, channel tag, timestamps, burst flag) | Yes (`01` §3 #1) | Yes (`04` §3 #1) | Yes |
| Brain (`04`) | Messaging Gateway (`01`) | Send Message (text / voice Media ID+fallback / image Media ID / interactive) | Yes (`04` §3) | Yes (`01` §3 #2) | Yes |
| Brain (`04`) | Messaging Gateway (`01`) | Show Activity / Typing | Yes (`04` §3) | Yes (`01` §3 #3) | Yes |
| Brain (`04`) | Messaging Gateway (`01`) | Check Reachability (24h window) | Not explicitly named | Yes (`01` §3 #4, §4.6) | Pending minor note |
| Messaging Gateway (`01`) | Brain (`04`) | Report Delivery Status / `Window Closed` | Yes (`01` §3 #5, §4.6) | Yes (`04` §3 #5) | Yes |
| Brain (`04`) | Voice & Speech (`02`) | Transcribe Voice (Media ID → text) | Yes (`04` §3) | Yes (`02` §3.1) | Yes |
| Brain (`04`) | Voice & Speech (`02`) | Generate Voice (text → Media ID; split >4,000 chars) | Yes (`04` §3, §4.9) | Yes (`02` §3.2) | Yes |
| Voice & Speech (`02`) | Brain (`04`) | `Voice Ready / Voice Failed Signal` (async) | Yes (`02` §3) | Yes (`04` §3 #3) | Yes |
| Voice & Speech (`02`) | LLM Service (`03`) | `Script Rewrite` (Hinglish→Devanagari only) | Yes (`02` §4.2) | Yes (`03` §4.2, §5 #15, §7) | Yes |
| Brain (`04`) | LLM Service (`03`) | Generate Text / Structured Data (by task type) | Yes (`04` §3) | Yes (`03` §3, §5) | Yes |
| Brain (`04`) | Orders & Payments (`11`) | Check Entitlement / Quote Action | Yes (`04` §3, §4.8) | Yes (`11` §3 #1) | Yes |
| Brain (`04`) | Orders & Payments (`11`) | Reserve (Hold) / Commit (on delivery) / Release Hold | Yes (`04` §3, §4.8) | Yes (`11` §3 #2–3) | Yes |
| Brain (`04`) | Orders & Payments (`11`) | Start Payment Flow / Resend Payment Request (structured data) | Yes (`04` §3, §4.8) | Yes (`11` §3 #5) | Yes |
| Brain (`04`) | Orders & Payments (`11`) | Spend Credits (inline family profile unlock / report) | Yes (`04` §3, §4.4) | Yes (`11` §3 #6, §4.3) | Yes |
| Brain (`04`) | Orders & Payments (`11`) | Submit Manual Payment Claim (UTR only) | Yes (`04` §3, §4.8) | Yes (`11` §3 #7, §4.6.B) | Yes |
| Orders & Payments (`11`) | Brain (`04`) | Payment Confirmed Signal | Yes (`11` §3 Out #1) | Yes (`04` §3 #2) | Yes |
| Orders & Payments (`11`) | Brain (`04`) | `Credits Released / Refunded Signal` (to Brain only) | Yes (`11` §3 Out #2) | Yes (`04` §3 #6) | Yes |
| Orders & Payments (`11`) | Admin _(unwritten)_ | Manual Claim Pending / Expiring Alert | Yes (`11` §3 Out #3) | Pending PRD | Pending |
| Admin _(unwritten)_ | Brain (`04`) | Operator Resume Signal | Pending PRD | Yes (`04` §3 #4) | Pending |
| Messaging Gateway (`01`) | Media & Storage (`16`) | Store Media (inbound voice note via source link / direct upload) | Yes (`01` §3 #1, §4.2) | Yes (`16` §3.1, §4.2, §7 #7) | Yes |
| Messaging Gateway (`01`) | Media & Storage (`16`) | Retrieve Temporary Access Link (outbound voice/image → local memory → discard) | Yes (`01` §4.4) | Yes (`16` §3.2) | Yes |
| Voice & Speech (`02`) | Media & Storage (`16`) | Retrieve Temporary Access Link (STT → local memory → discard) & Store Media (TTS direct upload) | Yes (`02` §3, §4.4) | Yes (`16` §3.1–3.2, §4.2) | Yes |
| Orders & Payments (`11`) | Media & Storage (`16`) | Store / Reference Payment QR image (`Media ID`) | Implied (`11` §4.5) | Yes (`16` §1, §4.1) | Deferred (`ISS-023`) |
| Media & Storage (`16`) | Admin _(unwritten)_ | Capacity & Storage Error Alerts | Yes (`16` §4.8, §7 #8) | Pending PRD | Pending |
| Admin / Authorized Callers | Media & Storage (`16`) | Check Media Info / Delete Media | Pending PRD (`Admin`) | Yes (`16` §3.3–3.4, §4.5) | Pending |
| Brain (`04`) | Astrology & Kundli (`05`) | Get or Create Birth Chart (birth details + coords → `Kundli ID` + core chart) | Yes (`04` §3, §4.4, §4.9) | Yes (`05` §3.1) | Yes |
| Brain (`04`) | Astrology & Kundli (`05`) | Retrieve Chart by `Kundli ID` | Yes (`04` §3, §4.9) | Yes (`05` §3.2) | Yes |
| Brain (`04`) | Astrology & Kundli (`05`) | Get Transits & Timing Windows (by `Kundli ID`) | Yes (`04` §3, §4.9) | Yes (`05` §3.3) | Yes |
| Brain (`04`) | Astrology & Kundli (`05`) | Generate or Retrieve Chart Image (by `Kundli ID` → `Media ID`, optional `force regenerate`) | Yes (`04` §3, §4.9, §8) | Yes (`05` §3.4) | Yes |
| Astrology & Kundli (`05`) | Media & Storage (`16`) | Store Media (direct upload, `Chart Images`, No Expiry → `Media ID`) | Yes (`05` §3 Out, §3.4, §4.5) | Yes (`16` §3.1, §4.1–4.2, §4.5) | Yes |
| Astrology & Kundli (`05`) | Admin _(unwritten)_ | Usage Metrics, Fallback Events & Budget/Storage Alerts | Yes (`05` §3 Out, §4.2, §4.5, §7) | Pending PRD | Pending |

## Status vocabularies
| Service | Status | Meaning | Caller action stated | Callers that specify a response |
| :--- | :--- | :--- | :--- | :--- |
| **Messaging Gateway (`01`)** | `Accepted` (`Sent` in §5) | Accepted by channel | Track lifecycle | Brain: not stated (`ISS-012`, `ISS-019`) |
| **Messaging Gateway (`01`)** | `Delivered` / `Read` | Delivered / read by user | Track lifecycle | Brain: not stated (`ISS-012`) |
| **Messaging Gateway (`01`)** | `Failed` | Delivery failed | Review/handle | Brain: not stated (`ISS-012`) |
| **Messaging Gateway (`01`)** | `Uncertain` | Outcome unknown (do not auto-resend) | Surface for review/handling | Brain: not stated (`ISS-012`) |
| **Messaging Gateway (`01`)** | `Window Closed` | Outside WhatsApp 24h window | Stop outbound until user writes | Brain: not stated (`ISS-012`) |
| **Voice & Speech (`02`)** | `Success` | Transcript or Audio Media ID ready | Proceed normally | Brain: yes (`04` §5) |
| **Voice & Speech (`02`)** | `Needs Clarification` | Empty (<2 chars), silent, noisy, unintelligible | Ask user to repeat or type | Brain: yes (`04` §8) |
| **Voice & Speech (`02`)** | `Invalid Input / Limit Exceeded` | Missing ID, empty text, unsupported language, >limit | Fix input or inform politely | Brain: **no** (`ISS-010`, `ISS-012`) |
| **Voice & Speech (`02`)** | `Budget Exceeded` | Daily usage/character cap hit | Pause or apply fallback | Brain: TTS fallback yes; STT not stated (`ISS-012`) |
| **Voice & Speech (`02`)** | `Service Disabled` | Manually switched off | Apply fallback (e.g. text-only) | Brain: TTS fallback yes; STT not stated (`ISS-012`) |
| **Voice & Speech (`02`)** | `Provider Failed / Retry Exhausted` | All providers failed within 5-min window | Alert ops + fallback | Brain: yes (`04` §8) |
| **LLM Service (`03`)** | `Success` | Plain text or structured result ready | Proceed normally | Brain: yes |
| **LLM Service (`03`)** | `Invalid Input / Limit Exceeded` | Empty request, unknown task type, oversized input | Fix input / polite message | Brain: **no** (`ISS-012`) |
| **LLM Service (`03`)** | `Refused / Blocked by Provider` | Provider safety filter declined | Safe alternative or handoff | Brain: **no** (`ISS-012`) |
| **LLM Service (`03`)** | `Formatting Error` | Structured output unparseable after retry | Caller retry or fallback | Brain: **no** (`ISS-012`); Voice: **no** (`ISS-012`) |
| **LLM Service (`03`)** | `Budget Exceeded` | Daily/monthly hard stop hit | Pause, alert ops, or fallback | Brain: **no** (`ISS-012`); Voice: **no** (`ISS-012`) |
| **LLM Service (`03`)** | `Service Disabled` | Service/mode/task switched off | Fallback or pause message | Brain: **no** (`ISS-012`); Voice: **no** (`ISS-012`) |
| **LLM Service (`03`)** | `All Providers Failed` | Every backup provider failed/timed out | Alert ops + user fallback | Brain: yes (`04` §8); Voice: yes (`02` §4.2) |
| **Media & Storage (`16`)** | `Success` | File stored, link issued/extended, info returned, or deleted | Proceed normally | Gateway / Voice: yes (`01` §4.2/§4.4, `02` §3) |
| **Media & Storage (`16`)** | `Not Found` | Requested `Media ID` does not exist | Handle missing media / alert ops | Gateway (`01` §4.4), Voice (`02` §4.4) |
| **Media & Storage (`16`)** | `Expired / Deleted` | File expired via TTL or was deleted | Inform user or regenerate (e.g., chart) | Gateway (`01` §4.4), Voice (`02` §4.4), Brain (`04` §4.9) |
| **Media & Storage (`16`)** | `Invalid File / Limit Exceeded` | Empty/corrupt, unsupported category/format, or >size cap | Reject cleanly / inform politely | Gateway (`01` §4.2), Voice (`02` §4.4) |
| **Media & Storage (`16`)** | `Source Download Failed` | External temporary source link unreachable/timed out/expired | Retry safely or ask user to resend | Gateway (`01` §4.2) |
| **Media & Storage (`16`)** | `Service Disabled` | Manually paused/switched off in Admin | Caller fallback or pause processing | Gateway (`01` §4.2/§4.4), Voice (`02` §4.4) |
| **Media & Storage (`16`)** | `Storage Unavailable` | Underlying storage unreachable or full | Retry safely or alert ops | Gateway (`01` §4.2/§4.4), Voice (`02` §4.4), Astrology (`05` §4.5) |
| **Astrology & Kundli (`05`)** | `Success` | Chart data, transits, or chart image `Media ID` ready | Store/reuse `Kundli ID` + `Media ID` | Brain: yes (`04` §3, §4.9) |
| **Astrology & Kundli (`05`)** | `Not Found` | Requested `Kundli ID` does not exist | Re-submit full birth details via §3.1 | Brain: yes (`04` §8) |
| **Astrology & Kundli (`05`)** | `Invalid Input` | Missing/malformed date, time, coords, or future timestamp | Prompt user to clarify/correct | Brain: yes (`04` §4.4, §8) |
| **Astrology & Kundli (`05`)** | `Needs Location / Boundary Review` | Outside v1 India bounds, state-only, or planet/Lagna on sign cusp / stationary | Confirm exact city/time or route for review | Brain: yes (`04` §4.4, §8) |
| **Astrology & Kundli (`05`)** | `Partial Result` | Core chart succeeded; optional transit enrichment partially available | Proceed safely with core chart | Brain: yes (`04` §8) |
| **Astrology & Kundli (`05`)** | `Image Storage Failed` | Chart image could not be stored in Media & Storage | Proceed with reading; retry image later | Brain: yes (`04` §8) |
| **Astrology & Kundli (`05`)** | `Quota / Budget Exceeded` | Provider cap hit & built-in backup disabled by Admin | Pause gracefully, apologize, alert ops | Brain: yes (`04` §8) |
| **Astrology & Kundli (`05`)** | `Service Disabled` | Manually paused/switched off in Admin | Pause gracefully & inform user | Brain: yes (`04` §8) |
| **Astrology & Kundli (`05`)** | `All Providers Failed` | Primary provider & built-in backup both failed/timed out | Alert ops, release held credits, retry shortly | Brain: yes (`04` §8) |

## Numbers and limits register
| Item | Value / default | Service | Section | Related items (for timeout / limit chains) |
| :--- | :--- | :--- | :--- | :--- |
| Inbound text max length | 3,000 chars | Messaging Gateway (`01`) | §4.2 | Matches STT max transcript length (3,000 chars) |
| Stuck inbound voice notice threshold | **6 minutes** | Messaging Gateway (`01`) | §4.2, §7 | Strictly above Voice & Speech 5-min retry window (`ISS-002` resolved) |
| Burst quiet window — normal text (>3 words) | 6 seconds | Messaging Gateway (`01`) | §4.3 | Adds latency before turn reaches Brain |
| Burst quiet window — short text (1–3 words) | 12 seconds | Messaging Gateway (`01`) | §4.3 | Adds latency before turn reaches Brain |
| Burst quiet window — single voice note | 18 seconds | Messaging Gateway (`01`) | §4.3 | Adds latency before turn reaches Brain |
| Burst quiet window — multiple voice notes | 34 seconds | Messaging Gateway (`01`) | §4.3 | Adds latency before turn reaches Brain |
| WhatsApp outbound text max | 4,096 chars | Messaging Gateway (`01`) | §4.4 | Brain splits long text (`04` §4.9) |
| WhatsApp image caption max | 1,024 chars | Messaging Gateway (`01`) | §4.4 | — |
| Quick-reply buttons / selection list max | 3 buttons / 10 list items | Messaging Gateway (`01`) | §4.4 | — |
| WhatsApp messaging window | 24 hours | Messaging Gateway (`01`) | §4.6 | Blocks late nudges & paid replies (`ISS-004`, `ISS-012`) |
| STT max audio file size | 6 MB | Voice & Speech (`02`) | §4.1 | Caller response missing (`ISS-012`) |
| STT max audio duration | 3 min / 180 sec | Voice & Speech (`02`) | §4.1 | Caller response missing (`ISS-012`) |
| STT max transcript length | 3,000 chars | Voice & Speech (`02`) | §4.1 | Matches Gateway inbound text cap |
| Short/empty transcript cutoff | <2 chars | Voice & Speech (`02`) | §4.1 | Returns `Needs Clarification` |
| TTS standard / extended script limit | 4,000 / 12,000 chars | Voice & Speech (`02`) | §4.2 | **Gap:** Paid reading ~850–1,000+ words (~5k–6.5k chars) (`ISS-010`) |
| Pandit-ji speaking pace | 0.85× | Voice & Speech (`02`) | §4.3 | Pauses: ¶ 1.3s, `?` 1.0s, `.` 0.8s, `...` 0.65s, `,` 0.28s |
| Voice provider retry window | 5 minutes | Voice & Speech (`02`) | §2, §4.4, §6 | **Conflict:** > Gateway 4-min stuck notice (`ISS-002`) & eats into 10-min credit hold (`ISS-003`) |
| Daily TTS voice character cap | 120,000 chars/day | Voice & Speech (`02`) | §4.5, §6 | — |
| LLM interactive / reading timeouts | ~12–25s / ~45–80s (extract ~16s, free reading ~45s+, judge ~12–30s) | LLM Service (`03`) | §4.4, §5 | Multiplied by backups × up to 3 retries (`ISS-003`) |
| LLM spend alert thresholds | 75%, 90% | LLM Service (`03`) | §4.5 | Hard stop returns `Budget Exceeded` |
| Free post-confirmation birth edits | 1 edit | Orders & Payments (`11`) | `11` §4.3, §7 | Owned exclusively by `11-orders` (`ISS-009` resolved) |
| Free pre-overview probes | 2 default (configurable up to 3) | Brain (`04`) | §2, §4.1.A, §4.6, §7 | Aligned (`ISS-019` resolved) |
| Paid reading length | 6–7 min (~850–1,000+ words) | Brain (`04`) | §4.7 | Brain splits at natural boundaries if >4,000 chars (`ISS-010` resolved) |
| Self-harm care check-in | 30 minutes | Brain (`04`) | §3, §4.2 #4 | Scheduled via Follow-ups & Nudges |
| Abuse 2nd-strike handover window | 24 hours | Brain (`04`) | §4.2 #4 | — |
| Angry-user team alert cooldown | 6 hours | Brain (`04`) | §4.1.A #6 | — |
| Age eligibility / child-safe cutoffs | <18 block, <10 assume parent, <12 no adult topics | Brain (`04`) | §4.3 | — |
| Auto-confirm read-back count | 2 read-backs | Brain (`04`) | §4.4 | — |
| City disambiguation retries | Up to 2 attempts (1 retry) | Brain (`04`) | §4.1.B, §4.4 | Aligned (`ISS-019` resolved) |
| Paywall pitch cap | max 3 pitches/day (Legacy) | Brain (`04`) | §4.1.A #4, §7 | — |
| Long-term memory cap | ~14 key life facts | Brain (`04`) | §4.5 | — |
| Credit hold auto-release timeout | 10 minutes | Orders & Payments (`11`) | §4.7, §7 | LLM/TTS/probe budgeted to finish within 10 min (`ISS-003` resolved) |
| Manual approval-link validity | 3 days (72h) | Orders & Payments (`11`) | §4.6.B, §7 | Matches 72h claim expiry (`ISS-019` resolved) |
| Manual claim auto-expiry | **72 hours** | Orders & Payments (`11`) | §4.6.B, §7 | Matches 3-day approval link (`ISS-019` resolved) |
| Temporary internal link base validity | **5 minutes** | Media & Storage (`16`) | §2, §3.2, §4.3, §6 | Compatible with Voice 5-min retry window & 6-min stuck notice |
| Temporary link sliding extension | **+3 minutes** (no shortening) | Media & Storage (`16`) | §2, §3.2, §4.3, §6 | Extends single active link on concurrent/repeat requests |
| Media file-size limit (v1) | **Unlimited** (configurable later) | Media & Storage (`16`) | §2, §4.6, §6 | Defers to domain limits (e.g., `02-voice` 6 MB STT cap) |
| Media category TTLs | Admin-configured (**No Expiry** default for Chart Images, Paid Reports, Static Images) | Media & Storage (`16`) | §4.5, §6 | Aligned (`ISS-020` resolved) |
| Source link fetch timeout | **30 seconds** (configurable) | Media & Storage (`16`) | §6 | Stays well inside Gateway 6-min stuck notice (`ISS-024` resolved) |
| v1 India geographic bounds | Lat `6°N–38°N`, Lon `68°E–98°E`, `Asia/Kolkata` | Astrology & Kundli (`05`) | §4.6 | Aligned with `04-brain` §4.4, §8 (`ISS-027` resolved) |
| Sign-cusp / stationary boundary guards | Planet `0.025°`, Lagna `0.1°`, stationary `<0.001°/day` | Astrology & Kundli (`05`) | §4.2, §4.6, §7 | Returns `Needs Location / Boundary Review` (`ISS-027` resolved) |
| Vimshottari Dasha cycle & lookahead | `120y` (`365.2425 d/y`), next `8` Antardashas | Astrology & Kundli (`05`) | §4.3.C | — |
| Transit cache & timing windows | `1/day` global cache; `30m` transits; `48m` marriage (top `2` × `6–9m`) | Astrology & Kundli (`05`) | §4.1, §4.4 | — |
| Chart image aspect & planet layout | `4:5` portrait, max `2` planets/row | Astrology & Kundli (`05`) | §4.5 | Stored in `16-media` (`Chart Images`, No Expiry) |
| Prokerala spend alert thresholds | `75%`, `90%` | Astrology & Kundli (`05`) | §7 | Matches `03-llm` alert thresholds |
| Prokerala primary-provider timeout | **15 seconds** (configurable) | Astrology & Kundli (`05`) | §4.2, §7 | Triggers built-in backup; fits 10-min credit-hold chain (`ISS-029` resolved) |

## Referenced but not yet specified
| Service | Referenced by | What is expected of it |
| :--- | :--- | :--- |
| **Identity & Access Service** | `04-brain` §3/§6, `11-orders` §6, `16-media` §5 | User authentication, login codes, session security, user identity mapping across channels, per-user access authorization |
| **Chat History Service** | `04-brain` §3/§6, `11-orders` §6, `16-media` §5 | Conversation state, birth profiles, preferences, lasting memory, chat archives |
| **Admin, Settings & Monitoring Service** | `01-gateway` §7, `02-voice` §6, `03-llm` §8, `04-brain` §3/§6/§7, `05-astrology` §3/§7, `11-orders` §3/§6/§7, `16-media` §4.8/§6 | Live config/toggles/prompts, provider selection/fallback/caps (LLM, Voice, Astrology), media TTLs/storage backend/limits/maintenance switches, alert routing (crisis, abuse, spend, fallback, manual claims, storage capacity/errors), operator resume signal, shadow-trial logs, manual replies, dashboards |
| **Places & Location Service** | `04-brain` §3, §4.4, §6, `05-astrology` §2, §3.1, §6 | City search, spelling variations, disambiguation, verified coordinates & timezones (`Asia/Kolkata` in v1) |
| **Scripture & Knowledge Service** | `04-brain` §3, §6, `05-astrology` §2, §6 (`03-llm` §7 mentions RAG) | Keyword/full-text storage and retrieval of grounded astrology reference passages, Lal Kitab text, and remedies |
| **Follow-ups, Nudges & Recovery Service** | `04-brain` §3, §4.2 #4, §6, `11-orders` §6 | 30-min crisis care check-ins, abandoned onboarding/payment nudges, unanswered-message watchdogs, stuck-job retries |
| **Daily Content & Panchang Service** | `04-brain` §6 (`03-llm` §5 #18), `16-media` §1/§4.1 | Daily/weekly horoscopes, panchang, vrat/festival guides, broadcasts, daily content audio stored via `Media & Storage` |
| **Reports Service** | `02-voice` §1, `04-brain` §6 (`11-orders` §4.1), `16-media` §1/§4.1/§5 | Multi-section downloadable PDF/HTML paid reports and report audio stored via `Media & Storage`, consuming universal credits |

## Glossary and decisions
| Term / decision | Meaning / choice | Source |
| :--- | :--- | :--- |
| **Media ID** | Opaque reference to stored audio/image/report media; raw bytes never cross service interfaces | `02-voice` §1, §3, `04-brain` §4.9, `05-astrology` §3.4, `16-media` §1, §4.2 |
| **Kundli ID** | Permanent opaque reference to a deduplicated Vedic birth chart (user-agnostic; zero extra external API calls on repeat lookups) | `05-astrology` §1, §3.1–§3.4, §4.1 |
| **Temporary Internal Link** | Single active short-lived link (5 min base, +3 min sliding extension) issued by `Media & Storage` strictly for internal service download — never exposed to end users | `16-media` §1, §3.2, §4.3 |
| **SAAR** | Concise bulleted written summary paired with every deep paid reading | `04-brain` §2, §4.7, §4.9 |
| **Universal Credits** | Single wallet currency bought with real money and spent on readings, reports, 2nd+ birth edits, and extra profile unlocks | `11-orders` §1, §2, §4.2 |
| **Release Hold vs. Refund / Reversal** | `Release Hold` = automatic return of held credits on failure/timeout/no-charge; `Refund / Reversal` = Admin-initiated reversal/refund with recorded reason (pending `ISS-007` alignment) | `11-orders` §4.2, §4.7 |
| **Pandit Vishnu Dwivedi Ji** | Core virtual Vedic jyotishi persona (~50–55 yr elder mentor, warm tone, 0.85× speaking pace, `aap` / `main-mera`) | `02-voice` §4.3, `04-brain` §4.9 |
