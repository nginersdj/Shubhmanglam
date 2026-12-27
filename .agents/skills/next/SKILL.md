---
name: next
description: Build orchestrator. Reads docs/build state and tells the user the next step of the build, then runs it. Use when the user says /next, "what now", "continue the build", "resume", "build status", or starts a new chat to carry on implementing the project.
---

# Next step

You coordinate. You do not write code or tests under this skill; the role skills and subagents do, so that each role starts with only the context it needs.

Read `docs/build/state.json`, `docs/build/dag.json`, `docs/build/spec-audit.md`, the `Status:` line of each `docs/build/changes/*/change.md`, and `git status` / `git log`. If a DAG exists, run `python3 .agents/scripts/check_dag.py`. Read nothing else.

## Pick the step

| Situation | Step |
|-----------|------|
| No git repository | Ask the user to run `git init` and make the first commit |
| The user asks for a new change or reports a bug | `change` |
| A change is `draft` or `approved` | `change`, to finish it |
| A change is `specs_updated` | `spec-audit` on what changed (skip if no spec changed), then `plan-phases` |
| No `dag.json`, and specs not yet audited (no `docs/build/spec-audit.md` or it has open blockers) | `spec-audit` |
| No `dag.json` | `plan-phases` |
| A spec under `docs/tech/` is new or changed since the last audit (check `git status` and `git log`), or `check_dag.py` reports uncovered requirements | `spec-audit` on what changed, then `plan-phases` to update the DAG |
| No current task, or the current task is `done` and its phase needs no verification | Propose the next task, or a parked one, whose dependencies are all `done` and whose phase's `depends_on` phases are `verified`; ask before starting it |
| `todo` | `test-design`, case list only |
| `cases_drafted` | `build-phase`, plan only, then one approval covering cases and plan |
| `approved` | `test-design`, write the tests (new chat) |
| `tests_written` | `build-phase`, implement (new chat) |
| `testing` | `build-phase`, test loop |
| `quality` | `quality-reviewer` subagent, then `build-phase` applies the chosen fixes |
| `awaiting_commit` | Check `git log` and `git status`. If the user has committed the work, mark `done` and record the commit. If not, remind them of the report and suggested message |
| All tasks of a phase `done`, phase not `verified` | `phase-verifier` subagent |
| `stale` | Explain what made it stale, then `test-design` again |
| `blocked` | Show the open question and ask it |

## Reply format
```
Now:   <phase / task / status>
Next:  <step and why>
You:   <what the user must do or approve, or "nothing yet">
```

## After phase verification
Save the report to `docs/build/phases/<phase>/verify.md`. If it says `VERIFIED` and the user agrees, set the phase to `verified` in `state.json` and tick its tasks in `BUILD.md`. For a change phase, also set `Status: verified` in its `change.md` and give the user the human checks to try. If it needs fixes, show the proposed DAG changes; after approval add them to `dag.json`, mark affected tasks `stale`, and run `check_dag.py` again.

Then run the step if it belongs in this chat. Where the table says "new chat", tell the user to open one and type the skill name, because carrying the earlier discussion into test writing or coding is what lets one role's assumptions leak into another.

If the state file and git disagree (for example a task marked `done` with no commit), say so and ask before fixing the state.
