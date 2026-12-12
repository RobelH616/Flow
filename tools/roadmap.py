"""Master's roadmap: the checklist in Progress/Roadmap.md, read and ticked from the hub's Roadmap page.

The note stays the source of truth (edit it freely in Obsidian). This module only counts its `- [ ]` tasks per
section, works out which term is "now" from the `terms:` frontmatter, and ticks one task in place. A tick names the
task by position AND text, so an edit made in Obsidian meanwhile is never overwritten by a stale page.

    python tools/roadmap.py            # progress per section and the current term's open tasks
"""
from __future__ import annotations
import os

import datetime as dt
import re
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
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


# ---------------------------------------------------------------- edits by task text (the tutor and the hub's jobs use these)
def _read(path: Path) -> tuple[list[str], str]:
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n").split("\n"), ("\r\n" if "\r\n" in raw else "\n")


def _write(path: Path, lines: list[str], eol: str) -> None:
    path.write_text("\n".join(lines).replace("\n", eol), encoding="utf-8", newline="")


def _plain(s: str) -> str:
    return re.sub(r"[*_`]|\[([^\]]*)\]\([^)]*\)", r"\1", s).strip().lower()


def find(ts: list[dict], text: str) -> dict:
    """The task whose text is `text` (exactly, or the only one containing it, ignoring markdown and case)."""
    exact = [t for t in ts if t["text"] == text.strip() or _plain(t["text"]) == _plain(text)]
    hits = exact or [t for t in ts if _plain(text) in _plain(t["text"])]
    if len(hits) == 1:
        return hits[0]
    raise ValueError(f"No roadmap task matches '{text}'." if not hits else
                     f"'{text}' matches {len(hits)} tasks; be more specific: " + " | ".join(t["text"][:60] for t in hits[:5]))


def _block_end(lines: list[str], n: int) -> int:
    """The line after task n and anything indented under it."""
    indent = len(lines[n]) - len(lines[n].lstrip())
    k = n + 1
    while k < len(lines) and lines[k].strip() and len(lines[k]) - len(lines[k].lstrip()) > indent:
        k += 1
    return k


def _insert_at(lines: list[str], section: str, sub: str) -> int:
    """Where a new task goes: after the last task of `## section` (/ `### sub`), creating the heading(s) if needed."""
    def head_line(level: str, name: str, start: int, stop: int) -> int | None:
        for k in range(start, stop):
            m = HEAD.match(lines[k])
            if m and m.group(1) == level and m.group(2).lower().startswith(name.lower()):
                return k
        return None
    h2 = head_line("##", section, _body_start(lines), len(lines))
    if h2 is None:
        lines += ["", f"## {section}"]
        h2 = len(lines) - 1
    end = next((k for k in range(h2 + 1, len(lines)) if (m := HEAD.match(lines[k])) and m.group(1) == "##"), len(lines))
    start = h2
    if sub:
        h3 = head_line("###", sub, h2 + 1, end)
        if h3 is None:
            lines[end:end] = ["", f"### {sub}"]
            h3, end = end + 1, end + 2
        start = h3
        end = next((k for k in range(h3 + 1, end) if HEAD.match(lines[k])), end)
    last = max((k for k in range(start + 1, end) if TASK.match(lines[k])), default=None)
    return _block_end(lines, last) if last is not None else start + 1


def add(path: Path, text: str, section: str = "", sub: str = "", after: str = "", done: bool = False) -> dict:
    lines, eol = _read(path)
    ts = tasks("\n".join(lines))
    if any(_plain(t["text"]) == _plain(text) for t in ts):
        raise ValueError("That task is already on the roadmap.")
    if after:
        a = find(ts, after)
        at = _block_end(lines, a["line"])
        indent = lines[a["line"]][:len(lines[a["line"]]) - len(lines[a["line"]].lstrip())]
    else:
        if not section:
            raise ValueError("Say where: --section (and --sub), or --after a task.")
        at, indent = _insert_at(lines, section, sub), ""
    lines.insert(at, f"{indent}- [{'x' if done else ' '}] {text.strip()}")
    _write(path, lines, eol)
    return find(tasks("\n".join(lines)), text)


def remove(path: Path, text: str) -> dict:
    lines, eol = _read(path)
    t = find(tasks("\n".join(lines)), text)
    del lines[t["line"]:_block_end(lines, t["line"])]
    _write(path, lines, eol)
    return t


def move(path: Path, text: str, section: str = "", sub: str = "", after: str = "") -> dict:
    lines, _ = _read(path)
    t = find(tasks("\n".join(lines)), text)
    remove(path, t["text"])
    return add(path, t["text"], section, sub, after, t["done"])


def tick(path: Path, text: str, done: bool = True) -> dict:
    lines, _ = _read(path)
    t = find(tasks("\n".join(lines)), text)
    toggle(path, t["i"], t["text"], done)
    return t


def rename(path: Path, text: str, new: str) -> dict:
    lines, eol = _read(path)
    t = find(tasks("\n".join(lines)), text)
    m = TASK.match(lines[t["line"]])
    lines[t["line"]] = f"{m.group(1)}{m.group(2)}{m.group(3)}{new.strip()}"
    _write(path, lines, eol)
    return find(tasks("\n".join(lines)), new)


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = VAULT / NOTE
    if not p.exists():
        sys.exit(f"No {NOTE} yet.")
    ap = argparse.ArgumentParser(description="Show the roadmap, or change it by task text (keeps every other line as it is).")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("add", "move"):
        s = sub.add_parser(name)
        s.add_argument("text")
        s.add_argument("--section", default="", help="the ## heading (start of its name is enough)")
        s.add_argument("--sub", default="", help="the ### heading inside it, e.g. 'Year 1, spring'")
        s.add_argument("--after", default="", help="put it right after this task instead")
    for name in ("remove", "tick", "untick"):
        sub.add_parser(name).add_argument("text")
    r = sub.add_parser("rename")
    r.add_argument("text")
    r.add_argument("new")
    a = ap.parse_args()
    try:
        if a.cmd == "add":
            t = add(p, a.text, a.section, a.sub, a.after)
        elif a.cmd == "move":
            t = move(p, a.text, a.section, a.sub, a.after)
        elif a.cmd == "remove":
            t = remove(p, a.text)
        elif a.cmd in ("tick", "untick"):
            t = tick(p, a.text, a.cmd == "tick")
        elif a.cmd == "rename":
            t = rename(p, a.text, a.new)
        else:
            for s in sections(tasks(p.read_text(encoding="utf-8"))):
                print(f"{s['done']:>3}/{s['total']:<3} {s['h2']}{' / ' + s['h3'] if s['h3'] else ''}")
            sys.exit(0)
    except ValueError as e:
        sys.exit(str(e))
    import journal   # the change goes in the student's record too
    journal.log(VAULT, "roadmap", f"{'Done' if a.cmd == 'tick' else a.cmd.capitalize()}: {re.sub(r'[*_]', '', t['text'])[:140]}", NOTE)
    print(f"{a.cmd}: {t['text']}  ({t['h2']}{' / ' + t['h3'] if t['h3'] else ''})")
