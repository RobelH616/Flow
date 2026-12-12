"""Units added with tools/new_module.py: the registry the sync, lecture order and hub read.

The four TB1 units have their own hand-written sync and ordering code. Every unit added later is one entry in
tools/config/modules.json instead, so it needs no new code:
- `site`: where its material is (a GitHub repo is cloned; any other page is crawled for file links, up to 2 levels
  deep under the same path; Blackboard/SharePoint links are fetched with the student's saved sign-in);
- `week_pattern`: how a lecture's teaching week is read from its name or source (no match = left unordered);
- `language`, `test_runner`, `aliases` (words that name the unit in chat), `skills` (Progress/Skills.md ids).
"""
from __future__ import annotations
import os

import collections
import html
import json
import re
import statistics
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
REGISTRY = VAULT / "tools" / "config" / "modules.json"

# files worth taking from a unit site (lecture PDFs, lab sheets, the lecturers' code)
FILE_EXT = (".pdf", ".c", ".h", ".hs", ".lhs", ".java", ".py", ".v", ".sv", ".sql", ".sh", ".js", ".ts", ".css", ".html",
            ".ipynb", ".zip")
# on a crawled site these are the site itself (pages, its own scripts), not material; a cloned repo keeps them
SITE_ASSETS = (".html", ".htm", ".css", ".js")
LOGIN_HOSTS = ("ole.bris.ac.uk", "sharepoint.com")
CODE_EXT = {".c": "c", ".h": "c", ".hs": "haskell", ".lhs": "haskell", ".java": "java", ".py": "python", ".v": "verilog",
            ".sv": "verilog", ".sql": "sql", ".sh": "bash", ".js": "javascript", ".ts": "javascript"}
# how practice problems run their public tests (same conventions as the code-problem skill; C/Haskell/Java in WSL)
TEST_RUNNERS = {
    "python": "uvx pytest -q test_public.py",
    "c": 'wsl -e sh -c "gcc -Wall -std=c11 -o t solution.c test_public.c && ./t"',
    "haskell": "wsl -e runghc TestPublic.hs",
    "java": 'wsl -e bash -lc "javac -d out *.java && java -cp out TestPublic"',
    "verilog": 'wsl -e sh -c "iverilog -g2012 -Wall -o t solution.v tb.v && vvp -n t"',
    "sql": "uvx pytest -q test_public.py",
    "bash": "uvx pytest -q test_public.py",
    "javascript": "wsl -e bash -lc \"node test_public.js\"",
}
# the WSL commands each runner needs (checked, never installed: the student is asked first)
TOOLCHAIN = {"c": ["gcc"], "haskell": ["ghc", "runghc"], "java": ["javac", "java"], "verilog": ["iverilog", "vvp"],
             "javascript": ["node"], "python": [], "sql": [], "bash": []}
# only names that say "week": a lecture NUMBER isn't a week (two a week, reading week), so that needs --week-pattern
DEFAULT_WEEK_PATTERN = r"(?:week|wk)[ _-]?(\d{1,2})\b|\bw(\d{1,2})\b"


def load(vault: Path = VAULT) -> dict[str, dict]:
    f = vault / "tools" / "config" / "modules.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(reg: dict, vault: Path = VAULT):
    f = vault / "tools" / "config" / "modules.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(reg, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def week_of(entry: dict, name: str, source: str = "") -> int | None:
    """Teaching week from the lecture's name, else its source text, with the unit's pattern (first number group)."""
    pat = re.compile(entry.get("week_pattern") or DEFAULT_WEEK_PATTERN, re.I)
    for text in (name, source):
        m = pat.search(text or "")
        if m:
            n = next((g for g in m.groups() if g), None) if m.groups() else m.group(0)
            if n and n.isdigit():
                return int(n)
    return None


# ---------------------------------------------------------------- finding the unit's files
def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (study-hub sync)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def github_repo(site: str) -> str | None:
    m = re.match(r"https?://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", site.strip())
    return f"https://github.com/{m.group(1)}/{m.group(2)}.git" if m else None


def crawl(site: str, max_pages: int = 40, depth: int = 2, get=_get) -> dict[str, list[str]]:
    """Every file link on the unit site: {"public": [...], "login": [...]} (login = Blackboard/SharePoint).
    Takes file links from any host (lecturers host files elsewhere, e.g. Computer Architecture's PDFs), but only
    follows pages on the same host under the site's own path."""
    base = urlparse(site)
    prefix = base.path.rsplit("/", 1)[0] + "/" if not base.path.endswith("/") else base.path
    seen, queue, public, login = set(), [(site, 0)], set(), set()
    while queue and len(seen) < max_pages:
        url, d = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            text = html.unescape(get(url).decode("utf-8", "replace"))
        except Exception:
            continue
        for href in re.findall(r"""(?:href|src)\s*=\s*["']([^"'#]+)""", text, re.I) + \
                re.findall(r"https://[^\s\"'<>)]+", text):
            u = urljoin(url, href.strip())
            p = urlparse(u)
            path = unquote(p.path).lower()
            if any(h in p.netloc for h in LOGIN_HOSTS):
                if path.endswith(FILE_EXT):
                    login.add(re.sub(r"/:[a-z]:/r/", "/", u).split("?")[0])   # SharePoint share forms (:b: file, :f: folder)
            elif path.endswith(FILE_EXT) and not path.endswith(SITE_ASSETS):
                public.add(u.split("?")[0])   # a file the unit's own page links to, wherever it's hosted
            elif p.netloc == base.netloc and p.path.startswith(prefix) and d < depth and                     (path.endswith((".html", ".htm", "/")) or "." not in path.rsplit("/", 1)[-1]):
                queue.append((u.split("?")[0], d + 1))
    return {"public": sorted(public), "login": sorted(login)}


def dest_for(site: str, url: str) -> str:
    """Where a file goes under Sources/: its path below the site's own folder (login files: below the course folder)."""
    p = unquote(urlparse(url).path)
    base = urlparse(site).path
    base = base if base.endswith("/") else base.rsplit("/", 1)[0] + "/"
    if p.startswith(base):
        rel = p[len(base):]
    else:   # Blackboard: .../courses/<COURSE>/content/<rest>; SharePoint: the last two folders
        m = re.search(r"/courses/[^/]+/(?:content/)?(.+)$", p)
        rel = m.group(1) if m else "/".join(p.split("/")[-3:])
    rel = rel.strip("/") or Path(p).name
    return rel


def clone_or_update(repo_url: str, dest: Path):
    if not (dest / ".git").exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", repo_url, str(dest)], check=False)
    else:   # shallow clones can't `pull` once upstream moves on, so fetch and reset (as the Software Tools sync does)
        subprocess.run(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin", "HEAD"], check=False)
        subprocess.run(["git", "-C", str(dest), "reset", "-q", "--hard", "FETCH_HEAD"], check=False)


# ---------------------------------------------------------------- house style, measured from the lecturers' code
def code_files(module_dir: Path) -> dict[str, list[Path]]:
    out = collections.defaultdict(list)
    for f in (module_dir / "Sources").rglob("*"):
        lang = CODE_EXT.get(f.suffix.lower())
        if lang and f.is_file() and "solution" not in f.name.lower():
            out[lang].append(f)
    return dict(out)


def _indent(lines: list[str]) -> str:
    steps = collections.Counter()
    if any(l.startswith("\t") for l in lines):
        steps["tab"] += sum(l.startswith("\t") for l in lines)
    prev = 0
    for l in lines:
        if not l.strip() or l.startswith("\t"):
            continue
        n = len(l) - len(l.lstrip(" "))
        if n > prev:
            steps[n - prev] += 1
        prev = n
    if not steps:
        return ""
    k = steps.most_common(1)[0][0]
    return "tabs" if k == "tab" else f"{k} spaces"


NAME_RE = {
    "c": r"^\s*(?:static\s+)?(?:const\s+)?[A-Za-z_][\w\s\*]*?\b([a-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*\{?\s*$",
    "java": r"^\s*(?:public|private|protected|static|final|\s)+[\w<>\[\], ]+\s+([a-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*(?:throws [\w, ]+)?\{?\s*$",
    "python": r"^\s*def\s+([A-Za-z_]\w*)",
    "javascript": r"^\s*function\s+([A-Za-z_]\w*)",
    "haskell": r"^([a-z]\w*)\s*::",
}


def _case(name: str) -> str:
    if "_" in name.strip("_") and name.lower() == name:
        return "snake_case"
    if re.search(r"[a-z][A-Z]", name):
        return "camelCase"
    return ""


def measure(files: list[Path], lang: str) -> dict:
    """Counts per file (so one long file can't outvote the rest): brace placement, indentation, naming, comments,
    line length."""
    same, nextl, cases, indents, slash, block, hashc, longest = 0, 0, collections.Counter(), collections.Counter(), 0, 0, 0, []
    for f in files:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        if not lines:
            continue
        if lang in ("c", "java", "javascript"):
            body = "\n".join(lines)
            same += bool(re.search(r"\)\s*\{\s*$", body, re.M))
            nextl += bool(re.search(r"\)\s*\n\s*\{\s*$", body, re.M))
        ind = _indent(lines)
        if ind:
            indents[ind] += 1
        pat = NAME_RE.get(lang)
        if pat:
            fc = collections.Counter(_case(m) for l in lines for m in re.findall(pat, l) if _case(m))
            if fc:
                cases[fc.most_common(1)[0][0]] += 1
        text = "\n".join(lines)
        slash += bool(re.search(r"(^|\s)//", text, re.M)) if lang in ("c", "java", "javascript") else 0
        block += bool(re.search(r"/\*", text)) if lang in ("c", "java", "javascript") else 0
        hashc += bool(re.search(r"^\s*(#|--)", text, re.M)) if lang in ("python", "bash", "sql", "haskell") else 0
        longest.append(max(len(l) for l in lines))
    return {"files": len(files), "brace_same_line": same, "brace_next_line": nextl, "indent": dict(indents),
            "naming": dict(cases), "slash_comments": slash, "block_comments": block, "line_comments": hashc,
            "line_length_p90": int(statistics.quantiles(longest, n=10)[-1]) if len(longest) >= 2 else (longest[0] if longest else 0)}


def style_guide(name: str, module_dir: Path, today: str) -> tuple[str, bool]:
    """(markdown, measured): the unit's Style guide.md from its lecture code; a placeholder until code arrives."""
    found = code_files(module_dir)
    if not found:
        return (f"---\ntags: [style-guide]\nmodule: {name}\nstatus: pending\n---\n# Style guide: write it the way the lectures do\n\n"
                "No lecture code yet. The sync measures this guide automatically once the lecturers' code arrives "
                f"(or run `python tools/new_module.py --restyle \"{name}\"`).\n"), False
    parts, built = [], []
    for lang, files in sorted(found.items(), key=lambda kv: -len(kv[1])):
        s = measure(files, lang)
        n = s["files"]
        built.append(f"{n} lecture {lang} file{'s' * (n != 1)}")
        rows = []
        if s["brace_same_line"] or s["brace_next_line"]:
            side = "same line" if s["brace_same_line"] >= s["brace_next_line"] else "next line"
            rows.append(f"- Opening brace on the **{side}** as the header ({s['brace_same_line']}/{n} files same line, "
                        f"{s['brace_next_line']}/{n} next line).")
        if s["indent"]:
            top, c = max(s["indent"].items(), key=lambda kv: kv[1])
            rows.append(f"- Indentation: **{top}** ({c}/{n} files).")
        if s["naming"]:
            top, c = max(s["naming"].items(), key=lambda kv: kv[1])
            rows.append(f"- Function names in **{top}** ({c}/{n} files; " +
                        ", ".join(f"{k} {v}" for k, v in s["naming"].items()) + ").")
        if s["slash_comments"] or s["block_comments"]:
            rows.append(f"- Comments: `//` in {s['slash_comments']}/{n} files, `/* */` in {s['block_comments']}/{n}.")
        if s["line_comments"]:
            rows.append(f"- Line comments in {s['line_comments']}/{n} files.")
        rows.append(f"- Lines up to about **{s['line_length_p90']}** characters (90% of files' longest line is shorter).")
        parts.append(f"## {lang.capitalize()}\n" + "\n".join(rows) + "\n")
    md = (f"---\ntags: [style-guide]\nmodule: {name}\nstatus: measured\nbuilt_from: \"{', '.join(built)} (Sources), "
          f"measured {today}\"\n---\n# Style guide: write it the way the lectures do\n\n"
          "Every practice problem, starter file, reference solution and code review follows this. It's measured from the "
          "lecturers' own code (counts are files out of all lecture files). **If the lectures haven't taught a feature yet, "
          "don't use it** (check the lecture order in [[_Overview]]).\n\n"
          "These are the measured basics; add the course's idioms (how it tests, structures programs, handles errors) "
          "with examples from named lecture files the first time a problem is set.\n\n" + "\n".join(parts))
    return md, True


def missing_tools(lang: str, run=subprocess.run) -> list[str]:
    """WSL commands the language's test runner needs that aren't installed (login shell, so ghcup/sdkman PATHs count)."""
    need = TOOLCHAIN.get(lang, [])
    if not need:
        return []
    try:
        r = run(["wsl", "-e", "bash", "-lc", " ; ".join(f"command -v {t} >/dev/null || echo {t}" for t in need)],
                capture_output=True, text=True, timeout=60)
        return r.stdout.split()
    except Exception:
        return need
