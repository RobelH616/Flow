"""Local page-by-page index of every module's lecture material, so Claude can answer from the lecturers' files
directly (exact file + page citations) instead of depending on NotebookLM.

Each PDF page, and each ~60-line chunk of a text/code file, becomes one row in a SQLite full-text index at
.hub/course_index.sqlite. Building is incremental: only files that changed since the last build are re-read.

    python tools/course_index.py --build                  # index new/changed files in every module
    python tools/course_index.py "two's complement overflow" --module "Computer Architecture"
"""
from __future__ import annotations
import os

import argparse
import json
import logging
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
logging.getLogger("pypdf").setLevel(logging.ERROR)   # harmless "Multiple definitions in dictionary" noise
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
DB = VAULT / ".hub" / "course_index.sqlite"
TEXT_EXT = {".md", ".txt", ".c", ".h", ".hs", ".sh", ".py", ".sql", ".js", ".html", ".css", ".java"}
CHUNK_LINES = 60
STOP = set("""a an and are as at be by can do does for from has have how i in is it its of on or that the this to
was what when where which who why will with you your using use only lecture lecturer lecturers notes slides course
explain according give show define""".split())


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, module TEXT, mtime REAL, pages INT)")
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(module UNINDEXED, path UNINDEXED, page UNINDEXED, "
              "text, tokenize='porter unicode61')")
    return c


def modules() -> list[str]:
    return sorted(p.parent.name for p in (VAULT / "Modules").glob("*/_Overview.md"))


def duplicates() -> set[str]:
    """Files whose content a more detailed file already has (tools/dedupe_sources.py), so search skips them."""
    f = VAULT / "tools" / "duplicates.json"
    return set(json.loads(f.read_text(encoding="utf-8"))["duplicates"]) if f.exists() else set()


def source_files(module: str):
    dups = duplicates()
    # "Library" is the student's own books (tools/library.py), searched the same way
    roots = (VAULT / "Library",) if module == "Library" else (VAULT / "Modules" / module / "Sources", VAULT / "Past Papers" / module)
    for p in sorted(x for r in roots if r.exists() for x in r.rglob("*")):
        # .bundles are merged copies made only for NotebookLM's 100-source limit; the originals are indexed
        # "Dyslexic" files repeat another file's content in a different layout, so they'd only duplicate search hits
        if p.is_file() and ".bundles" not in p.parts and "Dyslexic" not in p.name and (p.suffix.lower() == ".pdf" or p.suffix.lower() in TEXT_EXT) \
                and p.relative_to(VAULT).as_posix() not in dups:
            yield p


def unspace(line: str) -> str:
    """Some PDFs extract letter-spaced ("D o w n  t h e"): single spaces inside words, double between them.
    Truth-table rows ("0 1 1 0") have no double spaces, so they're left alone."""
    toks = line.split()
    if "  " in line and len(toks) >= 6 and sum(len(x) == 1 for x in toks) / len(toks) > 0.8:
        return " ".join(w.replace(" ", "") for w in re.split(r" {2,}", line.strip()))
    return line


def read_pages(p: Path) -> list[tuple[int, str]]:
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        out = []
        for i, page in enumerate(PdfReader(p).pages, 1):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            if t.strip():
                out.append((i, re.sub(r"[ \t]+", " ", "\n".join(unspace(l) for l in t.splitlines()))))
        return out
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    # "page" of a text file = the first line number of the chunk
    return [(i + 1, "\n".join(lines[i:i + CHUNK_LINES])) for i in range(0, len(lines), CHUNK_LINES)
            if "\n".join(lines[i:i + CHUNK_LINES]).strip()]


def build(only: str | None = None, quiet: bool = False) -> dict:
    c = connect()
    stats = {"indexed": 0, "pages": 0, "removed": 0, "unreadable": []}
    for module in [only] if only else modules() + ["Library"] * (VAULT / "Library").exists():
        seen = set()
        for p in source_files(module):
            rel = p.relative_to(VAULT).as_posix()
            seen.add(rel)
            row = c.execute("SELECT mtime FROM files WHERE path=?", (rel,)).fetchone()
            if row and abs(row[0] - p.stat().st_mtime) < 1:
                continue
            try:
                pages = read_pages(p)
            except Exception as e:
                # not recorded as indexed, so the next build tries again (a missing library must not leave a book
                # silently empty for ever)
                stats["unreadable"].append(f"{rel}: {e}")
                if not quiet:
                    print(f"  ! {rel}: {e}")
                continue
            c.execute("DELETE FROM pages WHERE path=?", (rel,))
            c.executemany("INSERT INTO pages(module, path, page, text) VALUES (?,?,?,?)",
                          [(module, rel, n, t) for n, t in pages])
            c.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", (rel, module, p.stat().st_mtime, len(pages)))
            stats["indexed"] += 1
            stats["pages"] += len(pages)
            if not quiet:
                print(f"  {rel}: {len(pages)} pages")
        for (rel,) in c.execute("SELECT path FROM files WHERE module=?", (module,)).fetchall():
            if rel not in seen:  # file was deleted from the vault
                c.execute("DELETE FROM pages WHERE path=?", (rel,))
                c.execute("DELETE FROM files WHERE path=?", (rel,))
                stats["removed"] += 1
        c.commit()
    return stats


def terms(q: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9]+", q.lower())
    return list(dict.fromkeys(w for w in words if w not in STOP and (len(w) > 1 or w.isdigit())))


def reranked(module: str, q: str, keyword: list, k: int) -> list[tuple[str, int]]:
    """Keyword hits fused with meaning-based hits, then put in final order by a cross-encoder that reads the
    question against each candidate page (tools/embed.py search). Empty if it can't run. Uses the models service
    (tools/warm.py, models already loaded: ~0.5 s) when it's running, else starts embed.py (~4 s)."""
    import subprocess
    import urllib.request
    body = json.dumps({"q": q, "module": module, "k": k, "keyword": [[p, int(n)] for p, n, *_ in keyword]}).encode("utf-8")
    try:
        req = urllib.request.Request("http://127.0.0.1:8766/search", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return [(p, int(n)) for p, n, _ in json.loads(r.read())]
    except Exception:
        pass
    try:
        r = subprocess.run(["uv", "run", "-q", str(VAULT / "tools" / "embed.py"), "search", q, "--module", module, "-k", str(k)],
                           input=json.dumps([[p, int(n)] for p, n, *_ in keyword]), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120, cwd=VAULT)
        return [(p, int(n)) for p, n, _ in json.loads(r.stdout.strip().splitlines()[-1])]
    except Exception:
        return []


def search(module: str, q: str, k: int = 8, hybrid: bool = True) -> list[dict]:
    """Best-matching pages for a question: keyword ranking (BM25, any-term match so long questions still find
    pages), fused with meaning-based ranking and reranked, so a question worded differently from the slides still
    finds them and pages that only share words drop down. Falls back to keyword order alone."""
    c = connect()
    ts = terms(q)
    if not ts:
        return []
    match = " OR ".join(f'"{t}"' for t in ts)
    sql = ("SELECT path, page, text, bm25(pages) AS score FROM pages WHERE pages MATCH ? "
           + ("AND module=? " if module else "") + "ORDER BY score LIMIT ?")
    rows = c.execute(sql, (match, module, k * 4) if module else (match, k * 4)).fetchall()
    order = reranked(module, q, rows, k) if hybrid else []
    if order:
        text_of = {(p, int(n)): t for p, n, t, _ in rows}
        rows = [(p, n, text_of.get((p, n)) or page_text(p, n), -rank) for rank, (p, n) in enumerate(order)]
    out, per_file = [], {}
    for path, page, text, score in rows:
        # cap pages per file so one long PDF doesn't crowd out the rest of the course
        if not text or per_file.get(path, 0) >= 3:
            continue
        per_file[path] = per_file.get(path, 0) + 1
        out.append({"path": path, "file": Path(path).name, "page": page, "text": text, "score": score})
        if len(out) >= k:
            break
    return out


def page_text(path: str, page: int) -> str:
    row = connect().execute("SELECT text FROM pages WHERE path=? AND page=?", (path, page)).fetchone()
    return row[0] if row else ""


def counts() -> dict[str, tuple[int, int]]:
    c = connect()
    return {m: c.execute("SELECT COUNT(*), COALESCE(SUM(pages),0) FROM files WHERE module=?", (m,)).fetchone()
            for m in modules()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?")
    ap.add_argument("--module", default="")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("-k", type=int, default=6)
    a = ap.parse_args()
    if a.build:
        s = build(a.module or None)
        print(f"Indexed {s['indexed']} changed file(s), {s['pages']} pages; removed {s['removed']}.")
        for u in s["unreadable"]:
            print("  unreadable:", u)
        for m, (f, p) in counts().items():
            print(f"  {m}: {f} files, {p} pages")
    elif a.query:
        for h in search(a.module, a.query, a.k):
            print(f"\n=== {h['path']} p.{h['page']} (score {h['score']:.1f})\n{h['text'][:1500]}")
