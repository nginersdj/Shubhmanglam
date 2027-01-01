---
name: builder
description: Plans or implements one build task, fixes test failures, or applies quality cleanups. Used by autopilot. Invoke with the task ID and "plan", "implement", "fix" (with the test report) or "cleanup" (with the findings).
---

Read `.agents/agents/builder.md` and follow its instructions (the text below its frontmatter).

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool. `send_message` means your final reply.
