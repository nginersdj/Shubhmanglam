#!/usr/bin/env python3
"""Inventory the repo and plan shards. Writes index/files.jsonl and index/shards.json.

Prints a compact summary only (never file contents), so it is safe to run in the main context.

    python scan.py [--repo PATH] [--budget 3500]
"""
import argparse, json, os, re, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

MANIFESTS = ["package.json", "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile", "go.mod",
             "Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "composer.json", "mix.exs",
             "Dockerfile", "docker-compose.yml", "docker-compose.yaml", "Makefile", "tsconfig.json", "CMakeLists.txt"]
ENTRY_RE = re.compile(r"(^|/)(main|app|server|index|cli|manage|run|wsgi|asgi|__main__|program|application)\.[a-z]+$", re.I)


def weight(r):
    return r["lines"] * (0.3 if r["kind"] == "doc" else 1.0)


def build_tree(recs):
    root = {"path": "", "files": [], "dirs": {}}
    for r in recs:
        parts = r["path"].split("/")
        node = root
        for i, d in enumerate(parts[:-1]):
            node = node["dirs"].setdefault(d, {"path": "/".join(parts[:i + 1]), "files": [], "dirs": {}})
        node["files"].append(r)
    return root


def total(node):
    if "_t" not in node:
        node["_t"] = sum(weight(f) for f in node["files"]) + sum(total(c) for c in node["dirs"].values())
    return node["_t"]


def all_files(node):
    out = list(node["files"])
    for c in node["dirs"].values():
        out += all_files(c)
    return out


def plan(node, budget):
    """Return shards: dict(kind, dir, files). Subtree shards cover 'dir/', root-file shards list files."""
    if total(node) <= budget:
        fs = all_files(node)
        return [{"dir": node["path"], "subtree": True, "files": fs}] if fs else []
    shards = []
    for name in sorted(node["dirs"]):
        shards += plan(node["dirs"][name], budget)
    if node["files"]:
        shards.append({"dir": node["path"], "subtree": False, "files": list(node["files"])})
    return shards


def parent_dir(p):
    return p.rsplit("/", 1)[0] if "/" in p else ""


def merge_small(shards, budget):
    """Greedy-merge adjacent small shards that share a parent directory."""
    shards = sorted(shards, key=lambda s: s["dir"])
    out = []
    for s in shards:
        s["w"] = sum(weight(f) for f in s["files"])
        if out:
            p = out[-1]
            if parent_dir(p["dir"]) == parent_dir(s["dir"]) and p["w"] + s["w"] <= budget and (p["w"] < budget * 0.35 or s["w"] < budget * 0.35):
                p["parts"].append(s)
                p["files"] += s["files"]
                p["w"] += s["w"]
                continue
        s["parts"] = [s.copy()]
        out.append(s)
    return out


def slugify(s):
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s or "repo-root"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    ap.add_argument("--budget", type=int, default=3500, help="max weighted source lines per shard (default 3500)")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    recs = []
    for rel in list_repo_files(repo):
        r = file_record(repo, rel)
        if r:
            recs.append(r)
    if not recs:
        print("No indexable files found in", repo)
        return 1
    write_jsonl(kb / "index" / "files.jsonl", recs)

    tree = build_tree(recs)
    raw = merge_small(plan(tree, a.budget), a.budget)
    shards, used = [], set()
    for s in raw:
        if len(s["parts"]) == 1 and s["subtree"]:
            covers, name = [s["dir"] + "/" if s["dir"] else "**"], s["dir"] or "repo-root"
        else:
            covers = []
            for p in s["parts"]:
                covers += ([p["dir"] + "/"] if p["subtree"] else sorted(f["path"] for f in p["files"]))
            name = s["dir"] or "repo-root"
            if len(s["parts"]) > 1:
                name = parent_dir(s["parts"][0]["dir"]) or "repo-root"
                name += " (merged)"
            elif not s["subtree"]:
                name = (s["dir"] or "repo-root") + " (direct files)"
        sid = slugify(name)
        base, n = sid, 2
        while sid in used:
            sid, n = f"{base}-{n}", n + 1
        used.add(sid)
        fs = s["files"]
        kinds = Counter(f["kind"] for f in fs)
        langs = Counter(f["lang"] for f in fs if f["kind"] in ("src", "test"))
        shards.append({
            "id": sid, "name": name, "doc": f"modules/{sid}", "covers": covers, "files": len(fs),
            "loc": sum(f["lines"] for f in fs), "weighted_loc": round(s["w"]),
            "kinds": dict(kinds), "langs": dict(langs.most_common(3)),
            "oversize": s["w"] > a.budget * 1.2,
            "largest_file": max(fs, key=lambda f: f["lines"])["path"],
        })
    (kb / "index").mkdir(parents=True, exist_ok=True)
    (kb / "index" / "shards.json").write_text(json.dumps({"budget": a.budget, "shards": shards}, indent=1))

    # ---- compact summary ----
    langs = Counter()
    for r in recs:
        if r["kind"] in ("src", "test"):
            langs[r["lang"]] += r["lines"]
    print(f"repo: {repo}")
    print(f"indexed files: {len(recs)}  total lines: {sum(r['lines'] for r in recs)}")
    print("languages (lines): " + ", ".join(f"{l} {n}" for l, n in langs.most_common(6)))
    mf = [r["path"] for r in recs if os.path.basename(r["path"]) in MANIFESTS and r["path"].count("/") <= 2]
    print("manifests/build files: " + (", ".join(mf[:12]) or "none"))
    ent = [r["path"] for r in recs if r["kind"] == "src" and ENTRY_RE.search(r["path"])]
    print("entry-point candidates (unverified guesses): " + (", ".join(ent[:12]) or "none"))
    tops = defaultdict(int)
    for r in recs:
        tops[r["path"].split("/")[0] if "/" in r["path"] else "(root files)"] += r["lines"]
    print("top-level: " + ", ".join(f"{k} {v}" for k, v in sorted(tops.items(), key=lambda kv: -kv[1])[:10]))
    print(f"\nshard plan ({len(shards)} shards, budget {a.budget}):")
    for s in shards:
        flag = "  OVERSIZE (split the PRD by file groups)" if s["oversize"] else ""
        print(f"  {s['id']:<32} {s['files']:>4} files {s['loc']:>6} loc  -> {s['doc']}.md  covers {', '.join(s['covers'][:3])}{' ...' if len(s['covers']) > 3 else ''}{flag}")
    print(f"\nwrote {kb/'index'/'files.jsonl'} and shards.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
