#!/usr/bin/env python3
"""Extract symbols (functions, classes, routes, tables...) and imports with exact line ranges.

Python uses the real `ast` parser (exact). Other languages use regex + brace/indent matching, which is
good enough for navigation but approximate; those symbols are flagged approx=true.

    python symbols.py build [--repo PATH]     # writes index/symbols.jsonl and index/imports.jsonl
"""
import argparse, ast, json, os, re, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *

KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "else", "do", "try", "function", "new", "await", "typeof",
            "sizeof", "elif", "with", "constructor_", "super", "this", "when", "synchronized", "using", "lock"}
MAX_DOC = 140


# ------------------------------------------------------------------ python (exact)
def py_extract(src, path):
    syms, imps = [], []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [], [], False

    def sig_of(n):
        try:
            args = ast.unparse(n.args)
        except Exception:
            args = "..."
        ret = ""
        if getattr(n, "returns", None) is not None:
            try:
                ret = " -> " + ast.unparse(n.returns)
            except Exception:
                pass
        return f"({args}){ret}"

    def first_doc(n):
        d = ast.get_docstring(n)
        return (d.strip().splitlines()[0][:MAX_DOC] if d else "")

    def visit(body, prefix, in_class):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start = min([n.lineno] + [d.lineno for d in n.decorator_list])
                kind = ("async " if isinstance(n, ast.AsyncFunctionDef) else "") + ("method" if in_class else "function")
                syms.append({"name": n.name, "qname": prefix + n.name, "kind": kind, "start": start, "end": n.end_lineno,
                             "sig": sig_of(n), "doc": first_doc(n),
                             "decor": [("@" + ast.unparse(d))[:120] for d in n.decorator_list]})
            elif isinstance(n, ast.ClassDef):
                start = min([n.lineno] + [d.lineno for d in n.decorator_list])
                bases = ", ".join(ast.unparse(b) for b in n.bases)
                syms.append({"name": n.name, "qname": prefix + n.name, "kind": "class", "start": start, "end": n.end_lineno,
                             "sig": f"({bases})" if bases else "", "doc": first_doc(n),
                             "decor": [("@" + ast.unparse(d))[:120] for d in n.decorator_list]})
                visit(n.body, prefix + n.name + ".", True)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)) and not in_class and prefix == "":
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                for t in targets:
                    if isinstance(t, ast.Name) and (t.id.isupper() or t.id == "__all__"):
                        try:
                            val = ast.unparse(n.value)[:70] if n.value is not None else ""
                        except Exception:
                            val = ""
                        syms.append({"name": t.id, "qname": t.id, "kind": "const", "start": n.lineno, "end": n.end_lineno,
                                     "sig": "= " + val, "doc": "", "decor": []})
            elif isinstance(n, ast.If) and prefix == "":
                try:
                    if "__name__" in ast.unparse(n.test) and "__main__" in ast.unparse(n.test):
                        syms.append({"name": "__main__", "qname": "__main__", "kind": "entry", "start": n.lineno,
                                     "end": n.end_lineno, "sig": "", "doc": "script entry point", "decor": []})
                except Exception:
                    pass
                visit(n.body, prefix, in_class)
            elif isinstance(n, ast.Try) and prefix == "":
                visit(n.body, prefix, in_class)

    visit(tree.body, "", False)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imps.append({"module": a.name, "line": n.lineno, "rel": 0})
        elif isinstance(n, ast.ImportFrom):
            imps.append({"module": n.module or "", "line": n.lineno, "rel": n.level or 0,
                         "names": [a.name for a in n.names][:12]})
    return syms, imps, True


# ------------------------------------------------------------------ regex languages (approximate)
MODS = r"(?:(?:public|private|protected|internal|static|final|abstract|sealed|open|data|partial|override|virtual|async|readonly|export|default|declare|suspend|inline|unsafe|pub(?:\([^)]*\))?|extern|const)\s+)*"
RX = {
    "javascript": [
        ("test", r"""^\s*(?:describe|it|test|context|suite|specify)(?:\.(?:only|skip|each))?\(\s*(['"`])(.+?)\1""", 2),
        ("function", rf"^\s*{MODS}function\s*\*?\s*([A-Za-z_$][\w$]*)\s*(\(.*)?$", 1),
        ("class", rf"^\s*{MODS}class\s+([A-Za-z_$][\w$]*)", 1),
        ("function", r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::\s*[^=]+?)?=>|[A-Za-z_$][\w$]*\s*=>)", 1),
        ("function", r"^\s*([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)", 1),
        ("route", r"""^\s*\w+\.(get|post|put|delete|patch|all|use)\(\s*['"`]([^'"`]+)['"`]""", (1, 2)),
        ("export", r"^\s*(module\.exports(?:\.[\w$]+)?|exports\.[\w$]+)\s*=(?!\s*(?:async\s+)?function\b)", 1),
        ("method", r"^\s+(?:(?:public|private|protected|static|async|readonly|override|get|set)\s+)*(\*?[A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\([^;{]*\)\s*(?::\s*[^{;]+)?\{\s*$", 1),
    ],
    "go": [
        ("method", r"^func\s+\(\s*\w+\s+\*?([\w.]+)(?:\[[^\]]*\])?\s*\)\s*(\w+)", (1, 2)),
        ("function", r"^func\s+(\w+)\s*(?:\[[^\]]*\])?\(", 1),
        ("struct", r"^type\s+(\w+)\s+struct\b", 1),
        ("interface", r"^type\s+(\w+)\s+interface\b", 1),
        ("type", r"^type\s+(\w+)\s+(?!struct|interface)", 1),
        ("const", r"^(?:const|var)\s+(\w+)\b", 1),
        ("route", r"""\.(GET|POST|PUT|DELETE|PATCH|Handle|HandleFunc)\(\s*"([^"]+)"|HandleFunc\(\s*"([^"]+)"|\.(Get|Post|Put|Delete|Patch)\(\s*"([^"]+)\"""", None),
    ],
    "rust": [
        ("function", rf"^\s*{MODS}fn\s+(\w+)", 1),
        ("struct", rf"^\s*{MODS}struct\s+(\w+)", 1),
        ("enum", rf"^\s*{MODS}enum\s+(\w+)", 1),
        ("trait", rf"^\s*{MODS}trait\s+(\w+)", 1),
        ("impl", r"^\s*impl(?:<[^>]*>)?\s+([^{]+?)\s*(?:where\b.*)?\{?\s*$", 1),
        ("mod", rf"^\s*{MODS}mod\s+(\w+)\s*\{{", 1),
        ("const", rf"^\s*{MODS}(?:const|static)\s+(?:mut\s+)?(\w+)\s*:", 1),
    ],
    "java": [
        ("class", rf"^\s*{MODS}(?:class|interface|enum|record|@interface)\s+(\w+)", 1),
        ("route", r"""^\s*@(Get|Post|Put|Delete|Patch|Request)Mapping\s*\(?(?:[^")]*")?([^")]*)""", (1, 2)),
        ("method", r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|default|native)\s+)+(?:<[^>]+>\s+)?[\w<>\[\],.?]+(?:\s*<[^>]*>)?\s+(\w+)\s*\(", 1),
    ],
    "kotlin": [
        ("class", rf"^\s*{MODS}(?:class|interface|object|enum class)\s+(\w+)", 1),
        ("function", rf"^\s*{MODS}fun\s+(?:<[^>]+>\s*)?(?:[\w.<>?]+\.)?(\w+)\s*\(", 1),
    ],
    "csharp": [
        ("class", rf"^\s*{MODS}(?:class|interface|enum|record|struct)\s+(\w+)", 1),
        ("route", r"""^\s*\[Http(Get|Post|Put|Delete|Patch)(?:\(\s*"([^"]*)"\s*\))?\]""", (1, 2)),
        ("method", r"^\s*(?:(?:public|private|protected|internal|static|virtual|override|abstract|async|sealed)\s+)+[\w<>\[\],.?]+\s+(\w+)\s*\(", 1),
    ],
    "ruby": [
        ("class", r"^\s*(?:class|module)\s+([\w:]+)", 1),
        ("method", r"^\s*def\s+((?:self\.)?\w+[?!=]?)", 1),
        ("route", r"""^\s*(get|post|put|patch|delete|resources|resource|root)\s+['":]([^'",\s]*)""", (1, 2)),
    ],
    "php": [
        ("class", r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+(\w+)", 1),
        ("function", rf"^\s*{MODS}function\s+&?(\w+)\s*\(", 1),
        ("route", r"""Route::(get|post|put|patch|delete|any|resource)\(\s*['"]([^'"]+)['"]""", (1, 2)),
    ],
    "swift": [
        ("class", rf"^\s*{MODS}(?:class|struct|enum|protocol|extension|actor)\s+(\w+)", 1),
        ("function", rf"^\s*{MODS}func\s+(\w+)", 1),
    ],
    "scala": [
        ("class", rf"^\s*{MODS}(?:case\s+)?(?:class|object|trait)\s+(\w+)", 1),
        ("function", rf"^\s*{MODS}def\s+(\w+)", 1),
    ],
    "c": [
        ("macro", r"^#define\s+([A-Z_][A-Z0-9_]{2,})\b", 1),
        ("struct", r"^(?:typedef\s+)?(?:struct|enum|union)\s+(\w+)", 1),
        ("function", r"^(?!(?:if|while|for|switch|return|else|do|typedef|#)\b)[A-Za-z_][\w\s\*&:<>,]*?[\s\*&](\w+)\s*\([^;]*$", 1),
    ],
    "cpp": [
        ("macro", r"^#define\s+([A-Z_][A-Z0-9_]{2,})\b", 1),
        ("class", r"^\s*(?:template\s*<[^>]*>\s*)?(?:class|struct|enum(?:\s+class)?|union|namespace)\s+(\w+)", 1),
        ("function", r"^(?!(?:if|while|for|switch|return|else|do|typedef|#|using)\b)[A-Za-z_][\w\s\*&:<>,~]*?[\s\*&:](~?\w+)\s*\([^;]*$", 1),
    ],
    "shell": [("function", r"^\s*(?:function\s+)?(\w[\w-]*)\s*\(\)\s*\{?", 1), ("function", r"^\s*function\s+(\w[\w-]*)", 1)],
    "lua": [("function", r"^\s*(?:local\s+)?function\s+([\w.:]+)", 1)],
    "elixir": [("module", r"^\s*defmodule\s+([\w.]+)", 1), ("function", r"^\s*defp?\s+(\w+[?!]?)", 1)],
    "dart": [("class", r"^\s*(?:abstract\s+)?(?:class|mixin|enum|extension)\s+(\w+)", 1)],
    "sql": [("table", r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:unique\s+)?(table|view|function|procedure|index|trigger|type)\s+(?:if\s+not\s+exists\s+)?([\w.\"`]+)", (1, 2))],
    "proto": [("message", r"^\s*(message|service|enum)\s+(\w+)", (1, 2)), ("rpc", r"^\s*rpc\s+(\w+)", 1)],
    "graphql": [("type", r"^\s*(?:extend\s+)?(type|input|enum|interface|union|scalar)\s+(\w+)", (1, 2))],
    "terraform": [("resource", r'^\s*(resource|data|module|variable|output)\s+"([^"]+)"(?:\s+"([^"]+)")?', None)],
    "dockerfile": [("docker", r"^\s*(FROM|EXPOSE|CMD|ENTRYPOINT|ENV|ARG|WORKDIR|VOLUME|USER|HEALTHCHECK)\s+(.*)$", (1, 2))],
    "makefile": [("target", r"^([A-Za-z_][\w./-]*)\s*:(?!=)", 1)],
    "markdown": [("heading", r"^(#{1,3})\s+(.+?)\s*#*$", (1, 2))],
}
RX["typescript"] = RX["javascript"] + [("type", rf"^\s*{MODS}(?:interface|type|enum|namespace)\s+([A-Za-z_$][\w$]*)", 1)]
RX["java"] = RX["java"]

IMPORT_RX = {
    "javascript": [r"""^\s*import\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]""", r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""", r"""^\s*export\s+[^'"]*?\s+from\s+['"]([^'"]+)['"]""",
                   r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)"""],
    "go": [r'^\s*(?:import\s+)?(?:\w+\s+|_\s+|\.\s+)?"([\w./-]+)"\s*$'],
    "rust": [r"^\s*(?:pub\s+)?use\s+([\w:]+)", r"^\s*(?:pub\s+)?mod\s+(\w+)\s*;"],
    "java": [r"^\s*import\s+(?:static\s+)?([\w.]+)\s*;"],
    "kotlin": [r"^\s*import\s+([\w.]+)"],
    "csharp": [r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;"],
    "ruby": [r"""^\s*require(?:_relative)?\s+['"]([^'"]+)['"]"""],
    "php": [r"^\s*use\s+([\w\\]+)", r"""^\s*(?:require|include)(?:_once)?\s*\(?\s*['"]([^'"]+)['"]"""],
    "c": [r'^\s*#\s*include\s+[<"]([^>"]+)[>"]'],
    "swift": [r"^\s*import\s+(\w+)"],
    "scala": [r"^\s*import\s+([\w.]+)"],
}
IMPORT_RX["typescript"] = IMPORT_RX["javascript"]
IMPORT_RX["cpp"] = IMPORT_RX["c"]
BRACE_LANGS = {"javascript", "typescript", "go", "rust", "java", "kotlin", "csharp", "php", "swift", "scala", "c", "cpp", "dart",
               "proto", "graphql", "terraform", "shell"}
END_LANGS = {"ruby", "lua", "elixir"}


def brace_end(lines, i):
    """End line index for a construct starting at lines[i], by brace matching (naive on strings/comments)."""
    depth, seen, in_block = 0, False, False
    limit = min(len(lines), i + 4000)
    for j in range(i, limit):
        s, k, quote = lines[j], 0, None
        while k < len(s):
            c = s[k]
            if in_block:
                if s[k:k + 2] == "*/":
                    in_block, k = False, k + 1
            elif quote:
                if c == "\\":
                    k += 1
                elif c == quote:
                    quote = None
            else:
                if s[k:k + 2] == "//" or (c == "#" and False):
                    break
                if s[k:k + 2] == "/*":
                    in_block, k = True, k + 1
                elif c in "\"'`":
                    quote = c if c != "'" or not re.match(r"'\w'?", s[k:k + 3]) else None
                elif c == "{":
                    depth += 1
                    seen = True
                elif c == "}":
                    depth -= 1
                    if seen and depth <= 0:
                        return j
                elif c == ";" and not seen and depth == 0:
                    return j
            k += 1
        if not seen and j - i >= 6:
            return i
    return i if not seen else limit - 1


def indent_end(lines, i, ruby_like):
    base = len(lines[i]) - len(lines[i].lstrip())
    last = i
    for j in range(i + 1, min(len(lines), i + 4000)):
        ln = lines[j]
        if not ln.strip():
            continue
        ind = len(ln) - len(ln.lstrip())
        if ind < base or (ind == base and not (ruby_like and re.match(r"\s*end\b", ln))):
            return last
        last = j
        if ruby_like and ind == base and re.match(r"\s*end\b", ln):
            return j
    return last


def regex_extract(lines, lang):
    rules = RX.get(lang)
    syms = []
    if not rules:
        return syms
    comp = [(k, re.compile(rx), g) for k, rx, g in rules]
    in_block = False
    for i, line in enumerate(lines):
        st = line.strip()
        if lang in BRACE_LANGS and lang not in ("proto", "graphql"):
            if in_block:
                if "*/" in line:
                    in_block = False
                continue
            if st.startswith("/*") and "*/" not in st:
                in_block = True
                continue
            if st.startswith("//") or st.startswith("*") or (st.startswith("#") and lang not in ("c", "cpp", "shell")):
                continue
        for kind, rx, g in comp:
            m = rx.search(line)
            if not m:
                continue
            if kind == "route" and lang == "go":
                parts = [x for x in m.groups() if x]
                name = (parts[0] + " " + parts[-1]) if len(parts) > 1 else parts[0]
            elif g is None:
                name = " ".join(x for x in m.groups() if x)
            elif isinstance(g, tuple):
                if kind in ("heading",):
                    name = m.group(g[1])
                    kind_use = f"h{len(m.group(g[0]))}"
                    syms.append({"name": name[:100], "qname": name[:100], "kind": kind_use, "start": i + 1, "end": i + 1, "sig": "", "doc": "", "decor": []})
                    break
                name = " ".join((m.group(x) or "").upper() if kind == "route" and x == g[0] else (m.group(x) or "") for x in g).strip()
            else:
                name = m.group(g)
            if not name or name in KEYWORDS or name.split(".")[-1] in KEYWORDS:
                continue
            if kind == "method" and lang == "javascript" and name.lstrip("*") in KEYWORDS:
                continue
            if kind in ("docker", "route", "table", "resource", "message", "type") and lang in ("dockerfile", "sql", "terraform", "proto", "graphql"):
                end = i
            elif kind == "route":
                end = i
            elif lang in BRACE_LANGS:
                end = brace_end(lines, i)
            elif lang in END_LANGS:
                end = indent_end(lines, i, True)
            else:
                end = i
            if lang in ("sql", "proto", "graphql", "terraform"):
                end = max(end, brace_end(lines, i)) if kind != "table" else end
            sig = ""
            if kind in ("function", "method"):
                sig = st[:160]
            syms.append({"name": name.split(".")[-1] if kind in ("method", "function") and lang != "ruby" else name,
                         "qname": name, "kind": kind, "start": i + 1, "end": end + 1, "sig": sig, "doc": "", "decor": []})
            break
    # qualify methods with enclosing class/impl/struct ranges
    containers = [s for s in syms if s["kind"] in ("class", "struct", "impl", "trait", "interface", "mod", "module", "enum")]
    for s in syms:
        if s["kind"] in ("method", "function") and lang in ("javascript", "typescript", "java", "kotlin", "csharp", "rust", "ruby", "php", "swift", "scala"):
            enc = [c for c in containers if c["start"] < s["start"] <= c["end"] and c is not s]
            if enc:
                inner = max(enc, key=lambda c: c["start"])
                s["qname"] = f"{inner['qname']}.{s['name']}"
                if s["kind"] == "function" and lang == "rust":
                    s["kind"] = "method"
    if lang in ("javascript", "typescript"):
        cont = [c for c in syms if c["kind"] == "class"]
        syms = [x for x in syms if x["kind"] != "method" or any(c["start"] < x["start"] <= c["end"] for c in cont)]
    for s in syms:
        s["approx"] = True
    return syms


def config_keys(text, lang):
    """Top-level keys for json/yaml/toml/ini as lightweight 'symbols'."""
    out, lines = [], text.splitlines()
    if lang == "json":
        try:
            data = json.loads(text)
        except Exception:
            return out
        if isinstance(data, dict):
            for k in list(data)[:40]:
                ln = next((i + 1 for i, l in enumerate(lines) if re.match(r'^\s{0,4}"%s"\s*:' % re.escape(k), l)), 1)
                out.append({"name": k, "qname": k, "kind": "key", "start": ln, "end": ln, "sig": "", "doc": "", "decor": [], "approx": True})
    elif lang in ("yaml", "toml", "ini"):
        pat = {"yaml": r"^([A-Za-z_][\w.-]*):(?:\s|$)", "toml": r"^\[+([\w.\"-]+)\]+|^([A-Za-z_][\w.-]*)\s*=", "ini": r"^\[([^\]]+)\]|^([A-Za-z_][\w.-]*)\s*="}[lang]
        for i, l in enumerate(lines):
            m = re.match(pat, l)
            if m and len(out) < 60:
                name = next(g for g in m.groups() if g)
                out.append({"name": name, "qname": name, "kind": "key", "start": i + 1, "end": i + 1, "sig": "", "doc": "", "decor": [], "approx": True})
    return out


def extract_file(repo, rec):
    rel, lang = rec["path"], rec["lang"]
    try:
        text = (Path(repo) / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], []
    syms, imps, exact = [], [], False
    if lang == "python":
        syms, imps, exact = py_extract(text, rel)
        if not exact:  # syntax error (py2, templates): fall back to nothing rather than guess
            syms, imps = [], []
    else:
        lines = text.splitlines()
        if lang in ("json", "yaml", "toml", "ini"):
            syms = config_keys(text, lang)
        else:
            syms = regex_extract(lines, lang)
        for rx in IMPORT_RX.get(lang, []):
            c = re.compile(rx)
            for i, l in enumerate(lines):
                m = c.search(l)
                if m:
                    imps.append({"module": m.group(1), "line": i + 1, "rel": 0})
    for s in syms:
        s["path"], s["lang"] = rel, lang
        s.setdefault("approx", not exact)
    for im in imps:
        im["path"], im["lang"] = rel, lang
    return syms, imps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build"])
    ap.add_argument("--repo")
    a = ap.parse_args()
    repo = resolve_repo(a.repo)
    kb = kb_dir(repo)
    recs = load_jsonl(kb / "index" / "files.jsonl")
    if not recs:
        print("Run scan.py first (index/files.jsonl missing).")
        return 1
    S, I = [], []
    for r in recs:
        s, i = extract_file(repo, r)
        S += s
        I += i
    write_jsonl(kb / "index" / "symbols.jsonl", S)
    write_jsonl(kb / "index" / "imports.jsonl", I)
    print(f"symbols: {len(S)}  imports: {len(I)}  (python exact, other languages approximate)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
