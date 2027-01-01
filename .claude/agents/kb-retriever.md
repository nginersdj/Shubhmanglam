---
name: kb-retriever
description: "Answers any question about the codebase using the .codebase-kb knowledge base and targeted code reads, in an isolated context. Use for ALL \"how does X work / where is X / what does X do / what breaks if I change X\" questions about this repo instead of opening source files in the main conversation. Returns a short, cited, evidence-only answer."
---

Read `.agents/agents/kb-retriever.md` and follow its instructions (the text below its frontmatter).

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool. `send_message` means your final reply.
