---
name: phase-verify
description: Verifies a completed phase against the specs and all earlier phases (integration, regression, requirement coverage, decisions) and proposes DAG fixes. Use when all tasks in a phase are done, or for "verify the phase" and "check everything built so far".
---

# Phase verify

Each task passed alone. You check that the system built so far holds together. Change no file.

## Checks
1. **Regression:** the project's lint and full test commands, `tests_lock.py check`, `check_dag.py`
2. **Trace:** for every requirement and acceptance test of the phase: test exists, asserts it, and passed. List the gaps
3. **Integration:** for each call or event between built services, compare caller, owner and `contracts/`: paths, fields, status strings, headers, idempotency keys, error handling. Run the documented cross-service flows that are now possible, locally with test doubles
4. **Run it:** start the stack from clean the way the project defines, check each built service's health endpoints, run migrations on an empty database
5. **Decisions:** compare the phase diff with `DECISIONS.md` and the baseline. Flag any dependency, behaviour or design choice with no decision behind it
6. **Human checks:** collect what the user must try, including anything that needs real providers

For a change phase (`C<number>`), also read its `change.md`: trace every acceptance criterion to a passing test, check the `Stays the same` list, and report any behaviour that changed without being asked for.

## Report
```
Phase <id>: <VERIFIED | NEEDS FIXES>
| Requirement / AT | Test | Result |
Integration findings: <severity, evidence, suggested fix>
Unapproved choices: <list, or none>
Not checked: <what and why>
Human checks: <steps>
Proposed DAG changes: <new fix tasks with depends_on and folders; tasks to mark stale>
```

A fix becomes a new task (`1.5-fix1`) that goes through the normal cycle; done tasks are not reopened silently. A task is stale when something it was built against has changed. The phase is not verified with failing or unrun required checks.
