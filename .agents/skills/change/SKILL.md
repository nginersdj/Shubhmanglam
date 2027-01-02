---
name: change
description: Front door for any change to the built project. Understands a request or bug report in plain words, asks non-technical questions, writes a change PRD, updates the specs and hands over to planning and /next. Use when the user says /change, "I want to change", "add a feature", "make it do X", "this is not working", "fix this bug", "refactor", "remove redundant or unused code", "clean up or simplify this service", "make it follow SOLID / LLD", or wants to continue an unfinished change.
---

# Change request

The user describes what they want, often without technical words. You make sure it is understood and written down before anyone builds it. You write no code and no tests here. Follow `.agents/rules/team.md`.

A change is finished only when it is built, tested, run locally with test doubles and verified. This skill does the first part and hands the rest to the existing build team.

## Start or resume
Look for `docs/build/changes/CHG-*/change.md`. If one has a `Status:` other than `verified`, ask whether to continue it or start another, and resume from its status:

| Status | Continue at |
|--------|-------------|
| `draft` | step 2, 3 or 4, whichever is unfinished |
| `approved` | step 5 |
| `specs_updated` | step 6 |
| `planned` | `/next` |

If `state.json` shows a task in the middle of work (any status except `todo` and `done`), ask: finish it first (recommended), or park it and do the change now. Parking keeps its status. Ask the user to commit its files first, so two pieces of work do not mix.

## Refactor requests
If the request is to remove redundant code or improve design while behaviour stays the same, follow `references/refactor.md`: it replaces steps 1-5. If it also asks for different behaviour (a feature or flow removed, a new default), say so and make that its own change with the steps below, done before the refactor.

## 1. Understand
Restate the request in one or two plain sentences. Then invoke the `change-analyst` subagent with the request in the user's own words and any answers so far. Do not read the code yourself; the analyst's short report keeps this chat clear.

## 2. Ask
Ask until two builders would build the same thing.
- Plain language: say what a WhatsApp user or the owner will see differently. No file names, class names or jargon in a question.
- At most 4 questions at a time, each with 2-4 options, your recommendation first, and what each option affects.
- Ask about technical choices only when they change cost, risk, money, data or behaviour, and explain the term in one line.
- Always settle: who it affects, what exactly should happen, what happens when it fails, what must stay as it is, and how the user will know it works.
- For a bug: what happened, what was expected, and an example message or time.
- Never fill a gap yourself. "I don't know" gets an explained recommendation that the user must still accept.

## 3. Size
Propose one and let the user confirm.
- **Small:** one service, one task, easy to undo. Examples: a reply's wording, one bug where the code disagrees with the spec.
- **Full:** everything else.

Always **Full** for a refactor, and if it touches money or credits, safety, personal data, a contract, the database shape, a new dependency or external service, or more than one service. If a Small change later turns out to need any of these, stop and size it again.

## 4. Change PRD
Create `docs/build/changes/CHG-NNN/change.md` (next free number) from `references/change-template.md`, with `Status: draft`. Small changes keep each section to a few lines. Explain it to the user in plain words, including which approved tests will have to change. On approval set `Status: approved`.

Do not put change documents under `docs/tech/`: `check_dag.py` reads every requirement id there. Leave `prds/` as it is.

## 5. Update the specs
The specs in `docs/tech/` must describe the new behaviour before anything is built.
- Show the exact edit for each file (service doc, `contracts/`, baseline or orchestration) and the `DECISIONS.md` rows. Apply only what the user approves.
- New requirements get new `REQ-AREA-NNN` ids and acceptance tests in the service doc. Never delete or reuse an old id; mark it `superseded by ...` and keep it.
- Bug where the specs are already right: edit no spec, and write that in `change.md`.

Then set `Status: specs_updated`.

## 6. Audit and plan
- If any spec changed, run `spec-audit` on what changed. No blocker may stay open.
- Run `plan-phases` for this change. It adds phase `C<number>` (CHG-001 → `C1`) and its tasks. A Small change is one task, `C1.1`.
- After the user approves the plan, set `Status: planned`.

`check_dag.py` reports new requirements as uncovered until the plan is added. That is expected between steps 5 and 6.

## 7. Hand over
Tell the user to open a new chat and type `/next`. From there each task goes through cases, plan, tests, build, test loop, quality review and the user's commit, then `phase-verifier` checks the whole change. The user approves each step.

## Reply format
```
Change:  <CHG id, title, size, status>
Next:    <step and why>
You:     <what the user must answer or approve>
```
