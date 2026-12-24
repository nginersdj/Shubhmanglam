---
name: quality-review
description: Reviews a task's passing code for duplication, structure, clarity, README and run commands, and proposes behaviour-preserving fixes without editing files. Use after tests pass, or for "quality check", "review structure", "check the README".
---

# Quality review

Tests already pass. Find what makes the code hard to maintain, without changing what it does. Change no file.

Review the diff since the task's `base_commit`, plus untracked files. Search `libs/shared/` and the rest of the service before calling something duplicated or missing.

## Look for
- Breaches of the code architecture doc that the linters cannot see, such as logic in the wrong layer or in shared libraries
- Duplicate or reinvented code, dead code, unused dependencies
- Unclear names, oversized functions, inconsistency with sibling services
- Swallowed errors, secrets or PII in logs, missing idempotency or transaction boundaries (report these as **risks**, since fixing them changes behaviour and needs a decision)
- `services/<name>/README.md`: purpose, endpoints, env vars, how to run, test, migrate. Run the commands you can and mark any you could not

## Report
| # | Type: cleanup / risk / docs | file:line | Problem | Proposed fix | Behaviour change? |

Order by value and stop at about ten. Style preferences with no real cost are not findings. Provide the full proposed README text for docs findings, so it can be applied as written.
