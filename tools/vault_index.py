"""Search the student's Obsidian vault itself: concept and lecture notes, saved answers, lecture checks, tutor chats,
marked-paper feedback, weekly sheets and progress notes. Obsidian links count: a note many others link to
([[backlinks]]) ranks higher, and every hit lists its links so related notes are one step away.

The hub runs `context()` before every job and puts the best matches into the prompt, so Claude always starts from
what's already in Obsidian (the student's own notes, past mistakes, earlier answers) without spending tool calls on it.

Never indexed: the lecturers' files (Sources/, they have their own page index), mark schemes (.schemes/, hidden until
a paper is marked), hidden tests (.tests/), private whiteboards, and Obsidian's own config.
Keyword ranking (SQLite FTS5, BM25), incremental by modification time: a rebuild after edits takes well under a second.

    python tools/vault_index.py "two's complement overflow" [--module "Computer Architecture"] [-k 8]
"""
from __future__ import annotations
import os

import argparse
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
DB = VAULT / ".hub" / "vault_index.sqlite"
SKIP = {"Sources", ".schemes", ".bank", ".tests", ".obsidian", ".git", ".hub", ".bin", "Whiteboards", "Templates", ".nlm",
        "node_modules", ".cache", "Past Papers"}
LINK = re.compile(r"\[\[([^\]|#]+)")
STOP = set("the a an and or of to in on for is are was be what how why when which with from that this it its as by at "
           "do does i me my you your can could should would will".split())


def kind_of(rel: str) -> str:
    p = rel.split("/")
    if p[0] == "Modules":
        return {"Concepts": "topic", "Lectures": "lecture"}.get(p[2] if len(p) > 2 else "", "module")
    if rel.startswith("Saved/Lecture checks") or rel.startswith("Saved/NotebookLM"):
        return "lecture check"
    if p[0] == "Papers":
        return "marked feedback" if rel.endswith(" - Marked.md") else "paper"
    if p[0] == "Library" and len(p) > 2 and p[1] == "Notes":   # a book's note: annotations, flags, chats
        return "book note"
    if p[0] == "Coding":   # a practice problem's own note (lessons, runs, coach) or its README
        return "practice note" if p[-1] == "notes.md" else "practice problem"
    return {"Saved": "saved answer", "Chats": "tutor chat", "Weekly": "weekly sheet", "Progress": "progress",
            "Practice": "problem", "Projects": "project", "Journal": "journal"}.get(p[0], "note")


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS notes USING fts5(path UNINDEXED, name, body, module UNINDEXED, kind UNINDEXED)")
    c.execute("CREATE TABLE IF NOT EXISTS meta (path TEXT PRIMARY KEY, mtime REAL, links TEXT)")
    return c


def build() -> int:
    """Index new or changed notes, drop deleted ones. Returns how many were (re)indexed."""
    c = connect()
    seen, n = set(), 0
    known = dict(c.execute("SELECT path, mtime FROM meta"))
    for f in VAULT.rglob("*.md"):
        rel = f.relative_to(VAULT).as_posix()
        if SKIP & set(rel.split("/")[:-1]):
            continue
        seen.add(rel)
        m = f.stat().st_mtime
        if known.get(rel) == m:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        parts = rel.split("/")
        module = parts[1] if parts[0] in ("Modules", "Papers", "Practice") and len(parts) > 2 else ""
        c.execute("DELETE FROM notes WHERE path=?", (rel,))
        # notes.md / README.md say little on their own: name them by their heading (e.g. "Two Sum (LeetCode)")
        h1 = re.search(r"^# (.+)$", text, re.M) if f.stem in ("notes", "README") else None
        c.execute("INSERT INTO notes VALUES (?,?,?,?,?)", (rel, h1[1].strip() if h1 else f.stem, text, module, kind_of(rel)))
        c.execute("INSERT OR REPLACE INTO meta VALUES (?,?,?)", (rel, m, "|".join(sorted(set(LINK.findall(text))))))
        n += 1
    for rel in set(known) - seen:
        c.execute("DELETE FROM notes WHERE path=?", (rel,))
        c.execute("DELETE FROM meta WHERE path=?", (rel,))
    c.commit()
    return n


def backlinks(c: sqlite3.Connection) -> dict[str, int]:
    count: dict[str, int] = {}
    for (links,) in c.execute("SELECT links FROM meta"):
        for l in filter(None, (links or "").split("|")):
            count[l.strip()] = count.get(l.strip(), 0) + 1
    return count


def search(q: str, module: str = "", k: int = 8, kinds: tuple[str, ...] = ()) -> list[dict]:
    build()
    c = connect()
    words = [w for w in re.findall(r"[\w']+", q.lower()) if len(w) > 1 and w not in STOP]
    if not words:
        return []
    match = " OR ".join(f'"{w}"' for w in words)
    rows = c.execute("SELECT path, name, kind, module, bm25(notes, 0, 8, 1) AS s, snippet(notes, 2, '', '', ' … ', 24) "
                     "FROM notes WHERE notes MATCH ? ORDER BY s LIMIT 60", (match,)).fetchall()
    back = backlinks(c)
    links = dict(c.execute("SELECT path, links FROM meta"))
    out = []
    for path, name, kind, mod, s, snip in rows:
        if module and mod and mod != module:
            continue
        if kinds and kind not in kinds:
            continue
        # BM25 is negative (lower = better); well-linked notes and the student's own records get a nudge up
        score = -s + 0.15 * min(back.get(name, 0), 20) + (1.5 if kind in ("saved answer", "marked feedback", "tutor chat", "practice note", "book note", "journal") else 0)
        out.append({"path": path, "name": name, "kind": kind, "module": mod, "score": round(score, 2),
                    "snippet": re.sub(r"\s+", " ", snip).strip(), "backlinks": back.get(name, 0),
                    "links": [l for l in (links.get(path) or "").split("|") if l][:8]})
    return sorted(out, key=lambda r: -r["score"])[:k]


def context(q: str, module: str = "", k: int = 6) -> str:
    """The block the hub puts at the top of a job's prompt."""
    try:
        hits = search(q, module, k)
    except Exception:
        return ""
    if not hits:
        return ""
    lines = ["(From the student's Obsidian vault, most relevant first. Use these: they are the student's own notes, "
             "earlier answers and past mistakes. Open a note with Read if you need more than the excerpt.)"]
    for h in hits:
        lines.append(f"- [[{h['name']}]] ({h['kind']}{', ' + h['module'] if h['module'] else ''}; {h['path']}): {h['snippet'][:220]}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", nargs="?")
    ap.add_argument("--module", default="")
    ap.add_argument("-k", type=int, default=8)
    ap.add_argument("--build", action="store_true")
    a = ap.parse_args()
    if a.build or not a.query:
        print(f"indexed {build()} new/changed notes")
    if a.query:
        for h in search(a.query, a.module, a.k):
            print(f"\n=== [[{h['name']}]] ({h['kind']}, {h['backlinks']} backlinks) {h['path']}\n{h['snippet']}"
                  + (f"\nlinks: {', '.join(h['links'])}" if h["links"] else ""))
