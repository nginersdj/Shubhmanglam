# Product Requirements Document (PRD): LLM Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Centralized, Provider-Agnostic Text & Structured AI Generation (External API Providers Only)

---

## 1. Overview & Vision

The **LLM Service** is the single place responsible for making **every AI language model call** across the entire application.

Its core goal is **complete neutrality and centralization**:
- **Caller & Channel Neutral:** Every other microservice (**Conversation & Pandit Brain Service**, **Voice & Speech Service**, internal CLI **Evaluations**, and future services) sends a standard sync REST request (with strict internal **Controller / Caller / Worker** separation for future async extensibility) and receives a standard result. No other service ever knows which AI vendor or model answered the request, and no other service ever holds an AI provider API key.
- **Provider & Model Agnostic:** This service hides all differences between external AI providers behind one uniform layer. Providers and models can be swapped, reordered, paused, or upgraded entirely inside this service with zero changes to any calling service.
- **Strictly Operational & Unaware of Business Meaning:** Matching the **Messaging Gateway Service** and **Voice & Speech Service**, this service does not own persona wording, astrology rules, banned-claim checks, crisis detection, or user-facing fallback messages. It strictly executes AI requests safely, reliably, and cost-effectively, operating standalone with safe defaults and a pluggable alert sink when no Admin service is deployed.

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **External API Providers Only** | **Included (v1)** | Supports **5 external providers**: **Anthropic (Claude)**, **OpenAI**, **Google Gemini**, **Groq**, and **Cerebras**. No built-in/platform AI is used. |
| **Task-Type Routing (No Vendor Names in Callers)** | **Included (v1)** | Callers pass a **task type** (not a model or vendor name). This service selects the assigned primary model and ordered backups. |
| **Live vs. Offline Modes** | **Included (v1)** | Supports separate provider/model backup orders and separate tracking for **Live** customer traffic vs. **Offline** evaluation/batch runs. |
| **Plain Text & Structured Outputs** | **Included (v1)** | Supports standard text replies and neatly organized structured outputs, with automatic formatting cleanup if a provider slips up. |
| **Ordered Backup Plans & Reliability** | **Included (v1)** | Every call follows an ordered fallback chain across external providers, with task-appropriate timeouts, targeted retries, and temporary skipping of unhealthy providers. |
| **Prompt Reuse & Response Caching** | **Included (v1)** | Supports provider-level prompt reuse where available, plus optional response caching for repeatable requests. |
| **Budgets, Alerts, Hard Stops & Tracking** | **Included (v1)** | Enforces configurable budgets and hard stop limits, sends spend alerts, and tracks usage, cost, speed, and failures per task, channel, and mode. |
| **Centralized Encrypted Key Management** | **Included (v1)** | Stores and manages all provider API keys securely inside this service so no other microservice manages keys. |
| **Grok (xAI) & Additional Providers** | **Future / Extensible** | Not required in v1, but can be added later behind the same uniform layer without changing calling services. |
| **Admin-Only Overrides (Exact Model / No-Backup Test)** | **Future Phase** | Deferred to later admin tooling capabilities. |
| **Streaming, Tool Calling, Media Inputs, Embeddings, Realtime Voice** | **Future / Out of Scope (v1)** | Not required for current user experience; interface stays open for future extension. |

---

## 3. Common Provider-Agnostic Interface (What Other Services Expect)

All internal microservices interact with the LLM Service through **one standard generation capability** (never naming a vendor, model, or API key):

### Request (What the Caller Provides)
- **Task Type:** Which kind of job is being performed (e.g., *Chat*, *Short Notice*, *Context / Empathy Reading*, *Live Agent*, *Free Reading*, *Paid Probe*, *Paid Reading*, *Quality Judge*, *Script Rewrite*, *Scripture / Remedy Enrichment*, *Evaluation*; future extensible: *Content & Reports*, *Care & Review*).
- **Execution Mode:** **Live** (default — prioritizes speed and reliability for active users) or **Offline** (prioritizes cost/throughput for evaluations, replays, and benchmarks).
- **Instructions & Input:** The system instructions and ordered conversation/input text prepared by the calling service.
- **Expected Output Format:** Either **Plain Text** or **Structured Data** (with the expected fields/list layout).
- **Optional Preferences:**
  - Creativity / variability level (e.g., strict/consistent vs. natural/expressive)
  - Maximum output length
  - Custom time limit (within allowed bounds for the task)
  - Whether to allow response caching for repeatable requests
  - Source tag (e.g., WhatsApp, Voice & Speech, Evaluation CLI) for usage and budget tracking

### Response (What This Service Returns)
- **Status Code:** One uniform outcome code (see Section 6).
- **Generated Result:** Clean plain text or validated structured data matching the caller's request.
- **Result Details (for visibility/logging only):**
  - Whether the response came from cache
  - Size / usage consumed and estimated cost
  - Response time
  - Trace reference for troubleshooting
  - Clear failure reason when unsuccessful (without exposing vendor secrets or raw provider internals)

> **Zero-Leak Rule:** No calling service passes API keys, chooses a vendor name, or parses vendor-specific errors. If a task's preferred provider changes tomorrow, calling services require zero updates.

---

## 4. Functional Requirements

### 4.1 Supported Providers (v1)
Only **external API providers** are supported in v1. Built-in/platform-bundled AI models are **explicitly excluded**.

| Provider | v1 Status | Notes |
| :--- | :--- | :--- |
| **Anthropic (Claude)** | **Included (v1)** | External API; supports prompt reuse for repeated instructions. |
| **OpenAI** | **Included (v1)** | External API; supports controlled thinking/reasoning effort. |
| **Google Gemini** | **Included (v1)** | External API; supports fast text and structured output. |
| **Groq** | **Included (v1)** | External API; fast inference option. |
| **Cerebras** | **Included (v1)** | External API; fast inference option. |
| **Grok (xAI)** *(and others)* | **Future / Extensible** | Not in v1; pluggable later without changing calling services. |
| **Built-in / Platform AI** | **Excluded** | Not allowed — all calls must go to external provider APIs. |

---

### 4.2 Task-Type Profiles & Live vs. Offline Modes
To deliver consistent consultation quality without coupling calling services to specific models:

- **Task-Type Profiles:** Each task type maintains its own configuration inside the LLM Service:
  - **Primary provider/model**
  - **Ordered backup list** (Backup 1 → Backup 2 → …)
  - **Default timeout** (e.g., shorter for quick chat/triage/judging; longer for free and paid readings)
  - **Default output length limit and variability setting**
  - **Thinking / reasoning effort default** (kept off or low so replies stay fast and predictable)
- **Live vs. Offline Mode Switching:**
  - Every task type can define a **separate provider order** for **Live** mode and **Offline** mode.
  - **Live Mode:** Optimized for responsiveness and reliability during active user interactions.
  - **Offline Mode:** Used for evaluations, replays, and benchmarks; switches automatically to the offline provider order (e.g., favoring lower cost over instant speed) and logs spend under offline budgets so experiments never interfere with live customer budgets.
- **Recommended v1 Task Types:**
  - *Chat* (everyday dialogue & onboarding)
  - *Short Notice* (triage, side remarks, rewording canned system notices)
  - *Context / Empathy Reading* (reading full chat history for mood, real issue, repetition)
  - *Live Agent* (structured extraction, short WhatsApp reply drafting, single-brain decision + reply)
  - *Free Reading* (pre-reading probe, initial chart reading, paid teaser)
  - *Paid Probe* (targeted post-payment follow-up question)
  - *Paid Reading* (long paid reading generation & voice-answer bullet summary `SAAR`)
  - *Quality Judge* (dedicated profile so judging/scoring can use a fast, objective model independently of the writer)
  - *Script Rewrite* (Hinglish-to-Devanagari conversion requested by **Voice & Speech Service**)
  - *Scripture / Remedy Enrichment* (v1 backing for `Conversation & Pandit Brain Service`'s Scripture & Knowledge API contract until the dedicated Scripture & Knowledge Service launches post-v1)
  - *Evaluation* (replays, offline judging, benchmarks via internal CLI/script contract)
  - *(Future / Extensible — Post-v1):* *Content & Reports* (daily horoscopes, festival guides, paid PDF/HTML report drafts) and *Care & Review* (nightly chat audits, abandoned-flow follow-ups).

---

### 4.3 Output Modes & Calling Behaviors (v1 Greenfield Standard)
- **Wait-for-Full-Answer Only (v1):** Every call waits for the complete response before returning (matching today's experience).
- **Text-Only Input (v1):** Conversations and instructions are sent as text. (Voice note audio is handled by the **Voice & Speech Service**.)
- **Structured Output Support:**
  - Handles structured lists and field-based responses (such as multiple chat bubbles, extracted birth details, and pass/fail review objects).
  - Automatically cleans up minor formatting wrappers or glitches before returning.
  - If a provider rejects a structured-output or thinking setting, retries once without the unsupported setting rather than failing immediately.
  - If a response comes back empty, retries once with additional output room.
- **Thinking / Reasoning Control:**
  - Turns off or lowers extended internal reasoning where supported so response speed and cost remain predictable.
- **Prompt Reuse (Cost & Speed Saving):**
  - Reuses repeated system instructions automatically on providers that support it (such as Anthropic).

---

### 4.4 Ordered Backup Plan & Reliability
- **Mandatory Backup Order:** Every call follows the configured ordered list for its task type and mode (**Primary → Backup 1 → Backup 2 → …**).
- **What Triggers Moving to the Next Backup:**
  - Request times out
  - Provider is unreachable or experiencing an outage
  - Provider rate-limits or rejects the request due to temporary capacity issues
  - Provider returns an empty or unusable response after targeted retry
- **Unhealthy Provider Protection (Circuit Breaker):** If a provider fails **3 consecutive times** (configurable), the service temporarily skips it for a **60-second cooldown** (configurable) and routes straight to the next healthy backup so customers do not suffer repeated timeouts. It probes the provider again once the cooldown expires.
- **Task-Appropriate Timeouts:** Shorter limits for quick interactive steps (e.g., ~12–25 seconds) and longer limits for detailed free/paid readings (e.g., ~45–80 seconds), configurable per task type, with max-retry / loop-guard caps. Live paid-reading calls coordinate with `Conversation & Pandit Brain Service`'s active credit-hold heartbeat.
- **Total Failure Behavior:** If **every** provider in the backup order fails, this service stops and returns **All Providers Failed**. It does **not** invent a fake reply or message the user directly — the calling service decides the right user experience.

---

### 4.5 Budgets, Alerts, Caching & Usage Tracking
- **Configurable Budgets & Hard Stops:**
  - Supports configurable daily and monthly limits (by spend and/or call count) globally, per mode (**Live** vs. **Offline**), and per feature/channel tag.
  - **Spend Alerts:** Notifies operations when usage crosses configurable warning thresholds (e.g., 75%, 90%).
  - **Hard Stop:** Once a hard budget limit is reached, new requests under that budget fail immediately with **Budget Exceeded** so there is never runaway vendor spend.
- **Response Caching:**
  - Supports optional caching for repeatable requests (such as message triage or Hinglish-to-Devanagari conversion) so identical inputs return immediately without paying a provider twice.
  - Cache entries follow configurable freshness/expiration rules (default TTL: **24 hours**) and record cache hits separately in usage tracking.
- **Complete Usage & Cost Tracking (PII-Safe Logging):**
  - Every call records: task type, mode (Live/Offline), source/channel tag, provider and model actually used (including whether a backup was needed), response time, cache hit or miss, input/output usage size, estimated cost, outcome status, trace ID, and failure reason if unsuccessful.
  - **PII Log Hygiene (v1 Baseline — Pending Legal Review):** Long-term usage/cost logs **never store raw user prompt or output text** — only metadata, usage, cost, and trace IDs. Response cache entries auto-expire after the configured TTL (default **24 hours**).

---

### 4.6 Operational Safety & Key Management
- **Operational Safety Inside This Service:**
  - Rejects empty, malformed, or oversized inputs immediately with a clear status code.
  - If a provider itself refuses to generate a reply due to its own safety filters, reports **Refused / Blocked by Provider** cleanly rather than guessing or retrying blindly.
- **Business Safety Stays Outside:**
  - Persona tone, astrology rules, banned-claim checks (death, guarantees, medical advice, AI self-disclosure), and crisis detection (e.g., Tele-MANAS helpline handling) remain strictly owned by the **calling services**, because each product feature has different rules and must choose its own user-facing response.
- **Centralized Key Management:**
  - All 5 external provider API keys are stored securely and encrypted inside the LLM Service.
  - Keys can be rotated or updated without redeploying or changing any other microservice.

---

## 5. Coverage of All v1 Application Call Types

Every AI language call currently used across the application is covered by this service:

| Pipeline / Feature | Task Type | Key Expectation | What Stays Outside This Service |
| :--- | :--- | :--- | :--- |
| **1. Message triage** | *Short Notice* | Structured extraction, fast timeout, optional cache | Caching policy / turn routing |
| **2. Brain v2 extract** | *Live Agent* | Structured fields, low variability, tight timeout (~16s), format retry | Conversation state updates |
| **3. Brain v2 reply** | *Live Agent* | Short natural Hinglish text reply | Task choice & tone rules |
| **4. Side remark** | *Short Notice* | Reply using recent chat history | Deciding when to trigger |
| **5. Mind / empathy pass** | *Context / Empathy Reading* | Full chat history + structured output | Softening/merge logic |
| **6. Single-brain agent** | *Live Agent* | Structured next action + reply | Live toggle & shadow logging |
| **7. Hosted dialogue** | *Chat* | Natural chat/onboarding reply (**no built-in AI backup** — uses ordered external backups) | Conversation flow & fallbacks |
| **8. Revoice control text** | *Short Notice* | Plain text rewording of canned notices | Original notice selection |
| **9. Pre-reading probe** | *Free Reading* | Structured clarifying question | Fixed default fallback on probe 0 failure |
| **10. Free / initial reading** | *Free Reading* | Longer timeout (~45s+), multi-bubble structured list | Chart facts & delivery pacing |
| **11. Paid teaser** | *Free Reading* | Short persuasive reading draft | Word-count/no-dates rules & up to 3 attempts |
| **12. Paid probe question** | *Paid Probe* | Targeted follow-up question (routed by task type, no hardcoded model) | No-pricing-mention rule |
| **13. Paid long reading** | *Paid Reading* | High output limit & longer timeout | Content checks & up to 3 retry attempts |
| **14. Quality judges** | *Quality Judge* | Structured pass/problems review (~12–30s timeouts) | Deciding whether to rewrite or pass |
| **15. Devanagari rewrite** | *Script Rewrite* | Structured list output + caching | Meaning checks (URLs, numbers, negations) owned by **Voice & Speech Service** |
| **16. Scripture / remedy enrichment (v1)** | *Scripture / Remedy Enrichment* | Grounded reference/remedy enrichment behind Brain's Scripture API contract | Post-v1 migration to dedicated Scripture & Knowledge Service |
| **17. Evaluations & benchmarks (CLI)** | *Evaluation* | Uses **Offline mode** provider order & separate tracking via internal CLI/script contract | Eval scripts & future admin exact-model tools |
| **18. Future / Post-v1 features** | *Content & Reports* / *Care & Review* | *(Deferred post-v1)* Daily horoscopes, festival guides, paid PDF/HTML reports, nightly chat audits | Extensible task profiles — not active in v1 |

---

## 6. Standard Status Vocabulary

| Status | Meaning | Expected Caller Action (Outside This Service) |
| :--- | :--- | :--- |
| **Success** | Plain text or structured result is ready. | Proceed normally with the returned output. |
| **Invalid Input / Limit Exceeded** | Empty request, unknown task type, or input exceeds allowed size. | Fix input or show appropriate polite message. |
| **Refused / Blocked by Provider** | The AI provider declined to answer under its safety rules. | Calling service decides safe alternative reply or handoff. |
| **Formatting Error** | Structured output could not be parsed cleanly even after cleanup/retry. | Calling service applies its own retry or fallback rule. |
| **Budget Exceeded** | Daily or monthly budget hard stop has been reached. | Pause feature, alert operations, or apply fallback. |
| **Service Disabled** | Service, mode, or task type is manually switched off. | Apply caller's fallback or pause message. |
| **All Providers Failed** | Every provider in the ordered backup plan failed or timed out. | Alert operations and decide user-facing fallback (retry later, hold, or polite notice). |

---

## 7. Explicitly Out of Scope (v1) & Service Boundaries

| Excluded Capability | Reason / Where It Belongs |
| :--- | :--- |
| **Built-In / Platform-Bundled AI** | Excluded by decision — strictly external provider APIs only. |
| **Grok (xAI)** | Deferred from v1; architecture allows adding later without changing callers. |
| **Speech-to-Text, Text-to-Speech & Pronunciation Rules** | Belongs to the **Voice & Speech Service**. When Voice & Speech needs AI help converting Hinglish to Devanagari, it calls the LLM Service as a client. |
| **Persona Prompts, Banned-Claim Checks & Crisis Detection** | Owned by calling services so each feature controls its own safety rules and user response. |
| **Quality-Driven Retry Loops** *(e.g., 3-attempt teaser or paid reading checks)* | Owned by calling services; each attempt is simply a normal call to this service. |
| **Admin Special Tools** *(exact single-model override, skipping backups for testing)* | Deferred to a later admin tooling phase. |
| **Word-by-Word Streaming Replies** | Not used today; future phase if needed. |
| **Tool / Action Calling** | Not used today; future phase if needed. |
| **Image / Document / Audio Inputs** | Audio belongs to Voice & Speech; inbound images/files are rejected at Messaging Gateway in v1. |
| **Embeddings / Semantic Search** | Deferred to post-v1 (when dedicated Scripture & Knowledge Service is built). |
| **Live Real-Time Voice-to-Voice AI** | Not used today; future phase if needed. |
| **Scheduling & Batch Triggers** *(e.g., nightly review timing)* | Owned by scheduler/calling services. |

---

## 8. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **API Keys:** Add, rotate, or disable keys for each of the 5 external providers.
- **Provider Availability & Circuit Breaker:** Enable/disable individual providers globally and tune unhealthy-provider trip threshold (default: **3 consecutive failures**) and cooldown window (default: **60 seconds**).
- **Task-Type Profiles:** Edit the **primary model + ordered backup list** separately for **Live** and **Offline** modes for every task type.
- **Timeouts & Defaults:** Adjust time limits, output limits, thinking/reasoning effort, max input size (per active model context window), and default variability per task type.
- **Budgets & Alerts:** Set daily/monthly soft warning thresholds (`75%`, `90%`) and hard stop limits (globally, per mode, and per source/channel tag).
- **Caching Rules:** Enable/disable response caching and set freshness TTL per task type (default: **24 hours**).
- **Kill Switches:** Pause the entire service, pause **Offline** mode only, or disable an individual task type cleanly.

---

## 9. Edge Cases & Expected Behavior

1. **Primary provider is slow or temporarily down during a live WhatsApp chat:** Service moves smoothly to Backup 1 (then Backup 2, etc.) inside the configured backup plan so the user still gets a reply.
2. **One provider repeatedly fails for several minutes:** Service temporarily skips that provider for live traffic so subsequent customers do not suffer wasted wait time, then re-checks it after cooldown.
3. **Every provider in the backup order fails:** Service returns **All Providers Failed** with no invented reply; the calling service decides whether to retry later or send a polite notice.
4. **An evaluation batch runs in Offline mode:** Uses the Offline provider order and Offline budget tag, keeping live customer traffic and budgets untouched.
5. **Same Devanagari rewrite or triage input arrives twice:** Returns the cached result immediately without paying a provider twice.
6. **Provider rejects a structured output or thinking flag:** Service retries once without the unsupported option and cleans up minor formatting wrappers before returning **Formatting Error**.
7. **Daily or monthly budget hard stop is hit:** New calls fail immediately with **Budget Exceeded** and alert operations—no runaway vendor spend.
8. **Admin swaps a task's primary model from Anthropic to OpenAI:** Takes effect immediately inside the LLM Service; zero calling services need edits, and none of them hold keys.

---

## 10. Acceptance Criteria (Definition of Done for v1)

- [ ] Every active v1 AI language call across the application (all `Conversation & Pandit Brain Service` pipeline steps, `Voice & Speech Service` `Script Rewrite`, v1 `Scripture / Remedy Enrichment`, and `Offline` CLI evaluations) routes strictly through the LLM Service.
- [ ] Only the **5 external API providers** (Anthropic, OpenAI, Google Gemini, Groq, Cerebras) are used — zero built-in/platform AI calls remain anywhere.
- [ ] No calling service stores provider API keys, references vendor/model names, or handles provider-specific error formats.
- [ ] Every task type supports independent **Live** and **Offline** ordered backup plans (Primary → Backup 1 → Backup 2 → …).
- [ ] Circuit breaker temporarily skips a provider for **60 seconds** after **3 consecutive failures** (both configurable), preventing cascading timeouts during outages.
- [ ] Total failure returns **All Providers Failed**, leaving all user-facing fallback decisions to the calling service.
- [ ] Plain text, structured output (with automatic cleanup), thinking-effort controls, and prompt reuse work reliably across all v1 task types.
- [ ] Budgets, spend alerts, hard stops, response caching (default **24-hour** TTL), and PII-safe usage/cost tracking (metadata/cost/trace ID only — no raw prompt/output text in long-term logs) are enforced per task, mode, and source tag.
- [ ] Speech-to-text, text-to-speech, persona prompts, banned-claim checks, crisis detection, and quality-driven retry loops remain cleanly outside this service.
- [ ] Interface stays extensible for future providers (e.g., Grok), admin testing overrides, streaming, tool calling, media inputs, and embeddings.
