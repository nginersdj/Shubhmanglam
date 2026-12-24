---
name: build-phase
description: Plans and implements the current build task against the specs, runs the bounded test-and-fix loop, applies approved quality fixes and writes the task report. Use for "plan this task", "implement the task", "build it", "fix the failing tests", or "apply the review fixes".
---

# Build one task

Read the current task in `dag.json`, its phase card, its `read` list, `cases.md`, and only the code inside its folders or that it directly imports. More context than that is where drift starts.

## Plan (`cases_drafted` → `approved`)
Use planning mode. Write `plan.md` in the task folder:
- files to create or change, by layer as the code architecture doc defines them
- contracts, tables and migrations involved
- order of work
- anything unclear, as questions
- what is deliberately not being done

Then ask for **one approval covering both `cases.md` and `plan.md`**. Answer open questions first; a plan with an unanswered question cannot be approved.

## Implement (`tests_written` → `testing`)
Record `base_commit` (`git rev-parse HEAD`) in `state.json`. Follow the plan, the code architecture doc and the contracts exactly. Do not add features, endpoints or dependencies that the task does not ask for. If the plan turns out wrong, stop and show the change.

Never edit a locked test, and never make a test pass by special-casing it.

## Test loop, 3 rounds at most
1. Invoke the `test-runner` subagent with the task ID and round number. It has not seen your reasoning, which is why its verdict counts.
2. Append its report to `report.md` and update `round` in `state.json`.
3. All pass → status `quality`. Otherwise fix causes, not symptoms, and go again.

Stop early, set `blocked` and ask when: the same test fails twice after a fix, round 3 still fails, or a fix needs a decision or a test change. Repeated failure usually means the spec or plan is wrong, so say which you think it is.

## Quality (`quality` → `awaiting_commit`)
Invoke `quality-reviewer`. Show findings; apply only those the user picks, without changing behaviour. Then run `test-runner` again on everything. A failure here means the cleanup broke something: fix or revert the cleanup.

## Task report
Finish `report.md` and show:
```
Task:           <id and title>
Result:         <passed / failed / not run>, per level, with commands
Rounds:         <what failed and how it was fixed>
Human checks:   <numbered steps and expected results>
Changed files:  <from git status>
Changed tests:  <output of tests_lock.py check>
Not done:       <deferred or unverified items>
Commit message: <conventional commit, e.g. feat(<service>): ...>
```
Set `awaiting_commit` and stop. The user commits and pushes.
