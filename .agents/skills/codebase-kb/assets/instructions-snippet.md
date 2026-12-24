## Codebase questions (knowledge base)

A verified, citation-backed knowledge base of this repo lives in `.codebase-kb/`.
For any question about how the code works, where something is, or what it does:
1. Delegate to the `kb-retriever` subagent (or, if unavailable, run `python3 .codebase-kb/tools/search.py "<question>"`
   and read only the returned line ranges with `span.py`). Do not open large source files directly.
2. Answer only from retrieved code/PRD lines, cite `[path:start-end]`, and say "not found in the code" when it isn't.
3. If `python3 .codebase-kb/tools/stale.py` reports stale docs, say so and prefer the code over the PRD.
