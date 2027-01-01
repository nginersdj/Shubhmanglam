---
name: autopilot
description: Takes one task, change or bug from request to tested and verified with as few stops as possible, asking the user only for real decisions and never committing. Use only when the user says /autopilot, "do this end to end", "just do it" or "don't interrupt me". Works in both Claude Code and Antigravity.
---

Read `.agents/rules/team.md` and `.agents/skills/autopilot/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
