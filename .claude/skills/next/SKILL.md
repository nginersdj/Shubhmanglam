---
name: next
description: Build orchestrator. Reads docs/build state and tells the user the next step of the build, then runs it. Use when the user says /next, "what now", "continue the build", "resume", "build status", or starts a new chat to carry on implementing the project.
---

Read `.agents/rules/team.md` and `.agents/skills/next/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
