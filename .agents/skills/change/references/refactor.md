# Refactor changes

For `/change refactor <service>` and any request to remove redundant code, simplify, or apply SOLID / LLD design
without changing what the system does. Everything in `SKILL.md` applies; this file replaces its steps 1-5.
Design rules: `lld-rules.md`. Script: `../scripts/code_health.py`.

A refactor changes **no behaviour**: no reply, status string, endpoint, stored row, event or migration. One service
per change. If you find a bug, or the user wants a feature removed, write it down and raise it as its own change.
Folding it in would leave no way to tell an intended difference from a broken one.

## 1. Measure
Create the `CHG-NNN` folder (`Status: draft`), then:

```bash
python3 .agents/skills/change/scripts/code_health.py services/<service>/src \
  --json docs/build/changes/CHG-NNN/baseline.json
```

Run the service's tests with branch coverage, external providers replaced by test doubles, and note which lines and
branches nothing runs:

```bash
uv run coverage run --branch --source=<service_pkg> -m pytest services/<service>/tests
uv run coverage report -m
```

Use this form, not `pytest --cov`: a test that itself runs pytest with coverage makes `--cov-branch` crash when the
results are merged. Integration tests need the local database; if some cannot run, say which, because their lines will
wrongly look unexecuted.

If tests already fail, stop and tell the user: there is no trustworthy "before".

## 2. Analyse
Invoke the `refactor-analyst` subagent with the service, the CHG folder and the coverage output. It returns
deletions with evidence, the target design, coverage gaps and questions. Do not read the whole service yourself.

## 3. Write `change.md`
Use `change-template.md` with `Size: Full`, and add:

- **Numbers:** baseline and target per hotspot
- **Deletions:** grouped, each with its evidence
- **Design:** for each hotspot, what moves where; each file moved or added
- **Proof:** the scenarios to record, and **Unproven:** every line or branch no scenario will run
- **Locked tests to unlock:** path, old check → new check, and the requirement both check. A test may change how it
  checks (imports, setup, which object it calls). It may not check less. If the new check is weaker, the design is
  wrong or this is not a refactor.

Acceptance criteria (`CHG-NNN#n`) are: recorded behaviour identical; all tests and `make lint` pass; API
description and migrations unchanged; each target met.

## 4. One approval
Explain in plain words, then ask **one** approval covering deletions, design, unproven list, locked tests and the
task list below. Anything the user rejects is removed from the change. Then record a `D-` row, edit a spec only if
it describes code that moves (the folder tree in a service doc, for example), and set `Status: specs_updated`.

## 5. Plan
Run `plan-phases`. The phase is `C<number>` with `requirements: []`, in this order:

1. **Record behaviour**, on untouched code. One task, no source change.
2. **Delete** what was approved, one task per group.
3. **One task per hotspot**, smallest risk first. Each names its target as a `--require` argument.
4. **Final check** of the whole service, carrying the user's human checks.

Set `Status: planned`. The user then runs `/next`, or `/autopilot` to run the tasks and stop only for real
decisions and human checks.

## Done
```bash
python3 .agents/skills/change/scripts/code_health.py services/<service>/src \
  --baseline docs/build/changes/CHG-NNN/baseline.json --require <each target> [--allow <approved exception>]
```
It prints `PASSED`, the recordings match, tests and `make lint` pass, and `git diff` shows no change to contracts or
`alembic/versions/`. The final report gives the before and after numbers, the unproven list again, and what the user
should try by hand. A target not met is reported as not done, even when every test passes.
