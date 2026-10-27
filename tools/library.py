"""The student's own books and reading (PDFs, text, web pages saved as HTML) in Library/, for the roadmap.

Files are indexed page by page with the lecture material's index (tools/course_index.py, module "Library"), so the
hub's mentor can search and cite them, and each can be attached to roadmap tasks. Library/library.json holds the
titles and attachments; the files themselves stay out of git (*.pdf is ignored), like the lecturers' files.

    python tools/library.py                 # list
    python tools/library.py --search "backpropagation chain rule"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

VAULT = Path(__file__).resolve().parents[1]
EXT = {".pdf", ".txt", ".md", ".html", ".htm", ".epub"}
MAX_BYTES = 200 * 1024 * 1024


def lib(vault: Path) -> Path:
    return vault / "Library"


def _meta_file(vault: Path) -> Path:
    return lib(vault) / "library.json"


def load(vault: Path) -> list[dict]:
    f = _meta_file(vault)
    items = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    have = {i["file"] for i in items}
    # files dropped into Library/ by hand (e.g. from Obsidian or Explorer) appear too
    if lib(vault).exists():
        for p in sorted(lib(vault).iterdir()):
            if p.is_file() and p.suffix.lower() in EXT and p.name not in have:
                items.append({"file": p.name, "title": p.stem, "tasks": [], "added": str(dt.date.fromtimestamp(p.stat().st_mtime))})
    return [i | {"path": f"Library/{i['file']}", "exists": (lib(vault) / i["file"]).exists()} for i in items]


def save(vault: Path, items: list[dict]) -> None:
    lib(vault).mkdir(exist_ok=True)
    keep = [{k: i[k] for k in ("file", "title", "tasks", "added", "page", "pages", "read") if k in i} for i in items]
    _meta_file(vault).write_text(json.dumps(keep, indent=1, ensure_ascii=False), encoding="utf-8")


def set_position(vault: Path, file: str, page: int, pages: int) -> dict:
    """Where the student stopped reading a book (the hub's reader reopens it there), mirrored into
    Progress/Reading.md so Obsidian and the mentor know what they're reading and how far they've got."""
    items = load(vault)
    b = next((i for i in items if i["file"] == file), None)
    if b is None:
        raise KeyError(file)
    b.update(page=max(1, int(page)), pages=max(1, int(pages)), read=str(dt.date.today()))
    save(vault, items)
    rows = [i for i in items if i.get("page")]
    lines = ["---", "tags: [progress, reading]", f"updated: {dt.date.today()}", "---", "# Reading", "",
             "_Written by the hub's book reader: where you stopped in each book in Library/._", ""]
    lines += [f"- **{i['title']}**: page {i['page']} of {i['pages']} ({round(100 * i['page'] / i['pages'])}%), last read {i['read']}"
              + (f" · for {', '.join(i['tasks'])}" if i.get("tasks") else "") for i in sorted(rows, key=lambda i: i["read"], reverse=True)]
    (vault / "Progress").mkdir(exist_ok=True)
    (vault / "Progress" / "Reading.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return b


def safe_name(name: str) -> str:
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    if ext not in EXT:
        raise ValueError(f"Only {', '.join(sorted(EXT))} files can go in the library.")
    stem = re.sub(r"[^\w\s.,()&'-]", "", stem).strip(" .")[:120] or "book"
    return stem + ext


def add(vault: Path, filename: str, data: bytes, title: str = "", task: str = "") -> dict:
    if len(data) > MAX_BYTES:
        raise ValueError("That file is over 200 MB.")
    name = safe_name(filename)
    d = lib(vault)
    d.mkdir(exist_ok=True)
    p, n = d / name, 2
    while p.exists():   # never overwrite a book that's already there
        p, n = d / f"{Path(name).stem} ({n}){Path(name).suffix}", n + 1
    p.write_bytes(data)
    items = load(vault)
    item = {"file": p.name, "title": title.strip() or Path(filename).stem, "tasks": [task] if task else [], "added": str(dt.date.today())}
    items = [i for i in items if i["file"] != p.name] + [item]
    save(vault, items)
    return item | {"path": f"Library/{p.name}"}


def attach(vault: Path, file: str, task: str, on: bool = True) -> None:
    items = load(vault)
    it = next((i for i in items if i["file"] == file), None)
    if not it:
        raise FileNotFoundError(file)
    it["tasks"] = [t for t in it["tasks"] if t != task] + ([task] if on else [])
    save(vault, items)


def for_task(vault: Path, task: str) -> list[dict]:
    return [i for i in load(vault) if task in i["tasks"]]


def search(q: str, k: int = 8) -> list[dict]:
    sys.path.insert(0, str(Path(__file__).parent))
    import course_index
    return course_index.search("Library", q, k=k, hybrid=False)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--search")
    a = ap.parse_args()
    if a.search:
        for h in search(a.search):
            print(f"{h['path']} p.{h['page']}: {' '.join(h['text'].split())[:200]}")
    else:
        for i in load(VAULT):
            print(f"{i['path']}  {i['title']}  {'; '.join(i['tasks'])}")
