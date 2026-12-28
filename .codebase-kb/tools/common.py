"""Shared helpers for the codebase-kb tools. Standard library only."""
import fnmatch, hashlib, json, os, re, subprocess, sys
from pathlib import Path

KB_DIRNAME = ".codebase-kb"

IGNORE_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", "target", "__pycache__", ".venv", "venv",
    "env", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next", ".nuxt", "coverage",
    ".idea", ".vscode", ".gradle", ".cache", "site-packages", ".terraform", ".codebase-kb", ".claude",
    ".agents", ".agent", ".gemini",  # agent config + installed skills/subagents: not project code
    ".svn", ".hg",
}
IGNORE_FILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "go.sum",
    "Gemfile.lock", "composer.lock", "uv.lock", "Pipfile.lock", ".DS_Store",
}
LANG_BY_EXT = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".vue": "javascript", ".svelte": "javascript",
    ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".kts": "kotlin",
    ".cs": "csharp", ".rb": "ruby", ".php": "php", ".swift": "swift", ".scala": "scala",
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp",
    ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".lua": "lua", ".dart": "dart", ".ex": "elixir",
    ".exs": "elixir", ".sql": "sql", ".proto": "proto", ".graphql": "graphql", ".gql": "graphql",
    ".tf": "terraform", ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml",
    ".ini": "ini", ".cfg": "ini", ".md": "markdown", ".rst": "markdown", ".txt": "text",
    ".html": "html", ".css": "css", ".scss": "css",
}
SPECIAL_NAMES = {"Dockerfile": "dockerfile", "Makefile": "makefile", "makefile": "makefile",
                 "Jenkinsfile": "groovy", "Rakefile": "ruby", "Gemfile": "ruby"}
CONFIG_LANGS = {"json", "yaml", "toml", "ini", "dockerfile", "makefile", "terraform", "text"}
DOC_LANGS = {"markdown"}
MAX_FILE_BYTES = 1_000_000
MAX_CONFIG_BYTES = 200_000


def sha1_bytes(b):
    return hashlib.sha1(b).hexdigest()


def sha1_file(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_repo(arg=None):
    if arg:
        return Path(arg).resolve()
    here = Path(__file__).resolve()
    if here.parent.name == "tools" and here.parent.parent.name == KB_DIRNAME:
        return here.parent.parent.parent
    cur = Path.cwd().resolve()
    for p in [cur, *cur.parents]:
        if (p / KB_DIRNAME).is_dir() or (p / ".git").exists():
            return p
    return cur


def kb_dir(repo):
    return Path(repo) / KB_DIRNAME


def lang_of(path):
    name = os.path.basename(path)
    if name in SPECIAL_NAMES:
        return SPECIAL_NAMES[name]
    if name.startswith("Dockerfile"):
        return "dockerfile"
    return LANG_BY_EXT.get(os.path.splitext(name)[1].lower())


def is_test_path(rel):
    parts = rel.lower().split("/")
    name = parts[-1]
    if any(p in ("test", "tests", "__tests__", "spec", "specs", "e2e", "testing") for p in parts[:-1]):
        return True
    return bool(re.match(r"(test_.*\.py|.*_test\.(py|go|rb|rs)|.*\.(test|spec)\.[jt]sx?|.*Tests?\.(java|kt|cs|swift)|.*_spec\.rb)$", name))


def looks_binary(b):
    return b"\x00" in b[:4096]


def load_kb_config(repo):
    """Load optional per-repo overrides from .codebase-kb/config.json."""
    p = kb_dir(repo) / "config.json"
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def list_repo_files(repo):
    """Return repo-relative posix paths. Prefers `git ls-files` so .gitignore is honoured."""
    repo = Path(repo)
    cfg = load_kb_config(repo)
    ignore_dirs = IGNORE_DIRS | set(cfg.get("ignore_dirs", []))
    ignore_files = IGNORE_FILES | set(cfg.get("ignore_files", []))
    keep_files = set(cfg.get("keep_files", []))
    ignore_res = [glob_to_re(g) for g in cfg.get("ignore_globs", []) if g.strip()]
    files = None
    if (repo / ".git").exists():
        try:
            out = subprocess.run(["git", "-C", str(repo), "ls-files", "-co", "--exclude-standard", "-z"],
                                 capture_output=True, timeout=60, check=True).stdout
            files = [f for f in out.decode("utf-8", "replace").split("\0") if f]
        except Exception:
            files = None
    if files is None:
        files = []
        for root, dirs, fs in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in ignore_dirs and not d.startswith(".git")]
            for f in fs:
                files.append(os.path.relpath(os.path.join(root, f), repo).replace(os.sep, "/"))
    keep = []
    for f in files:
        parts = f.split("/")
        if any(p in ignore_dirs for p in parts[:-1]):
            continue
        if parts[-1] in ignore_files or parts[-1].endswith(".min.js") or parts[-1].endswith(".min.css"):
            continue
        if f not in keep_files and any(rx.match(f) for rx in ignore_res):
            continue
        if not (repo / f).is_file():
            continue
        keep.append(f)
    return sorted(set(keep))


def file_record(repo, rel):
    """Build the index record for one file, or None if it should be skipped."""
    lang = lang_of(rel)
    if lang is None:
        return None
    cfg = load_kb_config(repo)
    max_file_bytes = int(cfg.get("max_file_bytes", MAX_FILE_BYTES))
    max_config_bytes = int(cfg.get("max_config_bytes", MAX_CONFIG_BYTES))
    p = Path(repo) / rel
    try:
        size = p.stat().st_size
        if size > max_file_bytes or size == 0:
            return None
        if lang in CONFIG_LANGS and size > max_config_bytes:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    if looks_binary(data):
        return None
    text = data.decode("utf-8", "replace")
    nlines = text.count("\n") + (0 if text.endswith("\n") else 1)
    if lang not in DOC_LANGS and nlines and size / nlines > 300:  # minified / generated blob
        return None
    kind = "test" if is_test_path(rel) else "config" if lang in CONFIG_LANGS else "doc" if lang in DOC_LANGS else "src"
    return {"path": rel, "lang": lang, "kind": kind, "size": size, "lines": nlines, "sha1": sha1_bytes(data)}


def load_jsonl(path):
    out = []
    p = Path(path)
    if not p.exists():
        return out
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def write_jsonl(path, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_lines(repo, rel):
    p = Path(repo) / rel
    return p.read_text(encoding="utf-8", errors="replace").splitlines()


# ---------- globs / coverage ----------
def glob_to_re(g):
    g = g.strip()
    if g.endswith("/"):
        g += "**"
    i, out = 0, ""
    while i < len(g):
        c = g[i]
        if c == "*":
            if g[i:i + 2] == "**":
                i += 2
                if i < len(g) and g[i] == "/":
                    i += 1
                    out += "(?:.*/)?"
                else:
                    out += ".*"
                continue
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        else:
            out += re.escape(c)
        i += 1
    return re.compile("^" + out + "$")


def covers_match(path, patterns):
    for g in patterns:
        g = g.strip().rstrip()
        if not g:
            continue
        if not any(ch in g for ch in "*?"):
            gg = g.rstrip("/")
            if path == gg or path.startswith(gg + "/"):
                return True
            continue
        if glob_to_re(g).match(path):
            return True
    return False


# ---------- front matter ----------
def parse_frontmatter(text):
    """Return (meta, body_start_line_1based). Minimal YAML subset: scalars, lists, booleans."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 1
    meta, key, i = {}, None, 1
    while i < len(lines) and lines[i].strip() != "---":
        ln = lines[i]
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", ln)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val == "":
                meta[key] = []
            elif val.startswith("[") and val.endswith("]"):
                meta[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()]
            elif val.lower() in ("true", "false"):
                meta[key] = val.lower() == "true"
            else:
                meta[key] = val.strip("'\"")
        elif key and re.match(r"^\s+-\s+", ln):
            if not isinstance(meta.get(key), list):
                meta[key] = []
            meta[key].append(re.sub(r"^\s+-\s+", "", ln).strip().strip("'\""))
        i += 1
    return meta, i + 2


def split_identifiers(text):
    """'parseConfigFile_v2' -> 'parse config file v 2' (lowercase tokens for fuzzy code search)."""
    t = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    t = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", t)
    return " ".join(re.findall(r"[A-Za-z]+|\d+", t)).lower()


def git_head(repo):
    try:
        h = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, timeout=10)
        d = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, timeout=20)
        if h.returncode == 0:
            return h.stdout.decode().strip(), bool(d.stdout.strip())
    except Exception:
        pass
    return None, None


CITE_RE = re.compile(r"\[((?:[\w.@+~-]+/)*[\w.@+~-]+):(\d+)(?:-(\d+))?\]")
