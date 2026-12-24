---
name: spec-audit
description: Build-readiness audit of the tech specs in docs/tech before any code is written. Finds gaps, contradictions and places a coding agent would have to guess, and asks the user to decide them. Use for "audit the specs", "find gaps in the tech PRDs", "is this ready to build", or before planning phases.
---

# Spec audit

Goal: a coding agent reading only these documents would never have to invent a major decision. You find the guesses; the user makes them.

## Scope
One pass per area, so each pass fits in context: (1) baseline, architecture, orchestration, DECISIONS; (2) `contracts/`; (3) one service at a time with its API yaml; (4) `BUILD.md` against all of the above. If the specs keep a list of open contradictions or gaps, start there and check each is really resolved. When only a new or changed PRD needs auditing, check it and every document it touches, not the whole set.

## What to look for
Read each operation as if you had to implement it now.
- **Behaviour:** inputs, outputs, errors, empty and duplicate cases, limits, timeouts, retries, restart and concurrency behaviour
- **Contracts:** yaml vs service doc vs caller's expectation (fields, status strings, events, idempotency keys)
- **Data:** every entity has columns, constraints and one owner
- **Money, safety and personal data:** treat any ambiguity here as a blocker
- **Testability:** every requirement has an acceptance test with an observable result
- **Build:** every `BUILD.md` task has deliverables, read list and tests, and nothing is required that no task builds; versions and libraries are pinned or approved

Report only what you can show with a file and section. "The doc does not say" is a finding; your idea of a better design is not.

## Output
Keep `docs/build/spec-audit.md`:

| ID | Severity | Where | Question | Options | Recommendation | Status |

Severity: **blocker** (two reasonable builders would build different behaviour), **major** (rework likely), **minor** (list them, fix in one batch).

## Deciding
Ask blockers first, at most 3 questions at a time. After each answer, add a row to `DECISIONS.md`, set the finding to `decided`, then show the exact spec edit and apply it once the user agrees. A decision that only lives in the log and not in the spec will be missed by the coder.

If an answer changes a contract, check every service that uses it.

Finish with: areas audited, blockers open, areas not yet audited. Do not call the specs ready while a blocker is open.
