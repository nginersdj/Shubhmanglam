#!/usr/bin/env python3
"""List shards that still need mapping: not documented, not verified, or changed since. Run after index.py.

    python3 pending.py [--repo PATH] [--json]
A shard is done only when every file in it is covered by a verified, current doc under modules/, so this works
even when a mapper split one shard into several docs.
"""
import argparse, json, os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *


def pending(repo):
    kb = kb_dir(repo)
    shards = json.loads((kb / "index" / "shards.json").read_text())["shards"]
    files = [r["path"] for r in load_jsonl(kb / "index" / "files.jsonl")]
    kinds = {r["path"]: r["kind"] for r in load_jsonl(kb / "index" / "files.jsonl")}
    mapped = set(load_kb_config(repo).get("map_kinds", ["src", "test", "config", "doc"]))
    mp = kb / "manifest.json"
    docs = json.loads(mp.read_text())["docs"] if mp.exists() else {}
    done, why = set(), {}
    for doc_id, d in docs.items():
        if not doc_id.startswith("modules/"):
            continue
        current = all((Path(repo) / f).is_file() and sha1_file(Path(repo) / f) == h for f, h in d["files"].items())
        now = {f for f in files if covers_match(f, d["covers"]) and kinds[f] in mapped}
        added = now - set(d["files"])
        if d.get("verified") and current and not added:
            done |= now
        else:
            for f in now:
                why[f] = "unverified" if not d.get("verified") else "stale"
    out = []
    for s in shards:
        todo = [f for f in files if covers_match(f, s["covers"]) and kinds[f] in mapped and f not in done]
        if todo:
            reasons = sorted({why.get(f, "missing") for f in todo})
            out.append({"id": s["id"], "doc": s["doc"], "reason": "+".join(reasons), "loc": s["loc"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = pending(resolve_repo(a.repo))
    if a.json:
        print(json.dumps(rows))
        return 0
    for r in rows:
        print(f"{r['id']:<34} {r['reason']:<12} {r['loc']} loc")
    print(f"{len(rows)} shard(s) pending")
    return 0


if __name__ == "__main__":
    sys.exit(main())
