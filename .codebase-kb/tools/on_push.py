#!/usr/bin/env python3
"""Keep the knowledge base learned: run after `git push` by the pre-push hook (see install_hook.py).

    on_push.py --hook             called by git; reads pushed refs on stdin, starts the work in the background
    on_push.py --run BASE HEAD    do the work in the foreground (--dry-run: show the plan, no model calls)

The push is never delayed or blocked. Work: record what was pushed in history.md, find the docs the push made
stale, have kb-updater (kb-mapper for new code) rewrite them headlessly, then have kb-verifier check them.
A doc only counts as current again after the verifier passes it; anything else is retried on the next push.
"""
import argparse, fcntl, json, os, shutil, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from pending import pending
from verify import stamp

ZERO = "0" * 40
# Session-only permission for headless agents: the knowledge-base tools and nothing else.
SETTINGS = {"permissions": {"allow": ["command(python3 .codebase-kb/tools)"]}}
MAX_HISTORY = 200


def log(msg):
    print(f"{time.strftime('%F %T')} {msg}", flush=True)


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)
    return r.stdout if r.returncode == 0 else ""


def tool(repo, *args):
    subprocess.run([sys.executable, str(Path(__file__).parent / args[0]), *args[1:], "--repo", str(repo)],
                   check=True, stdout=subprocess.DEVNULL)


def pushed_range(repo, base, head):
    """(commits as (sha, date, subject), changed files, added files) for one pushed ref."""
    rng = [f"{base}..{head}"] if base != ZERO and git(repo, "cat-file", "-t", base) else [head, "--not", "--remotes"]
    commits = [tuple(l.split("\t", 2)) for l in git(repo, "log", "--format=%h%x09%as%x09%s", *rng).splitlines()]
    changed, added = set(), set()
    for line in git(repo, "log", "--name-status", "--no-renames", "--format=", *rng).splitlines():
        if "\t" in line:
            status, path = line.split("\t", 1)
            changed.add(path)
            if status == "A":
                added.add(path)
    return commits, changed, added


def remember(kb, commits, files):
    """Newest-first record of what was pushed. Taken from git, so it needs no model and no verification."""
    p = kb / "history.md"
    old = p.read_text(encoding="utf-8").split("\n## ")[1:] if p.is_file() else []
    seen = {e.split(" ", 2)[1] for e in old if len(e.split(" ", 2)) > 1}
    shown = ", ".join(sorted(files)[:12]) + (f" (+{len(files) - 12} more)" if len(files) > 12 else "")
    new = [f"{date} {sha} {subject}\n- files in this push: {shown}\n" for sha, date, subject in commits if sha not in seen]
    entries = (new + old)[:MAX_HISTORY]
    head = "# Push history (from git, newest first)\n\n"
    p.write_text(head + "".join("## " + e.rstrip("\n") + "\n\n" for e in entries), encoding="utf-8")


def plan(repo, kb, changed, added):
    """Shard ids to update now: touched by this push first, then work left over from earlier pushes."""
    shards = {s["id"]: s for s in json.loads((kb / "index" / "shards.json").read_text())["shards"]}
    rows = {r["id"]: r for r in pending(repo)}
    qp = kb / "index" / "push-queue.json"
    queued = json.loads(qp.read_text()) if qp.is_file() else []
    first, later = [], []
    for sid, row in rows.items():
        covers = shards[sid]["covers"]
        touched = any(covers_match(f, covers) for f in changed)
        new_code = any(covers_match(f, covers) for f in added)
        documented = row["reason"] != "missing"
        # A shard nobody ever built is left to the initial build, unless this push brought new code into it.
        if touched and (documented or new_code):
            first.append(sid)
        elif sid in queued or "stale" in row["reason"]:
            later.append(sid)
    return [shards[s] for s in first + later]


def docs_of(repo, kb, shard):
    """Existing module docs that describe files of this shard."""
    manifest = json.loads((kb / "manifest.json").read_text())["docs"]
    files = [r["path"] for r in load_jsonl(kb / "index" / "files.jsonl") if covers_match(r["path"], shard["covers"])]
    out = [d for d, v in manifest.items()
           if d.startswith("modules/") and any(covers_match(f, v["covers"]) for f in files)]
    if not out and (kb / f"{shard['doc']}.md").is_file():
        out = [shard["doc"]]
    return out, files


def agent(repo, agy, name, prompt, model):
    cmd = [agy, "--agent", name, "-p", prompt, "--settings", json.dumps(SETTINGS), "--new-project",
           "--print-timeout", "14m"] + (["--model", model] if model else [])
    log(f"  agent {name} started")
    try:
        r = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
        log(f"  agent {name} exit {r.returncode}\n" + (r.stdout + r.stderr).strip()[-1500:])
    except subprocess.TimeoutExpired:
        log(f"  agent {name} timed out")


def update(repo, kb, agy, shard, changed, model):
    docs, files = docs_of(repo, kb, shard)
    before = {f: sha1_file(repo / f) for f in files if (repo / f).is_file()}
    old = json.loads((kb / "manifest.json").read_text())["docs"]
    for d in docs:
        stamp(kb / f"{d}.md", False)  # so that only the verifier's new stamp counts
    touched = sorted(f for f in set(changed) if covers_match(f, shard["covers"]))
    if docs:
        agent(repo, agy, "kb-updater",
              f"Update shard {shard['id']}. Docs: {', '.join(d + '.md' for d in docs)} (under .codebase-kb/). "
              f"Files changed by the push: {', '.join(touched) or 'unknown; compare every claim with the code'}.", model)
    else:
        agent(repo, agy, "kb-mapper", f"Document shard {shard['id']} following .codebase-kb/PRD-TEMPLATE.md.", model)
        tool(repo, "index.py")
    docs, _ = docs_of(repo, kb, shard)
    if not docs:
        log("  no doc was written")
        return False
    for d in docs:
        stamp(kb / f"{d}.md", False)  # the author never stamps its own work
        agent(repo, agy, "kb-verifier",
              f"Verify .codebase-kb/{d}.md and stamp it if it passes. It was just updated: check every claim that "
              f"cites one of these files, whatever the doc's size: {', '.join(touched) or 'all cited files'}.", model)
    moved = any(not (repo / f).is_file() or sha1_file(repo / f) != h for f, h in before.items())
    passed = [d for d in docs
              if parse_frontmatter((kb / f"{d}.md").read_text(encoding="utf-8"))[0].get("verified") and not moved]
    mp = kb / "manifest.json"
    manifest = json.loads(mp.read_text())
    for d in passed:
        manifest["docs"].pop(d, None)  # accept today's file hashes, even if no wording had to change
    mp.write_text(json.dumps(manifest, indent=1))
    for d in docs:
        if d not in passed:
            stamp(kb / f"{d}.md", False)
    tool(repo, "index.py")
    manifest = json.loads(mp.read_text())
    for d in docs:
        if d not in passed and d in old:
            manifest["docs"][d]["files"] = old[d]["files"]  # keep it flagged STALE
    mp.write_text(json.dumps(manifest, indent=1))
    if moved:
        log("  files changed while the agents were working; will redo on the next push")
    return len(passed) == len(docs)


def run(repo, ranges, dry):
    kb = kb_dir(repo)
    if not (kb / "manifest.json").is_file():
        log("knowledge base not built yet: nothing to update")
        return 0
    commits, changed, added = [], set(), set()
    for base, head in ranges:
        c, ch, ad = pushed_range(repo, base, head)
        commits += c
        changed |= ch
        added |= ad
    cfg = load_kb_config(repo)
    opts = cfg.get("on_push", {})
    budget = json.loads((kb / "index" / "shards.json").read_text()).get("budget", 3500)
    tool(repo, "scan.py", "--budget", str(budget))
    tool(repo, "symbols.py", "build")
    tool(repo, "index.py")
    todo = plan(repo, kb, changed, added)
    limit = int(opts.get("max_shards", 3))
    log(f"{len(commits)} commit(s), {len(changed)} file(s); {len(todo)} shard(s) to update, limit {limit} per push")
    for s in todo:
        log(f"  {'now  ' if s in todo[:limit] else 'later'} {s['id']}")
    if dry:
        return 0
    remember(kb, commits, changed)
    agy = shutil.which("agy") or str(Path.home() / ".local/bin/agy")
    left = [s["id"] for s in todo[limit:]]
    for shard in todo[:limit]:
        log(f"updating {shard['id']}")
        try:
            ok = update(repo, kb, agy, shard, changed, opts.get("model"))
        except Exception as error:  # one bad shard must not lose the queue
            log(f"  error: {error!r}")
            ok = False
        if not ok:
            left.append(shard["id"])
        log(f"{shard['id']}: {'updated and verified' if ok else 'NOT verified, queued for the next push'}")
    (kb / "index" / "push-queue.json").write_text(json.dumps(left))
    log("done")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hook", action="store_true")
    ap.add_argument("--run", nargs="+", metavar="SHA", help="pairs of BASE HEAD")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repo")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    if a.hook:
        refs = [l.split() for l in sys.stdin.read().splitlines()]
        pairs = [x for r in refs if len(r) == 4 and r[1] != ZERO and r[2].startswith("refs/heads/") for x in (r[3], r[1])]
        if not pairs or os.environ.get("KB_ON_PUSH") == "0" or not (kb / "manifest.json").is_file():
            return 0
        logfile = kb / "index" / "push.log"
        logfile.parent.mkdir(exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with open(logfile, "a") as out:
            subprocess.Popen([sys.executable, __file__, "--repo", str(repo), "--run", *pairs], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=out, env=env, start_new_session=True)
        print(f"codebase-kb: updating the knowledge base in the background (log: {logfile})", file=sys.stderr)
        return 0
    if not a.run or len(a.run) % 2:
        ap.error("use --hook, or --run BASE HEAD")
    (kb / "index").mkdir(parents=True, exist_ok=True)
    with open(kb / "index" / "push.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # a second push waits for the first one's update
        return run(repo, list(zip(a.run[::2], a.run[1::2])), a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
