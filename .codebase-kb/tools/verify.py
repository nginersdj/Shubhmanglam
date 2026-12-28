#!/usr/bin/env python3
"""Mechanical anti-hallucination checks for PRD docs. A PRD passes only if every claim is anchored in code.

Checks per doc:
  1. front matter has doc/covers; covers match at least one indexed file
  2. every content block (paragraph, list item, table row) carries >=1 citation [path:START-END]
     (or starts with UNKNOWN: / NOT_IN_CODE: ... searched: <patterns>)
  3. every citation points at an existing file and a valid, reasonably tight line range
  4. every `backticked` token in a block (identifier, literal, flag, path) literally appears in that block's
     cited lines (+-2 lines of slack) -- this catches invented names, wrong values, wrong files
  5. cited files should be inside the doc's `covers` (warning)

    python verify.py DOC.md [DOC2.md ...] | --all   [--strict] [--stamp]
--stamp writes `verified: true` into front matter, only if there are no errors.
"""
import argparse, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from index import kb_docs

MAX_SPAN = 150
SLACK = 2
IDENT_SKIP = {"true", "false", "null", "none", "nil", "undefined", "yes", "no", "todo"}


def blocks(lines, body_start):
    """Yield (start_line, end_line, text) for content blocks, skipping headings, fences, blank lines, rules."""
    out, cur, fence = [], None, False

    def flush():
        nonlocal cur
        if cur:
            out.append((cur[0], cur[1], " ".join(cur[2])))
            cur = None

    for i, ln in enumerate(lines, start=1):
        if i < body_start:
            continue
        s = ln.strip()
        if s.startswith("```"):
            flush()
            fence = not fence
            continue
        if fence:
            continue
        if not s or re.match(r"^(#{1,6}\s|-{3,}$|\*{3,}$|<!--)", s) or re.match(r"^\|[\s:|-]+\|$", s):
            flush()
            continue
        if s.startswith("|") and i < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i].strip()):
            flush()  # table header row: labels only, no claim
            continue
        is_item = bool(re.match(r"^(\s*[-*+]|\s*\d+[.)])\s+", ln)) or s.startswith("|")
        if s.startswith(">"):
            flush()
            continue
        if is_item:
            flush()
            cur = [i, i, [s]]
        elif cur:
            cur[1] = i
            cur[2].append(s)
        else:
            cur = [i, i, [s]]
    flush()
    return out


def tokens_in(text):
    """Backticked tokens, excluding those inside citations."""
    text = CITE_RE.sub(" ", text)
    return [t.strip() for t in re.findall(r"`([^`\n]+)`", text) if t.strip()]


def has(text, s):
    """Whole-token containment: `b64encode` must not match inside `urlsafe_b64encode`."""
    if not s:
        return True
    pre = r"(?<![\w$])" if re.match(r"[\w$]", s[0]) else ""
    post = r"(?![\w$])" if re.match(r"[\w$]", s[-1]) else ""
    return re.search(pre + re.escape(s) + post, text) is not None


def check_token(tok, cited_text, repo, files_set):
    """Return None if the backticked token is supported by the cited text, else a reason."""
    t = tok.strip()
    if t.lower() in IDENT_SKIP:
        return None
    if re.match(r"^[\w.@~+-]+(/[\w.@~+-]+)+/?$", t) or (re.match(r"^[\w.-]+\.[A-Za-z]{1,5}$", t) and t in files_set):
        p = t.rstrip("/")
        if p in files_set or (Path(repo) / p).exists():
            return None
        return f"path `{t}` does not exist in the repo"
    probe = re.sub(r"\(.*\)$", "", t).strip()
    if len(probe) <= 1:
        return None
    plain = re.fullmatch(r"[A-Za-z_$@][\w$.:@-]*|-{1,2}[\w-]+|\d[\d_.]*|\"[^\"]*\"|'[^']*'", probe)
    if plain:
        parts = [x for x in re.split(r"[.:]+", probe) if x]
        if has(cited_text, probe) or has(cited_text, probe.strip("'\"")) or (len(parts) > 1 and all(has(cited_text, x) for x in parts)):
            return None
        return f"`{tok}` not found in the cited lines (cite the lines where it appears, or drop the backticks)"
    # signature / expression: every identifier word in it must appear in the cited text
    missing = [w for w in dict.fromkeys(re.findall(r"[A-Za-z_]\w+", probe)) if not has(cited_text, w)]
    if not missing:
        return None
    return f"`{tok}`: word(s) {', '.join(missing[:4])} not found in the cited lines"


def enclosing_names(syms_by_path, p, a, b):
    """Names of symbols whose range contains the cited range: citing a function's body may name that function."""
    names = []
    for s in syms_by_path.get(p, []):
        if s["start"] <= a and b <= s["end"]:
            names += [s["name"], s["qname"]] + s["qname"].split(".")
    return names


def verify_doc(repo, kb, rel, path, files_set, syms_by_path):
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    meta, body_start = parse_frontmatter(text)
    errors, warns = [], []
    if not meta.get("doc"):
        errors.append("front matter: missing `doc:`")
    covers = meta.get("covers") or []
    if isinstance(covers, str):
        covers = [covers]
    if not covers:
        errors.append("front matter: missing `covers:` list")
    elif not any(covers_match(f, covers) for f in files_set):
        errors.append(f"front matter: covers {covers} match no indexed file")
    n_blocks = n_cited = n_cites = 0
    cache = {}

    def file_lines(p):
        if p not in cache:
            cache[p] = read_lines(repo, p)
        return cache[p]

    for (s, e, btxt) in blocks(lines, body_start):
        n_blocks += 1
        loc = f"{rel}:{s}" + (f"-{e}" if e != s else "")
        plain = re.sub(r"^[-*+\d.)|\s]+", "", btxt)
        cites = CITE_RE.findall(btxt)
        if re.search(r"\[[^\[\]]*:\d+(?:-\d+)?\s*,\s*[^\[\]]*:\d+", btxt):
            errors.append(f"{loc}: put each citation in its own brackets: [a.py:1-5][b.py:9-12], not [a.py:1-5, b.py:9-12]")
            continue
        if re.match(r"^(UNKNOWN|NOT_IN_CODE)\b", plain, re.I):
            if plain.upper().startswith("NOT_IN_CODE") and not re.search(r"searched\s*:", plain, re.I):
                errors.append(f"{loc}: NOT_IN_CODE needs `searched:` with the grep patterns/paths used")
            n_cited += 1
            continue
        if not cites:
            if len(plain) > 3:
                errors.append(f"{loc}: no citation -> add [path:START-END] or rewrite as UNKNOWN:/NOT_IN_CODE: ({plain[:70]}...)")
            continue
        n_cited += 1
        cited_text = []
        ok_block = True
        for (p, a, b) in cites:
            n_cites += 1
            a = int(a)
            b = int(b) if b else a
            if p not in files_set and not (Path(repo) / p).is_file():
                errors.append(f"{loc}: cites missing file {p}")
                ok_block = False
                continue
            fl = file_lines(p)
            if a < 1 or b < a or b > len(fl):
                errors.append(f"{loc}: cite [{p}:{a}-{b}] out of range (file has {len(fl)} lines)")
                ok_block = False
                continue
            if b - a + 1 > MAX_SPAN:
                warns.append(f"{loc}: cite [{p}:{a}-{b}] is {b - a + 1} lines; cite the tight range")
            if covers and not covers_match(p, covers) and not p.startswith(".codebase-kb"):
                warns.append(f"{loc}: cites {p} which is outside this doc's covers")
            cited_text.append("\n".join(fl[max(0, a - 1 - SLACK): b + SLACK]))
            cited_text.append("\n".join(enclosing_names(syms_by_path, p, a, b)))
        if not ok_block:
            continue
        blob = "\n".join(cited_text)
        for tok in tokens_in(btxt):
            why = check_token(tok, blob, repo, files_set)
            if why:
                errors.append(f"{loc}: {why}")
    return meta, errors, warns, (n_blocks, n_cited, n_cites)


def stamp(path, value=True):
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return False
    head_end = text.find("\n---", 3)
    head = text[:head_end]
    if re.search(r"^verified:.*$", head, re.M):
        head = re.sub(r"^verified:.*$", f"verified: {str(value).lower()}", head, flags=re.M)
    else:
        head += f"\nverified: {str(value).lower()}"
    path.write_text(head + text[head_end:], encoding="utf-8")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("docs", nargs="*")
    ap.add_argument("--repo")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--strict", action="store_true", help="treat warnings as errors")
    ap.add_argument("--stamp", action="store_true", help="set verified: true if clean")
    ap.add_argument("--max-errors", type=int, default=25)
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    recs = load_jsonl(kb / "index" / "files.jsonl")
    files_set = {r["path"] for r in recs}
    syms_by_path = {}
    for sy in load_jsonl(kb / "index" / "symbols.jsonl"):
        syms_by_path.setdefault(sy["path"], []).append(sy)
    targets = []
    if a.all:
        targets = kb_docs(kb)
    else:
        for d in a.docs:
            p = Path(d)
            if not p.is_file():
                p = kb / d
            if not p.is_file():
                print(f"ERROR: {d} not found")
                return 2
            targets.append((p.resolve().relative_to(kb.resolve()).as_posix(), p))
    if not targets:
        print("nothing to verify")
        return 2
    bad = 0
    for rel, p in targets:
        meta, errs, warns, (nb, nc, ncite) = verify_doc(repo, kb, rel, p, files_set, syms_by_path)
        status = "PASS" if not errs and not (a.strict and warns) else "FAIL"
        print(f"{status} {rel}: {nb} blocks, {nc} cited/declared, {ncite} citations, {len(errs)} errors, {len(warns)} warnings")
        for e in errs[:a.max_errors]:
            print("  ERROR", e)
        if len(errs) > a.max_errors:
            print(f"  ... {len(errs) - a.max_errors} more errors (fix these first)")
        for w in warns[:8]:
            print("  warn ", w)
        if status == "FAIL":
            bad += 1
        elif a.stamp:
            stamp(p, True)
            print("  stamped verified: true")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
