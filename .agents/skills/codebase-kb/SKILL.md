---
name: codebase-kb
description: Builds and queries a citation-backed knowledge base of a codebase (PRD-style docs plus a symbol/search index in .codebase-kb/) so questions about the code are answered from small retrieved pieces instead of loading source into context. Subagents read the code in isolation and write PRDs where every claim cites exact file:line ranges; a verifier rejects anything the code doesn't support. Use whenever the user wants to understand, document, onboard onto, map, audit, or ask questions about a repository; asks to create PRDs from the code, reverse-engineer requirements, index the repo, or build a knowledge base/RAG for code; asks how something works, where something is defined or used, or what breaks if it changes; or whenever a .codebase-kb/ folder exists. Trigger even if the user never says "knowledge base". Don't use for writing new code, fixing a specific failing test, or general programming questions not about this repo.
---

# codebase-kb

Turns a repository into a small, verified, searchable knowledge base, then answers questions by retrieving only
the few lines that matter. Two goals drive every design choice:

1. **Context stays small.** Source code is read by scripts and isolated subagents, never pasted wholesale into the main
   conversation. Questions are answered by *retrieval* (search → read a PRD section → confirm a code span).
2. **Answers contain only what the code supports.** Every statement in the KB cites `[path:START-END]`; a script
   rejects uncited claims, bad line ranges and invented names; an independent verifier agent checks meaning.
   When the code doesn't say, the answer says so.

## What gets created (inside the target repo)

```
.codebase-kb/
├── README.md · PRD-TEMPLATE.md        how to use / how PRDs are written
├── 00-overview.md                     system map: purpose, modules, flows, stack, how to run
├── modules/<shard>.md                 one PRD per code area (≤ ~300 lines each)
├── cross-cutting/*.md                 data-model, api-surface, config-env, build-test-deploy, auth ... (only if present)
├── gaps.md                            what the code does NOT reveal
├── manifest.json                      per-doc hashes of the source files it was written from
├── index/ files.jsonl symbols.jsonl imports.jsonl shards.json kb.sqlite   (generated, FTS5 search)
└── tools/*.py                         the scripts below, copied in so the KB works without this skill
```

## Tools (all print capped output; run from the repo root as `python3 .codebase-kb/tools/<tool>.py`)

| Tool | Purpose |
|---|---|
| `scan.py` | Inventory files, plan shards sized to fit an agent's context. Prints a summary only. |
| `symbols.py build` | Symbols with exact line ranges + imports (Python via AST: exact; other languages: regex, approximate). |
| `outline.py PATH...` | Structure of files/dirs without bodies. Use before reading anything. |
| `span.py PATH S [E]` / `--symbol Q.name` / `kb:doc.md S E` | Read an exact, line-numbered, size-capped span (default cap 120 lines). |
| `grep.py PATTERN --path P` | Capped search; also how absence is proven. |
| `deps.py PATH --in/--out` | Import graph (heuristic; confirm key edges). |
| `search.py "question"` | Pointers to matching PRD sections, symbols, files; flags STALE docs. |
| `verify.py DOC [--stamp]` | Mechanical anti-hallucination gate for a PRD. |
| `index.py` | Rebuild search index + manifest after docs change. |
| `stale.py` | Which docs no longer match the code; which source files are uncovered. |

Subagent definitions live in `agents/` (`kb-mapper`, `kb-verifier`, `kb-synthesizer`, `kb-retriever`). They are
written once in Claude Code subagent format; `init_kb.py` converts them to Antigravity CLI's format when installing
them there. They also serve as role instructions when subagents are unavailable.

## Decide the mode

- No `.codebase-kb/` yet (or user asks to index/document the repo) → **BUILD**
- `.codebase-kb/` exists and the user asks about the code → **ASK** (never rebuild just to answer)
- `stale.py` shows stale/uncovered files, or the user changed code/pulled → **UPDATE**

Ask the user before BUILD only for what you can't infer: the repo path, and whether to install the subagents into
the repo (`.claude/agents/` for Claude Code, `.agents/agents/` for Antigravity CLI) so future sessions can call
`kb-retriever`. You know which tool you are running in, so name it; don't ask about that. Don't ask about anything else.

---

## Running in Claude Code vs Antigravity CLI

The tools and the contract are identical; only how subagents are launched differs.

- **Claude Code:** call `kb-mapper` / `kb-verifier` / `kb-synthesizer` / `kb-retriever` as subagents (installed in `.claude/agents/`).
- **Antigravity CLI (`agy`):** the same four agents are installed in `.agents/agents/` as custom subagents; start them
  with the `invoke_subagent` tool, naming the agent. Three things differ from what you may expect:
  1. A subagent starts with a **clean context** and does not see this conversation, so put everything it needs in the
     task text (the exact task strings below are written to be self-contained; add nothing else, and never paste code).
  2. Subagents run **asynchronously**: launch the batch, then wait for each one's result message before the next phase.
     Don't start verifiers on a doc whose mapper hasn't reported back.
  3. The user is prompted to approve shell commands unless they've allowed them; if the subagents stall waiting on
     approval, tell the user (`Alt+J` in the CLI jumps to the subagent that is waiting).
- If a `kb-*` agent isn't found after installing, ask the user to restart `agy`. If a subagent hangs on start, re-run the
  installer with `--no-tool-restrictions` (Antigravity can hang on a tool name it doesn't recognise).
- Use `python` instead of `python3` on Windows.

Details and the verified Antigravity facts this relies on are in `references/antigravity.md`.

---

## BUILD

Run these steps in order. After each phase print one status line for the user; don't narrate details.

1. **Init + scan.** `python3 <skill>/scripts/init_kb.py <repo> --install-agents <claude|antigravity>` (omit the flag if the
   user declined). `<skill>` is the folder containing this SKILL.md.
   This copies the tools into `.codebase-kb/`, scans, and prints the shard plan. Then
   `python3 .codebase-kb/tools/symbols.py build`.
   Large repos: lower `--budget` (e.g. 2000) so each shard fits comfortably; check that no shard is flagged OVERSIZE
   without a plan to split it.
2. **Map every shard** with `kb-mapper` — one subagent per shard, as many in parallel as the environment allows
   (typically 3-5 at once). Task text: `Document shard <id> following .codebase-kb/PRD-TEMPLATE.md.` Each returns ≤12 lines;
   keep only those summaries. Do not read what the mappers read — that is the point.
3. **Verify every module doc** with `kb-verifier` (one per doc, parallel). On REJECTED, send the failure list back to a
   fresh `kb-mapper` for that shard (give it the list), then re-verify. Maximum 3 rounds per doc; after that leave
   the doc unstamped and record why in `gaps.md`.
4. **Synthesize** with `kb-synthesizer` (overview, cross-cutting docs, gaps), then verify those with `kb-verifier` too.
5. **Index + health check.** `python3 .codebase-kb/tools/index.py` then `python3 .codebase-kb/tools/stale.py`.
   Anything uncovered or unstamped is reported to the user rather than hidden.
6. **Report** to the user in ≤10 lines: docs created, how many claims verified, files/areas not covered, top gaps, and
   the one-liner for asking questions. Offer to append `assets/instructions-snippet.md` to the repo's `CLAUDE.md` (Claude Code) or `AGENTS.md`
   (Antigravity CLI); it makes every future session route code questions through `kb-retriever`; do it only if they agree.

**If subagents are not available** (e.g. a plain chat with a code sandbox): perform the same roles one shard at a time
yourself, reading each `agents/kb-*.md` as your instructions for that role. Be honest with the user that
context isolation is weaker here — the code read for a shard stays in this conversation — and reduce the damage:
use `--budget 1500`, rely on `outline.py` + targeted `span.py` instead of whole-file reads, write each PRD to disk
immediately, and never restate code in your messages. For the strongest isolation recommend running the BUILD in
Claude Code or Antigravity CLI, where each shard's reading stays in the subagent's own context. Do the verifier role as a separate
pass with a fresh look at the cited lines, not by trusting your own memory of the code.

## ASK

1. `python3 .codebase-kb/tools/search.py "<question using the code's own vocabulary>"`
2. Delegate to `kb-retriever` if available, passing the user's question verbatim; relay its answer. Otherwise do its
   procedure yourself (read `agents/kb-retriever.md`): PRD section via `span.py kb:...`, then confirm in code with
   `span.py`, never reading more than ~500 lines total.
3. Answer in this shape: direct answer → cited evidence → what the code doesn't show. Cite `[path:start-end]`.
4. If the answer relies on a STALE doc, re-check the code lines and tell the user the doc is out of date; offer UPDATE.
5. If nothing relevant is found after search + two grep phrasings, say so and name what was searched. Do not fall back
   on general knowledge about the framework or project to fill the gap.

Question types and the fastest route are in `references/answering-protocol.md` (read it when the question is
about impact analysis, behaviour across modules, or "why" questions).

## UPDATE

`python3 .codebase-kb/tools/stale.py --rescan` lists stale docs and uncovered files. For each stale doc: re-run
`kb-mapper` on its shard (it rewrites the doc from the current code) → `kb-verifier` → `index.py`. New directories mean
re-running `scan.py` (it re-plans shards; keep existing shard ids where `covers` are unchanged). Re-synthesize the
overview only if module responsibilities changed. Never hand-edit a PRD claim without re-reading its cited lines.

---

## The anti-hallucination contract (applies to every agent and to you)

- **Code is the only source of truth.** Not memory of the framework, the project's public docs, or "how such systems
  usually work". If a fact isn't in a line you read in this session via a tool, it doesn't go in an answer or a PRD.
- **Every claim is cited** with the tightest `[path:START-END]`. Line numbers come from tool output, never estimated.
- **Observed ≠ intended.** State behaviour. State intent only when a comment/docstring says it (and cite it).
- **Unknown is a valid, valuable answer.** Use `UNKNOWN:` (can't be determined from code: runtime data, reflection,
  generated code, third-party internals, deployment) and `NOT_IN_CODE:` + `searched:` (proven absent by grep).
- **Dependencies are black boxes.** Say how the code calls a library, not what the library does.
- **The checks are layered because each layer misses something:** `verify.py` catches missing/invalid citations and
  invented names/values but not wrong meaning; `kb-verifier` catches wrong meaning but samples large docs; the
  retriever re-reads the cited code at answer time, which catches both stale and wrong docs. Keep all three.

## Context-budget rules

- Main conversation never opens source files larger than ~60 lines directly; use `span.py` (capped) or delegate.
- Never `cat` a KB doc; use `search.py` → `span.py kb:<doc> START END`.
- Keep subagent returns short (the agent files cap them). Don't re-read what a subagent already summarized.
- Typical answer cost: 1 search (~25 lines) + 1-2 PRD sections (~40 lines) + 1-3 code spans (~100 lines).

## Honest limits (say these to the user when relevant; details in `references/limits.md`)

Static reading only: runtime behaviour, data contents, config injected at deploy time, reflection/metaprogramming and
generated code can't be known. Non-Python symbol extraction is regex-based (approximate ranges; method nesting
can be wrong in unusual syntax) — the verifier and span reads compensate, but unusual repos may need hand-checking.
Import graphs are heuristic. Files over 1 MB, binaries, lock files and minified bundles are not indexed.