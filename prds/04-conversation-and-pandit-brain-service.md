# Product Requirements Document (PRD): Conversation & Pandit Brain Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Core Conversation Orchestrator, Pandit Persona, Safety & Crisis Guardrails, Probing, Readings, Multi-Flow & Shadow Trial Support, User State/Profiles/Chat History Persistence, and 30-Min Crisis Check-In (100% Channel-Neutral; WhatsApp in v1)

---

## 1. Overview & Vision

The **Conversation & Pandit Brain Service** is the central brain and orchestrator of the entire application.

Its core mission is to deliver the authentic, warm, trustworthy **Pandit Vishnu Dwivedi Ji** consultation experience cleanly across channels (WhatsApp in v1, extensible to future channels post-v1), while keeping all specialized plumbing (messaging channels, speech processing, AI vendors, chart math/city lookup, payments, and media storage) cleanly separated into their own microservices.

Four guiding principles define this service:
- **100% Channel-Neutral Experience:** The Brain never cares which channel adapter delivered a turn. Every user receives the exact same onboarding, probing, safety care, reading depth, and persona.
- **Orchestrator & v1 User-State Owner:** The Brain decides *what should happen next*—when to transcribe audio, resolve an Indian birthplace (via **Astrology & Kundli Service**), calculate a birth chart, fetch scripture/remedy enrichment (behind a clean **Scripture & Knowledge** API contract fulfilled via **LLM Service** in v1), check credit entitlement, trigger a payment link, generate an AI reply, convert it to voice, or attach a chart image. In v1 (greenfield, no legacy data migration), the Brain directly owns its own database for canonical `user_id` mapping, birth profiles (`Kundli ID` + chart `Media ID` references), preferences, conversation state, lasting memory (~14 facts), and chat history/logs.
- **Sync REST in v1, Async-Ready Architecture:** Internal service calls use **synchronous REST APIs** in v1 with strict internal **Controller / Caller / Worker** separation and explicit correlation IDs (`turn_id`, `part_index`, `hold_id`, `release_reason`, `event_id`) so any hop can migrate to async later without changing core logic.
- **Standalone, Configurable & Extensible:** Runs completely standalone without an Admin service using safe defaults and a pluggable alert sink (logging/webhook) while exposing admin-ready configuration/control APIs, and supports all three conversation flows (**Legacy Structured Flow**, **Conversational v2 Flow**, and **Agent Trial / Shadow Flow**).

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **Multi-Flow & Trial Architecture** | **Included (v1)** | Supports both the **Legacy Structured Flow** and the **Conversational v2 Flow** (selectable via configuration or tester groups), plus an extensible plug-in structure to add and shadow-test future trial flows without affecting live users. |
| **Channel-Neutral Orchestration** | **Included (v1)** | Identical conversation flows, probing, reading depth, and safety rules across WhatsApp (v1) and any future channel adapter. *(Mobile App is excluded from v1.)* |
| **Safety, Crisis & Policy Guardrails** | **Included (v1)** | Highest-priority handling for self-harm, domestic violence, abuse/harassment, inappropriate advances, underage protection, and hard refusals—fully configurable. |
| **Onboarding & Explicit Consent** | **Included (v1)** | Warm welcome, clear disclaimer, and **explicit-yes consent** gating (resends prompt if the user has not explicitly accepted). |
| **Birth-Detail Collection & Multi-Person Profiles** | **Included (v1)** | Conversational collection + configurable structured forms, graceful handling of uncertain/approximate details, city disambiguation, read-back confirmation, 1 free post-confirmation edit (paid thereafter), and credit-gated family/other-person profiles. |
| **Intent, Emotion, Side-Talk & Memory** | **Included (v1)** | Turn-level intent detection, emotional/urgency awareness, off-script side-talk handling without losing the active step, and persistent personal memory. |
| **Pre-Reading Probing (Free & Paid)** | **Included (v1)** | Grounded, jargon-free listening questions before free readings (2–3 max) and optional targeted clarifying question before paid readings (0–1, configurable). |
| **Free & Paid Astrology Readings** | **Included (v1)** | Brief, warm free overview/follow-ups and deep 6–7 minute paid readings (~850–1,000+ words) with concise bulleted written summaries (`SAAR`), strictly grounded in calculated chart facts and free devotional remedies. |
| **Entitlement Checks & Payment Triggering** | **Included (v1)** | Delegates all pricing, free limits, credit balances, and verification to the Orders, Payments & Credits Service; checks entitlement before billable steps and triggers the payment flow whenever payment is needed or requested by the user. |
| **Persona, Tone & Smart Language Switching** | **Included (v1)** | Configurable Pandit Vishnu Dwivedi Ji persona; defaults to Roman Hinglish, supports explicit switches to English or Devanagari Hindi, and auto-detects sustained non-Hinglish input to offer a one-tap switch button that locks for the conversation. |
| **Output Modality, Chart Image & Voice Fallback** | **Included (v1)** | Decides text vs. voice vs. both, attaches reusable Kundli chart images on initial overview and whenever the user asks, and **automatically falls back to text** whenever voice generation fails. |
| **Manual Payment Screenshot Verification** | **Out of Scope** | Removed from this service; all payment collection and verification belongs exclusively to the Orders, Payments & Credits Service. |

---

## 3. Common Service Interface (How the Brain Orchestrates)

### What Enters the Brain
1. **Standardized User Turn (from Messaging Gateway):** Channel user identifier, `turn_id`, channel tag (for routing back only, never altering logic), ordered list of text / voice note `Media ID`s / interactive button or form responses, and timestamps.
2. **Payment Confirmed Signal (from Orders, Payments & Credits):** Notifies the Brain (and **only** the Brain) when a user completes payment so it can check reachability via Messaging Gateway and warmly acknowledge/continue the paid consultation flow.
3. **Voice Result (from Voice & Speech):** Sync REST response in v1 (with Controller / Caller / Worker architecture ready for async `Voice Ready / Voice Failed Signal` post-v1) carrying status code, `Media ID` (or transcript), duration, and correlation ID (`turn_id`, `part_index`).
4. **Operator Resume Signal (Admin-Ready API Hook):** Exposed endpoint ready for post-v1 operations tooling to return a user from human takeover back to automated Pandit ji handling. *(Live human-takeover inbox routing is not active in v1; takeover triggers are logged.)*
5. **Delivery Status / Window Closed Signal (from Messaging Gateway):** Reports `Accepted`, `Delivered`, `Read`, `Failed`, `Uncertain`, or `Window Closed` (correlated by `message_id`) so the Brain commits held credits on `Accepted` of Part 1 (or optimistically on `Uncertain` with an ops alert) or releases them on pre-acceptance `Failed` / `Window Closed`.
6. **Credits Released / Refunded Signal (from Orders, Payments & Credits):** Carries `hold_id`, `release_reason` (`caller_release` / `timeout_auto_release` / `admin_refund`), and `event_id` so the Brain (as the **sole speaker**) checks reachability and sends one warm Pandit ji update without duplicating messages it already sent.

### What the Brain Orchestrates (Outbound Coordination)
- **Messaging Gateway:** Requests typing indicators, calls **`Check Reachability`** before async-triggered replies (`Payment Confirmed`, `Credits Released`, 30-min crisis check-in), sends **`Acknowledge Turn / Voice Processed`** once inbound voice STT completes (or on silent-ack / takeover-logged turns) to clear Gateway's 6-minute stuck-voice timer, and delivers final assembled replies (text, voice note, chart image, interactive buttons, lists, or forms).
- **Voice & Speech:** Requests transcription of incoming voice notes (in **parallel** for multi-voice bursts) and generation of outgoing Pandit ji voice replies (passing `paid` vs. `free` priority and `turn_id`/`part_index`).
- **Astrology & Kundli:** Requests Indian birthplace lookup & disambiguation (`Resolve Indian Birthplace` via its bundled India gazetteer), birth-chart creation (`Get or Create Birth Chart`), fast repeat lookups by saved `Kundli ID` (`Retrieve Chart by Kundli ID`), modular transits & timing windows (`Get Transits & Timing Windows` by `Kundli ID`), and one-time chart image creation/regeneration (`Generate or Retrieve Chart Image` by `Kundli ID`), storing both the returned **`Kundli ID`** and chart **`Media ID`** against the user's birth profile in the Brain's own database. *(Two-chart compatibility matching / Kundli Milan is deferred to future scope.)*
- **Scripture & Knowledge Contract (v1 Backed by LLM Service):** Keeps the clean **Scripture & Knowledge** API contract ready for the dedicated post-v1 service; in v1, fulfills scripture/remedy enrichment via **`LLM Service`** (*Scripture / Remedy Enrichment* task type), falling back gracefully to calculated chart facts alone if unavailable.
- **LLM Service:** Requests all AI text and structured understanding tasks by task type (never naming AI vendors or models).
- **Orders, Payments & Credits:** Checks entitlement before any free (welcome-credit — granted lazily by Orders & Payments on first access) or paid reading, 2nd+ birth-detail edit, or additional profile reading; reserves (holds) credits (**after** optional Paid Probe completes) with mandatory **`idempotency_key`**, refreshes/heartbeats active holds during healthy work, commits on `Accepted` of Part 1 (or optimistically on `Uncertain`), or releases the hold (`Release Hold`) on failure, delivery block, or no-charge safety turn; runs inline family-profile unlock on the first reading + Kundli chart image; triggers clickable payment link / UPI deep link creation (no QR images in v1); forwards `Submit Manual Payment Claim` (user's *"I have paid"* + UTR from a non-interrupting side-flow); and supports a simple conversational balance check (`View History & Balance`).
- **Own Database (v1 User State & Chat History):** Directly persists canonical `user_id` mapping, conversation state, birth profiles (`Kundli ID` + chart `Media ID`), language/modality preferences, lasting memory (~14 facts), and conversation logs.
- **Internal 30-Minute Crisis Check-In Timer:** Schedules and executes the safety-critical 30-minute self-harm care check-in internally (checking `Messaging Gateway` `Check Reachability` first). *(Abandoned-flow nudges, watchdogs, and nightly audits are deferred post-v1.)*
- **Pluggable Alert Sink & Standalone Config:** Reads safe local defaults (with admin-ready API hooks for post-v1) and emits urgent crisis, abuse, angry-user, downstream error alerts, and shadow-trial comparison logs to a pluggable alert/log sink.

---

## 4. Functional Requirements

### 4.1 Pluggable Conversation Flows & Shadow Trials (Complete Flow Specifications)

The Brain supports running **multiple conversation flows** behind one unified orchestration layer—controlled via Admin configuration (globally or per tester group)—and is explicitly designed so new experimental flows can be plugged in and tested safely without changing the core Brain.

#### A. Legacy Structured Flow (Full End-to-End Baseline Flow)
The **Legacy Structured Flow** handles the **entire conversation lifecycle** from first contact through post-overview paid consultations using clear, predictable stages:

1. **Turn Pre-Checks:**
   - **Paid-Question Hold:** When a user has paid credits (confirmed via Orders & Payments), confirmed birth details, and already received their initial free overview, a real question receives a single holding acknowledgement (*voice note + written summary will follow*) and is routed into the deep paid consultation flow rather than answered inline as a short chat.
   - **Payment-Link Resend Shortcut:** Short messages asking for the payment link again immediately trigger a resend via Orders & Payments.
   - **Quick Typo Catch:** Catches obvious 3-digit birth-year typos (e.g., `12/03/199`) and prompts for the full 4-digit year.
2. **Stage 1 — Onboarding & Explicit Consent:**
   - Sends Pandit Vishnu Dwivedi Ji's welcome + terms/disclaimer and holds the user's first message.
   - Proceeds **only on explicit acceptance** (accept button, in-chat terms form, or clear affirmative reply); resends the consent prompt if the user has not explicitly accepted, and respects declines with a configurable cooldown.
3. **Stage 2 — Birth-Detail Collection & Confirmation:**
   - Collects birth details via chat (stitching partial dates across turns) or via a structured form (in-chat or web form, if enabled).
   - Handles unknown exact dates (estimating mid-year + afternoon with a caveat if a birth year is known) and unknown/approximate times (daypart midpoints or afternoon default after 2 asks).
   - Reads back details with **Confirm** and **Fix** options; verifies the birthplace via the **Astrology & Kundli Service** (bundled India gazetteer) and presents city choices if ambiguous.
4. **Stage 3 — Pre-Overview Probing → Free Initial Overview:**
   - If a family member was mentioned while it is still unclear whose chart is being checked, asks *"is this for your relative or yourself?"* first.
   - If name or main worry is still missing, asks gently before probing.
   - Asks chart-grounded, jargon-free probing questions—stopping after **2 probes** (default; configurable up to 3), or **1 probe** if the user already asked a direct question, or immediately if the user sounds impatient.
   - Delivers the **Free Initial Overview** accompanied by the saved **Kundli Chart Image**.
5. **Stage 4 — Post-Overview Paywall & Paid Consultation Flow:**
   - Checks entitlement with Orders & Payments. When unpaid, stays quiet on simple acknowledgements (*"ok / ji / thanks"*), responds empathetically if the user mentions budget constraints or no UPI, and triggers payment offers on real questions with an anti-spam cadence (first hit, new day, or every 3rd message with a minimum gap and max 3 pitches/day).
6. **Stage 5 — Side-Talk & Objections:**
   - First checks fast rule/config-based answers for common side topics (privacy, refunds, bargaining, guarantees, human requests, referrals, *"not now"*, etc.).
   - For general small talk, doubts, or complaints, uses an AI companion reply that answers naturally without losing the user's current step.
7. **Stage 6 — Emotional & Memory Review Pass ("Mind Pass"):**
   - Runs after normal turns (skipped on probes and full readings) to:
     - Detect emotional state and extract lasting facts into long-term memory.
     - Catch missed birth-detail corrections and re-run the turn cleanly to apply them.
     - Alert the team (with a 6-hour cooldown) if the user is angry or needs human help.
     - Refine a plain reply or prepend a brief empathy line when the user feels sad, confused, annoyed, or angry.

---

#### B. Conversational v2 Flow (Fluid Pre-Overview Experience)
The **Conversational v2 Flow** makes **birth-detail collection and pre-overview listening** feel smoother and more conversational. It plugs in specifically **after explicit consent and before the initial free overview is delivered**:

- **Entry Criteria (When It Runs):** Active when enabled globally or for designated tester groups, *only* for consented users who have not yet received their initial free overview (and are not in human takeover, opted out, underage block, self-harm crisis, or manual birth-fix mode). All consent, safety, and post-overview turns continue through the core/Legacy layer.
- **Optional Live Context Summary ("Sheet"):** When enabled, maintains a lightweight live summary of *whose chart is in focus, whether the user is correcting something, and their current mood/urgency*—immediately spotting hurry, irritation, or a switch between self and a family member.
- **Natural Birth-Detail Collection:**
  - Extracts date, time, place, and relationship naturally while verifying every extracted date and place actually appeared in the user's own words (preventing AI guesswork).
  - Remembers a standalone year *or* day+month across turns until the missing piece arrives, resolves AM/PM from nearby daypart words, and supports quick AM/PM flip corrections.
  - Asks for all 3 fields once, then asks missing fields one by one—**at most 2 asks per field** (rotating non-repeating phrasings)—before gracefully applying estimates (afternoon for unknown time, mid-month/mid-year for unknown date, or previously mentioned home town for unknown birthplace).
  - If an estimate was applied, announces it clearly and moves **straight into listening** without an extra read-back step; otherwise reads back with a confirm button.
- **Fluid Listening & Probing:**
  - Supports **live mid-listening corrections** without restarting (e.g., if the user says *"actually this is for myself"* or *"change time to 2:36 pm"* mid-probing, it updates smoothly and keeps listening).
  - Exits listening and delivers the **Free Initial Overview** as soon as **any** of these stop conditions are met:
    1. The user shared their worry and answered **2 probes** (or **1 probe** with a detailed ~40+ word answer)
    2. The user sounds **hurried or irritated**
    3. Listening reaches **3–4 total exchanges**
    4. No fresh, non-duplicate chart question remains
  - If city disambiguation is needed, lets the user pick by number or city name (up to 2 attempts / 1 retry before selecting the top match) and proceeds directly to the Free Initial Overview.
- **Automatic Safety Fallback:** If anything unexpected fails in Conversational v2, the turn automatically falls back to the **Legacy Structured Flow** so the user never hits a dead end.

---

#### C. Agent Trial / Shadow Flow & Future Experimental Blueprint
This flow provides an **AI-guided trial architecture** and serves as the standard plug-in pattern for adding future experimental flows (such as v3 or new agent strategies) safely:

- **What It Decides:** Reads the user's profile and recent conversation, identifies who is speaking, their language, mood, problem, and goal, selects 0–5 structured actions (*save/fix birth details, trigger free reading, show paid options, trigger payment flow, remember facts, alert team, switch script*), and drafts a concise Pandit ji reply (1–4 short sentences, under 70 words, at most 1 question).
- **Built-In Quality Guardrails:** Automatically flags or rejects any draft reply that apologizes excessively, invents astrology facts, quotes an unlisted price, inserts a raw link, uses fear or guarantees, claims to be AI, repeats recent bot phrasing, or invents numbers.
- **Three Rollout Modes (Configurable):**
  1. **Shadow Mode (Default for New Trials):** Runs silently in the background on real conversations without messaging the user. Logs **"What the live bot sent"** side-by-side with **"What the trial flow would have sent"** (along with reasoning, chosen actions, quality flags, cost, and speed) for team review.
  2. **Live Mode:** Replaces the Emotional/Memory Review Pass on plain conversational turns—refining plain replies and executing safe actions (remember facts, alert team, save/fix birth details, trigger payment flow) while leaving structured probes and full readings untouched.
  3. **Lead Mode:** Adds loop-breaking authority—detects when the rule engine is repeating itself or stuck, breaks out with its own natural reply, resolves city picks, or advances directly to the free reading when enough context is gathered.
- **Safe Fallback:** If a Live or Lead trial fails or times out, the Brain automatically falls back to the standard Emotional/Memory Review Pass so the user experience is never disrupted.

---

### 4.2 Immediate Priority Gates (Evaluated Before Any Normal Flow)
Every incoming user turn passes through these gates in strict order before onboarding or astrology logic runs:

1. **Human Takeover Gate (Admin-Ready in v1):**
   - Because no live Admin service exists in v1, live human-inbox routing is **not active in v1**:
     - **Polite human requests** (e.g., *"human"*, *"pandit ji se baat"*, *"insaan se baat"*) emit an operational alert and reply politely that live human support is not active yet, **without** blocking future automated turns (and still calling `Acknowledge Turn / Voice Processed` on voice notes).
     - **Only 2nd-strike abuse** pauses automation in v1 (resumable via the admin-ready `Operator Resume Signal` API).
2. **Opt-Out & Auto-Resume Gate:**
   - If the user asks to stop messaging, the Brain marks them opted out and sends a respectful closing line.
   - If an opted-out user writes again later with a normal message, the Brain automatically welcomes them back and resumes.
3. **Reply-Mode Preference Command:**
   - Users can switch their preferred delivery mode anytime (*text only*, *voice only*, or *both*). The Brain updates their preference and confirms immediately.
4. **Safety, Crisis & Policy Guardrails (Highest Priority — Bypasses Consent & Never Charges):**
   - **Self-Harm / Suicide:** Detects direct and obfuscated expressions of self-harm. Immediately bypasses consent, turn-serialization queues, and normal flow, never charges credits, never shows payment prompts, sends a compassionate human-care response encouraging reaching out to family/friends and **Tele-MANAS (`14416`)**, raises an **urgent** alert to the pluggable alert sink, and schedules an internal **30-minute care check-in** inside `04-brain` (which checks `Messaging Gateway` `Check Reachability` before sending).
   - **Domestic Violence / Physical Abuse:** Immediately sets astrology aside, offers compassionate support with **Emergency (`112`)** and **Women's Helpline (`181`)**, and alerts the owner.
   - **Customer Abuse / Harassment:** 1st offense triggers a firm, dignified boundary and an owner alert. A 2nd offense within 24 hours automatically triggers **human handover** and stops automation.
   - **Sexual / Inappropriate Advances:** Sends a firm boundary reply and raises an owner alert.
   - **Hard Refusals (No Credit Charged):** Politely and firmly refuses:
     - Death or lifespan predictions
     - Pre-natal sex determination (explicitly noted as illegal and outside astrology)
     - Black magic, *vashikaran*, or harm to others (also raises an owner alert)
     - Gambling, lottery, betting, fantasy sports, stock tips, or crypto investment advice
     - Medical diagnosis or advising anyone to stop doctor-prescribed treatment (explicitly states medical care comes first)
     - Fear-mongering, doom predictions, guaranteed divorce/illness/accident claims, or requesting passwords, OTPs, or bank/ID details.
   - **Configurability:** All crisis helplines, refusal messages, abuse thresholds, and detection keywords/rules must be configurable by operations.

---

### 4.3 Onboarding, Explicit Consent & Eligibility
- **Welcome & Disclaimer:** First-time users receive Pandit Vishnu Dwivedi Ji's warm welcome introducing the virtual consultation, explaining what details are needed, and stating the core terms (*guidance, not guaranteed outcomes; 18+ age requirement; link to terms/privacy*).
- **Explicit Consent Only:**
  - The user's initial message is held safely until they **explicitly accept** the terms (via an accept button, an in-chat terms form, or an explicit affirmative text/voice reply such as *"yes"*, *"haan"*, *"sahmat"*, *"ok"*).
  - **No implicit continuation:** If the user ignores the terms and sends another message without explicitly accepting, the Brain politely resends the consent prompt and waits for an explicit yes before proceeding.
  - If the user explicitly declines, the Brain respects their choice and pauses onboarding (with a configurable cooldown before reminding if they return).
- **Age Eligibility & Minor Protection:**
  - If a user enters their own birth date indicating age **under 18**, the Brain blocks self-service and politely asks them to have a parent or elder reach out instead.
  - If a birth date indicates age **under 10** and no relationship was specified, the Brain assumes a parent is asking for their child.
  - Whenever a parent asks about a child **under 12**, all adult topics (marriage, career, job, money, adult decisions) are strictly excluded from probing and readings.

---

### 4.4 Birth-Detail Collection, Validation, Confirmation, Edits & Family Profiles
- **Collection Modes (Brain-Decided):**
  - Supports both **conversational collection** (natural back-and-forth) and **structured birth forms** (in-chat form or web form).
  - The Brain decides when to offer a structured form based on configuration and conversation state, and handles form submissions seamlessly.
- **Fields Collected:** Whose chart (*self* or family relation), name, date of birth, time of birth (with exact / approximate / unknown status), birthplace, and optional gender.
- **Graceful Handling of Uncertain & Incomplete Details (All 5 Rules Required):**
  1. **Partial Dates Across Turns:** Remembers day+month or year shared in earlier turns and combines them once the missing piece arrives.
  2. **Approximate Dayparts:** Converts approximate time-of-day answers (*morning / afternoon / evening / night*) into standard midpoint times marked as approximate.
  3. **Unknown Birth Time:** If birth time is unknown (or after repeated asks), defaults to afternoon (*approximate*) and clearly tells the user that timing-sensitive details may shift slightly.
  4. **Unknown Exact Date:** If only the birth year (or month + year) is known after asking twice, estimates mid-year (or mid-month) with an accuracy caveat.
  5. **Ambiguous Birthplace Disambiguation (India Scope in v1):** Calls the **Astrology & Kundli Service** (`Resolve Indian Birthplace`, using its bundled Indian cities/districts gazetteer — zero external API calls) to validate cities (`Asia/Kolkata` in v1), rejects state-only or unresolvable inputs, and when multiple cities match, asks the user to pick (up to 2 attempts before selecting the top match). If a birthplace falls outside v1 India bounds, Pandit ji politely explains the current India-only limitation or asks to confirm the nearest Indian city. If `Astrology & Kundli Service` returns `boundaryCaution: true` for a sign-cusp or stationary planet, the Brain logs it internally for future refinement **without notifying the user** and proceeds straight to the answer.
- **Read-Back & Confirmation:**
  - Once complete, the Brain reads back the birth details clearly (highlighting midnight ambiguities like `12:xx AM`) and asks for confirmation via button or plain *"yes"*.
  - If the user keeps chatting without tapping confirm, the Brain auto-confirms after **2 read-backs**.
- **Post-Confirmation Birth-Detail Edits (Anti-Abuse Credit Rule):**
  - Before confirmation, users may freely correct any detail.
  - The configurable free post-confirmation edit allowance (default `1`) is **owned exclusively by the Orders, Payments & Credits Service**; the Brain checks entitlement with Orders & Payments on every post-confirmation edit (which grants free edits up to the allowance, and charges/prompts for payment once exceeded) before applying the change, obtaining a new **`Kundli ID`** and fresh chart image **`Media ID`** from Astrology & Kundli, and updating both on the profile.
- **Multi-Person & Family Profiles (Credit-Gated):**
  - Users can store and switch between their own chart and charts for family members or others (*daughter, son, spouse, parents, siblings, child, partner*) for individual chart readings. *(Two-chart compatibility matching / Kundli Milan is deferred to future scope.)*
  - If a user asks a question about another person whose birth details are not yet on file, the Brain collects that person's details first without blocking or charging.
  - **Anti-Exploitation Rule (No Extra Turn Delay):** When delivering the first reading + Kundli chart image for an additional profile, the Brain checks entitlement and deducts the one-time profile unlock + reading credit inline in the same flow (no extra back-and-forth prompt unless credits are insufficient, in which case the payment flow is triggered). Every subsequent reading on that profile consumes normal question credits from the user's universal wallet.

---

### 4.5 Intent, Emotion, Side-Talk & Conversation Memory
- **Intent Classification:** Understands both conversational intent (*astrology question, birth details, probe answer, pricing/payment inquiry, greeting, thanks, refusal, complaint, small talk*) and astrology topic (*marriage timing, marriage delay, love vs. arranged, Manglik, Sade Sati, spouse, career, money, health, children, nature, gemstone, general*).
- **Emotional & Urgency Awareness:** Detects the user's emotional state (*calm, worried, sad, confused, hurried, annoyed, angry, grateful*):
  - Adds warm, grounded empathy when the user is worried, sad, or confused.
  - Detects hurry or irritation and **immediately skips extra probing** to deliver the answer without testing the user's patience.
  - Raises a team alert (with cooldown) if the user is angry or explicitly needs human attention.
- **Side-Talk & Objections:** Recognizes and answers side questions naturally without forgetting where the user was in onboarding or probing—covering *"are you AI?"*, privacy concerns, phone call/in-person meeting requests, gemstone questions, bargaining, refund inquiries, trust doubts, referral welcomes (*"a friend sent me"*), and language requests.
- **Persistent Conversation Memory & Context Compaction:**
  - Maintains a sliding window of recent messages for immediate context and proactively **compacts older conversation history once context reaches 60% of the active model's context window**, weighting recent messages higher so the natural essence of the conversation is preserved.
  - Maintains a compact long-term memory per user (up to ~14 key life facts, core worry, and mood) in the Brain's database so Pandit ji remembers their story across sessions and never re-asks what they already shared. *(PII Baseline — Pending Legal Review: user profiles, memory, and chat history are stored in the Brain's DB with manual DB/API deletion supported in v1; self-service deletion is deferred to v2.)*
- **Per-User Turn Serialization (Concurrency Guard):**
  - Processes one active turn per user at a time: if a second user turn arrives while Turn 1 is still executing, Turn 2 is **queued** until Turn 1 finishes (sending a single rate-limited *"Pandit ji is preparing your answer"* notice if Turn 1 is a paid reading). **Safety / Crisis / Self-Harm turns immediately bypass the queue.**

---

### 4.6 Probing & Listening Flows (Pre-Reading)
- **Before Free Overview:**
  - After birth confirmation, Pandit ji listens to the user's main worry and asks **up to 2–3 short, warm, spoken-style clarifying questions** grounded in their calculated chart.
  - No astrology jargon (no house numbers, dasha names, or technical terms) during probing.
  - From the 2nd question onward, includes one gentle, authentic observation about a strength in their chart.
  - Stops probing early as soon as the user has shared enough context, or immediately if the user sounds hurried or irritated.
- **Before Paid Reading (Configurable):**
  - After payment is confirmed and the user states their question, the Brain optionally asks **1 targeted clarifying question** (short, jargon-free, with a brief warm thank-you for their dakshina).
  - Skips the probe if the user already provided rich context, seems impatient, or if paid probing is turned off in configuration.
  - Waits for the user's reply up to a configurable timeout (default: **120 seconds**); if they do not reply in time, proceeds automatically using what they already shared.
  - **Hold-Start & Heartbeat Rule:** The credit hold is reserved **after** the optional Paid Probe completes (so user reply wait never consumes hold time). While healthy LLM/TTS processing is actively progressing, the Brain refreshes/heartbeats the active hold with Orders & Payments (so slow healthy runs are never falsely cancelled, while configurable retry/loop guards prevent infinite loops and the 10-minute auto-release catches crashed/orphaned jobs). Before dispatching the final reading, the Brain verifies the hold is still active.

---

### 4.7 Free vs. Paid Astrology Readings, Grounding & Special Overrides
- **Free Initial Overview (and Free Follow-ups, if entitled by Orders & Payments):**
  - Concise, warm, and structured across 2–3 short messages: (1) direct answer first, (2) 1–2 plain-language chart reasons + 1 practical real-life action, (3) at most 1 simple free remedy + a warm closing blessing or gentle curiosity hook hinting at deeper chart insights (never pushy).
- **Paid Reading (Deep Consultation — Identical Across All Channels):**
  - Triggered after payment confirmation + brief question-settling window (default: **90 seconds**; if the user stays silent after paying, uses their pre-payment question automatically). Before starting any async-triggered reply (`Payment Confirmed`, `Credits Released / Refunded`, or 30-min crisis check-in), the Brain calls `Messaging Gateway` **`Check Reachability`** — if `Window Closed` or the user is Opted Out, the Brain does **not** hold credits or run LLM/TTS and drops the notice silently so the user's next inbound message naturally sees their updated credit balance.
  - Produces a rich **6–7 minute spoken consultation (~850–1,000+ words)** structured across 8 parts:
    1. Echoes the user's worry in their own words
    2. Explains the relevant planetary/house influences in plain everyday Hindi/language
    3. Connects why things have felt this way to their shared history
    4. Highlights one genuine strength in their chart
    5. Shares grounded approximate time windows
    6. Gives 2–3 practical real-life steps
    7. Recommends 2–3 specific, simple, free devotional remedies (with clear what, when, how often, and why)
    8. Closes with a warm blessing and invitation to ask anything else
  - Always paired with a concise **bulleted written summary (`SAAR`)** highlighting key timings, one caution, and each remedy for easy reference.
- **Strict Grounding & Remedy Rules:**
  - Every timeline must come strictly from calculated chart periods (stated as approximate month/year ranges—never exact single dates or guaranteed outcomes).
  - Never invents unsupported named yogas or blames the user, spouse, or in-laws.
  - Remedies are strictly optional, simple, free devotional practices (e.g., *daan, mantra, diya, jal, seva*)—never paid pujas, gemstones to buy, fear tactics, or miracle promises.
- **Special Content Overrides:**
  - **Grief / Bereavement:** Shifts to a gentle, comforting, respectful tone appropriate for loss.
  - **Body / Weight Concerns:** Stays focused on health/habits and avoids unrelated job/career talk.
  - **Children Under 12:** Strips all marriage, career, job, and adult financial topics.

---

### 4.8 Entitlement Checks, Payment Triggers & Paywall Conversation Flow
- **Zero Payment/Pricing Logic Inside the Brain:** The Brain does **not** store prices, credit balances, free-question quotas, or verify payments.
- **Check-Before-Proceed Rule (Uniform Hold Flow & Idempotency):** Before starting any reading (welcome-credit free overview, free follow-up, or paid reading — reserving the hold **after** the optional Paid Probe completes), any post-confirmation birth-detail edit, or any additional-profile reading, the Brain uses the same **`Check Entitlement → Reserve Hold → Commit / Release Hold`** lifecycle with the **Orders, Payments & Credits Service**, passing a mandatory **`idempotency_key`** (`turn_id` / `request_id`) on every credit mutation. Users can also ask for their current credit balance in chat (handled via `View History & Balance`).
- **Triggering the Payment Flow (Links Only in v1):**
  - Whenever Orders & Payments reports that **payment is required**, OR whenever the user **explicitly asks to pay / asks for plans or a payment link**, the Brain triggers the payment flow in Orders, Payments & Credits Service to fetch structured offer and clickable **payment link / UPI deep link** data *(QR image delivery is excluded from v1)* and renders it warmly in Pandit ji's tone and locked language.
  - **Manual UPI Claim Side-Flow:** When Orders & Payments uses manual UPI mode, the Brain runs a lightweight, non-interrupting side-flow to ask for and collect the user's **UTR** (and forward *"I have paid"* + UTR via `Submit Manual Payment Claim` to Orders & Payments, which creates the verification incident). Inbound payment screenshots remain out of scope.
  - **Anti-Spam Paywall Cadence:** When a user has no credits left, the Brain stays quiet on simple acknowledgements (*"ok"*, *"ji"*, *"thanks"*) and pitches paid options only on real questions—respecting a configurable daily cap (default: `3/day`) and minimum gap (default: **6 hours**) while always honoring explicit *"send payment link"* requests immediately.
- **Credit Commit, Multi-Part Rules, `Uncertain` Handling & Sole Speaker Rule:**
  - **Commit on Part 1 `Accepted` (or Optimistic `Uncertain`):** Once Messaging Gateway reports **Part 1** of the consultation as **`Accepted`** (or optimistically on **`Uncertain`**, logging/alerting Ops rather than waiting for WhatsApp `Delivered` webhooks), the Brain notifies Orders & Payments to **commit** the held credit, treating remaining parts as best-effort with retry or text fallback. *(Optional clean enhancement: if the user asks to repeat the last reading they missed, resend the cached reading without new LLM/TTS calls or extra credit deduction.)*
  - If a critical pre-send failure, pre-acceptance delivery failure (`Failed` / `Window Closed`), or no-charge safety turn prevents delivering Part 1, the Brain notifies Orders & Payments to **release the held credit (`Release Hold`)** — reserving *Refund / Reversal* for Admin-initiated actions. On rare post-`Accepted` async `Failed` webhooks, log/alert Ops.
  - The Brain is the **sole speaker** to the user: when Orders & Payments emits a `Credits Released / Refunded Signal` (carrying `hold_id`, `release_reason`, `event_id`), the Brain checks `Check Reachability` (dropping silently if `Window Closed` or Opted Out) and sends one warm Pandit ji notice (skipping duplicates if it already notified the user in-turn).

---

### 4.9 Persona, Tone, Language Switching, Output Modality & Chart Image
- **Persona & Tone (All Configurable):**
  - **Pandit Vishnu Dwivedi Ji:** ~50–55-year-old small-town elder Vedic jyotishi speaking with calm, quiet authority—never salesy, never pleading, never claiming to be human (identifies as *Pandit ji's virtual form* if asked), never breaking into generic AI phrasing.
  - **Addressing & Style:** Always uses respectful `aap` and `<Name> ji` (sparingly); first person is `main/mera` (never `hum`); avoids Urdu/Persian, English, and bookish Sanskritized words in Hindi/Hinglish; writes in plain conversational prose (no markdown/bullets except the paid `SAAR`) with natural pauses for speech.
- **Smart Language Policy:**
  - **Default:** Roman **Hinglish**.
  - **Explicit Request:** If the user explicitly asks to switch to **English** or **Devanagari Hindi**, the Brain switches immediately and locks that language for the conversation.
  - **Auto-Detect & Button Confirmation:** From the beginning of the conversation, if the user consistently writes in Hinglish, continue in Hinglish. If the user consistently replies in **English** or **Devanagari Hindi**, the Brain sends a **quick button prompt** asking if they would like to switch to that language; once selected, it locks that language for the entire conversation (until explicitly changed again).
- **Output Modality & Reply Assembly:**
  - **Text Only:** Operational prompts, consent/confirmation buttons, forms, safety/crisis replies, paywall offers, `SAAR` summaries, English replies (supported by Voice & Speech v1, disabled by default in Brain configuration), and users who selected `text` mode.
  - **Voice (or Voice + Text):** Probing questions and astrology readings when voice is enabled and the user is in `voice` or `both` mode.
  - **Long-Voice Script Splitting (Self-Contained Segments):** The Brain exclusively owns multi-part grouping and splitting. For long paid readings exceeding Voice & Speech's **4,000-character** standard limit, the Brain splits the script into **self-contained, conclusive segments** at natural sentence/paragraph boundaries before calling Voice & Speech, so that even if a later part falls back to text, each part reads naturally and never sounds abrupt.
  - **Paid Readings:** Always assembled as the spoken voice reading + the written `SAAR` summary.
  - **Automatic Voice Failure Fallback:** If Voice & Speech fails to generate audio for any reply (including when `Script Rewrite` fails after `LLM Service` exhausts all backups, or when `Budget Exceeded` / voice-fallback timeout default **180 seconds** is hit), the Brain **automatically falls back to text mode** and delivers the answer cleanly as text so the user is never left waiting without a response.
  - **Long-Message Splitting:** Splits long text into natural, readable chunks without cutting mid-sentence.
- **Kundli Chart Image (One-Time Creation, Reusable Anytime):**
  - Sent alongside the initial free overview, **and** whenever the user explicitly asks to see their Kundli chart image at any point in the conversation.
  - The Brain never generates or stores chart files itself; it stores both the **`Kundli ID`** and the chart **`Media ID`** linked to each birth profile directly in its own database. Whenever a user's chart data is already present, the Brain calls Astrology & Kundli using the saved **`Kundli ID`** (for repeat chart lookups, transits/timing windows, or chart image retrieval). It asks Astrology & Kundli to generate the image **once** per `Kundli ID` (saved in **Media & Storage**, which defaults chart images to no expiry), remembers **only the returned `Media ID`**, and reuses that `Media ID` on future requests—where **Messaging Gateway** fetches a fresh temporary internal link from Media & Storage, downloads into local memory, delivers it, and discards it. A new `Kundli ID` and image are requested only if the user's birth details change (or if a saved `Media ID` is ever reported as expired/deleted, in which case the Brain calls Astrology & Kundli with the saved `Kundli ID` + `force regenerate` once and updates the saved `Media ID`).

---

## 5. End-to-End User Journey Overview

```mermaid
flowchart TD
    IN["User Turn arrives from Messaging Gateway"] --> STT{"Contains Voice Note?"}
    STT -- Yes --> TRANS["Transcribe via Voice & Speech"]
    STT -- No --> GATES
    TRANS --> GATES["Priority Gates: Human Takeover / Opt-Out / Reply Mode / Crisis & Safety"]

    GATES -- Crisis / Handover / Stop --> SAFE["Immediate Safe Reply + Ops Alert (No Credit Charged)"]
    GATES -- Normal --> CONSENT{"Explicit Consent Given?"}

    CONSENT -- No --> TERMS["Send Welcome / Resend Consent Prompt"]
    CONSENT -- Yes --> BIRTH{"Confirmed Birth Details on File?"}

    BIRTH -- No --> COLLECT["Collect via Chat or Form -> Resolve City -> Read-Back Confirm"]
    BIRTH -- Yes --> INTENT["Understand Intent, Emotion, Language & Side-Talk"]

    INTENT -- Wants Chart Image --> CHART["Fetch Saved Chart Media ID & Send"]
    INTENT -- Side-Talk / Ack --> SIDE["Answer Side-Talk or Stay Quiet on Simple Ack"]
    INTENT -- Wants to Pay --> PAYTRIG["Trigger Payment Flow via Orders & Payments"]
    INTENT -- Astrology Question / 2nd+ Edit / Other Profile --> CHECK["Check Entitlement with Orders & Payments"]

    CHECK -- Not Entitled --> PAYWALL["Trigger Payment Flow & Present Offer (Anti-Spam Cadence)"]
    CHECK -- Free / Welcome Credit Eligible --> FREE["Hold Credit -> Probing (if first overview) -> Chart + Scripture + AI -> Free Reading (+ Chart Image)"]
    CHECK -- Paid Credit Eligible --> PAID["Optional 1 Paid Probe -> Hold Credit (with Heartbeat) -> Chart + Scripture + AI -> Deep Paid Reading + SAAR"]

    FREE --> MODALITY{"Voice Needed?"}
    PAID --> MODALITY

    MODALITY -- No / English / Text Mode --> SEND["Deliver Text Bundle via Messaging Gateway -> Commit on Part 1 Accepted/Uncertain (else Release Hold)"]
    MODALITY -- Yes --> TTS["Request Audio from Voice & Speech (self-contained parts <=4,000 chars)"]
    TTS -- Success --> SENDV["Deliver Voice (+ Text/SAAR) via Messaging Gateway -> Commit on Part 1 Accepted/Uncertain (else Release Hold)"]
    TTS -- Failed --> FALLBACK["Auto Fallback to Text Mode -> Deliver via Messaging Gateway -> Commit on Part 1 Accepted/Uncertain (else Release Hold)"]
```

---

## 6. Explicitly Out of Scope (v1) & Service Boundaries

| Responsibility | Owned By (Not This Service) |
| :--- | :--- |
| Blocklist, allowlist, pause mode, 3,000-char cap, burst combining, duplicate filtering, 24h window, channel formatting | **Messaging Gateway Service** |
| Audio transcription, Hindi/Hinglish speech cleanup, voice synthesis | **Voice & Speech Service** |
| AI provider selection, backups, API keys, spend budgets, caching | **LLM Service** |
| Planetary math, dasha/transit calculation, bundled India city gazetteer, chart image rendering *(and future compatibility math)* | **Astrology & Kundli Service** |
| Pricing, product catalog, free quotas, credit balances, payment links, payment verification, refunds | **Orders, Payments & Credits Service** |
| Storing media files, temporary internal links, TTL cleanup | **Media & Storage Service** |
| Dedicated scripture/knowledge base *(v1 uses Brain's Scripture API contract backed by LLM Service)* | *Post-v1 — First Service After v1* |
| Abandoned-onboarding/payment nudges, unanswered-message watchdogs, nightly chat audits | *Post-v1 — Deferred* |
| Daily horoscopes (rashifal), panchang, vrat stories, broadcasts | *Post-v1 — Deferred* |
| Multi-section downloadable reports (PDF/HTML) | *Post-v1 — Deferred* |
| Mobile App channel & user login/authentication | *Post-v1 — Deferred* |
| Admin dashboard UI, live human takeover inbox, cost dashboards | *Post-v1 — Deferred (v1 runs standalone with admin-ready APIs)* |

---

## 7. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the Brain runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **Flow Selection & Trials:** Active default flow (*Legacy* vs. *Conversational v2* vs. future flows), tester-group overrides, and shadow-mode trial toggles.
- **Persona & Tone:** Custom persona guidance, addressing rules, forbidden/replacement vocabulary lists, and welcome/closing templates.
- **Safety & Crisis Rules:** Crisis helpline numbers (`14416`, `112`, `181`), crisis/refusal message wording, abuse-to-handover strike count and cooldown window (`24h`), underage cutoff age (`18`), and child-safe cutoff age (`12`).
- **Onboarding & Birth Collection:** Structured form toggle (on/off), consent reminder cooldown (default: **24 hours**), max city disambiguation asks (`2` attempts / `1` retry), and auto-confirm read-back count (`2`). *(Free post-confirmation edit allowance is owned exclusively by Orders, Payments & Credits Service.)*
- **Probing, Readings & Compaction:** Max free probes (`2`, configurable up to `3`), paid probe toggle (on/off) and reply wait timeout (default: **120 seconds**), post-payment question-settling wait window (default: **90 seconds**), paid reading target length (~850–1,000+ words), context-compaction threshold (default: **60%** of model context), and special-topic overrides.
- **Language & Modality:** Default language (`Hinglish`), auto-detect switch threshold (default: **2 consecutive messages**), default reply mode for new users (default: **`voice`**), and voice-fallback timeout (default: **180 seconds**).
- **Paywall Cadence:** Daily cap on unsolicited paywall pitches (default: **3/day**) and minimum gap between pitches (default: **6 hours**).

---

## 8. Edge Cases & Downstream Failure Fallbacks

| Scenario | Expected User Experience |
| :--- | :--- |
| **Voice note unclear or transcription fails** | Pandit ji politely asks the user to speak clearly again or type their message (and sends `Acknowledge Turn / Voice Processed` to Gateway). |
| **Voice & Speech returns `Invalid Input / Limit Exceeded`, `Budget Exceeded`, or `Service Disabled`** | On limit exceeded, politely ask the user to send a shorter voice note (<3 min / 6 MB); on budget/disabled, fall back to text for TTS or ask the user to type for STT and emit an operational alert. |
| **LLM Service returns `Invalid Input / Limit Exceeded`, `Refused / Blocked by Provider`, `Formatting Error`, `Budget Exceeded`, or `Service Disabled`** | On `Invalid Input / Limit Exceeded`, compact/trim older chat history and retry once (if still failing, release hold & apologize); on provider refusal, send a safe Pandit ji alternative; on formatting error, retry/fallback cleanly; on budget/disabled, release held credits (`Release Hold`), send a warm pause notice, and emit an operational alert. |
| **Orders, Payments & Credits returns `Hold Already Active`, `Hold Expired / Not Found`, `Duplicate Claim / UTR`, `Payment Provider Unavailable`, `Invalid Input`, or `Service Disabled`** | On `Hold Already Active`, queue/wait politely; on `Hold Expired / Not Found`, abort sending and apologize warmly; on `Duplicate Claim / UTR`, inform the user their claim is already recorded (or under review); on `Invalid Input`, fix caller input or ask the user to re-enter a valid UTR; on `Payment Provider Unavailable` / `Service Disabled`, ask the user to try paying again shortly and emit an operational alert. |
| **Messaging Gateway returns `Window Closed`, `Failed`, or `Uncertain`** | Release held credits (`Release Hold`) on pre-acceptance `Window Closed` or `Failed`; on `Uncertain`, commit optimistically without blindly resending and emit an operational alert. For async-triggered events arriving after `Window Closed` / Opt-Out, drop silently after `Check Reachability`. |
| **Birthplace cannot be resolved** | Pandit ji politely asks for the nearest major Indian town or district name. |
| **Astrology & Kundli returns `Needs Location / Boundary Review` or `Invalid Input`** | Never fabricates uncertain placements or consumes credits; Pandit ji politely asks the user to confirm their exact Indian city/birth details. *(Sign-cusp `boundaryCaution: true` returns `Success` and is logged internally without informing the user.)* |
| **Astrology & Kundli returns `Not Found`** | Silently re-submits the profile's saved birth details via *Get or Create Birth Chart* to obtain a valid `Kundli ID` and updates the profile. |
| **Astrology & Kundli returns `Partial Result` or `Image Storage Failed`** | Proceeds smoothly with the core chart reading (never fails the reading or releases credits); retries chart image generation later if needed and emits an operational alert on storage failures. |
| **Astrology & Kundli returns `Quota / Budget Exceeded`, `Service Disabled`, or `All Providers Failed`** | Never fabricates planetary facts; releases any held credit (`Release Hold`), sends a warm Pandit ji pause/try-again message, and emits an operational alert. |
| **Scripture reference lookup is empty or unavailable** | Proceeds smoothly using the calculated chart facts alone (never blocks a reading). |
| **AI generation fails (after LLM Service exhausts backups)** | Releases any held credit (`Release Hold`), sends a warm *"please try again in a little while"* reply, and emits an operational alert. |
| **Voice generation fails** | Automatically falls back to **text mode** (with self-contained segments if mid-multi-part) so the user receives their full answer without being left hanging. |
| **User stays silent after paying** | After the **90-second** wait window, checks reachability and uses their pre-payment question automatically so their paid consultation still gets delivered. |
| **User sends a 2nd message while a reading is in progress** | Queues Turn 2 until Turn 1 finishes (sending one rate-limited *"Pandit ji is preparing your answer"* notice on paid readings); **Crisis / Self-Harm bypasses the queue immediately**. |
| **User asks about another person without their birth details** | Pauses and asks for that person's birth details before using the consultation credit. |
| **User is hurried or irritated during probing** | Immediately stops probing and delivers the reading without asking further questions. |
| **User sends simple *"ok / ji / thanks"* after free overview** | Stays respectfully quiet instead of spamming a payment pitch (and sends `Acknowledge Turn / Voice Processed` if the turn was a voice note). |
| **User asks to see their Kundli chart again later** | Reuses the saved chart `Media ID` linked to their profile so Messaging Gateway fetches a fresh temporary link from Media & Storage and delivers it without regenerating (regenerating via the saved `Kundli ID` + `force regenerate` only if the saved `Media ID` was expired/deleted, or issuing a new `Kundli ID` + image if birth details changed). |
| **User keeps writing in English or Devanagari from the start** | Prompts with a quick button after **2 consecutive messages** to switch language; once selected, locks that language for the rest of the conversation. |

---

## 9. Acceptance Criteria (Definition of Done for v1)

1. **Channel Neutrality (Deterministic Verification):** Given identical normalized user turns from WhatsApp or a test channel adapter, the Brain produces identical deterministic state transitions, safety/crisis gate decisions, credit entitlement/hold actions, and LLM task-type prompt inputs without any channel-specific branching.
2. **Multi-Flow & Extensibility:** Operations can switch between the Legacy flow and Conversational v2 flow (globally or per tester), and can enable a shadow trial flow that logs outputs without impacting live users.
3. **Strict Explicit Consent:** No user proceeds to birth collection or readings until they explicitly accept terms; non-accepting messages receive a polite consent resend.
4. **Safety First:** Self-harm (including internal 30-min check-in via `Check Reachability`), domestic violence, abuse (2nd strike → logged handover), sexual advances, underage `<18` self-use, `<12` child-safe filtering, and all hard refusals behave accurately, bypass paywalls/queues, never deduct credits, and emit operational alerts where required.
5. **Credit & Payment Separation:** The Brain never computes prices or verifies payments; every billable action (readings, 2nd+ birth edit, other-person profiles) checks entitlement with Orders & Payments, passes `idempotency_key`, reserves holds after Paid Probe with active heartbeats, commits on Part 1 `Accepted` (or optimistic `Uncertain`), and releases held credits (`Release Hold`) on pre-send failure.
6. **Smart Language Switching:** Defaults to Hinglish, switches immediately on explicit request, and offers a one-tap switch button after **2 consecutive** English or Devanagari messages—locking the chosen language once confirmed.
7. **Reusable Chart Image & Local State:** Chart image is generated once per `Kundli ID` (outside this service), linked to the user profile alongside the `Kundli ID` in the Brain's own database, sent on the initial overview, and resent instantly whenever the user asks.
8. **Graceful Voice, Context & Service Fallbacks:** Voice generation failure cleanly delivers self-contained text replies; chat context compacts at **60%** weighting recent turns; chart, billing, or AI failures release held credits (`Release Hold`) and inform the user warmly without silence or raw errors.
9. **Standalone Configurability:** Persona notes, vocabulary rules, crisis/refusal templates, probing limits, forms, defaults, and flow toggles work out of the box with safe defaults and expose admin-ready APIs without code changes.
