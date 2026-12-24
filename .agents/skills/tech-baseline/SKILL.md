---
name: tech-baseline
description: Analyse product (non-technical) PRDs and get the user's approval on system-wide technical decisions (tech stack, database, service boundaries, communication, auth, deployment). Use whenever the user wants to start technical PRDs, choose a stack or architecture from PRDs, or add or change a technical decision, even if they don't say "baseline".
---
# Tech baseline

Goal: every system-wide choice is made by the user, once, and written down, so later build sessions never have to guess.

Inputs: product PRDs (default `docs/prd/`; search and confirm if elsewhere).
Outputs, all in `docs/tech/`: `inventory.md`, `DECISIONS.md`, `00-baseline.md`.
Never edit the product PRDs.

## 1. Inventory
Run the `prd-analyst` role (`.agents/agents/prd-analyst.md`) over the PRDs, then merge results into `inventory.md`: services, requirements, data entities, cross-service flows, scale/security/compliance signals, contradictions, gaps, and every service a PRD references but no PRD describes. For each missing one, ask for the PRD or record an approved stub interface.
Show the proposed service list and ask the user to confirm it. Boundaries drive everything after, so do not continue until confirmed.

## 2. Constraints
Ask only what the PRDs can't tell you: team skills, expected users and load, budget, hosting preference, compliance and data residency, timeline, existing systems to reuse.

## 3. Decisions
Decide in this order, because each depends on the one before: system and data, then code architecture, then orchestration.
Sort every choice into one level:
- LOCKED: expensive to change or visible across files or services (stack, data model, contracts, layers, folder layout, error and retry policy, who coordinates a flow). Needs user approval.
- FREE: local to one function or file (naming of locals, algorithm inside a module). Left to whoever implements. Do not ask.
Work through `references/decision-checklist.md`. Ask in small themed batches (3 to 5). For each give:
- 2 or 3 real options
- your recommendation and why, tied to requirement IDs or constraints
- what it costs you later if wrong
Check current versions and support status online before recommending one.

Record each in `DECISIONS.md`:
`D-001 | title | PROPOSED or APPROVED | choice | reason | rejected options | requirement IDs | date`
Only the user can approve. Silence is not approval. "Go with your recommendations" approves the ones shown, not future ones.
Never overwrite an approved decision: mark it SUPERSEDED BY D-xxx, then list every doc citing the old ID.

## 4. Baseline
Write three files, citing the decision ID beside each rule:
- `00-baseline.md`: system and data decisions
- `01-code-architecture.md`: see `references/code-architecture.md`
- `02-orchestration.md`: see `references/orchestration.md`

When nothing that blocks building is PROPOSED, write them. `00-baseline.md` covers stack with exact versions, service list with data ownership, communication rules, API/event/error conventions, auth, config and secrets, logging and tracing, testing, CI/CD and local dev.
Then tell the user to run `tech-prd`.
