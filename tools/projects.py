"""The student's own projects (the roadmap's project ladder and anything else they build), in `Projects/<slug>/`.

A project is a normal folder in the vault, so Obsidian, the vault search and git history all see it:
    README.md   goal, `## Milestones` as a checklist (each with a "done when" test), how to run it
    notes.md    a dated log of decisions, results and what was learned (the write-up starts here)
    *.py ...    the code (the student writes it; the mentor helps)
Frontmatter: `title`, `from_task` (the roadmap task it came from), `run_cmd` (e.g. `python3 main.py`),
`language`, `status` (active / done), `created`.

Code runs only in the WSL sandbox (no network, Windows drives hidden), with NumPy/Matplotlib/pytest available
and longer limits than practice problems. Datasets go in the project's `data/` folder.
"""
from __future__ import annotations
import os

import datetime as dt
import re
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
ROOT = "Projects"
TEXT = {".py", ".md", ".txt", ".c", ".h", ".hs", ".java", ".sh", ".sql", ".json", ".csv", ".toml", ".yaml", ".yml",
        ".ipynb", ".js", ".html", ".css", ".v", ".cfg", ".ini", ".gitignore"}
SKIP = {".git", "__pycache__", ".pytest_cache", ".ipynb_checkpoints", "data", ".venv", "node_modules"}
MAX_FILE = 1_000_000


def slug(title: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")[:50] or "project"


def create(vault: Path, title: str, from_task: str = "", language: str = "python") -> Path:
    """New project folder with a README (milestone checklist to fill in with the mentor), notes and a main file."""
    d = vault / ROOT / slug(title)
    if d.exists():
        return d
    d.mkdir(parents=True)
    today = dt.date.today().isoformat()
    main = {"python": "main.py", "c": "main.c", "haskell": "Main.hs"}.get(language, "main.py")
    run = {"python": "python3 main.py", "c": "gcc -Wall -std=c11 -o main main.c -lm && ./main",
           "haskell": "runghc Main.hs"}.get(language, "python3 main.py")
    (d / "README.md").write_text(
        f"---\ntitle: \"{title}\"\nfrom_task: \"{from_task.replace(chr(34), chr(39))}\"\nlanguage: {language}\n"
        f"run_cmd: \"{run}\"\nstatus: active\ncreated: {today}\ntags: [project]\n---\n# {title}\n\n"
        f"{('From the roadmap: ' + from_task) if from_task else ''}\n\n## Goal\n_What will exist when this is done, and what will it prove?_\n\n"
        f"## Milestones\n_Plan these with the mentor: small steps, each with a test for \"done\"._\n- [ ] Milestone 1: \n\n"
        f"## How to run\n`{run}` (Run button in the hub; runs offline in the sandbox, data goes in `data/`)\n",
        encoding="utf-8")
    (d / "notes.md").write_text(f"---\ntags: [project-notes]\n---\n# {title}: notes\n\n- {today}: started.\n", encoding="utf-8")
    (d / main).write_text("" if language != "python" else '"""' + title + '"""\n\n\ndef main():\n    pass\n\n\nif __name__ == "__main__":\n    main()\n', encoding="utf-8")
    (d / "data").mkdir()
    return d


def files(d: Path) -> list[dict]:
    out = []
    for f in sorted(d.rglob("*")):
        rel = f.relative_to(d)
        if f.is_dir() or SKIP & set(rel.parts[:-1]) or f.name.startswith(".~"):
            continue
        out.append({"path": rel.as_posix(), "size": f.stat().st_size, "text": f.suffix.lower() in TEXT or f.name in TEXT})
    return out


def safe_file(d: Path, rel: str) -> Path:
    """A file inside the project (never outside it, never in .git)."""
    f = (d / rel).resolve()
    if d.resolve() not in f.parents or ".git" in f.parts or not rel.strip():
        raise ValueError("path outside the project")
    return f


def milestones(readme: str) -> list[dict]:
    sec = re.search(r"^## Milestones\s*\n(.*?)(?=^## |\Z)", readme, re.S | re.M)
    return [{"text": m.group(2).strip(), "done": m.group(1) != " "}
            for m in re.finditer(r"^\s*[-*] \[([ xX])\] (.+)$", sec.group(1) if sec else "", re.M)]


def projects(vault: Path) -> list[dict]:
    out = []
    for r in sorted((vault / ROOT).glob("*/README.md")):
        t = r.read_text(encoding="utf-8", errors="replace")
        fm = dict(re.findall(r"^(\w+):\s*\"?(.*?)\"?\s*$", t.split("\n---", 1)[0], re.M)) if t.startswith("---") else {}
        ms = milestones(t)
        out.append({"slug": r.parent.name, "dir": f"{ROOT}/{r.parent.name}", "title": fm.get("title", r.parent.name),
                    "from_task": fm.get("from_task", ""), "status": fm.get("status", "active"), "run_cmd": fm.get("run_cmd", ""),
                    "language": fm.get("language", ""), "milestones": len(ms), "done": sum(m["done"] for m in ms),
                    "mtime": max((f.stat().st_mtime for f in r.parent.rglob("*") if f.is_file()), default=0)})
    return sorted(out, key=lambda p: -p["mtime"])
