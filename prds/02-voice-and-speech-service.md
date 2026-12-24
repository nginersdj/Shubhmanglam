# Product Requirements Document (PRD): Voice & Speech Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Combined Speech-to-Text (Transcription) + Text-to-Speech (Voice Generation) — Channel-Agnostic & Provider-Agnostic

---

## 1. Overview & Vision

The **Voice & Speech Service** is the single place responsible for **listening to users** and **speaking back to them**.

Its core goal is **complete neutrality** in two directions:
- **Caller & Channel Neutral:** Every other microservice (**Conversation & Pandit Brain Service**, **Messaging Gateway Service**, and future services) submits a standard request and receives a standard result. It never matters whether the request originated from WhatsApp or any future channel.
- **Provider & Model Neutral:** This service completely hides which underlying speech or voice provider is doing the work—whether that is Navana, Bolna, local/self-hosted models, or any future provider. Providers can be swapped, reordered, or combined entirely inside this service without changing a single calling service.
- **Standalone & Future-Admin Ready:** Operates cleanly without an Admin service using safe defaults and a pluggable alert sink, while exposing admin-ready configuration and usage endpoints.

All audio exchanged with this service moves strictly by **Media ID**—other services never pass raw audio files in or receive raw audio files back.

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **Speech-to-Text (Transcription)** | **Included (v1)** | Accepts a **Media ID** for a user's voice note and returns clean written text, language info, and a standard status code. |
| **Text-to-Speech (Voice Generation)** | **Included (v1)** | Accepts written text (plus an optional persona profile) and returns a **Media ID** for the generated audio, duration, and a standard status code. |
| **Script Preparation (Natural Speech)** | **Included (v1)** | Automatically prepares Hindi, Hinglish, and English text so it sounds natural when spoken—handling numbers, dates, times, local wording, and pauses. |
| **Provider Retries & Fallback** | **Included (v1)** | Retries failed requests and switches between backup providers inside this service for up to the configured retry window (default **3 minutes / 180s** for both STT and TTS per part — configurable). |
| **Separable Persona / Speaking Style** | **Included (v1)** | Stores the speaking persona, pronunciation rules, and pacing separately from core logic so the voice style can be updated or swapped freely. |
| **Usage Budget & Kill Switch** | **Included (v1)** | Enforces configurable daily limits and on/off toggles; returns clear error status codes when limits are reached or the service is paused. |
| **Pre-recorded Clip Library** | **Out of Scope (v1)** | Not required for v1. |

---

## 3. Common Neutral Interface (What Other Services Expect)

All internal microservices interact with the Voice & Speech Service through **two standard capabilities**, passing and receiving **Media IDs** for all audio:

### 3.1 Transcribe Voice (Speech-to-Text)
- **What the caller provides:**
  - **Audio Media ID** (reference to the stored voice note)
  - Optional **language hint** (auto-detect if not provided)
  - Optional **correlation ID** (`turn_id`, `part_index`) echoed back for tracing and future async migration
- **What this service returns:**
  - **Status code** (*Success*, *Needs Clarification*, *Invalid Input / Limit Exceeded*, *Budget Exceeded*, *Service Disabled*, or *Provider Failed / Retry Exhausted* — see Section 4.4)
  - **Written transcript** (clean text, ready for downstream services)
  - **Detected/used language** (Hindi, Hinglish, or English)
  - **Audio duration** (where available)

### 3.2 Generate Voice (Text-to-Speech)
- **What the caller provides:**
  - **Text / script** to be spoken
  - Optional **language** (Hindi, Hinglish, or English)
  - Optional **Persona Profile** (defaults to the active Pandit-ji persona if omitted)
  - Optional **priority flag** (`paid` vs. `free`, used for the Paid-Priority Reserve budget guardrail) and **correlation ID** (`turn_id`, `part_index`)
- **What this service returns:**
  - **Status code** (*Success*, *Needs Clarification*, *Invalid Input / Limit Exceeded*, *Budget Exceeded*, *Service Disabled*, or *Provider Failed / Retry Exhausted* — see Section 4.4)
  - **Audio Media ID** (reference to the stored generated voice reply)
  - **Audio duration** (seconds)
  - **Final spoken script** (optional, for quality review/logging)

> **Media ID Rule:** No calling service sends raw audio bytes into the Voice & Speech Service or receives raw audio bytes back. For STT, this service requests a **temporary internal link** from the **Media & Storage Service** for the `Audio Media ID`, downloads the audio into local memory for that single STT job (retaining it in memory across provider retries for up to the configured STT retry window so link expiry never interrupts retries), and discards it immediately once the job finishes. For TTS, this service saves the generated audio to **Media & Storage** (`Store Media`, direct upload) to obtain an `Audio Media ID` and discards the local memory buffer afterward.
>
> **Sync / Async Delivery (v1 Sync REST, Async-Ready):** In v1, callers invoke STT and TTS via **synchronous REST APIs** (with multi-voice bursts transcribed in **parallel** by the caller). Internally, this service maintains strict **Controller / Caller / Worker** separation and echoes correlation IDs (`turn_id`, `part_index`) so an asynchronous `Voice Ready / Voice Failed Signal` can be enabled post-v1 without changing core business logic.

---

## 4. Functional Requirements

### 4.1 Speech-to-Text (Transcription)

#### Supported Languages & Extensibility
- **v1 Languages:** **Hindi**, **Hinglish** (mixed Hindi-English), and **English**.
- **Future Extensibility:** The interface and configuration must allow additional languages (e.g., regional Indian languages) to be added later without changing any calling service.

#### Limits (Configurable Defaults)
- **Maximum audio file size:** **6 MB** (configurable).
- **Maximum audio duration:** **3 minutes / 180 seconds** (configurable).
- **Maximum transcript length:** **3,000 characters** (configurable).
- Requests exceeding configured limits are rejected cleanly with a clear status code (never silently dropped).

#### Listening Quality & Reliability
- **Unclear Audio Protection:** If a voice note is silent, noisy, or unintelligible, the service must not guess or invent repeated words. It returns a **Needs Clarification** status so the caller can decide how to respond.
- **Short / Empty Result Rule:** Transcripts that are empty or shorter than **2 characters** are flagged as **Needs Clarification**.
- **Duplicate Request Safety:** If the same **Media ID** is submitted more than once, the service can reuse the already-generated transcript instead of transcribing and paying for it twice.
- **Noise Filtering:** Where supported by the underlying provider, background noise/silence filtering should be used to improve accuracy on casual mobile voice notes.

---

### 4.2 Script Preparation (Making Speech Sound Natural)

Before any text is sent to a voice provider, this service prepares it so the spoken output sounds natural, respectful, and accurate—without changing the meaning:

#### Cleanup & Spoken Formatting
- Removes non-spoken items such as website links, emojis, bullet points, formatting symbols, and internal system notes.
- Converts short bracketed remarks into natural spoken phrasing (e.g., *"yaani…"*).
- Handles common spellings that voice engines tend to mispronounce so they sound natural to Indian listeners.

#### Numbers, Dates, Times & Everyday Terms
- Converts written digits and symbols into natural spoken words:
  - **Numbers & years**
  - **Dates & months**
  - **Clock times** (including morning, afternoon, evening, or night phrasing)
  - **Money, percentages & ordinals** (e.g., 1st, 2nd, 5th house)
  - **Acronyms & abbreviations**
  - **Common English & astrology terms** appearing inside Hindi/Hinglish text

#### Hinglish → Spoken Hindi Conversion & Meaning Protection
When AI conversion is needed to turn Hinglish/Roman Hindi text into spoken Devanagari Hindi, this service calls the **LLM Service** using the **`Script Rewrite`** task type (the **only** purpose for which Voice & Speech calls the LLM Service). The service **must protect the original meaning**:
- **Numbers must remain exact** (never dropped or altered).
- **Negations must be preserved** (e.g., *"not"*, *"never"*, *"nahi"* cannot disappear).
- **Uncertainty must be preserved** (e.g., *"maybe"*, *"approx"*, *"lagbhag"* cannot turn into certainty).
- **Customer names must be preserved accurately.**
- **Questions must keep their question tone.**
- If a paragraph fails these checks, the service retries the conversion—and if needed, breaks it down sentence-by-sentence before giving up.
- **LLM Failure Fallback (Quality-First):** `03-llm` exhausts all configured backup providers first. If the LLM Service still fails for `Script Rewrite` (returning *Refused / Blocked by Provider*, *Invalid Input / Limit Exceeded*, *Budget Exceeded*, *Service Disabled*, *Formatting Error*, or *All Providers Failed*), this service **fails the TTS job cleanly** (returning *Provider Failed / Retry Exhausted* — never falling back to a degraded/mimicky rule-only rewrite) so `Conversation & Pandit Brain Service` delivers the clean written text reply to the user instead.

#### Natural Human Pauses
Scripts are broken into natural speaking segments with intentional pauses (configurable inside the persona profile):
- **Paragraph break:** ~**1.3 seconds**
- **Question mark:** ~**1.0 second**
- **End of sentence:** ~**0.8 seconds**
- **Ellipsis (`...`):** ~**0.65 seconds**
- **Longer comma break:** ~**0.28 seconds**

#### Script Length Limits (Configurable Defaults)
- **Standard spoken reply limit:** **4,000 characters** (configurable).
- **Extended script preparation limit:** **12,000 characters** for longer readings/narrations (configurable).
- Scripts exceeding the active limit are rejected cleanly with a status code rather than silently truncated.

---

### 4.3 Separable Persona & Speaking Style Profile

All voice identity and style instructions live **separately from the core service logic** so product teams can refine or swap personas without altering the service contract:

- **Configurable per Persona Profile:**
  - **Voice identity & tone** (who is speaking and the emotional feel)
  - **Speaking pace / speed**
  - **Pronunciation & local wording dictionary** (how specific words should sound)
  - **Pause timings** (sentence, question, comma, and paragraph pauses)
  - **Language preference rules**
- **Default Active Persona (v1 — Current Standard):**
  - **Pandit-ji (Pandit Vishnu Dwivedi Ji):** Calm, warm, elder family-mentor tone
  - **Pace:** Slightly slower than normal (**0.85×**)
  - **Pronunciation:** Warm, everyday/rural-friendly Hindi phrasing (e.g., *dharm → dharam*, *karm → karam*, *vivah → biyah*, *samay → samai*, *janm → janam*)
  - **Pauses:** Standard human pauses listed in Section 4.2

---

### 4.4 Provider-Agnostic Execution, Retries & Status Codes

This service **alone** owns how requests are executed, retried, and routed across providers:

- **Provider Abstraction:** Underlying providers (e.g., Navana, Bolna, local/self-hosted models, or future vendors) are plugged in behind one internal provider layer. Calling services never choose or see the provider.
- **Retry Mechanism Inside This Service:**
  - When a provider fails, times out, or returns invalid/empty output, this service retries automatically—switching to backup providers where configured.
  - **Total Retry Window:** Default **3 minutes (180 seconds)** for STT (fitting comfortably inside Gateway's 6-minute stuck-voice notice, with multi-voice bursts processed in parallel) and **3 minutes (180 seconds)** per part for TTS (matching `Conversation & Pandit Brain Service`'s 180-second voice-fallback timeout) — both configurable. Live paid-reading requests respect caller-side loop guards and hold-heartbeat alignment.
  - If a provider is temporarily known to be unhealthy/down, requests avoid wasting retries on it and route to healthy options.
- **No Caller-Side Decisions Inside This Service:**
  - This service **does not** decide whether a user should receive text instead of voice, wait longer, or get an apology message.
  - Once the retry window expires (or a non-retryable error occurs), this service simply returns a **clear, standardized status code** so the calling service can decide the right user experience.

- **Media & Storage Failure Mapping:**
  - If **Media & Storage** returns `Not Found` or `Expired / Deleted` when fetching an `Audio Media ID` for STT, or `Invalid File / Limit Exceeded` when storing TTS output, this service returns **Invalid Input / Limit Exceeded**.
  - If **Media & Storage** returns `Service Disabled` or `Storage Unavailable` during STT fetch or TTS upload, this service alerts operations and returns **Provider Failed / Retry Exhausted** (or **Service Disabled** if storage is intentionally paused) so callers apply their fallback (e.g., text mode).

#### Standard Status Vocabulary

| Status | Meaning | Expected Caller Action (Outside This Service) |
| :--- | :--- | :--- |
| **Success** | Transcript or Audio Media ID is ready. | Proceed normally with the returned text or Media ID. |
| **Needs Clarification** | Audio was empty, too short, noisy, or unintelligible. | Ask the user to repeat or type their message. |
| **Invalid Input / Limit Exceeded** | Missing Media ID, empty text, unsupported language, or size/length above limit. | Fix input or inform user politely. |
| **Budget Exceeded** | Daily usage/character limit has been reached. | Pause voice/transcription or apply caller's fallback rule. |
| **Service Disabled** | Feature is manually switched off in configuration. | Apply caller's fallback rule (e.g., text-only mode). |
| **Provider Failed / Retry Exhausted** | All provider attempts failed within the configured retry window (default **3 min / 180s** STT and TTS). | Alert operations and apply caller's fallback rule. |

---

### 4.5 Budget Controls & Safety Guardrails

- **Global On/Off Switches:** Separate configurable switches to enable or disable **Speech-to-Text** and **Text-to-Speech** independently.
- **Daily Usage / Character Caps & Paid-Priority Reserve:**
  - Configurable global daily budget for voice generation (default: **120,000 characters/day** for soft launch) with a **Paid-Priority Reserve**: the last **30%** of the daily TTS cap is reserved strictly for **paid** readings (pausing free-tier voice generation with `Budget Exceeded` once **70%** is reached so free traffic never degrades paid voice consultations).
  - Configurable daily usage cap for transcription (default: **1,000 minutes/day**, configurable).
- **Hard Stop Behavior:** Once a daily cap is reached, new requests **fail immediately** and return the **Budget Exceeded** status code—no runaway vendor spend.
- **Usage & Cost Tracking:** Every request records usage (characters, minutes, outcome status, and provider used) internally for cost visibility and reliability monitoring.

---

## 5. Explicitly Out of Scope (v1)

To keep the Voice & Speech Service focused, reusable, and clean, the following are **excluded** from v1:

| Excluded Capability | Reason / Where It Belongs |
| :--- | :--- |
| **Pre-recorded Clip Library** | Not needed for v1; replies are generated fresh as requested. |
| **Deciding What Happens After Failure (e.g., Send Text vs. Hold Reply)** | Belongs to the calling service; this service only retries within its window and returns a status code. |
| **Channel-Specific Delivery Rules** | This service is channel-agnostic; delivery belongs to the **Messaging Gateway Service**. |
| **Sending Raw Audio Files Directly to/from Callers** | Only **Media IDs** are used for both input and output. |
| **Sending User-Facing Delay/Apology Messages** | Belongs to **Conversation & Pandit Brain Service** (except gateway transport-level notices in **Messaging Gateway Service**). |
| **Business Rules, Billing & Astrology Meaning** | Strictly handled by upstream services before calling Voice & Speech. |

---

## 6. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **On/Off Toggles:** Enable or disable Speech-to-Text and Text-to-Speech independently.
- **Retry Windows:** Adjust total retry duration for STT (default: **3 minutes / 180s**) and TTS (default: **3 minutes / 180s** per part).
- **Provider Order & Availability:** Choose primary and backup providers (e.g., Navana, Bolna, local models) and temporarily bypass unhealthy providers.
- **Supported Languages:** Add new languages beyond Hindi, Hinglish, and English.
- **Limits:** Audio size (default **6 MB**), audio duration (default **3 min**), transcript length (default **3,000 chars**), standard script length (default **4,000 chars**), extended script limit (default **12,000 chars**).
- **Daily Budgets & Priority:** Voice generation daily character cap (default **120,000 chars/day**), **Paid-Priority Reserve** (default **30%** reserved for paid readings; free voice pauses at **70%**), and transcription daily cap (default **1,000 minutes/day**).
- **Persona Profiles:** Edit or swap voice persona, speed, pronunciation rules, and pause durations independently of core service logic.

---

## 7. Edge Cases & Expected Behavior

1. **Same voice note submitted twice for transcription:** Returns the previously generated transcript without incurring duplicate provider cost.
2. **Noisy or silent voice note:** Returns *Needs Clarification* rather than guessing or repeating words.
3. **Voice provider goes down briefly for 2 minutes:** Service retries and/or switches to a backup provider inside the 5-minute window and still succeeds without the caller noticing.
4. **All voice providers stay down past the 5-minute retry window:** Service stops retrying and returns *Provider Failed / Retry Exhausted* so the caller can decide whether to hold, alert ops, or send text.
5. **Daily voice character budget is exhausted:** Service rejects new generation requests immediately with *Budget Exceeded*.
6. **Hinglish script contains numbers, dates, and a negation ("nahi"):** Script preparation converts it into natural spoken Devanagari while verifying the numbers and negation remain intact before speaking.
7. **Persona is changed to a new voice style or language:** Updated via the separate persona profile; no calling service needs to be modified.
8. **Input audio exceeds 6 MB or 3 minutes, or script exceeds length limit:** Rejected immediately with *Invalid Input / Limit Exceeded* (never silently cut off).

---

## 8. Acceptance Criteria (Definition of Done for v1)

- [ ] Any internal microservice can request transcription (Media ID → text) and voice generation (text → Media ID) without knowing the channel or underlying provider.
- [ ] Raw audio files are never passed into or returned from the service interface—only **Media IDs** are used for both input and output.
- [ ] Providers (e.g., Navana, Bolna, local models, or future vendors) can be swapped or reordered behind the service without changing any calling service.
- [ ] Retries and provider fallbacks run strictly inside this service for up to the configurable retry windows (default **3 minutes / 180s** STT and TTS per part).
- [ ] When requests fail, are unclear, are disabled, exceed limits, or hit the daily budget, the service returns clear standardized status codes.
- [ ] Hindi, Hinglish, and English are supported in v1, with the design ready to add more languages later.
- [ ] Script preparation naturally handles numbers, dates, times, local wording, and pauses while protecting numbers, negations, uncertainty, names, and question tone.
- [ ] Persona, pronunciation, pace, and pause settings live separately from core service logic, initialized with the current Pandit-ji persona.
- [ ] Configurable daily usage caps and on/off toggles immediately stop spend and return explicit error codes when triggered.
- [ ] No pre-recorded clip library or channel-specific fallback policy lives inside this service.
