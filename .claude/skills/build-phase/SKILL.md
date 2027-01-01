---
name: build-phase
description: Plans and implements the current build task against the specs, runs the bounded test-and-fix loop, applies approved quality fixes and writes the task report. Use for "plan this task", "implement the task", "build it", "fix the failing tests", or "apply the review fixes".
---

Read `.agents/rules/team.md` and `.agents/skills/build-phase/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
