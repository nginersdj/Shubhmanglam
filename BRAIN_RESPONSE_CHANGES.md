# Conversation Brain Response Changes

> **Status:** Running Change Notes (no code edited yet)  
> **To implement later:** Use `/change` so each change goes through specs and planning before touching code.  
> **Flow being walked through:** `goal_guided` (brand-new user, `hinglish`)

---

## 1. JSON-Driven Interactive Buttons

### Goal
Control WhatsApp interactive buttons **purely through JSON**, without editing Python code for each new button prompt:
- **Which** messages are sent as interactive buttons (vs plain text).
- **What** each button looks like (label/title per language: `hinglish`, `hindi`, `english`, plus optional body text).
- **What** each button means when tapped (action/semantic intent such as `yes` / `accept`, `no` / `decline`, `confirm`, `cancel`, `fix`, language choice, etc.).

## Current State (Verified)
Today, buttons are **partially** JSON-backed:
- **Labels only** live in `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (`gates.button.confirm`, `gates.button.cancel`, `gates.button.fix`, `gates.button.lang_english`, `gates.button.lang_hindi`, `gates.button.lang_hinglish`).
- **Button builders** (which message gets buttons and what IDs are sent) are hardcoded in `services/conversation-brain/src/conversation_brain/domain/copy/buttons.py`:
  - `precautionary_button_items` (`precautionary_confirm`, `precautionary_cancel`)
  - `birth_readback_buttons` (`birth_confirm`, `birth_fix`)
  - `language_switch_buttons` (`lang_switch_english`, `lang_switch_hindi`, `lang_switch_hinglish`)
- **Consent (`gates.consent.prompt`)**:
  - **Receiving** button taps already works in `services/conversation-brain/src/conversation_brain/domain/priority_gates.py` (`_CONSENT_ACCEPT_IDS`: `consent_accept`, `agree`, `accept_terms`; `_CONSENT_DECLINE_IDS`: `consent_decline`, `decline`, `reject_terms`).
  - **Sending** consent buttons is **not wired up yet** (`consent_prompt` returns plain `reply_text` only, and `process_turn_use_case.py` sends `text=decision.reply_text` only).
- **Caching:** Copy JSON files are cached in-process via `@lru_cache(maxsize=1)` in `services/conversation-brain/src/conversation_brain/domain/copy/catalog.py`, so edits currently require restarting the `conversation-brain` API and worker processes.

## Proposed JSON Shape (Draft Concept)
Example of how a message entry could declare its buttons directly in JSON:

```json
{
  "gates.consent.prompt": {
    "hinglish": "Aage badhne ke liye kripya hamari Terms & Privacy Policy ko swikar karein.",
    "hindi": null,
    "english": null,
    "buttons": [
      {
        "id": "consent_accept",
        "meaning": "yes",
        "title": {
          "hinglish": "Yes, I agree",
          "hindi": null,
          "english": "Yes, I agree"
        }
      },
      {
        "id": "consent_decline",
        "meaning": "no",
        "title": {
          "hinglish": "No, I decline",
          "hindi": null,
          "english": "No, I decline"
        }
      }
    ]
  }
}
```

## Notes for Future Implementation
- Keep existing button IDs (`consent_accept`, `consent_decline`, `precautionary_confirm`, `precautionary_cancel`, `birth_confirm`, `birth_fix`, `lang_switch_*`) compatible with current gate/flow handlers.
- Validate `buttons` schema at catalog load time (unique `id`, allowed `meaning` values, non-empty fallback title in `hinglish`, WhatsApp button count/title length limits if enforced by `messaging-gateway`).
- Forward `interactive_payload` when `process_turn_use_case.py` sends non-continuing gate replies (like `consent_prompt`).

---

## 2. Mandatory Birth-Details Read-Back on `ready_for_confirm`

### Goal
Whenever all birth details (`display_name`, `birth_date`, `birth_time`, `birthplace`) are collected and `goal_guided` signals `"ready_for_confirm"`, **always** read back the extracted values (Name, Date of Birth, Time of Birth, Birthplace) and ask the user to confirm (with `Confirm` / `Fix` buttons) — never just ask *"Kya hum aage ki kundli vichar ke liye badhein?"* without showing the extracted details.

### Why Needed (Observed in Real Chat)
On `"Delhi"`, the LLM returned:
> *"Dhanyavaad Devansh ji. Aapka janam sthan Delhi prapt ho gaya hai. Kya hum aage ki kundli vichar ke liye badhein?"*

Without showing parsed date/time/place, the user cannot catch parsing mistakes (e.g., AM vs PM on `"12:49 dupair"`) before confirming the chart.

### Current State (Verified)
- `services/conversation-brain/src/conversation-brain/domain/prompts/templates/goal_guided_responder.md` (line 25) only says `"ready_for_confirm" when birth details are ready for read-back/confirmation` — it does **not** instruct the LLM to list all `collected_slots`.
- `services/conversation-brain/src/conversation-brain/application/process_turn_use_case.py` (lines 1550–1592) sets `confirmation_status = PENDING_CONFIRM` on `ready_for_confirm`, but does **not** attach `Confirm` / `Fix` buttons on that same turn because `allowed_buttons_for_goal("collect_birth_details")` returns `()` (`goal_guided_flow.py` lines 193–197).

### Options for Future Implementation
1. **Deterministic (recommended):** When `goal_signal == "ready_for_confirm"` transitions to `PENDING_CONFIRM`, send the fixed read-back template from `birth.json` with `Confirm` / `Fix` buttons immediately.
2. **Prompt-only:** Update `goal_guided_responder.md` to explicitly require reading back `display_name`, `birth_date`, `birth_time`, and `birthplace` on `ready_for_confirm`, plus allow `birth_confirm` / `birth_fix` buttons on that transition.

---

## 3. `goal_guided` Stuck in `PENDING_CONFIRM` After `"Confirm"` / `"Haan"`

### Bug Observed in Live Chat (`917042919762`)
1. User sent `"Delhi"` → bot didn't read back details.
2. User sent `"Haan"` → bot read back details (`5 April 2000, 12:49, Delhi`).
3. User sent `"Confirm"` → bot stayed in `goal_guided_responder.md` and replied *"Bahut achha Devansh ji. Aaiye ab aapke grahon ki sthiti aur vichar ki taraf aage badhte hain."* — **did NOT flip profile to `CONFIRMED` and did NOT ask a question**.
4. User sent `"Ji theek hai"` → bot finally asked what topic/worry to discuss.
5. User shared their real job problem (`"Ji meri naukri lgne mein samamsya chl rhi hai..."`) → **only then** did deterministic `BirthAndCityNode` trigger and send `birth.readback.summary` from `birth.json`:
   > *"Kripya apni janam details check kar lein: Date: 2000-04-05, Time: 12:49, Place: Delhi. Agar sahi hai toh aage badhein, ya Fix par tap karein."*

### Root Cause
`_node_goal_guided` in `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py` has no code that confirms the profile on text replies like `"Confirm"` / `"Haan"` while `confirmation_status == PENDING_CONFIRM`, so the user stays stuck in `PENDING_CONFIRM` until they tap a `birth_confirm` button or the turn falls back to `BirthAndCityNode`.

### Goal / Required Improvement
This UX must **not** happen in production. Improve it so that:
- Confirming via text (`"Confirm"`, `"Haan"`, etc.) or button (`birth_confirm`) while in `PENDING_CONFIRM` immediately flips `confirmation_status` to `CONFIRMED` and transitions to `PROBING` — **never** trap the user in a repeat-confirmation loop.
- Immediately after confirming, ask what topic/question the user wants to discuss (no dead-end reply without a question).
- Never ignore a user's real problem/worry message (like sharing job trouble) by responding with a robotic birth-detail read-back; always acknowledge the user's message empathetically first if any confirmation is still pending.
- Keep the overall transition tight: **collect details → single read-back with Confirm/Fix buttons → confirm once → immediately ask/probe the user's worry**.
- Never let the LLM attach a lone `Confirm` button (especially after the user already confirmed). In `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py` (lines 1581–1592), `selected_buttons` filters `birth_readback_buttons()` down to whatever subset the LLM returns — so when the LLM returned only `["birth_confirm"]`, the app sent a single `Confirm` button. Button pairs (`Confirm` + `Fix`) should be controlled deterministically (see §1).

---

## 4. `goal_guided` Infinite Loop — Never Triggers Free Reading

### Bug Observed in Live Chat (`917042919762`)
Across **13 turns**, after the user confirmed their birth details AND clearly explained their problem (*"meri naukri lgne mein samamsya chl rhi hai mai 6 mhine se koshish kr rha hun..."* and *"apply kr rha par kisi ka koi reply nhi aa rha"*), the bot kept replying with endless teasers from `goal_guided_responder.md`:
- `"Aaiye aapki naukri ki samasya par vistar se charcha shuru karte hain."`
- `"Aaiye aapki naukri ki samasya par aage charcha karte hain."`
- `"Aaiye dekhte hain graho ki sthiti kya kehti hai."`
- `"Devansh ji, aapki naukri ki sthiti aur graho ke adhyayan ke anusar aage ke margdarshan par charcha karein?"`

### Root Cause
- `GoalGuidedNode` intercepts every turn in `{BIRTH_COLLECTION, PROBING, POST_OVERVIEW}` (`goal_guided_flow.py` lines 31–37) **before** `ReadingNode` ever runs.
- `goal_guided_responder.md` (lines 23–26) only exposes `goal_signal` values `"continue"`, `"ready_for_confirm"`, and `"escalate_deterministic"` — there is **no explicit signal or rule** telling it when to hand off to `ReadingNode` (`free_reading.md`) once birth details are confirmed and the user has stated their worry.

### Goal / Required Improvement
- Once birth details are confirmed and the user has stated their question/worry (and probing is complete, or the user says `"Ji"` / agrees to proceed), **immediately trigger the free overview reading (`free_reading.md`)** instead of looping in teaser questions.
- Forbid dead-end teaser replies like *"Aaiye charcha shuru karte hain."* without either delivering the reading or asking a concrete next question.

---

## 5. Recommended Fix Plan — "Orchestrator = Brain, LLM = Warmth"

Use this summary when running `/change` to fix §1–§4 together cleanly.

### Core Principle
- **Orchestrator (Python + JSON)** owns state transitions, slot completeness, read-back, button pairs, topic locking, probing turn count, and when to start the reading.
- **LLM (`goal_guided_responder.md`)** only extracts slots (verified by code) and writes **one warm, empathetic Hinglish message** for the exact goal the orchestrator chose.

### Concrete Fixes
1. **Deterministic confirmation & button-tap handling (fixes §3)**
   - Handle `birth_confirm` / `birth_fix` buttons and confirm/decline text (`"Haan"`, `"Confirm"`, etc.) **before** `GoalGuidedNode` runs whenever `confirmation_status == PENDING_CONFIRM`.
   - Flip `PENDING_CONFIRM → CONFIRMED → PROBING` immediately on that same turn.
2. **Deterministic read-back with full button pair (fixes §2 + lone `Confirm` button)**
   - The moment all required slots (`display_name`, `birth_date`, `birth_time`, `birthplace` + lat/lng) exist, the orchestrator sets `PENDING_CONFIRM` and forces a read-back showing **Name, DOB, Time (AM/PM clear), and Place** with **both** `[Confirm]` and `[Fix]` buttons.
   - Never filter a button pair down to an LLM-chosen subset (`selected_buttons`).
3. **Deterministic reading trigger / hard cap on probing (fixes §4 infinite loop)**
   - Add an explicit probing turn limit (e.g., max 1–2 probing questions once `profile == CONFIRMED` and a worry is known).
   - Once the user has stated their worry and answered (or hit the cap / confirmed `"Ji"` to proceed), the orchestrator **directly invokes `ReadingNode` (`free_reading.md`)** instead of calling `GoalGuidedNode` again.
4. **Topic Lock / Single-Goal Focus (prevents rotating between topics)**
   - Pass `active_topic` + `current_step` + `must_ask_for` explicitly in `TurnBrief`.
   - Restrict the LLM to acknowledging the user's latest message + completing **only** `must_ask_for` (no switching topics or re-asking answered questions).
   - If the user shares an emotional worry while birth details are still pending, acknowledge it warmly in 1 line first, then return to `must_ask_for`.
5. **Reply Quality Guardrail (no dead-end / bad replies)**
   - On turns that expect user input (`collect_birth_details`, `confirm_birth_details`, `probe_worry`), validate the LLM reply before sending:
     - Must end with a question (`?`) / clear call to action.
     - Reject teaser-only dead ends (e.g., *"aaiye charcha shuru karte hain"*, *"aaiye dekhte hain graho ki sthiti"* with no reading and no question).
     - On failure, immediately fall back to the clean fixed JSON template (`birth.json` / `probing.json`).
6. **JSON-driven interactive buttons (fixes §1)**
   - Move button definitions (`id`, `meaning`, per-language `title`) into JSON (`gates.json` / copy catalog) so turning any message into buttons (including `gates.consent.prompt`) requires JSON edits only — no Python changes per prompt.
