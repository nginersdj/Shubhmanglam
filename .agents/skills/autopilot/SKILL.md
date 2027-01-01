---
name: autopilot
description: Takes one task, change or bug from request to tested and verified with as few stops as possible, asking the user only for real decisions and never committing. Use only when the user says /autopilot, "do this end to end", "just do it" or "don't interrupt me". Works in both Claude Code and Antigravity.
---

# Autopilot

One request in, finished and tested work out. You coordinate the existing roles; their skills and `.agents/rules/team.md` still apply, except where this file says otherwise. This exception was granted by the user in `DECISIONS.md` D-087 and covers only runs they start with this skill.

## What changes, what does not
| | Normal flow | Autopilot |
|---|---|---|
| Starting the next step or task | asks, or new chat | continues, but stops for your human checks |
| Separating test design from coding | new chat | separate subagents |
| Case list and plan with no open question | one approval each task | proceed, list them in the final report |
| Quality findings with no behaviour change | user picks | apply |
| Real decisions (team.md "The user decides") | ask | **ask** |
| Git history | user only | **user only** |

## Decisions
Never decide for the user, even when the answer looks obvious or reversible. Inform them what you found, give 2-4 options, your recommendation and what each affects. Then wait. Record the answer in `DECISIONS.md`.
- Claude Code: use `AskUserQuestion`. Antigravity: ask in chat and end the turn.
- Ask at most 4 per message. Collect everything you can at the start (step 1).
- If a question comes up later, first finish work that does not depend on the answer, then ask.
- Choices already settled by the specs or existing code are not decisions.

## 0. Start
Read `docs/build/state.json`, `dag.json` and `git status`. Note files already modified, so they are not attributed to this run.
- Request names existing work ("continue", a task id): resume from its status, using the table in `.agents/skills/next/SKILL.md`.
- New request while another task is unfinished: ask whether to finish or park it. Put that in step 1.

## 1. One briefing, before any code
For a new change or bug, follow `.agents/skills/change/SKILL.md` steps 1-6 (`change-analyst`, spec edits, `spec-audit`, `plan-phases`), but gather all of it into one stop:
1. the questions with recommendations
2. after the answers, one approval covering `change.md`, the exact spec edits, the decision rows and the DAG tasks

Then write them, run `check_dag.py`, and continue without pausing.

## 2. Each task, in dependency order
Use one subagent per role. Give it only the task id and any user answers, never your own reasoning. A subagent cannot ask the user: it returns `QUESTIONS:` and you ask.

| Status | Do | Then |
|--------|----|------|
| `todo` | `test-designer`: case list | `cases_drafted` |
| `cases_drafted` | `builder`: plan only | `approved` if neither file has an open question, and no locked test changes |
| `approved` | `test-designer`: write and lock tests | `tests_written` |
| `tests_written` | record `base_commit`; `builder`: implement | `testing` |
| `testing` | `test-runner`; failures back to `builder`; 3 rounds at most | `quality` or `blocked` |
| `quality` | `quality-reviewer`; `builder` applies cleanup and docs fixes; `test-runner` again | `awaiting_commit` |

Update `state.json` at every change, so either tool can resume. Append reports to `report.md`.

Ask instead of continuing when: a locked test must change, a plan turns out wrong, a dependency is new, work is needed outside the task's folders, the same test fails twice after a fix, or round 3 fails. A "risk" finding from quality review is reported, not fixed.

**No commits.** Within this run, a dependency that is `awaiting_commit` with passing tests counts as met. Do not mark it `done`. Later tasks share one uncommitted working tree, so tell each reviewer which files earlier tasks changed.

## Human checks
The user follows the build through these, so they are never skipped, batched to the end or marked passed by you.

After a task reaches `awaiting_commit`:
- **It has human checks** (`human` cases in `cases.md`, or checks in its plan or report): stop before starting any other task. Show what was built, test results with anything not run, progress (`task 2 of 5`), the numbered steps with expected results, changed files and a suggested commit message. Then wait for "passed" or what failed. The user may commit now.
- **It has none:** post one line, such as `C3.4-fix1: tests passed (2 of 3 tasks done)`, and continue.

Record the user's result in `report.md`. "Passed" covers only the checks shown. If they skip a check, write it as not run and list it again in the final report. If one fails, set the task to `testing`, have `test-designer` add a case for it where it can be automated, fix it, and show the checks again. A general "don't interrupt me" does not waive these stops; only an explicit instruction to skip human checks does.

Approval is the user's own command, `python3 .claude/human_gate.py approve <task>`, run in their terminal. A "passed" in chat is not enough: ask them to run it. A hook blocks other tasks until they do. Never run it, write the approvals file or work around the block.

If checks are pending when a run resumes (`awaiting_commit` with no result in `report.md`), show them first.

## 3. Verify and report
When every task of the phase has passed, run `phase-verifier` and save `verify.md`. Proposed fix tasks and marking the phase `verified` are the user's decisions. End with:
```
Done:           <tasks and results, with the commands that ran>
Not run:        <anything skipped or unrunnable, and why>
Auto-approved:  <case and plan files to skim>
Open questions: <with recommendations, or none>
Risks:          <unfixed findings>
Human checks:   <results per task; phase-level and not-run ones as numbered steps>
Commits:        <per task: suggested message and files; say where files are shared>
```
If the request is only a question or a tiny non-code edit, answer it directly instead of running this flow. Anything that changes behaviour goes through the steps above.
