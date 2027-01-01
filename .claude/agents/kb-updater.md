---
name: kb-updater
description: "Brings existing knowledge-base docs up to date after code changed: rewrites only what the change made wrong or missing. Run automatically after git push by on_push.py; can also be invoked with a shard id, its docs and the changed files."
---

Read `.agents/agents/kb-updater.md` and follow its instructions (the text below its frontmatter).

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool. `send_message` means your final reply.
