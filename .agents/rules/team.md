---
trigger: always_on
description: Approval, git and testing rules for building this project
---

# Build team rules

These apply to any work that writes or changes code, tests or specs under this repo. `/next` says which step comes next.

## The user decides
The point of this team is that no major decision is invented. Stop and ask when:
- a requirement is missing, unclear, or contradicts another document
- architecture, a contract, a data model, or money, safety or security behaviour would change
- a new dependency, library or external service is needed
- the DAG would change, or a phase would start or close
- an approved plan or test would change
- work is needed outside the task's listed folders
- the test loop reaches its limit

Ask with 2-4 options, your recommendation, and what each option affects. Record the answer in `docs/tech/DECISIONS.md` in its existing table format with the next `D-` number, so it is never asked twice. An approval covers only what was shown.

A small choice that the docs and existing code already settle (a variable name, a private helper) is not a major decision. Make it.

## Git belongs to the user
Never commit, push, merge, rebase, tag or hard-reset, and never work around the guard hook. Reading (`git status`, `diff`, `log`, `rev-parse`) is fine. Finish by suggesting a conventional commit message.

## Files hold the state
Chats are disposable. Anything the next step needs goes into `docs/build/`:

| File | Content |
|------|---------|
| `dag.json` | Phases, tasks, dependencies |
| `state.json` | `current_task`; per task `status`, `round`, `base_commit`; per phase `status` |
| `phases/<phase>/card.md` | Phase scope and done criteria |
| `phases/<phase>/<task>/cases.md`, `plan.md`, `report.md` | Task artefacts |
| `changes/CHG-NNN/change.md` | Change PRD and its `Status:` |
| `test-lock.json` | Hashes of approved tests (written by `tests_lock.py` only) |

Task status order: `todo` → `cases_drafted` → `approved` → `tests_written` → `testing` → `quality` → `awaiting_commit` → `done`. `blocked` and `stale` can apply at any point.

## Automated tests never touch real providers
The local stack may use real external providers by default. Before any automated test run, switch every one to its test double, the way the baseline describes. If one has no test double, stop and report it. Real-provider checks are human checks for the user.

## Report honestly
Say what was run and what was not. A skipped or unrunnable test is not a pass.
