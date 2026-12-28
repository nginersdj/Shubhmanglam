#!/usr/bin/env python3
"""Find PRDs that no longer match the code, and source files no PRD covers.

    python stale.py [--repo PATH] [--rescan]
Exit 0 = KB is current; 1 = stale or uncovered files exist (lists the shards/docs to refresh).
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    ap.add_argument("--rescan", action="store_true", help="re-list repo files (detects NEW files) instead of trusting files.jsonl")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    mp = kb / "manifest.json"
    if not mp.exists():
        print("no manifest.json: run index.py after writing PRDs")
        return 1
    manifest = json.loads(mp.read_text())
    recs = load_jsonl(kb / "index" / "files.jsonl")
    if a.rescan:  # also pick up files created since the last scan
        recs = [r for r in (file_record(repo, p) for p in list_repo_files(repo)) if r]
    cur = {}
    for r in recs:  # hash what is on disk NOW; files.jsonl only tells us which paths to look at
        p = Path(repo) / r["path"]
        if p.is_file():
            cur[r["path"]] = sha1_file(p)
    stale, covered = [], set()
    for doc, d in manifest["docs"].items():
        for f in cur:
            if covers_match(f, d["covers"]):
                covered.add(f)
        changed, removed, added = [], [], []
        for f, h in d["files"].items():
            if f not in cur:
                removed.append(f)
            elif cur[f] != h:
                changed.append(f)
        added = [f for f in cur if covers_match(f, d["covers"]) and f not in d["files"]]
        if changed or removed or added:
            stale.append((doc, changed, removed, added))
        elif not d.get("verified"):
            stale.append((doc, [], [], []))
    uncovered = sorted(f for f in cur if f not in covered)
    code_uncovered = [f for f in uncovered if next((r["kind"] for r in recs if r["path"] == f), "") in load_kb_config(repo).get("map_kinds", ["src", "test"])
                      and next((r["kind"] for r in recs if r["path"] == f), "") != "config"]
    head, dirty = git_head(repo)
    if head and manifest.get("repo_commit") and head != manifest["repo_commit"]:
        print(f"git HEAD moved: indexed at {manifest['repo_commit'][:10]}, now {head[:10]}")
    for doc, ch, rm, ad in stale:
        why = []
        if ch: why.append(f"{len(ch)} changed ({', '.join(ch[:3])}{'...' if len(ch) > 3 else ''})")
        if rm: why.append(f"{len(rm)} removed ({', '.join(rm[:3])})")
        if ad: why.append(f"{len(ad)} new ({', '.join(ad[:3])})")
        if not why: why.append("not verified")
        print(f"STALE {doc}.md: " + "; ".join(why))
    if code_uncovered:
        print(f"UNCOVERED source/test files (no PRD covers them): {len(code_uncovered)}")
        for f in code_uncovered[:15]:
            print("  ", f)
        if len(code_uncovered) > 15:
            print(f"   ... {len(code_uncovered) - 15} more; re-run scan.py to re-plan shards")
    if not stale and not code_uncovered:
        print("KB is current: all PRDs match the code they cover and every source file is covered.")
        return 0
    print("\nRefresh: re-run the kb-mapper only for the STALE docs' shards (and new shards), then index.py.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
