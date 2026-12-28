#!/usr/bin/env python3
"""(Re)build the retrieval index: index/kb.sqlite (FTS5 over PRD sections, symbols, file paths) and manifest.json
(which source-file hashes each PRD was written against). Run after writing or updating PRDs.

    python index.py [--repo PATH]
"""
import argparse, json, os, re, sqlite3, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

SKIP_DIRS = {"index", "tools", "review"}
HEAD_RE = re.compile(r"^(#{1,4})\s+(.*\S)\s*$")


def kb_docs(kb):
    out = []
    for p in sorted(kb.rglob("*.md")):
        rel = p.relative_to(kb).as_posix()
        if rel.split("/")[0] in SKIP_DIRS or rel in ("README.md", "PRD-TEMPLATE.md", "glossary.md", "history.md"):
            continue
        out.append((rel, p))
    return out


def sections(text, body_start):
    lines = text.splitlines()
    secs, cur, fence = [], None, False
    for i, ln in enumerate(lines, start=1):
        if i < body_start:
            continue
        if ln.strip().startswith("```"):
            fence = not fence
        m = None if fence else HEAD_RE.match(ln)
        if m:
            if cur:
                cur["end"] = i - 1
                secs.append(cur)
            cur = {"heading": m.group(2), "start": i, "end": len(lines), "body": []}
        else:
            if cur is None:
                cur = {"heading": "(preamble)", "start": i, "end": len(lines), "body": []}
            cur["body"].append(ln)
    if cur:
        cur["end"] = len(lines)
        secs.append(cur)
    return [s for s in secs if "".join(s["body"]).strip() or s["heading"] != "(preamble)"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    recs = load_jsonl(kb / "index" / "files.jsonl")
    syms = load_jsonl(kb / "index" / "symbols.jsonl")
    if not recs:
        print("Run scan.py first.")
        return 1
    mp = kb / "manifest.json"
    previous = json.loads(mp.read_text())["docs"] if mp.exists() else {}
    db_path = kb / "index" / "kb.sqlite"
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(db_path)
    tok = "porter unicode61 tokenchars '_'"
    db.execute(f"CREATE VIRTUAL TABLE sec USING fts5(doc UNINDEXED, heading, start UNINDEXED, end UNINDEXED, body, terms, tokenize=\"{tok}\")")
    db.execute(f"CREATE VIRTUAL TABLE sym USING fts5(name, qname, kind UNINDEXED, path UNINDEXED, start UNINDEXED, end UNINDEXED, sig, doc, terms, tokenize=\"{tok}\")")
    db.execute(f"CREATE VIRTUAL TABLE fil USING fts5(path, kind UNINDEXED, lang UNINDEXED, lines UNINDEXED, terms, tokenize=\"{tok}\")")

    db.execute(f"CREATE VIRTUAL TABLE spec USING fts5(path UNINDEXED, heading, start UNINDEXED, end UNINDEXED, body, terms, tokenize=\"{tok}\")")
    spec_dirs = tuple(load_kb_config(repo).get("spec_dirs", []))
    for r in recs:
        p = Path(repo) / r["path"]
        if spec_dirs and r["path"].startswith(spec_dirs) and r["path"].endswith(".md") and p.is_file():
            for s in sections(p.read_text(encoding="utf-8", errors="replace"), 1):
                body = "\n".join(s["body"])
                db.execute("INSERT INTO spec VALUES (?,?,?,?,?,?)", (r["path"], s["heading"], s["start"], s["end"],
                           body, split_identifiers(s["heading"] + " " + body)))
    manifest = {"created": time.strftime("%Y-%m-%dT%H:%M:%S"), "docs": {}}
    head, dirty = git_head(repo)
    manifest["repo_commit"], manifest["repo_dirty_at_index"] = head, dirty
    by_path = {r["path"]: r for r in recs}
    n_sec = 0
    for rel, p in kb_docs(kb):
        text = p.read_text(encoding="utf-8", errors="replace")
        meta, body_start = parse_frontmatter(text)
        doc_id = rel[:-3]
        covers = meta.get("covers", []) or []
        if isinstance(covers, str):
            covers = [covers]
        files = {f: by_path[f]["sha1"] for f in sorted(by_path) if covers_match(f, covers)}
        doc_sha = sha1_bytes(text.encode())
        old = previous.get(doc_id)
        if old and old.get("doc_sha1") == doc_sha:
            files = old["files"]  # doc not rewritten: keep the hashes it was written from, so drift stays visible
        manifest["docs"][doc_id] = {"title": meta.get("title", doc_id), "kind": meta.get("kind", ""), "covers": covers,
                                    "files": files, "verified": bool(meta.get("verified", False)),
                                    "doc_sha1": doc_sha}
        for s in sections(text, body_start):
            body = "\n".join(s["body"])
            db.execute("INSERT INTO sec VALUES (?,?,?,?,?,?)",
                       (rel, s["heading"], s["start"], s["end"], body, split_identifiers(s["heading"] + " " + body)))
            n_sec += 1
    for s in syms:
        db.execute("INSERT INTO sym VALUES (?,?,?,?,?,?,?,?,?)",
                   (s["name"], s["qname"], s["kind"], s["path"], s["start"], s["end"], s.get("sig", ""), s.get("doc", ""),
                    split_identifiers(s["qname"] + " " + s.get("doc", "") + " " + " ".join(s.get("decor", [])))))
    for r in recs:
        db.execute("INSERT INTO fil VALUES (?,?,?,?,?)", (r["path"], r["kind"], r["lang"], r["lines"], split_identifiers(r["path"])))
    db.commit()
    db.close()
    (kb / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"indexed {len(manifest['docs'])} docs ({n_sec} sections), {len(syms)} symbols, {len(recs)} files -> {db_path.relative_to(repo)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
