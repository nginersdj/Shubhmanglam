---
name: test-design
description: Designs and writes the tests for the current build task from the specs, before the code exists, including human checks and integration with earlier phases. Use for "design tests", "list test cases", "write the tests for this task", or when an approved test is wrong or a task is stale.
---

# Test design

Tests come from the specs, not from the code or the implementation plan. A test derived from the code repeats the code's mistakes, so do not open `plan.md` or the implementation while designing cases.

Read the current task in `dag.json`, its phase card, its `read` list, and the fixtures or public interfaces of tasks it depends on. In test-only work you may look at existing test helpers.

## Step 1: case list (`todo` → `cases_drafted`)
Write `docs/build/phases/<phase>/<task>/cases.md`:

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |

Use the acceptance test ids recorded in `dag.json`. Cover every acceptance test and requirement of the task, then what the specs imply: invalid input, duplicates and idempotency, boundaries, dependency failure and timeout, concurrency, restart recovery, auth, PII in logs, money invariants. Add integration cases against each earlier task this one touches. A case with no source is a guess: ask instead.

Level is `unit`, `contract`, `integration` (real local database and services) or `human`. For human cases give numbered steps, the exact command or message to send, and what the user should see.

**Change tasks** (the `read` list has a `change.md`):
- Cover every `CHG-NNN#n` id of the task. For a bug, the first case reproduces it.
- Add "still works as before" cases for the `Stays the same` section.
- List each locked test that the new behaviour breaks, with its old and new assertion. The user's approval of the cases covers exactly that list.

## Refactor changes: record behaviour
When the `change.md` is a refactor (the change skill's `references/refactor.md`), the first task records what the code does **now**, so these tests must **pass on the untouched code**. That is the reverse of the rule below: a scenario that fails means the recording is wrong or you found a bug to report.
- Go through public entry points (HTTP routes, worker tasks), never private functions, so moving code cannot break the recording.
- Capture responses, stored rows, files and calls to fakes, including failure and duplicate cases. Replace ids, times and tokens with placeholders so runs compare exactly.
- Put them in the service's `tests/contract` or `tests/integration`, then run twice: output that differs between runs is not yet a recording.
- Run the coverage command from `refactor.md`. Add a scenario for each unexecuted line or branch you can reach; list the rest as unproven in `cases.md`.
- Lock the tests and their recorded files.

Later tasks in the phase add no new behaviour tests. Their cases are: the recordings match, existing tests pass, the task's `--require` target passes. List each locked test to unlock as old check → new check → requirement, exactly as `change.md` approved.

## Step 2: write tests (`approved` → `tests_written`)
Only the approved cases, in the service's `tests/unit`, `tests/contract`, `tests/integration`. Put the case ID in each test name or docstring.

- Assert observable results: response, status string, stored rows, calls to fakes. A test that would pass against an empty implementation is worthless.
- Use `ports/` protocols and fake adapters. You may write fakes and minimal interface stubs so tests import, but no business logic.
- Run them. They should fail because the behaviour is missing, not because of a typo or import error. Report any that already pass and why.

Then lock them: `python3 .agents/scripts/tests_lock.py lock <files>`, record them in `cases.md`, set status `tests_written`.

## Changing a locked test
Show what is wrong, with the spec line that proves it, and the new assertion. After the user approves: `tests_lock.py unlock`, edit, lock again. Never loosen a test to make code pass.
