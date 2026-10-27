"""Master's roadmap: the checklist in Progress/Roadmap.md, read and ticked from the hub's Roadmap page.

The note stays the source of truth (edit it freely in Obsidian). This module only counts its `- [ ]` tasks per
section, works out which term is "now" from the `terms:` frontmatter, and ticks one task in place. A tick names the
task by position AND text, so an edit made in Obsidian meanwhile is never overwritten by a stale page.

    python tools/roadmap.py            # progress per section and the current term's open tasks
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

VAULT = Path(__file__).resolve().parents[1]
NOTE = "Progress/Roadmap.md"
TASK = re.compile(r"^(\s*[-*+] \[)([ xX])(\] )(.*)$")
HEAD = re.compile(r"^(#{2,3}) +(.*?)\s*$")


class Conflict(Exception):
    """The task at that position no longer has that text (the note was edited since the page loaded)."""


def _body_start(lines: list[str]) -> int:
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1
    return 0


def tasks(text: str) -> list[dict]:
    """Every task line outside code fences, in document order, with the ## and ### headings it sits under."""
    lines = text.replace("\r\n", "\n").split("\n")
    out, h2, h3, fence = [], "", "", False
    for n in range(_body_start(lines), len(lines)):
        line = lines[n]
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if m := HEAD.match(line):
            if len(m.group(1)) == 2:
                h2, h3 = m.group(2), ""
            else:
                h3 = m.group(2)
            continue
        if m := TASK.match(line):
            out.append({"i": len(out), "line": n, "text": m.group(4).strip(), "done": m.group(2) != " ", "h2": h2, "h3": h3})
    return out


def sections(ts: list[dict]) -> list[dict]:
    out: dict[tuple, dict] = {}
    for t in ts:
        s = out.setdefault((t["h2"], t["h3"]), {"h2": t["h2"], "h3": t["h3"], "done": 0, "total": 0})
        s["total"] += 1
        s["done"] += t["done"]
    return list(out.values())


def terms(meta_terms: list[dict] | None, ts: list[dict], today: dt.date | None = None) -> tuple[list[dict], str | None]:
    """Each term from the frontmatter with its progress and whether it's past / now / ahead; plus the current heading."""
    today = today or dt.date.today()
    out, now = [], None
    for t in meta_terms or []:
        head = str(t.get("heading", ""))
        try:
            start, end = dt.date.fromisoformat(str(t["from"])), dt.date.fromisoformat(str(t["to"]))
        except (KeyError, ValueError):
            continue
        mine = [x for x in ts if x["h3"].startswith(head)] if head else []
        state = "past" if end < today else "now" if start <= today else "ahead"
        if state == "now" and now is None:
            now = head
        out.append({"heading": head, "label": str(t.get("label") or head), "from": str(start), "to": str(end),
                    "state": state, "done": sum(x["done"] for x in mine), "total": len(mine), "focus": str(t.get("focus") or "")})
    return out, now


def toggle(path: Path, index: int, text: str, done: bool) -> None:
    raw = path.read_bytes().decode("utf-8")
    eol = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.replace("\r\n", "\n").split("\n")
    ts = tasks(raw)
    if not (0 <= index < len(ts)) or ts[index]["text"] != text.strip():
        raise Conflict("The roadmap changed since this page loaded.")
    n = ts[index]["line"]
    m = TASK.match(lines[n])
    lines[n] = f"{m.group(1)}{'x' if done else ' '}{m.group(3)}{m.group(4)}"
    path.write_text("\n".join(lines).replace("\n", eol), encoding="utf-8", newline="")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = VAULT / NOTE
    if not p.exists():
        sys.exit(f"No {NOTE} yet.")
    ts = tasks(p.read_text(encoding="utf-8"))
    for s in sections(ts):
        print(f"{s['done']:>3}/{s['total']:<3} {s['h2']}{' / ' + s['h3'] if s['h3'] else ''}")
