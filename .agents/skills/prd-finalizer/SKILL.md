---
name: prd-finalizer
description: >-
  Interviews the user to close every remaining gap, unwritten-service reference,
  and tech-readiness hole across a fixed set of product PRDs so the PRDs become
  100% self-sufficient and ready for tech-prd-kit (tech-baseline, tech-prd,
  tech-audit). Use whenever the user wants to finalize product PRDs, make their
  existing PRDs self-sufficient without writing new service PRDs, discuss and
  resolve PRD gaps before technical design, or prepare prds/ for tech-baseline.
---

# PRD Finalizer (Self-Sufficiency & Tech-Readiness Interview)

Turns a set of non-technical product PRDs (default `prds/`; confirm if elsewhere)
into a **complete, self-sufficient, contradiction-free** specification ready for
`tech-baseline` -> `tech-prd` -> `tech-audit` (`tech-prd-kit`).

**Core invariant:** The current set of PRDs is treated as the **entire** system.
No dependency may be brushed aside as "pending an unwritten PRD", and **the
assistant never decides a product rule, ownership boundary, limit, or cut on the
user's behalf.** Every gap is settled by structured interview with the user.

---

## Inputs & Outputs
- **Inputs:** All service PRDs in `prds/` (or user-specified folder), plus
  `prds/PRD_CONSISTENCY.md` and `prds/PRD_FINALIZATION_LOG.md` if present.
- **Outputs (created/updated only when running this skill):**
  - `prds/PRD_FINALIZATION_LOG.md` — durable log of all gaps, user decisions
    (`F-001`, ...), and exact per-PRD amendment specs.
  - PRD edits — **ONLY** if and when the user explicitly asks to apply approved
    amendments. Never edit a PRD silently.
- **Done when:** Both audit agents report **0 BLOCKER** findings, every unwritten
  service reference is closed (absorbed, cut, or given an explicit minimal
  contract), and every approved amendment is verified applied.

---

## Workflow

### Step 1 — Load Context & Prior Decisions
1. Locate the PRD directory (default `prds/`, fallback `docs/prd/`).
2. Read `PRD_CONSISTENCY.md` and `PRD_FINALIZATION_LOG.md` (if present) so you
   never re-ask decisions the user already settled unless a contradiction or
   self-sufficiency hole remains.
3. Confirm with the user (only if not already stated) that the PRDs currently in
   the folder represent the **complete** service set they want for v1.

### Step 2 — Run Both Read-Only Audit Agents in Parallel
Invoke both specialist subagents in parallel on the PRD folder:
1. **`prd-scope-closer`** (`.agents/agents/prd-scope-closer.md`) — finds every
   unwritten service reference, lumped/ambiguous owner, orphaned capability,
   missing trigger, and legacy/migration/draft hygiene gap.
2. **`prd-tech-readiness-auditor`** (`.agents/agents/prd-tech-readiness-auditor.md`)
   — audits the PRDs against the exact gates of `tech-prd-kit` (`tech-baseline`,
   `tech-prd`, `spec-auditor`): time-budget math, money/partial-failure/uncertain
   outcomes, missing cross-service interfaces/signals, sync-vs-async gaps,
   capacity/quota sanity, unhandled status codes, and missing defaults.

If subagents are unavailable, execute each agent's prompt yourself sequentially,
following `references/gap-checklist.md`.

### Step 3 — Deduplicate, Group & Present the Audit Summary
Merge the two agents' findings into a single deduplicated list with stable IDs
(`F-001`, `F-002`, ...), grouped into four interview rounds:
1. **Round 1 — Scope Closure (Unwritten Services & Orphaned Capabilities):**
   Decide for every referenced-but-unwritten service whether to **Absorb** into
   one of the existing PRDs, **Cut from v1**, or define a **Minimal External /
   Infra Contract**.
2. **Round 2 — Ownership, State & Missing Interfaces:**
   Settle single owners for shared state (user identity, conversation state,
   takeover, language lock, runtime settings, alerts) and add missing signals
   (e.g., active-session check, turn-processed signal, sync vs async mode).
3. **Round 3 — Money, Partial Failures, Uncertain Outcomes & Time Budgets:**
   Settle credit commit/release on partial multi-part delivery and `Uncertain`
   delivery, reconcile end-to-end worst-case latency sums against holds and
   timeouts, and close duplicate/idempotency holes.
4. **Round 4 — Capacity, Defaults, Legacy/Migration & Document Hygiene:**
   Sanity-check numeric caps (e.g., daily TTS cap vs reading size), fill missing
   defaults, clarify existing-system/migration references, and clean up `Draft` /
   provisional-dependency headers.

Before starting Round 1, show the user a concise **Gap Summary Table** (counts by
round and severity: `BLOCKER` / `MAJOR` / `MINOR`) so they see the full scope.

### Step 4 — Conduct the Interactive Interview
Follow `references/interview-protocol.md` strictly:
- Work **round by round**, **2 to 4 related questions per turn** (never dump
  20 questions at once).
- For every question, show:
  - **Gap ID & Severity** (`F-001 · BLOCKER`)
  - **Exact Evidence** (`file:section` quotes from every involved PRD)
  - **Why it blocks `tech-prd-kit`** (one plain sentence)
  - **2–3 concrete options** with a clear **Recommendation** and its trade-off
- Use the `ask_question` tool when options are discrete choices; use concise
  numbered prompts when a user must supply numbers or custom rules.
- **Never assume or silently pick a default.** Wait for the user's answer.
- If an answer unlocks or invalidates downstream questions (for example, cutting
  `Reports` or `Daily Content` in Round 1 eliminates dependent catalog, quota,
  and extended-script questions in Rounds 2–4), **prune the invalidated
  questions before starting the next round** and tell the user which queued
  findings were auto-closed.

### Step 5 — Record Decisions & Draft Exact PRD Amendments
After each round (or once all rounds are settled), write/update
`prds/PRD_FINALIZATION_LOG.md` containing:
1. **Decision Log:** `ID | Round | Topic | Decision | Affected PRDs | Date`
2. **Per-PRD Amendment Plan:** Grouped by PRD file, listing each section, exact
   current text (or insertion point), and exact replacement/added text.

Ask the user whether they want to:
- **(a)** Review and apply the amendments themselves from `PRD_FINALIZATION_LOG.md`, or
- **(b)** Have you apply the approved amendments to the PRD files now.

Never modify any PRD file until the user explicitly chooses **(b)**.

### Step 6 — Verification & Handoff to `tech-prd-kit`
Once the amendments are applied:
1. Re-run `prd-scope-closer` and `prd-tech-readiness-auditor` in parallel.
2. Confirm **0 BLOCKER** findings remain (any remaining `MAJOR`/`MINOR` must be
   explicitly accepted by the user and logged in `PRD_FINALIZATION_LOG.md`).
3. Present the readiness sign-off and tell the user the exact next step for
   `tech-prd-kit`:
   > "All PRDs are self-sufficient and verified. When ready, start a fresh session
   > and say: **Run the tech baseline using the PRDs in `prds/`**."

---

## Hard Rules
1. **Interview, never invent.** A missing timeout, cap, owner, fallback, or
   cut/absorb choice is ALWAYS a question for the user.
2. **Evidence-first.** Every finding must cite exact `file` and `section` (and
   quote key wording). Never raise vague or speculative gaps.
3. **Stay at the product/contract level.** Do not pick databases, frameworks,
   languages, or cloud vendors here — that belongs to `tech-baseline`. Focus on
   *what* the system must do, *who* owns each capability/data/signal, *when*
   things time out or charge/refund, and *what* happens on failure.
4. **No silent PRD edits.** Only edit PRDs after explicit user approval of the
   amendments.
