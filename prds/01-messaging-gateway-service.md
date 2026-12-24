# Product Requirements Document (PRD): Messaging Gateway Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** WhatsApp (Full v1 Implementation; Future Channels Extensible by Design)

---

## 1. Overview & Vision

The **Messaging Gateway Service** is the single front door and exit door for all user conversations across chat channels.

Its core goal is **channel neutrality**: every other microservice in the application (**Conversation & Pandit Brain Service**, **Voice & Speech Service**, **Orders, Payments & Credits Service**, and future services) communicates through one uniform set of messaging actions and never needs to know whether a user is chatting on WhatsApp or any future channel.

At the same time, the Messaging Gateway Service stays **100% unaware of conversation meaning**. It does not read keywords, apply persona/writing style, transcribe voice notes, or make business decisions—it strictly handles safe access gating (owning its own channel gating database for blocklist, allowlist, pause, 24-hour window, and delivery state), ordered burst combining, channel translation, reachability rules, and reliable delivery. It operates completely standalone with safe defaults and a pluggable alert sink (logging/webhook) when no Admin service is deployed, while exposing admin-ready APIs/hooks for future operations tooling.

---

## 2. Scope & Channel Coverage

| Channel | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **WhatsApp** | **Fully Implemented** | End-to-end inbound and outbound messaging, access controls, burst combining, typing/read receipts, delivery tracking, and 24-hour window enforcement. |
| **Future Channels** *(e.g., Mobile App, Web, Instagram, Telegram)* | **Extensible by Design (Post-v1)** | Can be added later as new channel adapters behind the same interface without affecting internal services. *(Mobile App is excluded from v1.)* |

---

## 3. Common Channel-Neutral Interface (What Other Services Expect)

All internal microservices interact with the Messaging Gateway Service through six standard capabilities (invoked via **synchronous REST APIs in v1**, with strict internal **Controller / Caller / Worker** separation and explicit correlation IDs such as `turn_id` and `message_id` so any hop can migrate to async later without changing core logic; WhatsApp inbound/delivery webhooks remain webhook-driven and forward delivery statuses to `Conversation & Pandit Brain Service` via REST callback):

1. **Receive User Turn (Inbound)**  
   Delivers a clean, standardized user turn containing:
   - Who sent it (channel user identifier), `turn_id`, and which channel it came from
   - An **ordered list** of one or more message items (text, voice note **Media ID** stored via the **Media & Storage Service**, or interactive selection), preserving exact arrival order
   - Timestamps and whether the turn was combined from a rapid burst

2. **Send Message (Outbound)**  
   Accepts a standard outbound message—**text**, **voice note** (by **Media ID**, with an optional text fallback), **image** (by **Media ID**, with optional caption), or **interactive prompt** (buttons, selection list, clickable link, or in-chat form)—and translates it into the target channel's native format, returning `Accepted` (with `message_id`), `Window Closed`, `Failed`, or `Uncertain` synchronously.

3. **Show Activity / Typing**  
   Instructs the channel to mark the user's message as read and display a typing indicator where supported. Channels that do not support typing indicators ignore this gracefully.

4. **Check Reachability**  
   Answers whether a user can currently be messaged on their channel (e.g., inside the 24-hour window on WhatsApp).

5. **Report Delivery Status**  
   Notifies internal services of message progress (correlated by `message_id`) in one uniform vocabulary: **Accepted**, **Delivered**, **Read**, **Failed**, or **Uncertain**.

6. **Acknowledge Turn / Voice Processed**  
   Lightweight callback from **Conversation & Pandit Brain Service** (passing `turn_id` / voice `Media ID`s) once inbound voice transcription completes (or on silent-ack / takeover-logged turns), clearing the gateway's 6-minute stuck-voice safety timer.

---

## 4. Functional Requirements

### 4.1 Access Control & Traffic Protection (At the Door)
To prevent unnecessary load on internal services, the Messaging Gateway Service filters traffic before forwarding anything downstream:

- **Uniform Blocklist (All Channels):**  
  A single blocklist applies across every channel. Blocked users are always **silently ignored**—no replies, no indicators, no downstream processing. Blocklist takes highest priority over all other rules.
- **Allowlist & Access Mode:**  
  Supports switching between:
  - **Open to Everyone** (except blocked users), or
  - **Approved List Only** (only listed users and designated test accounts are allowed).  
  Disallowed users are silently ignored.
- **Global Pause Mode:**  
  Allows operations to pause new incoming traffic during maintenance or high load:
  - General users receive a polite pause notice instead of reaching internal services.
  - Users with an **active ongoing session**—defined strictly as a meaning-unaware time-window heuristic inside this gateway: any user with an inbound or outbound message within the last **15 minutes** (configurable)—plus designated testers are still allowed to finish, and all already-forwarded in-flight outbound replies are always allowed to finish delivering so conversations are not cut off mid-reading.

---

### 4.2 Inbound Message Handling

#### Supported Inbound Types (v1)
- **Text Messages:** Accepted up to **3,000 characters**. Messages exceeding the limit receive a polite clarification asking the user to shorten their message.
- **Voice Notes:** Accepted as audio, stored immediately via the **Media & Storage Service** (`Store Media`, passing the channel's temporary source link directly or direct upload) to obtain a **Media ID**, and forwarded downstream as **Media ID** references untouched (no transcription happens in this service). If `Store Media` fails (`Source Download Failed`, `Invalid File / Limit Exceeded`, `Service Disabled`, or `Storage Unavailable`), the gateway sends a polite retry/type notice (rate-limited, default cooldown **5 minutes**, configurable) and emits an operational alert to the pluggable alert sink on service/storage errors. Once a turn containing a voice note is **forwarded after burst settling**, the gateway starts a stuck-voice safety timer (default: **6 minutes**, configurable strictly above Voice & Speech's STT retry window); if `Conversation & Pandit Brain Service` has not called `Acknowledge Turn / Voice Processed` before the timer expires, the user receives a polite *"I couldn't hear that, please try again"* notice (rate-limited, default cooldown **5 minutes**).
- **Interactive Replies:** Button taps, list selections, and in-chat form submissions are captured and forwarded cleanly.

#### Unsupported Inbound Types (v1 — Designed for Future Extension)
- **Images, Documents, Videos, and Location Pins:** Not supported for inbound processing in v1. Handled directly at the gateway with a polite, configurable reply letting the user know photos/files/locations cannot be read and asking them to type or speak instead.
- **Stickers and Reactions:** Silently ignored.
- **Quoted/Replied-To Context & Inbound Media Captions:** Not captured in v1.
- **Extensibility Requirement:** The inbound message structure must allow any currently unsupported media type (such as images or documents) to be enabled and forwarded downstream in a future release without changing the common interface.

#### Duplicate & Reliability Protection
- If a chat provider delivers the same inbound message more than once, duplicates are automatically ignored so a user's message is never processed twice.

---

### 4.3 Per-User Burst Combining (Message Settling)
Users frequently send several short texts or multiple voice notes back-to-back to express a single thought. The Messaging Gateway Service handles this per user before forwarding downstream:

- **Order Preservation:** All messages in a burst are kept in their **exact chronological order** (e.g., *Text 1 → Voice Note 1 → Text 2*) and delivered downstream together as a single grouped user turn.
- **No Transcription in Gateway:** Voice notes are kept as voice items inside the ordered turn so downstream services can transcribe and understand them in context.
- **Quiet-Window Wait Rules (Configurable Defaults):**  
  The gateway waits for a brief quiet period after the latest message before forwarding the combined turn:
  - Normal text (>3 words): **6 seconds**
  - Short text (1–3 words): **12 seconds**
  - Single voice note: **18 seconds**
  - Multiple voice notes in a burst: **34 seconds**
  - **Maximum Burst Settling Cap (Configurable):** **60 seconds** total wait or **5 items** in a burst (whichever is reached first), ensuring a continuous stream of messages cannot delay forwarding indefinitely.
- **100% Keyword-Unaware:**  
  The gateway does **not** scan message text for keywords or special commands (such as *"human"*, *"stop"*, or *"text only"*). Every supported message follows the same neutral settling and forwarding rules.

---

### 4.4 Outbound Message Delivery

The Messaging Gateway Service delivers whatever downstream services ask it to send, without altering conversation tone, rewriting wording, or splitting long text into conversational bubbles:

- **Text Delivery:**  
  Delivered exactly as provided (subject to the channel's maximum message length, e.g., 4,096 characters on WhatsApp). Messages exceeding the channel limit are rejected back to the caller rather than silently truncated.
- **Voice Notes & Text Fallback:**  
  - Supports delivering single or multi-part voice notes (referenced by **Media ID**). For each `Media ID`, the gateway requests a **temporary internal link** from the **Media & Storage Service**, downloads the file into local memory to send to the channel, and immediately discards it from local memory afterward (never exposing the raw link to end users).
  - Supports an optional **text fallback** provided by the caller: if voice delivery cannot be completed by the channel—or if `Media & Storage` returns `Not Found`, `Expired / Deleted`, `Service Disabled`, or `Storage Unavailable`—the gateway delivers the text fallback if provided (alerting operations on storage/service errors), or otherwise reports `Failed` to the caller. (User delivery-mode preferences are owned by the Brain Service.)
- **Images:**  
  Delivered by **Media ID** with an optional caption (up to channel limits, e.g., 1,024 characters on WhatsApp), used in v1 for **Kundli chart images** *(payment QR image delivery is excluded from v1 — payments use clickable links/UPI deep links)*. The gateway fetches a **temporary internal link** from **Media & Storage**, downloads into local memory for channel delivery, and discards it immediately afterward. If `Media & Storage` returns `Not Found`, `Expired / Deleted`, `Service Disabled`, or `Storage Unavailable`, the gateway reports `Failed` (noting media expired/unavailable where applicable) to the caller and emits an operational alert to the pluggable alert sink on storage/service errors.
- **Interactive Elements:**  
  Supports standard interactive prompts—**Quick-Reply Buttons** (up to 3), **Selection Lists** (up to 10 items), **Clickable Links**, and **In-Chat Forms**. Each channel adapter is responsible for rendering these natively on its platform (or falling back gracefully if unsupported by that channel).
- **Delivery Tracking & Duplicate Prevention:**  
  - Tracks delivery lifecycle events from the channel (**Accepted → Delivered → Read / Failed**).
  - When a send outcome is **Uncertain** (e.g., temporary connection drop), the gateway must **not** blindly auto-resend, preventing users from receiving duplicate messages. Uncertain or failed deliveries are surfaced cleanly for review/handling.

---

### 4.5 Typing Indicators & Read Receipts
- When internal services begin working on a user's turn (and optionally during longer waits), they can ask the Messaging Gateway Service to show activity.
- On WhatsApp, this marks the latest inbound message as **read** and triggers the **typing indicator**.
- Internal services can choose not to trigger activity (for example, when a user's chat is closed at a paywall).

---

### 4.6 Reachability & 24-Hour Messaging Window
- **WhatsApp 24-Hour Rule:**  
  The gateway strictly enforces WhatsApp's 24-hour customer service window based on the timestamp of the user's last inbound message.
- Any outbound message (automated replies, admin replies, or proactive reminders/nudges) attempted after 24 hours have passed is **blocked** at the gateway and reported back to the caller as **Window Closed**.
- **No Template Fallback in v1:** Sending approved WhatsApp templates outside the 24-hour window is not included in v1.

---

## 5. Channel Behavior Matrix (v1)

| Capability | WhatsApp (v1 Full) | Future Channels (Post-v1 Extensible) |
| :--- | :--- | :--- |
| Uniform Blocklist & Allowlist | Enforced at gateway | Enforced at gateway via same adapter interface |
| Global Pause | Enforced at gateway (15-min active-session window) | Enforced at gateway via same adapter interface |
| Inbound Text, Voice, Interactive | Supported | Same neutral contract |
| Inbound Media (Photo/File/Video/Location) | Rejected politely at gateway | Same neutral contract |
| Per-User Ordered Burst Combining | Supported (6s–34s quiet window; 60s / 5-item cap) | Configurable per channel |
| Outbound Text, Voice (+ Fallback), Images | Supported | Same neutral contract |
| Outbound Interactive (Buttons/Lists/Links/Forms) | Native WhatsApp rendering | Adapter-owned rendering |
| Typing Indicator & Read Receipt | Supported (combined read + typing) | Adapter-owned |
| 24-Hour Messaging Window | Strictly enforced | Channel-configurable |
| Delivery Status Reporting | Accepted / Delivered / Read / Failed / Uncertain | Uniform status contract |

---

## 6. Explicitly Out of Scope (v1) & Service Boundaries

To keep the Messaging Gateway Service clean, focused, and reusable, the following are **explicitly excluded** from this service in v1:

| Excluded Capability | Reason / Where It Belongs |
| :--- | :--- |
| **Voice-to-Text Transcription** | Belongs to **Voice & Speech Service** (orchestrated by **Conversation & Pandit Brain Service**); gateway passes voice note **Media ID**s in order. |
| **Text Splitting, Multi-Bubble Pacing & Persona Restyling** | Belongs to **Conversation & Pandit Brain Service**; gateway delivers text as given. |
| **Keyword & Command Detection** *(e.g., "stop", "human", "text only", self-harm, chain messages)* | Gateway stays 100% unaware of message meaning; handled by **Conversation & Pandit Brain Service**. |
| **Payment Screenshot Detection & Payment QR Images** | Inbound images and outbound payment QR images are excluded from v1; payment links belong to **Orders, Payments & Credits Service** and **Conversation & Pandit Brain Service**. |
| **Mobile App Channel & Push Notifications** | Excluded from v1; future channel adapters plug in cleanly post-v1. |
| **Login-via-WhatsApp (`LOGIN <code>`) Handoff** | Excluded from v1. |
| **WhatsApp Templates (Outside 24h Window)** | Not required for v1; 24-hour window only. |
| **Quoted Messages, Image Captions (Inbound) & Outbound Reactions** | Not required for v1. |
| **Flood Reassurance ("I'm Listening") Notice** | Not required for v1. |

---

## 7. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs for future operations tooling:
- **Access Mode:** Switch between *Everyone* (default) and *Approved List Only*, and manage the **Uniform Blocklist**, **Allowlist**, and **Test Accounts**.
- **Global Pause:** Toggle pause on/off, customize the pause notice, and tune the **active-session time window** (default: **15 minutes**).
- **Burst Settling Timings:** Toggle burst combining on/off, tune quiet-wait durations (`6s` / `12s` / `18s` / `34s`), and tune the **maximum burst cap** (default: **60 seconds** or **5 items**).
- **Gateway Notices:** Customize polite user-facing messages for unsupported media, oversized text, stuck voice notes (stuck threshold default **6 minutes**, started after burst forwarding, configurable strictly above Voice & Speech's STT retry window), notice rate-limit cooldown (default **5 minutes**), and pause notices.

---

## 8. Edge Cases & Expected User Experience

1. **Blocked user messages from WhatsApp:** Silently ignored at the door before reaching any internal microservice.
2. **User sends a text, then a voice note, then another text within 10 seconds:** Gateway waits until the quiet window settles (or the 60s / 5-item cap is hit), then delivers all three items together in exact order (*Text 1 → Voice 1 → Text 2*) as one turn.
3. **User sends a photo or location pin:** Receives a polite message asking them to type or speak instead; internal services are never burdened.
4. **User replies after 24 hours have passed on WhatsApp, or an internal service tries to send a late message:** Outbound attempts after 24 hours are blocked cleanly (`Window Closed`); once the user sends a new message, the 24-hour window reopens automatically.
5. **Temporary network hiccup while sending a reply:** Marked as *Uncertain* rather than blindly resent, avoiding duplicate replies to the user and logging an operational alert.
6. **User sends a sticker or emoji reaction:** Silently ignored so it does not interrupt the conversation or trigger an unnecessary reply.

---

## 9. Acceptance Criteria (Definition of Done for v1)

- [ ] Any internal microservice can receive turns, send text/voice/image/interactive messages, trigger typing, check reachability, acknowledge processed voice turns, and read delivery statuses via sync REST without any WhatsApp-specific knowledge.
- [ ] WhatsApp works end-to-end for all supported inbound and outbound message types, with clean adapter boundaries for future channels.
- [ ] Uniform blocklist, allowlist, and global pause (with 15-minute active-session window) block unauthorized/paused traffic before it reaches any internal microservice.
- [ ] Rapid text and voice bursts from a user are combined into a single turn with exact message order preserved, bounded by the 60-second / 5-item cap, with zero transcription or keyword inspection inside the gateway.
- [ ] Stuck-voice 6-minute timer starts after burst forwarding and clears immediately when `Conversation & Pandit Brain Service` calls `Acknowledge Turn / Voice Processed`.
- [ ] Unsupported inbound media (photos, files, videos, locations) receive a polite gateway reply, and stickers/reactions are silently ignored.
- [ ] Outbound messages outside WhatsApp's 24-hour window are consistently blocked and reported back as `Window Closed`.
- [ ] Duplicate inbound deliveries are ignored, and uncertain outbound sends are never blindly retried.
