---
name: quality-review
description: Reviews a task's passing code for duplication, structure, clarity, README and run commands, and proposes behaviour-preserving fixes without editing files. Use after tests pass, or for "quality check", "review structure", "check the README".
---

# Quality review

Tests already pass. Find what makes the code hard to maintain, without changing what it does. Change no file.

Review the diff since the task's `base_commit`, plus untracked files. Search `libs/shared/` and the rest of the service before calling something duplicated or missing.

## Structure targets
When the task belongs to a refactor change, or its goal is a structure (split, replace, remove), a diff cannot show whether it was reached. Read each target file in full, and run the command under "Done" in the change skill's `references/refactor.md` with this task's targets. Check that:
- the command prints `PASSED`, and the numbers improved because the code got simpler, not because lines moved into meaningless helpers
- the new pieces hold the logic. Empty classes, do-nothing handlers, or closures left inside the old function mean **not done**
- everything the plan said to remove is gone

Report a missed target as a finding of type `structure`, listed first, whatever the ten-finding limit.

## Look for
- Breaches of the code architecture doc that the linters cannot see, such as logic in the wrong layer or in shared libraries
- Duplicate or reinvented code, dead code, unused dependencies
- Unclear names, oversized functions, inconsistency with sibling services
- Swallowed errors, secrets or PII in logs, missing idempotency or transaction boundaries (report these as **risks**, since fixing them changes behaviour and needs a decision)
- `services/<name>/README.md`: purpose, endpoints, env vars, how to run, test, migrate. Run the commands you can and mark any you could not

## Report
| # | Type: structure / cleanup / risk / docs | file:line | Problem | Proposed fix | Behaviour change? |

Order by value and stop at about ten. Style preferences with no real cost are not findings. Provide the full proposed README text for docs findings, so it can be applied as written.
