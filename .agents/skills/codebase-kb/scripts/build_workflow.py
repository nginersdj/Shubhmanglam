"""Antigravity workflow that builds or refreshes .codebase-kb. Run it with the run_workflow tool:

    run_workflow(ScriptPath="<abs path to this file>", Description="Build the codebase knowledge base",
                 Args={"only": [], "parallel": 4, "attempts": 3, "synthesize": true, "model": "inherit"})

Prerequisite: init_kb.py and symbols.py build have run (see SKILL.md). All args are optional. It only maps shards
that pending.py reports, so running it again resumes an interrupted build or refreshes stale docs.
agent, parallel, phase, log, tokens_used and args are provided by the workflow runtime.
"""
import asyncio
import json
import subprocess
import sys

TOOLS = ".codebase-kb/tools"
TEXT = {"type": "string"}
opts = dict(globals().get("args") or {})


def tool(name, *extra):
    r = subprocess.run([sys.executable, f"{TOOLS}/{name}", *extra], capture_output=True, text=True)
    if r.returncode and name != "verify.py":
        raise RuntimeError(f"{name} failed: {r.stderr[-800:] or r.stdout[-800:]}")
    return r.stdout


def waiting():
    tool("index.py")
    return json.loads(tool("pending.py", "--json"))


gate = asyncio.Semaphore(int(opts.get("parallel", 4)))


async def run(type_name, role, prompt):
    async with gate:
        try:
            return await agent(prompt, TEXT, role=role, type_name=type_name, model=opts.get("model", "inherit"))
        except Exception as error:  # one failed agent must not cancel the whole batch
            log(f"{role} failed: {error}")
            return f"AGENT FAILED: {error}"


async def document(shard):
    note = ""
    for attempt in range(1, int(opts.get("attempts", 3)) + 1):
        await run("kb-mapper", f"Map {shard['id']}",
                  f"Document shard {shard['id']} following .codebase-kb/PRD-TEMPLATE.md.{note}")
        verdict = await run("kb-verifier", f"Verify {shard['id']}",
                            f"Verify the knowledge-base doc(s) for shard {shard['id']} (planned path "
                            f".codebase-kb/{shard['doc']}.md; a split shard adds -<part> files). Stamp what passes.")
        if "REJECTED" not in verdict and "AGENT FAILED" not in verdict:
            return True
        note = f" A reviewer rejected attempt {attempt}; fix these:\n{verdict[:2000]}"
    log(f"{shard['id']}: left unverified after all attempts")
    return False


phase("Map and verify")
todo = waiting()
if opts.get("only"):
    todo = [s for s in todo if s["id"] in opts["only"]]
log(f"{len(todo)} shard(s) to map")
await parallel(todo, document)
left = waiting()
log(f"{len(left)} shard(s) still pending: {', '.join(s['id'] for s in left[:12])}")

if opts.get("synthesize", not opts.get("only")) and not left:
    phase("Synthesize")
    for attempt in range(2):
        written = await run("kb-synthesizer", "Synthesize", "Write the overview, cross-cutting docs, gaps and glossary.")
        verdict = await run("kb-verifier", "Verify overview",
                            "Verify 00-overview.md and every cross-cutting/*.md in .codebase-kb/. Stamp what passes.")
        if "REJECTED" not in verdict:
            break
    tool("index.py")
elif left:
    log("Overview skipped until every shard is verified. Run this workflow again.")

tool("index.py")
print(tool("stale.py") if not opts.get("only") else tool("pending.py"))
print("tokens used:", tokens_used())
