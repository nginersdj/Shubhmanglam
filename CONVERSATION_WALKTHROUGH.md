# Conversation Walkthrough (`goal_guided` — Brand-New User, Hinglish)

> **Purpose:** Turn-by-turn map of the conversation showing what the user sends, what the bot replies, and which **prompt (`.md`)** or **fixed message template (`.json`)** to edit to change that response.  
> **Note:** Both `.md` prompts and `.json` templates are cached in memory (`@cache` / `@lru_cache`), so restart `conversation-brain` API and worker processes after editing.

---

## Turn 1 — Onboarding / Consent Prompt

- **Stage / Gate:** Pre-consent (`evaluate_priority_gates` runs before all flow nodes)
- **User message:** *(first WhatsApp message, e.g. `"Hi"` or `"Meri shaadi kab hogi?"`)*
- **Bot message *(verbatim fixed JSON)*:**
  > Aage badhne ke liye kripya hamari Terms & Privacy Policy ko swikar karein (reply 'Yes, I agree' ya 'No, I decline').
- **Source type:** Fixed JSON *(LLM is not called)*
- **File to edit:** `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (lines 57–61)
  - **Key:** `"gates.consent.prompt"` → `"hinglish"`
- **Triggered by:** `services/conversation-brain/src/conversation_brain/domain/priority_gates.py` (lines 297–304)
- **Related code (not `.md`/`.json`):**
  - Sending consent as interactive buttons instead of plain text is **not wired up yet** (see `BRAIN_RESPONSE_CHANGES.md` §1).
  - First question sent before consent is saved as `held_first_message` and replayed after consent is accepted.

---

## Turn 2 — Consent Accepted → `goal_guided` Starts (`collect_birth_details`)

- **Stage / Goal:** `BIRTH_COLLECTION` → `current_goal: "collect_birth_details"`
- **User message:** `"Haan"`
- **Bot message *(example LLM output — exact wording varies)*:**
  > Namaste ji! Swagat hai. Aapki kundli dekhne ke liye mujhe kuch basic details chahiye hongi — sabse pehle aap apna naam aur janam ki tareekh (date of birth) bata sakte hain?
- **Source type:** LLM prompt
- **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - Lines 6–7: persona, tone, language rule, `<= 70 words`, max 1 question
  - Lines 18–26: slot extraction rules, side-talk handling, safety rules, `goal_signal`
- **Other files involved on this turn:**
  - Accepted consent words regex: `services/conversation-brain/src/conversation_brain/domain/priority_gates.py` (`_CONSENT_ACCEPT_TEXT_RE`, lines 113–117)
  - Fallback if LLM fails: `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json`

---

## Turn 3 — Partial Birth Details (`display_name` provided)

- **Stage / Goal:** `BIRTH_COLLECTION` → `current_goal: "collect_birth_details"`
- **User message:** `"Ji Mera naam Devansh hai"`
- **Extracted slots:** `display_name: "Devansh"`
- **Still missing:** birth date (`birth_date`), birth time (`birth_time`), birthplace (`birthplace`) *(and `worry` / `relationship` if not yet stated)*
- **Bot message *(example LLM output — exact wording varies)*:**
  > Bahut achha Devansh ji! Ab kripya apni janam ki tareekh (date of birth) bata dijiye.
- **Source type:** LLM prompt (`goal_signal: "continue"`)
- **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - Lines 6–7: persona, tone, language rule, `<= 70 words`, max 1 question
  - Line 19: slot extraction rules (`display_name`, `relationship`, `birth_date`, `birth_time`, `birthplace`, `worry`)
- **Fallback if LLM fails:** `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json` (deterministic missing-field prompt)

---

## Turn 4 — Birth Date & Time Provided (`birth_date`, `birth_time`)

- **Stage / Goal:** `BIRTH_COLLECTION` → `current_goal: "collect_birth_details"`
- **User message:** `"Ji mera janam 5 april 2000 12:49 dupair mein hua"`
- **Extracted slots:** `birth_date: "2000-04-05"`, `birth_time: "12:49"`
- **Already known:** `display_name: "Devansh"`
- **Still missing:** `birthplace` *(and `worry` / `relationship` if not yet stated)*
- **Bot message *(example LLM output — exact wording varies)*:**
  > Dhanyavaad Devansh ji! Date of birth 5 April 2000 aur time 12:49 PM note kar liya hai. Ab kripya apna janam sthan (city/town) bata dijiye.
- **Source type:** LLM prompt (`goal_signal: "continue"`)
- **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - Lines 6–7: persona, tone, language rule, `<= 70 words`, max 1 question
  - Line 19: slot extraction rules (`birth_date` as `YYYY-MM-DD`, `birth_time` as `HH:MM`, `birthplace`, etc.)
- **Fallback if LLM fails:** `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json`

---

## Turn 5 — Birthplace Provided → Moves to `PENDING_CONFIRM`

- **Stage / Goal:** `BIRTH_COLLECTION` → `current_goal: "collect_birth_details"` *(transitions profile to `PENDING_CONFIRM` after this turn)*
- **User message:** `"Delhi"`
- **Extracted slots:** `birthplace: "Delhi"` *(geocoded to lat/lng)*
- **Now known:** `display_name: "Devansh"`, `birth_date: "2000-04-05"`, `birth_time: "12:49"`, `birthplace: "Delhi"`
- **`goal_signal`:** `"ready_for_confirm"` → sets `confirmation_status = PENDING_CONFIRM` (`process_turn_use_case.py` lines 1550–1563)
- **Bot message *(example LLM output — exact wording varies)*:**
  > Shukriya Devansh ji! Ek baar details check kar lijiye — Naam: Devansh, Date: 5 April 2000, Time: 12:49 PM, Place: Delhi. Kya yeh sab sahi hai?
- **Buttons:**
  - On Turn 5 itself, `allowed_buttons` is `()` because `current_goal` is still `"collect_birth_details"` (`goal_guided_flow.py` lines 193–197).
  - Once `confirmation_status == PENDING_CONFIRM`, the **next** turn's goal becomes `"confirm_birth_details"` with `allowed_buttons: ["birth_confirm", "birth_fix"]`.
  - Button labels come from `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (`"gates.button.confirm"` lines 82–86, `"gates.button.fix"` lines 92–96).
- **Source type:** LLM prompt *(text)* + Fixed JSON *(button labels when attached)*
- **Files to edit:**
  - Reply text/tone: `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - Button labels (`Confirm` / `Fix`): `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (lines 82–86, 92–96)
  - Fallback if LLM fails (deterministic readback): `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json`

---

## Turn 6 — User Says `"Haan"` in `confirm_birth_details`

- **Stage / Goal:** `BIRTH_COLLECTION` (`PENDING_CONFIRM`) → `current_goal: "confirm_birth_details"`
- **Allowed buttons:** `["birth_confirm", "birth_fix"]` (`goal_guided_flow.py` lines 193–197)
- **User message:** `"Haan"`
- **Bot message *(example LLM output — exact wording varies)*:**
  > Kripya neeche diye gaye buttons se confirm ya fix kar dijiye. *(with buttons: **Confirm** | **Fix**)*
- **Source type:** LLM prompt (`goal_guided_responder.md`) + Fixed JSON button labels (`gates.json`)
- **Files to edit:**
  - **Reply text/tone:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **Button labels (`Confirm` / `Fix`):** `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (lines 82–86, 92–96)
  - **Fallback if LLM returns `escalate_deterministic` / fails:** deterministic `BirthAndCityNode` handles confirmation (`birth.json`) and moves to `PROBING` (`probing.json`)

---

## Turn 7 — Birth Details Confirmed → Moves to `PROBING`

- **Stage transition:** `BIRTH_COLLECTION` → `CONFIRMED` → `PROBING`
- **User message:** `"Confirm"` *(button `birth_confirm` or text confirm)*
- **Bot message *(verbatim fixed JSON — when deterministic `BirthAndCityNode` confirms)*:**
  > Dhanyawad! Aapki janam kundli taiyaar ho gayi hai. Ab batayein, aap kis vishay par jaanna chahte hain?
- **Source type:** Fixed JSON (`birth.json`)
- **File to edit:** `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json` (lines 72–76)
  - **Key:** `"birth.collect.confirmed_ask_topic"` → `"hinglish"`
- **Note:** Once in `PROBING`, subsequent turns in `goal_guided` use `current_goal: "probe_worry"` via `goal_guided_responder.md` (with `probing.json` as the deterministic fallback).

---

## Live App Sync (from `db_brain.chat_messages`, `917042919762`)

Actual outbound replies observed in the running application:

- **Turn `Namaste`** (`trn_01a2caf1-9ac9-7004-81be-c05052aa5bbc`)
  > Namaste! Aapka swagat hai. Kripya batayein, kiske baare mein janna chahte hain aur unka naam kya hai?
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28) *(user already had consent accepted, so consent gate was skipped)*

- **Turn `Ji mera naam Devansh hai`** (`trn_01a2caf3-ae77-73c1-8210-deb7d3cebd8c`)
  > Namaste Devansh ji! Aapke janm ki taarikh (birth date), samay (birth time) aur sthan (birthplace) bata sakte hain?
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)

- **Turn `Ji mera janam 5 april 2000 12:49 dupair mein hua`** (`trn_01a2caf4-b4d3-707b-b629-b4d2b1319d2d`)
  > Dhanyavaad Devansh ji. Aapke janam ki taarikh aur samay mil gaya hai. Kripya apna janam sthan (birthplace) bhi bata dijiye.
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)

- **Turn `Delhi`** (`trn_01a2caf5-3626-7749-9f48-0f808e124e21`)
  > Dhanyavaad Devansh ji. Aapka janam sthan Delhi prapt ho gaya hai. Kya hum aage ki kundli vichar ke liye badhein?
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)

- **Turn `Haan`** (`trn_01a2caf9-d667-767c-b80f-390870783aad`) — *real app DID read back details here (one turn after `Delhi`)*
  > Namaste Devansh ji! Maine aapke details note kar liye hain: 5 April 2000, 12:49, Delhi. Kya yeh bilkul thik hain?
  - **Source type:** LLM prompt (`confirm_birth_details`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **Button labels (if attached):** `services/conversation-brain/src/conversation_brain/domain/copy/templates/gates.json` (`gates.button.confirm`, `gates.button.fix`)

- **Turn `Confirm`** (`trn_01a2cafa-6443-73ac-8341-574692306ef7`) — *real app stayed in `goal_guided_responder.md` instead of `birth.json`*
  > Bahut achha Devansh ji. Aaiye ab aapke grahon ki sthiti aur vichar ki taraf aage badhte hain.
  - **Source type:** LLM prompt (NOT fixed JSON `birth.collect.confirmed_ask_topic`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX observation:** This reply does not ask the user what topic/question they want to ask next — it leaves the conversation hanging.

- **Turn `Ji theek hai`** (`trn_01a2cafd-4afa-7317-8e10-c62eac10e682`)
  > Devansh ji, aapki kundli vichar ke liye details tayar hain. Kripya bataiye, aaj aap kis vishay ya chinta par sabse pehle charcha karna chahenge?
  - **Source type:** LLM prompt (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX observation:** This is the question the bot should have asked immediately after `"Confirm"` — the user had to send an extra `"Ji theek hai"` turn just to reach it.

- **Turn `Ji meri naukri lgne mein samamsya chl rhi hai mai 6 mhine se koshish kr rha hun par koi solution nhi nikal rha.`** (`trn_01a2cafe-808f-73a6-a34a-1cc59da229b7`)
  > Kripya apni janam details check kar lein: Date: 2000-04-05, Time: 12:49, Place: Delhi. Agar sahi hai toh aage badhein, ya Fix par tap karein.
  - **Source type:** **Fixed JSON** (deterministic fallback to `BirthAndCityNode`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/copy/templates/birth.json` (lines 7–11)
    - **Key:** `"birth.readback.summary"` → `"hinglish"`
  - **BUG CAUGHT:** The user had **already sent `"Confirm"`** earlier, yet the profile was **still `PENDING_CONFIRM`**. When `goal_guided` fell back / escalated here, `BirthAndCityNode` finally sent the fixed read-back **after** the user already moved on to asking their job question. (Logged in `BRAIN_RESPONSE_CHANGES.md` §3.)

- **Turn `Confirm` (2nd time)** (`trn_01a2caff-d160-75d2-84d5-36d2d5ebd701`)
  > Aapki janam details ek baar fir confirm karne ke liye shukriya, Devansh ji. Aaiye aapki naukri ki samasya par vistar se charcha shuru karte hain.
  - **Source type:** **LLM prompt** (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX observation:** Same dead-end pattern — no question asked and no free overview/probing question started. The user is left hanging again.

- **Turn `Confirm` (3rd time — button tap)** (`trn_01a2cb00-a82d-74bb-89de-599d56aba1f6`)
  > Devansh ji, aapki janam details confirm ho gayi hain. Aaiye aapki naukri ki samasya par aage charcha karte hain.
  - **Source type:** **LLM prompt** (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX/flow bug:** Even tapping the `Confirm` button was intercepted by `GoalGuidedNode` (runs **before** `BirthAndCityNode` in `graph_default.py`), so it returned another dead-end LLM reply with no question and no reading started.

- **Turn `Theek hai`** (`trn_01a2cb01-e698-75fa-906b-11e79064ee02`)
  > Bahut achhe, Devansh ji. Aaiye aapki naukri ki samasya ke samadhan ke liye aage ki charcha shuru karte hain. Aapko is samay kis tarah ki pareshani ka sabse zyada samna karna pad raha hai?
  - **Source type:** **LLM prompt** (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX observation:** Finally asked a probing question (on turn 11), but it feels repetitive because the user already shared their problem (job trouble for 6 months) 3 turns earlier.

- **Turn `Ji meri naukri nhi lg rhi koshisho ke bad bhi mai apply kr rha par kisi ka koi reply nhi aa rha.`** (`trn_01a2cb02-d366-75f2-91fd-46f3b10e8f5e`)
  > Devansh ji, aapki ye chinta bilkul samajh aati hai. Koshish karne ke baad bhi safalta na milna nirashajanak hota hai. Aaiye dekhte hain graho ki sthiti kya kehti hai.
  - **Source type:** **LLM prompt** (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **UX observation:** Another dead-end tease — empathetic acknowledgement, *no actual reading* (`free_reading.md` still hasn't triggered) and *no next question*.

- **Turn `Ji`** (`trn_01a2cb03-cd04-73bc-b43b-9ff665974866`)
  > Devansh ji, aapki naukri ki sthiti aur graho ke adhyayan ke anusar aage ke margdarshan par charcha karein?
  - **Source type:** **LLM prompt** (`goal_guided_responder.md`)
  - **File to edit:** `services/conversation-brain/src/conversation_brain/domain/prompts/templates/goal_guided_responder.md` (lines 1–28)
  - **Critical bug:** 13 turns in and **still stuck** inside `goal_guided_responder.md` — `ReadingNode` (`free_reading.md`) has never been triggered. Logged as §4 in `BRAIN_RESPONSE_CHANGES.md`.
