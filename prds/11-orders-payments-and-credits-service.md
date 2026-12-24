# Product Requirements Document (PRD): Orders, Payments & Credits Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Unified Product Catalog & Pricing, Configurable Discount Engine, Universal Credit Wallet & Ledger, Clickable Payment Links & UPI Deep Links (Payment-Mode Agnostic), Automatic & Manual Payment Verification, Order Tracking, Payment History, Holds & Refunds

---

## 1. Overview & Vision

The **Orders, Payments & Credits Service** is the single, authoritative home for all money, pricing, discounts, orders, and user credits across the entire application.

Its core mission is to act as a **strict, self-contained interface** for every other service—especially the **Conversation & Pandit Brain Service**—so that no calling service ever needs to know how pricing, discounts, credit balances, or payment modes work, and **no other service can ever modify, bypass, or impact a user's credit balance**.

Four guiding principles define this service:
- **Single Source of Truth for Credits:** Every credit earned, granted, held, spent, expired, reversed, or refunded is controlled exclusively by this service through one consistent credit ledger.
- **Universal Credit Currency (Extensible to Hybrid):** In v1, users purchase **universal credits** using real money and spend those credits on every active v1 billable action (readings, 2nd+ birth-detail edits, and unlocking additional family profiles — with the catalog config-extensible for future reports post-v1). The design cleanly leaves room to plug in **time-based daily passes** (with automatic fallback to wallet credits once a daily limit is reached) in a future version.
- **Payment-Mode Agnostic & Channel-Neutral:** All callers (WhatsApp in v1, extensible to future channels post-v1) see the same configurable catalog and pricing via sync REST APIs (with strict internal **Controller / Caller / Worker** separation). Whether payment completes via **Razorpay** or **manual verification**, calling services never see or care about the payment method.
- **Standalone & Future-Admin Ready:** Operates cleanly without an Admin service using safe defaults and a pluggable alert sink, while keeping all catalog, history, adjustment, and manual-approval endpoints exposed and ready for future operations tooling.

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **Unified Configurable Product Catalog & Pricing** | **Included (v1)** | One consistent catalog containing real-money **credit packs** and credit-priced **v1 billable actions** (config-extensible for future reports). Prices, credit amounts, reference prices, and visibility are configurable anytime. |
| **Universal Credit Currency & Single Ledger** | **Included (v1)** | Real money buys universal credits; universal credits buy all v1 billable tasks (questions, 2nd+ birth edits, unlocking extra profiles; config-extensible for future reports). Cleanly extensible to a **hybrid daily-pass + wallet** model later. |
| **Welcome Credits for New Users** | **Included (v1)** | New users receive configurable **welcome credits** lazily on first `Check Entitlement` / wallet access (default equivalent to 1 initial overview) so even free usage runs strictly through the exact same credit-ledger check, hold, commit, and release flow. |
| **Configurable Discount Rule Engine** | **Included (v1)** | Supports **time-based** offers (limited-time/festival windows) and **user-focused** offers (first-time buyer, loyal/returning user, promo/referral codes) with **selective stacking** (each rule marked stackable or non-stackable). |
| **Non-Expiring Credits (Expiry-Ready)** | **Included (v1)** | Credits **do not expire** by default in v1, while cleanly supporting optional per-pack / per-grant expiry dates (using oldest-expiring credits first) when enabled in the future. |
| **Clickable Payment Links & UPI Deep Links** | **Included (v1)** | Creates clickable payment requests (**Razorpay payment links** or **UPI deep links**; QR image delivery is excluded from WhatsApp v1) behind one payment-mode-agnostic interface. |
| **Automatic & Manual Payment Verification** | **Included (v1)** | Supports **Razorpay** (automatic webhook confirmation) and **Manual Verification** (user claim with **unique UTR / transaction reference only** — no inbound screenshots in v1, operator approval via API/3-day approval link, and 72h auto-expiry of unverified claims). |
| **Credit Hold, Commit, Auto-Release & Refunds** | **Included (v1)** | Holds credits while an answer is prepared (including atomic `profile_unlock + reading` holds for a new family profile's first reading), prevents duplicate concurrent charges, commits on Part 1 `Accepted` / optimistic `Uncertain`, automatically releases on failure/crisis/orphan-timeout, and supports operator-initiated refunds/reversals with a recorded reason. |
| **Order Tracking & Payment History** | **Included (v1)** | Tracks real-money credit purchase orders and credit-spent service orders end-to-end, with a complete audit trail and clear customer-facing payment & credit history. |
| **Time-Based Daily / Unlimited Passes (Hybrid Mode)** | **Future Extension** | Not active in v1, but architecture must cleanly accommodate time-limited daily allowances (checked first, falling back to wallet credits when daily limit is hit). |
| **Live Consultation Bookings** | **Out of Scope (v1)** | Slot selection, pandit assignment, calendar blocking, meeting links, and call tracking are deferred to a later version. |
| **Automated Bank/UTR Check & Screenshot OCR** | **Out of Scope (v1)** | Manual payments are verified by Admin; automated bank-statement matching or screenshot reading is not part of v1. |
| **Auto-Renewing Subscriptions** | **Out of Scope (v1)** | No automatic recurring billing in v1. |

---

## 3. Common Service Interface (Payment-Mode & Channel Agnostic)

This service acts as a **black box** to the Conversation & Pandit Brain Service and every other caller. No calling service can directly read/write balances, calculate prices, or choose payment providers.

### What Enters This Service (Requests From Callers — Sync REST in v1)
1. **Check Entitlement / Quote Action:** Caller asks whether a specific `user_id` can perform a billable action (e.g., *initial overview, deep question, 2nd+ birth-detail edit, unlock family profile*, or future reports)—without naming prices or credit rules. If this is the user's first wallet access, this service **lazily initializes their wallet and grants welcome credits** once. Returns *eligible* or *not eligible* (along with what is needed).
2. **Reserve (Hold) Credits (`idempotency_key` Required):** Caller requests to hold the required credits (after optional Paid Probe completes) with a mandatory caller-provided **`idempotency_key`** (`turn_id` / `request_id`) to guarantee zero double-holds on retries. For the first reading on a new family profile, `Reserve Hold` atomically holds **`(profile_unlock + reading)`** together so both commit or release atomically.
3. **Refresh / Heartbeat Hold, Commit, or Release Hold (`idempotency_key` Required):** Caller refreshes/heartbeats an active hold while healthy preparation is progressing, notifies **Commit** once Part 1 is `Accepted` (or optimistically on `Uncertain`), or notifies **Release Hold** on pre-send failure / cancellation / no-charge safety turn.
4. **Get Available Offers / Catalog:** Exposed and future-ready endpoint returning personalized credit pack options (with applicable discounts already calculated) or credit-priced services—never revealing internal discount logic.
5. **Start Payment Flow / Resend Payment Request:** Caller triggers a real-money credit pack purchase on behalf of the user (or asks to resend an active payment link). This service chooses the active payment mode and returns structured offer and clickable **payment link / UPI deep link** data *(no QR images in v1)*, which `Conversation & Pandit Brain Service` renders in Pandit ji's tone and locked language.
6. **Spend Credits on a Non-Reading Order (`idempotency_key` Required):** Caller requests to unlock an additional family profile (or future report) using the user's universal credit balance.
7. **Submit Manual Payment Claim:** `Conversation & Pandit Brain Service` (via a lightweight, non-interrupting UTR collection side-flow) submits the user's manual payment claim with their **UTR / transaction reference** (no screenshot upload in v1). Enforces **unique UTR per non-rejected claim**.
8. **Admin-Ready Actions:** Exposed endpoints for catalog items, prices, discount rules, manual payment approvals/rejections (or 3-day secure approval links), manual credit adjustments, and refunds/reversals.
9. **View History & Balance:** Exposed endpoint for `Conversation & Pandit Brain Service` (balance check) and future Admin dashboards to read a user's current credit balance, order status, and payment/credit history.

### What Leaves This Service (Signals / Notifications)
1. **Payment Confirmed Signal (to `Conversation & Pandit Brain Service` Only):** Notifies **only the Brain Service** (never messaging users directly, preserving Brain as the sole speaker) when a real-money payment is verified (automatically or manually) so Pandit ji can check reachability and warmly acknowledge/continue the consultation.
2. **Credits Released / Refunded Signal (to `Conversation & Pandit Brain Service` Only):** Notifies the **Brain Service** only, carrying **`hold_id`**, **`release_reason`** (`caller_release` / `timeout_auto_release` / `admin_refund`), and **`event_id`** so the Brain can check reachability and send a single warm Pandit ji update without duplicating in-turn notices.
3. **Manual Claim Pending / Expiring Alert (Pluggable Alert Sink):** Emits an operational alert when a user submits a manual payment claim requiring verification.

---

## 4. Functional Requirements

### 4.1 Unified Product Catalog & Pricing
- **Single Source of Truth:** Maintains one consistent catalog across WhatsApp (v1) and any future channel—eliminating split pricing or conflicting pack names.
- **Two Clear Sides of the Catalog:**
  1. **Credit Packs (Purchased with Real Money):** Configurable packs that add a set number of universal credits to the user's wallet (e.g., starter/single-question equivalent pack, multi-question value pack, larger bundle pack), with optional crossed-out reference price (MRP), badge (*"Most Popular"*), description, and active/inactive toggle.
  2. **Billable Actions & Services (Purchased with Universal Credits):** Every chargeable item carries a configurable **credit cost**:
     - Deep astrology question / reading
     - Initial free overview *(covered by welcome credits for new users)*
     - 2nd+ post-confirmation birth-detail edit *(defaults to the same credit cost as 1 standard question)*
     - Unlocking an additional family/other-person profile *(configurable one-time credit cost)*
     - *(Future / Extensible — Post-v1):* Full downloadable reports (Complete Kundli, Kundli Milan, Marriage Timing, Career & Money, Varshphal, Gemstone & Upay, Shubh Muhurat) and new features can be enabled purely via catalog configuration.
- **Live Price Updates Without Disruption:** Changing a pack price or action credit cost in Admin applies to *new* quotes/orders going forward. Quotes already locked for an active checkout or previously completed orders remain unaffected.

---

### 4.2 Universal Credit Currency & Ledger (Extensible to Hybrid)
- **One Universal Wallet per User:** Every user has a single credit balance tracked strictly inside this service.
- **Every Change Is Recorded as a Ledger Entry:** No balance is ever overwritten directly. Every movement creates a permanent entry recording *what happened, how many credits moved, why, who/what triggered it, and when*:
  - Welcome credit grant (new user)
  - Credit pack purchase (verified real-money payment)
  - Bonus / Admin credit adjustment (with mandatory reason)
  - Credit hold (temporary reservation while preparing an answer/report)
  - Credit commit (finalized charge on delivery)
  - Credit release (automatic return on failure, timeout, or crisis/no-charge turn)
  - Refund / reversal (Admin-initiated reversal with mandatory reason)
  - *(Future)* Expiry deduction
- **Non-Expiring Default (Expiry-Ready):** All granted credits default to **never expire** in v1. Each credit grant still supports an optional expiry date so that if future packs or promotional grants expire, the service consumes **oldest-expiring credits first** automatically without changing how callers interact with it.
- **Strict Isolation:** Calling services cannot pass a custom balance, override a credit cost, or force a deduction. They only ask this service to check, hold, commit, or release.
- **Future Hybrid Extensibility (Daily Pass Overlay):** The entitlement check is intentionally structured as an ordered check so a future **time-based daily pass** (e.g., 5 questions/day for 30 or 90 days) can be inserted *before* the wallet check—and if the daily limit is reached, automatically **fall back to the user's universal wallet credits** instead of blocking them.

---

### 4.3 Welcome Credits, Birth-Detail Edits & Family Profiles
All three rules run strictly through the universal credit ledger:

1. **Welcome Credits for New Users (Lazy Initialization):**
   - Every new user automatically receives configurable **welcome credits** once — granted **lazily on their first `Check Entitlement` / wallet access** (default: equivalent to **1 initial overview**; configurable for future campaigns).
   - Welcome credits are **never** consumed by safety/crisis turns or hard refusals, and are protected by the same hold/release rules as paid credits.
2. **Post-Confirmation Birth-Detail Edits:**
   - Before confirming birth details, edits are free and do not touch this service.
   - After confirmation, each user gets **1 free edit** (configurable).
   - Every **2nd+ post-confirmation edit** is checked against the user's credit wallet and costs the **same as 1 standard question** (configurable). If the user lacks enough credits, this service signals *not eligible* and offers a credit pack purchase.
3. **Family / Other-Person Profiles:**
   - The user's **first (primary) profile** needs no unlock fee.
   - Each **additional person's profile** requires a configurable **one-time unlock cost in credits** before readings can run on that profile. To avoid slowing down the user's query, the unlock cost + reading credit are checked and deducted **inline** when delivering the first reading + Kundli chart image for that profile (only pausing to offer credit packs if credits are insufficient).
   - Once unlocked, **every reading** on that profile consumes normal question credits from the user's universal wallet (preventing exploitation of welcome/free readings by switching people).

---

### 4.4 Configurable Discount Rule Engine (Selective Stacking)
This service owns a clean, Admin-configurable discount engine applied automatically when quoting credit packs or credit-priced actions:

- **Discount Types Supported:**
  - **Time-Based Offers:** Active only between configured start and end dates/times (e.g., festival or weekend campaigns).
  - **User-Focused Offers:** Eligibility based on user attributes or history, such as:
    - First-time buyer discount (locked once offered to a user so the promised price stays honored during checkout)
    - Returning / loyal buyer rewards
    - Future pass-holder percentage discounts on reports
    - Promo / referral codes (when enabled)
- **Selective Stacking Rules:**
  - Every discount rule explicitly carries a **Stackable** vs. **Non-Stackable** setting.
  - **Non-Stackable (Exclusive) Rules:** Cannot combine with other offers; if multiple non-stackable rules qualify, the service applies the configured priority or the single **best discount for the user**.
  - **Stackable Rules:** May combine with other eligible stackable rules (and/or a non-stackable base offer only if explicitly permitted by rule configuration).
  - **Safety Floor:** Final payable amount or credit cost can never drop below zero (or a configured minimum floor).
- **Transparent Recording:** Every order records *which* discount(s) were applied, the original price, the discount amount, and the final price—so Admin and users always see why a price was charged.

---

### 4.5 Creating Payment Requests (Clickable Links Only in v1 — Payment-Mode Agnostic)
When a user needs more credits (or explicitly asks to pay, see plans, or resend a link), this service handles the entire payment request creation:

- **Two Active Payment Modes in v1 (QR Image Delivery Excluded from WhatsApp v1):**
  1. **Razorpay Mode:**
     - Generates a clickable **Razorpay payment link** (with UPI/card/netbanking options hosted on Razorpay).
     - Reuses an active, unexpired payment link for the same user and pack within a configurable reuse window (default: **30 minutes**) rather than creating unnecessary duplicates.
     - Uses short, human-friendly customer reference codes so links stay clean and traceable.
     - **Razorpay Outage Behavior:** Configurable **Razorpay → Manual UPI auto-fallback toggle** (default: **OFF** — returns `Payment Provider Unavailable` and emits an operational alert so operations isn't unexpectedly flooded with manual claims).
  2. **Manual Verification Mode (UPI Deep Link):**
     - Provides a clickable **UPI deep link** pre-filled with the exact amount and short order reference *(static QR image sending is excluded from WhatsApp v1)*.
     - Gives the user a clear way to mark *"I have paid"* with their UTR (manual claim).
- **Mode Switching:** Active payment modes can be switched or prioritized via configuration without affecting the Brain Service or user conversation logic.

---

### 4.6 Verifying Payments (Automatic & Manual Verification)

#### A. Automatic Verification (Razorpay)
- Automatically verifies completed payments via **instant gateway confirmation** (Razorpay payment webhooks).
- **Duplicate Protection:** Each real-money payment can only fulfill and grant credits **once**, even if multiple confirmation signals arrive simultaneously.
- If crediting temporarily fails after payment succeeds, the payment remains marked as needing retry—never silently dropped or double-credited.

#### B. Manual Verification (Operator-Approved, Unique UTR Only)
- When a user pays via UPI and submits a claim:
  - The user provides their **transaction reference (UTR)** (via the Brain's non-interrupting UTR side-flow). Payment screenshot uploads are **not** included in v1.
  - **Unique UTR Protection:** Enforces **unique UTR across all non-rejected claims**: if the same user resubmits their own pending UTR, returns the existing pending claim idempotently; if a different user submits an already-pending or already-approved UTR, rejects with **`Duplicate Claim / UTR`** and emits an operational alert.
  - Moves the order to **Pending Verification** and emits an operational alert (and/or time-limited **3-day / 72-hour** secure approval link).
  - Operator reviews the claim against the actual bank/UPI statement and chooses **Approve** or **Reject** (via API or secure approval link, with optional rejection note).
  - **Auto-Expiry of Stale Claims:** Unverified pending claims automatically move to **Expired** after a configurable window (default: **72 hours**, matching the approval-link validity).
- **On Verification (Both Modes):**
  - Credits are granted to the user's universal wallet in one atomic step.
  - The permanent payment history record is written.
  - The **Payment Confirmed Signal** is sent strictly to **Conversation & Pandit Brain Service** so Pandit ji can check reachability and warmly thank the user.

---

### 4.7 Credit Holds, Heartbeat, Auto-Release & Refunds
- **Single Active Hold Protection & Idempotency:** Prevents a user from accidentally triggering two simultaneous paid answers when one is already being prepared (`Hold Already Active`), and requires a caller-provided **`idempotency_key`** on all credit mutations (`Reserve Hold`, `Commit`, `Release Hold`, `Spend Credits`).
- **Hold While Preparing (With Active Heartbeat):** Before a billable answer begins (reserved **after** the optional Paid Probe completes), the exact credit cost is placed on **hold**. While healthy preparation is actively progressing, the caller refreshes/heartbeats the hold so normal latency never falsely cancels a working reading.
- **Commit on Dispatch:** Once the Brain confirms Part 1 is **`Accepted`** (or optimistically on **`Uncertain`**), the held credits are permanently deducted.
- **Automatic Release (No Charge / Orphan Safety Net):** Held credits are immediately released back to the user's wallet whenever:
  - Answer generation fails before Part 1 is accepted
  - The request is classified as a **no-charge turn** (self-harm/crisis, domestic violence, hard refusal, safety boundary)
  - The hold receives **no heartbeat or completion update** beyond the **configurable auto-release timeout** (default: **10 minutes** — acting as an orphan/crash safety net)
  - When released due to failure/timeout, this service emits the **`Credits Released / Refunded Signal` to `Conversation & Pandit Brain Service` only** (carrying `hold_id`, `release_reason`, and `event_id`).
- **Owner-Initiated Refunds & Credit Reversals:**
  - Exposed admin-ready API allows issuing a **full or partial credit reversal** or recording a **real-money refund** for a completed order with a mandatory **recorded reason**.
- **Financial Ledger Retention (PII Baseline — Pending Legal Review):** On manual user-data deletion in v1, financial ledger and payment records are retained in **anonymized** form for accounting integrity.

---

### 4.8 Order Tracking & Payment History
- **Real-Money Credit Purchase Orders Track:**
  - Clear lifecycle: *Created → Pending Verification (manual) / Awaiting Payment → Paid (Credits Granted)* or *Rejected / Expired / Refunded*
  - User, channel of origin, pack purchased, credits granted, original price, discount(s) applied, final amount paid, payment mode, verification source (automatic gateway vs. Admin), reference ID / UTR (if manual), timestamps, and refund notes.
- **Credit-Spent Service Orders Track:**
  - Clear lifecycle: *Held → Preparing → Delivered (Committed)* or *Released (Failed / Timed Out / No-Charge)* or *Reversed*
  - Action/product type (question, report, 2nd+ birth edit, profile unlock), target profile, credits spent, discount applied (if any), and timestamps.
- **Customer-Facing History:** Shows a clear, human-readable timeline of:
  - Current **available credits** (and held credits, if any)
  - Past **payments** (status, amount paid, credits received, payment method, receipt/reference, applied discounts)
  - Past **credit usage & returns** (spent on what, released/refunded credits, and notes)
- **Admin Reporting:** Tracks daily/weekly/total verified revenue, pending manual claims, credits granted vs. spent vs. refunded, and top-selling packs/services (exposed via admin-ready APIs).

---

### 4.9 Standard Status Vocabulary

Every operation returns a standardized status code so calling services never guess how to handle errors:

| Status | Meaning | Expected Caller Action (Outside This Service) |
| :--- | :--- | :--- |
| **Success** | Entitlement verified, hold placed/refreshed/committed/released, link generated, or claim recorded. | Proceed normally with the returned payload. |
| **Insufficient Credits** | User lacks enough universal credits for the requested action. | Trigger `Start Payment Flow` and present offer in Pandit ji's tone. |
| **Hold Already Active** | Another credit hold is currently active for this user (Single Active Hold Protection). | Queue or ask user to wait politely; do not double-charge. |
| **Hold Expired / Not Found** | Referenced `hold_id` does not exist or already auto-released. | Abort outbound dispatch of unpaid reading and apologize warmly. |
| **Duplicate Claim / UTR** | Submitted UTR already exists on another user's pending/approved claim (same-user resubmission returns existing pending claim idempotently). | Inform user cleanly and emit an operational alert. |
| **Invalid Input** | Missing `idempotency_key`, unknown action/pack ID, or malformed UTR/amount. | Fix caller input or ask user to re-enter valid UTR. |
| **Payment Provider Unavailable** | Razorpay API unreachable/failed (and Razorpay→Manual fallback toggle is OFF). | Ask user to try paying again shortly and emit an operational alert. |
| **Service Disabled** | Service or payment mode is manually paused in configuration. | Pause billable action gracefully and emit an operational alert. |

---

## 5. End-to-End Flow Overview

```mermaid
flowchart TD
    REQ["Brain / Caller requests: Check Entitlement for Action"] --> BAL{"Enough Universal Credits?\n(or Future Daily Pass?)"}

    BAL -- Yes --> HOLD["Place Credit Hold\n(Single-Flight Guard + Idempotency Key)"]
    HOLD --> PREP["Caller Prepares Reading / Edit\n(Refreshes Hold Heartbeat While Active)"]
    PREP -- Part 1 Accepted / Uncertain --> COMMIT["Commit Held Credits\n+ Record Order & Ledger Entry"]
    PREP -- Failed / Orphan Timeout / No-Charge --> REL["Auto-Release Held Credits\n+ Signal Brain Only"]

    BAL -- No --> OFFER["Apply Active Discounts\n(Time-Based + User-Focused + Stacking)"]
    OFFER --> PAYMODE{"Active Payment Mode"}

    PAYMODE -- Razorpay --> RZP["Create Clickable Razorpay Payment Link\n(30-min Reuse Window)"]
    RZP --> RZPV{"Razorpay Webhook"}
    RZPV -- Verified --> GRANT["Grant Credits Once\n+ Record Payment History\n+ Signal Brain Only"]

    PAYMODE -- Manual UPI --> MAN["Show Clickable UPI Deep Link\n+ Claim Option (Unique UTR Only)"]
    MAN --> CLAIM["Order -> Pending Verification\n+ Alert Ops / 72h Approval Link"]
    CLAIM -- Approved --> GRANT
    CLAIM -- Rejected / Auto-Expires (72h) --> CLOSED["Mark Rejected / Expired\n(No Credits Granted)"]

    GRANT --> RESUME["Brain Acknowledges Payment\n& Continues User Consultation"]
```

---

## 6. Explicitly Out of Scope (v1) & Service Boundaries

| Responsibility | Owned By (Not This Service) |
| :--- | :--- |
| Conversation flow, probing, persona, safety detection, deciding *when* to ask a billable question, chat archives & birth profiles | **Conversation & Pandit Brain Service** |
| Generating birth charts & Kundli visuals | **Astrology & Kundli Service** |
| Sending WhatsApp messages & formatting buttons | **Messaging Gateway Service** |
| Storing media files & temporary internal links | **Media & Storage Service** |
| Timed abandoned-payment nudges and follow-up reminders | *Post-v1 — Deferred* |
| Downloadable PDF/HTML reports, Mobile App checkout, & Payment QR image delivery | *Post-v1 — Deferred* |
| Admin UI screens (this service exposes admin-ready APIs and runs standalone in v1) | *Post-v1 — Deferred* |
| **Live consultation bookings** (slot picking, pandit assignment, calendars, call links) | *Deferred — Not in v1* |
| **Automated UTR/bank matching & screenshot OCR** | *Deferred — Not in v1* |
| **Auto-renewing recurring subscriptions** | *Deferred — Not in v1* |

---

## 7. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **Catalog & Credit Packs:** Add/edit/pause packs, real-money prices, reference prices (MRPs), credit quantities, badges, and display order.
- **Action Credit Costs:** Credit cost for deep questions, 2nd+ post-confirmation birth-detail edits, unlocking additional family profiles, and future report types.
- **Welcome & Free Allowances:** Welcome credits granted lazily to new users (default: 1 overview equivalent) and free post-confirmation edit count (default: `1`).
- **Discount Rules:** Create/edit/schedule **time-based** and **user-focused** discounts, toggle **stackable vs. non-stackable**, set priority/tie-break rules, and configure minimum payable floor.
- **Credit Expiry Settings:** Global default (`non-expiring`), plus optional per-pack / per-grant expiry days for future campaigns.
- **Payment Modes:** Active mode selection (Razorpay, Manual UPI, or both), Razorpay→Manual auto-fallback toggle (default: **OFF**), UPI details, payment link reuse window (default: **30 minutes**), and manual approval-link validity (default: **3 days / 72 hours**).
- **Manual Claim Expiry:** Hours before an unverified pending manual claim auto-expires (default: **72 hours**, matching the 3-day approval-link validity).
- **Hold Auto-Release Timeout:** Minutes without a heartbeat or completion update before an orphaned hold automatically releases held credits (default: **10 minutes**).

---

## 8. Edge Cases & Failure Fallbacks

| Scenario | Expected User Experience |
| :--- | :--- |
| **User taps twice / sends two questions at once** | Second request waits politely (`Hold Already Active`); credits are **never** held or charged twice for the same moment. |
| **Caller retries a credit API call after a network hiccup** | Mandatory `idempotency_key` guarantees the hold, commit, release, or spend executes **at most once**. |
| **Answer generation fails or crashes (orphan hold)** | Held credits automatically release immediately on failure (or after 10 minutes without heartbeat), emitting `Credits Released / Refunded Signal` to Brain only. |
| **Safety/crisis or hard-refusal message** | Never holds or deducts credits (even welcome credits). |
| **Duplicate payment confirmation arrives from Razorpay** | Idempotent protection grants credits **exactly once** and logs the duplicate safely. |
| **Payment succeeds at Razorpay, but crediting hits a temporary error** | Payment is preserved and retried automatically; operational alert is emitted so the user is never left short. |
| **User submits the same UTR twice, or another user submits an existing UTR** | Same user resubmitting a pending UTR receives their existing pending claim idempotently; a different user submitting an already-pending/approved UTR is rejected with `Duplicate Claim / UTR` + operational alert. |
| **User replies with a UTR or says "I have paid" without tapping the claim button** | Brain forwards it via `Submit Manual Payment Claim` to create/link the pending verification claim for review against the actual bank receipt. |
| **Unverified manual claim sits untouched past 72h expiry window** | Auto-marks as **Expired** to keep the queue clean; if money actually arrives later, an operator can still grant credits manually with a note. |
| **Price changes while a user is mid-checkout** | The user's already-created active payment link honors the quoted price until that link expires. |
| **Multiple discounts qualify at once** | Engine deterministically applies stackable offers and picks the best/highest-priority non-stackable offer—never charging below zero. |
| **User requests a refund or had a mistaken purchase** | Operator issues a credit reversal or records a real-money refund via admin-ready API with a mandatory reason; history reflects the exact adjustment. |

---

## 9. Acceptance Criteria (Definition of Done for v1)

1. **Strict Credit Isolation:** No service outside this service can create, modify, deduct, or bypass user credits or prices.
2. **Channel-Neutral & Payment-Mode Agnostic:** Callers interact through one uniform sync REST interface (WhatsApp in v1, extensible to future channels), see one consistent catalog/pricing, and never depend on whether Razorpay or manual verification is active.
3. **Universal Credit Currency Working End-to-End:** Real money purchases credit packs via clickable payment links / UPI deep links; universal credits pay for questions, 2nd+ birth-detail edits, and additional family profile unlocks (with catalog extensible for future reports).
4. **Welcome Credits & Anti-Exploitation Rules Enforced:** New users receive configurable welcome credits lazily on first access; 1st post-confirmation birth edit is free (2nd+ costs credits); additional family profiles require a one-time credit unlock and consume credits per reading.
5. **Discount Engine With Selective Stacking:** Supports time-based and user-focused rules, honors stackable vs. non-stackable flags accurately, and records applied discounts on every order.
6. **Non-Expiring Credits, Expiry-Ready:** Credits do not expire by default in v1, while cleanly supporting optional per-grant expiry dates and oldest-expiring-first use when turned on later.
7. **Reliable Automatic & Manual Verification:** Razorpay payments verify automatically without double-crediting; manual UPI claims enforce unique UTR per non-rejected claim, operator approval/rejection, and 72h auto-expiry (no screenshot upload or QR images in v1).
8. **Safe Holds, Heartbeat, Idempotency & Refunds:** Concurrent holds are blocked (`Hold Already Active`); all credit mutations honor `idempotency_key`; active heartbeats protect healthy slow runs while 10-minute orphan auto-release and failure releases return credits safely; signals go to Brain only.
9. **Standard Status Vocabulary & Complete Audit Trail:** All error states return standardized status codes (§4.9), and every credit movement, order state change, discount, payment mode, verification source, and refund is recorded accurately (with anonymized ledger retention on manual deletion).
10. **Clean Extension Point for Hybrid Passes:** A future time-based daily pass (with fallback to wallet credits) can be introduced without breaking existing callers or rewriting the core ledger.
