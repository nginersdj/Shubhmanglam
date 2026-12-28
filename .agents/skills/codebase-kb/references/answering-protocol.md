# Answering protocol by question type

Read this when the question isn't a simple "what does X do". Every route ends with confirming the specific lines in
code and citing them.

| Question | Route | Pitfalls |
|---|---|---|
| **Where is X defined / used?** | `search.py "X"` → symbols for the definition; `grep.py "\bX\b" --path ...` for usages. List files with counts (`grep.py -c`), show only the most relevant lines. | Don't claim "only used in A" from one grep: say "found N uses in these files". Dynamic access (strings, getattr, reflection) can hide uses — mention if the code has such patterns near X. |
| **What does X do / how does it work?** | PRD section → `span.py --symbol X`. Walk the body in order; cite each step. | Don't explain what called library functions do. Name them. |
| **Feature / requirement behaviour ("what happens when a user does Y")** | `search.py` for Y words → module PRD "Key flows" → follow the flow's cites in code, crossing modules via the imports/calls you can see. | Stop at the boundary of what you read: "then it calls `foo()` in module B (not read)". |
| **Impact: "what breaks if I change X?"** | `deps.py <file> --in` + `grep.py` for the symbol + tests that mention it (`grep.py X --kind test`). Report callers with file:line. | Static view only: say so. Heuristic import resolution → confirm each caller with `span.py`. |
| **A flow across services** | `wiring.py <word>` for the call edges → confirm both ends with `span.py`. | It matches URL strings only; webhooks and vendor calls are not listed. |
| **Data model / API / config questions** | `cross-cutting/*.md` first, then confirm rows in code. | Tables in docs can be stale — check STALE flag. |
| **Why was X done this way?** | Look only for comments, docstrings, commit-style notes, ADR/docs in repo (`grep.py -i "why|because|workaround|hack|todo|fixme" --path ...`). | Without such text: "The code doesn't state why." Do not invent a rationale. |
| **Architecture overview** | `00-overview.md` sections; confirm 2-3 entry-point claims in code. | Overview is a map, not proof; say which parts you confirmed. |
| **How do I run/test/deploy?** | `build-test-deploy.md` → confirm commands in Makefile/CI/README lines. | Only commands that appear in files. |
| **Is there a bug in X?** | Read the code, report concrete, cited observations (e.g. unchecked None at L42). Label as analysis, separate from facts. | Don't assert a runtime failure you can't derive from the lines. |
| **Compare / summarise several modules** | Use module PRD "Purpose" + "Public interface" sections only (via `span.py` on those ranges). | Don't merge claims across docs without checking they refer to the same thing. |

## Answer skeleton

```
<Direct answer in 1-4 sentences, each ending in [path:start-end].>

Details
- <step/fact> [path:start-end]
- ...

Not determinable from the code
- <what a reader might assume but the lines don't show>

Evidence: N code spans, M PRD sections · KB freshness: current | STALE (<docs>)
```

## When retrieval finds nothing

1. Re-search with identifiers/strings from the question; 2. `grep.py` two phrasings; 3. check `outline.py` of the
likely directory; 4. If still nothing: "I couldn't find X in the indexed files (searched: ...)". Offer: the file may be
outside the index (>1 MB, generated, ignored by .gitignore) or named differently — ask the user for a hint.
