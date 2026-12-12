"""The student's own books and reading (PDFs, text, web pages saved as HTML) in Library/, for the roadmap.

Files are indexed page by page with the lecture material's index (tools/course_index.py, module "Library"), so the
hub's mentor can search and cite them, and each can be attached to roadmap tasks. Library/library.json holds the
titles and attachments; the files themselves stay out of git (*.pdf is ignored), like the lecturers' files.

    python tools/library.py                 # list
    python tools/library.py --search "backpropagation chain rule"
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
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
    return [i | {"path": f"Library/{i['file']}", "exists": (lib(vault) / i["file"]).exists(),
                 "note": f"Library/Notes/{note_name(i['title'], i['file'])}.md"} for i in items]


def save(vault: Path, items: list[dict]) -> None:
    lib(vault).mkdir(exist_ok=True)
    keep = [{k: i[k] for k in ("file", "title", "tasks", "added", "page", "pages", "read") if k in i} for i in items]
    _meta_file(vault).write_text(json.dumps(keep, indent=1, ensure_ascii=False), encoding="utf-8")


def set_position(vault: Path, file: str, page: int, pages: int) -> dict:
    """Where the student stopped reading a book (the hub's reader reopens it there), mirrored into
    Progress/Reading.md so Obsidian and the mentor know what they're reading and how far they've got."""
    if is_course(file):
        b = book(vault, file)
        pos = _course_positions(vault)
        pos[file] = {"page": max(1, int(page)), "pages": max(1, int(pages)), "read": str(dt.date.today())}
        _course_pos_file(vault).parent.mkdir(exist_ok=True)
        _course_pos_file(vault).write_text(json.dumps(pos, indent=1, ensure_ascii=False), encoding="utf-8")
        b.update(pos[file])
        b["today"] = log_reading(vault, file, b["page"], b["pages"])
        return b
    items = load(vault)
    b = next((i for i in items if i["file"] == file), None)
    if b is None:
        raise KeyError(file)
    b.update(page=max(1, int(page)), pages=max(1, int(pages)), read=str(dt.date.today()))
    save(vault, items)
    b["today"] = log_reading(vault, file, b["page"], b["pages"])   # the book's own note: pages read today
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


# ---------------------------------------------------------------- each book's Obsidian note (Library/Notes/<title>.md)
# Fixed line formats, so the hub reads them back exactly:
#   ## Recommended chapters   - Ch 2: Linear Algebra · why · for: <task>
#   ## Flagged                - p. 34 · Ch 3: Analytic Geometry · why (2026-10-27)
#   ## Annotations            - p. 12 · 2026-10-27 14:02 · text
#   ## Reading log            - 2026-10-27: pages 10-25
SECTIONS = ["Recommended chapters", "Flagged", "Annotations", "Drawings", "Reading log", "Mentor chats"]
REC = re.compile(r"^- Ch (\S+?): (.*?)(?: · (.*?))?(?: · for: (.*))?$")
FLAG = re.compile(r"^- p\. (\d+) · (.*?)(?: · (.*?))? \((\d{4}-\d\d-\d\d)\)$")
NOTE = re.compile(r"^- p\. (\d+) · (\d{4}-\d\d-\d\d \d\d:\d\d) · (.*)$")


# ---------------------------------------------------------------- lecture files in the same reader
# A lecturer's PDF (Modules/<Module>/Sources/...) opens in the book reader too: same pages, notes, flags and drawing.
# Its notes live in Modules/<Module>/Annotations/<file>.md (linked from the lecture's own note), its ink in
# Modules/<Module>/Annotations/Ink/, and where you stopped in Progress/lecture_files.json.
def is_course(file: str) -> bool:
    return file.startswith("Modules/") and "/Sources/" in file and ".." not in file


def _course_pos_file(vault: Path) -> Path:
    return vault / "Progress" / "lecture_files.json"


def _course_positions(vault: Path) -> dict:
    f = _course_pos_file(vault)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _annotations_dir(vault: Path, file: str) -> Path:
    return vault / "Modules" / file.split("/")[1] / "Annotations"


def lectures_using(vault: Path, file: str) -> list[str]:
    """Lecture notes made from this file (their `source:` names it, incl. Computer Architecture's lec-11-2_s/_n)."""
    stem, name = Path(file).stem, Path(file).name
    out = []
    for n in sorted((vault / "Modules" / file.split("/")[1] / "Lectures").glob("*.md")):
        m = re.search(r"^source:\s*(.*)$", n.read_text(encoding="utf-8"), re.M)
        src = re.sub(r"([\w-]+)_s/_n", r"\1_s \1_n", m.group(1)) if m else ""
        if any(re.search(rf"(?<![\w-]){re.escape(x)}(?![\w-])", src) for x in (name, stem)):
            out.append(n.stem)
    return out


def book(vault: Path, file: str) -> dict:
    if is_course(file):
        if not (vault / file).is_file():
            raise KeyError(file)
        return {"file": file, "title": Path(file).stem, "tasks": [], "module": file.split("/")[1], "path": file,
                "course": True, **_course_positions(vault).get(file, {})}
    b = next((i for i in load(vault) if i["file"] == file), None)
    if b is None:
        raise KeyError(file)
    return b


def note_name(title: str, file: str) -> str:
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "", title).strip() or Path(file).stem


def note_path(vault: Path, file: str) -> Path:
    if is_course(file):
        return _annotations_dir(vault, file) / f"{note_name(Path(file).stem, file)}.md"
    return lib(vault) / "Notes" / f"{note_name(book(vault, file)['title'], file)}.md"


def ensure_note(vault: Path, file: str) -> Path:
    """The book's own Obsidian note: links to the PDF and the hub's reader, then the sections above."""
    b, n = book(vault, file), note_path(vault, file)
    if b.get("course") and not n.exists():
        lecs = lectures_using(vault, file)
        n.parent.mkdir(parents=True, exist_ok=True)
        n.write_text(f"---\ntags: [lecture-file, annotations]\nfile: \"{file}\"\nmodule: {b['module']}\n---\n"
                     f"# {b['title']}\n\nYour notes and drawings on the lecturers' file [[{file}|{Path(file).name}]]"
                     + (f", from {', '.join(f'[[{l}]]' for l in lecs)}" if lecs else "") + ". Read it in the Study Hub's reader.\n",
                     encoding="utf-8")
        for lec in lecs:   # the lecture's own note links to these annotations (at the end, so rewrites keep it)
            ln = vault / "Modules" / b["module"] / "Lectures" / f"{lec}.md"
            raw = ln.read_text(encoding="utf-8")
            link = f"- [[{n.relative_to(vault).with_suffix('').as_posix()}|{b['title']}]]"
            if link not in raw:
                raw = raw.rstrip("\n") + ("\n" if "\n## My annotations\n" in raw else "\n\n## My annotations\n") + link + "\n"
                ln.write_text(raw, encoding="utf-8")
    if not n.exists():
        n.parent.mkdir(parents=True, exist_ok=True)
        n.write_text(f"---\ntags: [book]\nfile: \"{file}\"\ntitle: \"{b['title']}\"\nadded: {b.get('added', dt.date.today())}\n---\n"
                     f"# {b['title']}\n\n[[Library/{file}|Open the PDF in Obsidian]] · read it in the Study Hub (Library → {b['title']})\n",
                     encoding="utf-8")
    raw = n.read_text(encoding="utf-8")
    for s in (SECTIONS[1:] if b.get("course") else SECTIONS):   # lecture files: no recommended chapters
        if f"\n## {s}\n" not in raw:
            if s != "Mentor chats" and "\n## Mentor chats\n" in raw:   # chats are appended at the end: stay last
                raw = raw.replace("\n## Mentor chats\n", f"\n## {s}\n\n## Mentor chats\n", 1)
            else:
                raw = raw.rstrip("\n") + f"\n\n## {s}\n"
    n.write_text(raw, encoding="utf-8")
    return n


def _section_lines(raw: str, name: str) -> list[str]:
    raw = raw.replace("\r\n", "\n")
    head = f"\n## {name}\n"
    return raw.split(head, 1)[1].split("\n## ", 1)[0].strip().splitlines() if head in raw else []


def _append(n: Path, section: str, line: str, replace=None) -> None:
    """Add a line at the end of a section; `replace(line) -> bool` removes matching lines first."""
    raw = n.read_text(encoding="utf-8").replace("\r\n", "\n")
    head = f"\n## {section}\n"
    i = raw.index(head) + len(head)
    j = raw.find("\n## ", i)
    j = len(raw) if j < 0 else j
    body = [x for x in raw[i:j].strip("\n").splitlines() if not (replace and replace(x))]
    if line:
        body.append(line)
    n.write_text(raw[:i] + "\n".join(body) + ("\n" if body else "") + raw[j:], encoding="utf-8")


def read_note(vault: Path, file: str) -> dict:
    n = ensure_note(vault, file)
    raw = n.read_text(encoding="utf-8")
    rec = [m.groups() for m in (REC.match(x) for x in _section_lines(raw, "Recommended chapters")) if m]
    flags = [m.groups() for m in (FLAG.match(x) for x in _section_lines(raw, "Flagged")) if m]
    notes = [m.groups() for m in (NOTE.match(x) for x in _section_lines(raw, "Annotations")) if m]
    return {"note": n.relative_to(vault).as_posix(),
            "recommended": [{"chapter": c, "title": t, "why": w or "", "task": k or ""} for c, t, w, k in rec],
            "flags": [{"page": int(p), "chapter": c, "why": w or "", "date": d} for p, c, w, d in flags],
            "annotations": [{"page": int(p), "at": a, "text": t} for p, a, t in notes],
            "log": [x[2:] for x in _section_lines(raw, "Reading log") if x.startswith("- ")]}


def annotate(vault: Path, file: str, page: int, text: str) -> dict:
    text = " ".join(text.split())
    if not text:
        raise ValueError("empty note")
    _append(ensure_note(vault, file), "Annotations", f"- p. {int(page)} · {dt.datetime.now():%Y-%m-%d %H:%M} · {text}")
    return read_note(vault, file)


def unannotate(vault: Path, file: str, page: int, at: str) -> dict:
    _append(ensure_note(vault, file), "Annotations", "", replace=lambda x: x.startswith(f"- p. {int(page)} · {at} · "))
    return read_note(vault, file)


def flag(vault: Path, file: str, page: int, chapter: str, why: str = "", on: bool = True) -> dict:
    """Flag (or unflag) a chapter of the book, at the page it starts."""
    chapter, why = " ".join(chapter.split()) or f"page {page}", " ".join(why.split())
    line = f"- p. {int(page)} · {chapter}" + (f" · {why}" if why else "") + f" ({dt.date.today()})"
    _append(ensure_note(vault, file), "Flagged", line if on else "", replace=lambda x: x.startswith(f"- p. {int(page)} · "))
    return read_note(vault, file)


def recommend(vault: Path, file: str, chapter: str, title: str, why: str = "", task: str = "") -> dict:
    """A chapter recommended for the student (from the roadmap or the mentor), shown flagged in the reader."""
    chapter = str(chapter).strip().removeprefix("Ch").strip()
    line = f"- Ch {chapter}: {' '.join(title.split())}" + (f" · {' '.join(why.split())}" if why else "") + (f" · for: {task}" if task else "")
    _append(ensure_note(vault, file), "Recommended chapters", line, replace=lambda x: x.startswith(f"- Ch {chapter}: "))
    return read_note(vault, file)


# ---------------------------------------------------------------- drawing on the pages (ink)
# Strokes per page in Library/Ink/<file>.json: {"12": [{"tool": "pen"|"hl", "color": "#…", "w": 0.004, "pts": [[x, y, p], …]}]}
# with x, y as fractions of the page (so ink fits any zoom). Each drawn page is also saved as a picture (the page with
# the ink on it) in Library/Notes/attachments/ and embedded in the book's note under ## Drawings, so Obsidian shows it.
def ink_path(vault: Path, file: str) -> Path:
    if is_course(file):
        return _annotations_dir(vault, file) / "Ink" / f"{Path(file).name}.json"
    return lib(vault) / "Ink" / f"{file}.json"


def load_ink(vault: Path, file: str) -> dict:
    f = ink_path(vault, file)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_ink(vault: Path, file: str, page: int, strokes: list, png: bytes | None = None) -> dict:
    book(vault, file)   # it must be a Library book
    clean = []
    for s in strokes[:2000]:
        pts = [[round(float(x), 4), round(float(y), 4), round(float(p), 2)] for x, y, p in (s.get("pts") or [])[:4000]]
        if pts:
            clean.append({"tool": "hl" if s.get("tool") == "hl" else "pen", "color": str(s.get("color", "#111"))[:9],
                          "w": min(max(float(s.get("w", .004)), .0005), .05), "pts": pts})
    ink = load_ink(vault, file)
    if clean:
        ink[str(int(page))] = clean
    else:
        ink.pop(str(int(page)), None)
    f = ink_path(vault, file)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(ink), encoding="utf-8")
    n = ensure_note(vault, file)
    name = f"{note_name(book(vault, file)['title'], file)} p{int(page)}.png"
    img = n.parent / "attachments" / name
    if png and clean:
        img.parent.mkdir(exist_ok=True)
        img.write_bytes(png)
    elif not clean:
        img.unlink(missing_ok=True)
    line = f"- p. {int(page)} · {dt.date.today()} · ![[{name}]]" if clean and img.exists() else ""
    _append(n, "Drawings", line, replace=lambda x: x.startswith(f"- p. {int(page)} · "))
    return {"pages": sorted(int(k) for k in ink), "note": n.relative_to(vault).as_posix()}


def log_reading(vault: Path, file: str, page: int, pages: int) -> str:
    """Today's line in the book's reading log: the range of pages seen today (grows as they read)."""
    n = ensure_note(vault, file)
    today = str(dt.date.today())
    old = next((x for x in _section_lines(n.read_text(encoding="utf-8"), "Reading log") if x.startswith(f"- {today}: ")), "")
    m = re.search(r"pages (\d+)-(\d+)", old)
    lo, hi = (min(int(m[1]), page), max(int(m[2]), page)) if m else (page, page)
    line = f"- {today}: pages {lo}-{hi} of {pages}"
    _append(n, "Reading log", line, replace=lambda x: x.startswith(f"- {today}: "))
    return line[2:]


def roadmap_chapters(vault: Path, file: str) -> list[dict]:
    """Chapters the roadmap names for this book ("Mathematics for Machine Learning chapters 2-3 …"): matched by the
    book's title words, so a book uploaded later picks up the chapters already planned for it."""
    rm = vault / "Progress" / "Roadmap.md"
    if not rm.exists():
        return []
    words = {w for w in re.findall(r"[a-z]{4,}", book(vault, file)["title"].lower())}
    out = []
    for line in rm.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*[-*] \[[ xX]\] (.*)", line)
        if not m or len(words & set(re.findall(r"[a-z]{4,}", m[1].lower()))) < max(2, len(words) // 2):
            continue
        ch = re.search(r"chapters? (\d+)(?:\s*[-–]\s*(\d+))?", m[1], re.I)
        if ch:
            for c in range(int(ch[1]), int(ch[2] or ch[1]) + 1):
                out.append({"chapter": str(c), "task": re.sub(r"[*_]", "", m[1]).strip()})
    return out


def sync_recommended(vault: Path, file: str) -> dict:
    """Add the roadmap's chapters for this book to its note (kept alongside the mentor's own recommendations)."""
    have = {r["chapter"] for r in read_note(vault, file)["recommended"]}
    for r in roadmap_chapters(vault, file):
        if r["chapter"] not in have:
            recommend(vault, file, r["chapter"], f"Chapter {r['chapter']}", "on your roadmap", r["task"][:160])
    return read_note(vault, file)


def needs_ocr(vault: Path, file: str, indexed_pages: int) -> bool:
    """A scanned PDF (or a scanned part of one): under 60% of its pages gave any text when indexed."""
    if not file.lower().endswith(".pdf") or (vault / ".hub" / "originals" / file).exists():
        return False
    from pypdf import PdfReader
    try:
        total = len(PdfReader(str(lib(vault) / file)).pages)
    except Exception:
        return False
    return total > 0 and indexed_pages < 0.6 * total


def ocr(vault: Path, file: str) -> bool:
    """Add a searchable text layer to a scanned PDF with OCRmyPDF + Tesseract (open source, in WSL). The pages look
    the same; pages that already have text are left alone. The original is kept in .hub/originals/."""
    import shutil
    import subprocess
    src = lib(vault) / file
    keep = vault / ".hub" / "originals" / file
    keep.parent.mkdir(parents=True, exist_ok=True)
    if not keep.exists():
        shutil.copy2(src, keep)
    tmp = vault / ".hub" / f"ocr-{abs(hash(file))}.pdf"
    fixed = vault / ".hub" / f"ocr-{abs(hash(file))}-fixed.pdf"
    wsl = lambda p: "/mnt/" + p.resolve().as_posix()[0].lower() + p.resolve().as_posix()[2:]  # noqa: E731
    # qpdf first rewrites a malformed PDF (broken cross-references are common in downloaded books); exit code 3
    # means "fixed, with warnings". Without it OCRmyPDF can refuse the output (exit code 4).
    q = subprocess.run(["wsl", "-e", "qpdf", wsl(keep), wsl(fixed)], capture_output=True, text=True, timeout=1800)
    inp = fixed if q.returncode in (0, 3) and fixed.exists() else src
    r = subprocess.run(["wsl", "-e", "ocrmypdf", "--skip-text", "--jobs", "4", "--output-type", "pdf", "-q", wsl(inp), wsl(tmp)],
                       capture_output=True, text=True, timeout=3 * 3600)
    fixed.unlink(missing_ok=True)
    # exit 4 = OCRmyPDF's own validator didn't like the output, which happens when the source already had broken
    # references; accept it only if it opens with every page there
    ok = r.returncode == 0 or (r.returncode == 4 and tmp.exists() and _same_pages(keep, tmp))
    if not ok or not tmp.exists():
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(src)
    return True


def _same_pages(a: Path, b: Path) -> bool:
    from pypdf import PdfReader
    try:
        return len(PdfReader(str(a)).pages) == len(PdfReader(str(b)).pages) > 0
    except Exception:
        return False


def retitle(vault: Path, file: str, title: str) -> dict:
    """Give a book its real title (files are often named "book1.pdf"); its Obsidian note is renamed to match."""
    title = " ".join(title.split())
    if not title:
        raise ValueError("empty title")
    old = note_path(vault, file)
    items = load(vault)
    b = next(i for i in items if i["file"] == file)
    b["title"] = title
    save(vault, items)
    new = note_path(vault, file)
    if old.exists() and old != new and not new.exists():
        raw = old.read_text(encoding="utf-8")
        raw = re.sub(r'^title: ".*"$', f'title: "{title}"', raw, count=1, flags=re.M)
        raw = re.sub(r"^# .*$", f"# {title}", raw, count=1, flags=re.M)
        new.write_text(raw, encoding="utf-8")
        old.unlink()
    return book(vault, file)


def outline(vault: Path, file: str, first_pages: int = 3) -> str:
    """The PDF's chapters (its bookmarks, with the page each starts on) and the text of its first pages. Needs pypdf:
    `uv run --with pypdf python tools/library.py outline "<file>"`."""
    from pypdf import PdfReader
    r = PdfReader(str(lib(vault) / file))
    lines = [f"{book(vault, file)['title']}: {len(r.pages)} pages", "", "Chapters (page each starts on):"]

    def walk(items, depth):
        for it in items:
            if isinstance(it, list):
                if depth < 1:
                    walk(it, depth + 1)
                continue
            try:
                lines.append(f"{'  ' * depth}- {it.title} (p. {r.get_destination_page_number(it) + 1})")
            except Exception:
                lines.append(f"{'  ' * depth}- {it.title}")
    walk(r.outline or [], 0)
    if len(lines) == 3:
        lines.append("(no bookmarks in this PDF: use the contents pages below)")
    for i in range(min(first_pages, len(r.pages))):
        lines += ["", f"--- page {i + 1} ---", (r.pages[i].extract_text() or "")[:2500]]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="The Library: list, search, and each book's Obsidian note.")
    ap.add_argument("--search")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("recommend", help="recommend a chapter of a book (shown flagged in the reader)")
    r.add_argument("file")
    r.add_argument("--chapter", required=True)
    r.add_argument("--title", required=True)
    r.add_argument("--why", default="")
    r.add_argument("--task", default="")
    t = sub.add_parser("attach", help="attach a book to a roadmap task (exact task text)")
    t.add_argument("file")
    t.add_argument("task")
    s = sub.add_parser("note", help="print a book's note (recommended, flagged, annotations, reading log)")
    s.add_argument("file")
    o = sub.add_parser("outline", help="chapters with page numbers + first pages (run with: uv run --with pypdf)")
    o.add_argument("file")
    o.add_argument("--pages", type=int, default=8, help="how many first pages' text to print (default 8)")
    rt = sub.add_parser("retitle", help="give a book its real title (its note is renamed to match)")
    rt.add_argument("file")
    rt.add_argument("title")
    sub.add_parser("unplaced", help="books not attached to any roadmap task yet")
    a = ap.parse_args()
    if a.search:
        for h in search(a.search):
            print(f"{h['path']} p.{h['page']}: {' '.join(h['text'].split())[:200]}")
    elif a.cmd == "recommend":
        print(json.dumps(recommend(VAULT, a.file, a.chapter, a.title, a.why, a.task)["recommended"], indent=1))
    elif a.cmd == "attach":
        attach(VAULT, a.file, a.task)
        print("attached")
    elif a.cmd == "outline":
        print(outline(VAULT, a.file, a.pages))
    elif a.cmd == "retitle":
        print(retitle(VAULT, a.file, a.title)["title"])
    elif a.cmd == "unplaced":
        for i in load(VAULT):
            if not i["tasks"]:
                print(f"{i['file']}  |  {i['title']}")
    elif a.cmd == "note":
        print(json.dumps(read_note(VAULT, a.file), indent=1, ensure_ascii=False))
    else:
        for i in load(VAULT):
            print(f"{i['path']}  {i['title']}  {'; '.join(i['tasks'])}")
