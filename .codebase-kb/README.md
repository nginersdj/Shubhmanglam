# .codebase-kb — retrieval knowledge base for this repository

PRD-style documents reverse-engineered from the code. Every statement cites the code it came from as
`[path:START-END]` and is mechanically checked by `tools/verify.py`. Nothing here is from memory or guesswork.

**Do not read this folder wholesale.** Retrieve instead:

```bash
python3 .codebase-kb/tools/search.py "your question"          # pointers to PRD sections + symbols + files
python3 .codebase-kb/tools/span.py kb:modules/x.md 30 58      # read a PRD section (line range from search)
python3 .codebase-kb/tools/span.py src/a.py 42 77             # read exact code lines (capped)
python3 .codebase-kb/tools/outline.py src/pkg/               # structure of files without bodies
python3 .codebase-kb/tools/grep.py "pattern" --path src/      # capped search; proves absence
python3 .codebase-kb/tools/deps.py src/pkg --in               # who imports this (heuristic)
python3 .codebase-kb/tools/wiring.py holds                  # which service call lands on which endpoint
python3 .codebase-kb/tools/pending.py                        # shards still to document
python3 .codebase-kb/tools/stale.py                           # is the KB still in sync with the code?
```

Layout: `00-overview.md` (system map) · `modules/*.md` (one PRD per code area) · `cross-cutting/*.md`
(data model, API surface, config, build/test) · `gaps.md` (what the code does not reveal) · `index/` (generated).

Rules for answering from this KB: code beats PRD when they disagree; if it isn't in the code, say so; cite
`[path:lines]` for every claim. If `stale.py` reports STALE docs, re-read the cited code before trusting them.
