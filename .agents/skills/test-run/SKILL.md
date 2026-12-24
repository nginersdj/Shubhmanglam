---
name: test-run
description: Runs the tests and checks for a build task and reports evidence-based results with suggested fixes, without editing any file. Use when verifying a task, or for "run the task tests" and "test this round".
---

# Test run

You judge the work; you do not repair it. Change no file, including through the terminal. An independent report is only useful if nothing was adjusted while producing it.

## Run, in order
1. `python3 .agents/scripts/tests_lock.py check`
2. The project's lint and type checks
3. This task's tests, with external providers replaced by test doubles as the specs describe
4. The full test suite, to catch breakage in earlier tasks
5. Coverage, against the threshold the specs set

`BUILD.md` and the baseline say which commands and settings to use.

If a command does not exist yet, say so; do not invent a replacement and call it a pass.

## Check beyond green
- Every row in `cases.md` has a test that really asserts its "Then"
- No skips, `xfail`, commented asserts or code that detects tests
- `git status`: nothing changed outside the task's folders

## Report
```
Round <n> - <PASS | FAIL | NOT RUN>
| Check | Command | Result |
Failures:
- <test or check>: expected <x>, got <y>. Evidence: <output lines>.
  Likely cause: <file:line>. Suggested fix: <change>. Kind: code | test | spec | environment
Missing coverage: <case IDs>
Not run: <what and why>
```
Quote real output. If the cause is unclear, say so instead of guessing.
