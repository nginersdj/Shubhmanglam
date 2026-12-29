# Conversation Brain — Chat Walkthrough Changes

Draft list of changes captured while playing through `conversation-brain` turn by turn.

## Turn 1 — Consent Prompt (`ONBOARDING`)

Current source: `services/conversation-brain/src/conversation_brain/domain/priority_gates.py` (lines 301–318), `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py` (lines 855–863).

- [ ] **Configurable message:** Move the consent prompt text out of hardcoded code into runtime config so it can be changed without editing code or redeploying.
- [ ] **Interactive buttons:** Send the consent prompt as an interactive button message instead of plain text.
- [ ] **Button options (`Haan` / `Nahi`):** Put the Yes/No choices inside the buttons labelled **Haan** and **Nahi** (instead of asking the user to reply `'Yes, I agree'` or `'No, I decline'`).

## Turn 2 — Post-T&C / Birth Collection Prompt (`BIRTH_COLLECTION`)

Current source: `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py` (lines 887–897).

- [ ] **Fixed template with richer copy:** Use a pre-written template asking for birth date, time, and city, and explicitly mentioning that a **voice note or rough time estimate is fine**.
- [ ] **Optional AI smoothing:** Add a business-settings toggle so that, when enabled, an AI lightly rephrases the template to sound warmer before sending.
- [ ] **Configurable prompts/templates:** Make both the core template and the AI-smoothing prompt configurable (not hardcoded).

## Turn 3 & 4 — Birth Detail Parsing Bugs (`BIRTH_COLLECTION`)

Current source: `services/conversation-brain/src/conversation_brain/domain/birth_rules.py` (lines 100–105, 649–702), `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py` (lines 510–552).

- [ ] **Fix city extraction (failed to extract `Delhi`):**
  - Natural mixed sentence (`"5 april 2000, mai delhi mein janma hun 12:39 dupair mein"`) failed because `_extract_birthplace` only inspects the last comma-separated chunk and rejects any chunk containing digits/colon (`12:39`).
  - Standalone city reply (`"Delhi"`) also failed because `_extract_birthplace` requires at least one comma (`len(parts) >= 2`).
  - Must extract cities from both natural sentences and standalone city replies without requiring a comma.
- [ ] **Fix afternoon / evening time recognition:**
  - Time parsing missed `"dupair"` (only `"afternoon"` and `"dopahar"` are currently listed in `_DAYPART_KEYWORDS`).
  - Also, when a numeric time matches early in `_RE_TIME_24H`, daypart qualifiers like afternoon/evening are never checked.
  - Must reliably detect afternoon/evening qualifiers (including common Hinglish spellings like `dupair`, `dopahar`, `shaam`, etc.) and apply them to the extracted time.

## Turn 4 — Read-Back Confirmation Message (`PENDING_CONFIRM`)

Current source: `services/conversation-brain/src/conversation_brain/domain/birth_rules.py` (lines 705–718), `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py` (lines 541–549, 868–875).

- [ ] **Configurable read-back message:** Make `"Kripya apni janam details check kar lein: Date: {birth_date}, Time: {birth_time}, Place: {resolved_city}, {resolved_state}. Agar sahi hai toh aage badhein, ya Fix par tap karein."` editable and configurable from config instead of hardcoded.

## Turn 6 — Probing / Follow-up Question (`PROBING`)

Current source: `services/conversation-brain/src/conversation_brain/domain/probing_rules.py` (lines 35–53, 82–90, 121–182), `services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py` (lines 181–199).

- [ ] **Listen deeper before reading (dynamic stop rule):** Do not jump straight to the full reading for a short worry (under 40 words) with no follow-up answered yet — normally ask **1 to 2 short follow-up questions** (never more than 3) before preparing the free first reading. If the user sounds hurried, irritated, or writes a long message (**40+ words**), skip ahead to the reading right away.
- [ ] **AI question grounded in the user's actual Kundli:** Replace fixed hardcoded probe strings with an AI-generated follow-up question. First pass the birth chart basics (rising sign, moon sign, current planetary period, and key topic/career-related chart points) plus the user's message and chat history to the AI model.
- [ ] **Persona prompt + strict style rules:** Instruct the AI to speak as **Pandit Vishnu Dwivedi Ji** (elder small-town pandit, natural Hinglish) — short, calm, voice-friendly sentences, no scary/doom words, no English jargon or house numbers, and **only one question**.
- [ ] **Built-in quality check & reviewer loop:** Allow up to **3 tries**. Check each draft against safety/quality rules (length, no repeats, no vague topic-menu questions, actually tied to the chart), and have a second AI reviewer double-check it before sending. If all tries fail or repeat, use a simpler fallback question.
