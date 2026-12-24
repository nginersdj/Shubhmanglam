---
name: prd-readiness
description: Review non-technical PRDs for missing, conflicting, vague or untestable requirements BEFORE any technical planning, ask the user to settle each gap, and produce paste-ready PRD amendments. Use this skill whenever the user hands over or edits PRDs, says "check my PRDs", "fix the PRDs", "are these PRDs ready", "find gaps or conflicts", or before tech-baseline or prd-to-trd starts. Run it again after any PRD change.
---

# PRD readiness

Specs fail where a PRD is silent: nobody owns a trigger, two services disagree,
a number is missing. Coding agents then guess. This skill finds those holes while
they are cheap to fix and makes the user decide, never the assistant.

## Stage protocol (this skill runs on its own, in a fresh session)
1. **Start from files, not chat.** Read docs/tech/STATUS.md and the inputs below.
   If a required input is missing, name the stage that produces it and stop.
2. **Do only this stage's work.** Don't begin the next stage; say what it is and
   how to start it.
3. **End with a handoff.** Update STATUS.md (stage row, open items, blockers),
   then tell the user what was produced (paths), what is still open, and the
   exact sentence to start the next stage, ideally in a new session.

## Inputs / Outputs
Inputs: docs/prd/*.md, docs/tech/decisions-seed.md (if present), docs/tech/prd-amendments.md (on re-runs).
Outputs: docs/tech/prd-review.md, docs/tech/prd-amendments.md, STATUS.md.
Done when: no BLOCKS finding is open and every amendment is verified Applied.

## Steps
1. **Find.** Run the prd-reconciler agent on docs/prd/. It applies the checklist
   below to every PRD and the cross-PRD checks to all of them together.
2. **Skip what is settled.** Entries in decisions-seed.md are decisions the user
   already made. Don't re-ask them; if a PRD contradicts one, raise it as a finding
   whose fix is a PRD amendment.
3. **Write docs/tech/prd-review.md.** One row per finding: ID (G-001...), PRD and
   section, the quoted text on each side, severity, and a proposed fix with one
   alternative. Include a section "Services referenced but without a PRD".
   - BLOCKS: design can't proceed or two PRDs contradict.
   - AFFECTS: design can proceed but would rest on an assumption.
   - COSMETIC: wording, naming, counts.
4. **Ask.** For every finding that needs a product choice or a missing number, ask
   with the question tool (batches of up to 4, recommendation first). If the answer
   is a technical rule, record it with `decision-adr`. Never fill a gap silently.
   A missing limit, default or timeout is a question, not a guess.
5. **Write docs/tech/prd-amendments.md**, grouped by PRD: section, the exact old
   text, the exact new text. This file is the user's to-do list. Don't edit the
   PRDs yourself.
6. **Verify.** When the user says the amendments are applied, re-read the PRDs.
   Mark each amendment Applied or Not found, and re-run the checks to catch
   conflicts the edits introduced. Repeat until no BLOCKS finding is open.
7. **Gate.** tech-baseline must not start while a BLOCKS finding is open. An AFFECTS
   finding may stay open only if the user explicitly accepts it; record it as an
   accepted risk in prd-review.md.

## Completeness checklist (apply to every PRD)
1. **Triggers and owners.** Every state change, grant, signal or alert has a named
   trigger and a named owner. ("New users get credits": who tells the service a user exists?)
2. **Undefined terms and receivers.** "Active session", "surfaced for review",
   "alert operations", "designated tester": who, what, how, where?
3. **Failure paths.** For each dependency, what happens when it fails or is slow,
   and what the user sees. Every flow state has an exit; no dead ends.
4. **Time.** Every window, timeout and retry has a number. Nested durations are
   consistent (the caller outlasts the callee). What happens when an event arrives
   after a window has closed?
5. **Concurrency and duplicates.** Two events from one user at once; duplicate
   deliveries; what must be idempotent.
6. **Ownership.** Each entity and each rule has one owning service; identity is
   resolved by someone.
7. **Data movement.** How media and large payloads travel (by reference or by
   value) and who stores them.
8. **Money and credits** (if present). Every movement is recorded, nothing can be
   charged or granted twice, refunds and expiries have rules.
9. **Personal data.** What is stored, for how long, how it is deleted, where
   consent is recorded. Flag for the user's legal review; never give legal conclusions.
10. **Configurables.** Every "configurable" item has a default value and an owner.
11. **Vocabulary and counts.** The same thing has one name and one count, within
    and across PRDs.
12. **Operations.** Alerts have a recipient and a channel; admin actions are
    listed and who may do them.
13. **Acceptance criteria.** Testable with concrete values, not "works correctly".
14. **Out of scope.** Each exclusion names who owns it, and that owner exists or is
    flagged as missing.

## Cross-PRD checks
- Follow each lifecycle end to end across services (user arrives, consents,
  pays, is served, is refunded) and note every handoff with no owner.
- Compare timings across services; flag any callee window longer than its caller's.
- List services referenced but without a PRD, with what each consumer assumes.
- Find events that can arrive when the user cannot be messaged (closed channel
  windows, paused service, blocked user).
- Find rules that one PRD states and another contradicts.

## Rules
- Ask, don't assume. The point is that requirements are settled before implementation.
- Quote both sides of every conflict with file and section.
- Keep the review short enough to act on: group related findings under one ID.