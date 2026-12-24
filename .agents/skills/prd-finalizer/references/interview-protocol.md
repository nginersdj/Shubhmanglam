# Interactive Interview Protocol

Follow this protocol whenever discussing gaps with the user in `prd-finalizer`.

## 1. Pacing & Structure
- **Never dump all gaps at once.** Open with a compact summary table (count of
  `BLOCKER`, `MAJOR`, `MINOR` per round), then run **one round at a time**,
  asking **2 to 4 related questions per turn**.
- Group questions that share a root decision (for example, all dependencies on
  `Admin, Settings & Monitoring` in one question block, not 7 scattered ones).
- Always finish `BLOCKER` items before `MAJOR`, and `MAJOR` before `MINOR`.

## 2. Anatomy of Every Interview Question
Present each item concisely in this exact shape:

> **F-001 · BLOCKER — [Short Title]**
> - **Where:** `01-gateway` §4.1, `04-brain` §3
> - **Gap:** [1–2 sentences quoting the exact conflict, missing signal, or math]
> - **Why it blocks tech PRDs:** [1 sentence explaining what a developer/architect would have to guess]
> - **Options:**
>   1. **(Recommended)** [Concrete option + brief why]
>   2. [Real alternative + trade-off]
>   3. [Third option if genuinely distinct, e.g., Cut from v1]

Use the `ask_question` tool for discrete choices (putting `(Recommended)` first),
and plain numbered prompts when the user needs to enter a number, threshold, or
custom business rule.

## 3. Scope-Closure Options for Unwritten Services
For every unwritten service in Round 1, always frame the choice around these
three concrete closure paths (adapted to the service):
1. **Absorb into existing PRD(s):** Name the exact target PRD (e.g., absorb basic
   user identity + conversation history into `04-brain`, or runtime settings
   into each service's own config + minimal admin API). State what sections
   would be added.
2. **Cut / Defer from v1:** Remove all v1 triggers, flows, and dependencies on
   this service from the existing PRDs (keep only a one-line Future Scope note
   if desired).
3. **Minimal External / Shared Contract:** Keep it outside the 7 PRDs ONLY if
   it is a thin external API or ops tool (e.g., Google Maps/Nominatim for
   Places, or env/DB config table for Settings), and define the exact minimal
   input/output contract inside the calling PRD so `tech-prd-kit` can build
   against it without an extra PRD.

## 4. Handling User Answers
- **Confirm & log immediately:** Echo back the settled decision in one line per
  ID (`F-001 -> Option 1: ...`) at the start of the next turn.
- **Cascade effects:** If a user's answer eliminates or simplifies later gaps
  (e.g., cutting Follow-ups removes the 30-min self-harm check-in scheduling
  gap, or absorbing Chat History settles conversation-state ownership), state
  which queued gaps were auto-closed or narrowed.
- **Push back gently on contradictions:** If a new answer contradicts an earlier
  decision (in `PRD_CONSISTENCY.md` or an earlier round), quote the conflict and
  ask which rule wins.
- **Respect "defer" or "accept risk":** For `MAJOR`/`MINOR`, the user may choose
  to accept the risk; record it explicitly as `ACCEPTED RISK`. For `BLOCKER`,
  explain clearly why `tech-prd` cannot proceed without a concrete rule.

## 5. Amendment Confirmation Gate
- After all rounds are complete, summarize the full list of decisions in
  `prds/PRD_FINALIZATION_LOG.md` with exact per-PRD amendments (PRD file,
  section, old text / insertion point, new text).
- Ask the user explicitly whether to apply the edits now or leave
  `PRD_FINALIZATION_LOG.md` as their paste-ready checklist.
