"""The student's week, in Obsidian (Progress/Timetable.md), and their deadlines: changed from the hub or by the tutor.

The note has two tables, read and written by this module (edit them freely in Obsidian too):
    ## Uni timetable      | Day | Time | What | Where | Source |   (only times the units publish, or the student gives)
    ## My study blocks    | Day | Time | What |
    ## Changes            - 2026-10-27: what changed and why (a log, newest last)
Deadlines live in each module's `_Overview.md` frontmatter (`deadlines:`), and must be real dates the student or a
unit site gave: never invent one.

    python tools/timetable.py                                    # print the week
    python tools/timetable.py add --day Mon --time 14:00-16:00 --what "IFP: C exercises" [--uni --where MVB --source "..."]
    python tools/timetable.py remove --day Mon --time 14:00-16:00
    python tools/timetable.py note "Skipping Friday's block: lab moved"
    python tools/timetable.py deadline add --module "Software Tools" --name "TB1 test" --date 2026-12-10 --weight 50%
    python tools/timetable.py deadline remove --module "Software Tools" --name "TB1 test"
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
NOTE = Path("Progress") / "Timetable.md"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
UNI_HEAD = "| Day | Time | What | Where | Source |\n|---|---|---|---|---|"
MINE_HEAD = "| Day | Time | What |\n|---|---|---|"
# what the unit sites publish (2026/27 TB1); IFP and Computer Architecture times aren't on their public pages
SEED = [
    ("Mon", "11:00-12:00", "Maths A lecture", "CHEM LT1", "cs-uob.github.io/COMS10014/schedule.html"),
    ("Tue", "11:00-12:00", "Software Tools lecture", "G.40 Auditorium, Victoria Rooms", "Software Tools unit repo README (TB1)"),
    ("Tue", "13:00-15:00", "Maths A problem class", "Queens F.101 (Bill Brown Suite)", "cs-uob.github.io/COMS10014/schedule.html"),
    ("Wed", "11:00-12:00", "Maths A lecture", "CHEM LT1", "cs-uob.github.io/COMS10014/schedule.html"),
    ("Thu", "13:00-15:00", "Maths A problem class", "Queens F.101 (Bill Brown Suite)", "cs-uob.github.io/COMS10014/schedule.html"),
    ("Fri", "11:00-13:00", "Software Tools lab (COMS10012)", "MVB 2.11", "Software Tools unit repo README (TB1)"),
]


def day_of(s: str) -> str:
    d = s.strip()[:3].title()
    if d not in DAYS:
        raise ValueError(f"Day must be one of {', '.join(DAYS)}")
    return d


def time_of(s: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):?(\d\d)?\s*-\s*(\d{1,2}):?(\d\d)?", s.strip())
    if not m:
        raise ValueError("Time must look like 14:00-16:00")
    return f"{int(m[1]):02d}:{m[2] or '00'}-{int(m[3]):02d}:{m[4] or '00'}"


def _note(vault: Path) -> Path:
    n = vault / NOTE
    if not n.exists():
        n.parent.mkdir(parents=True, exist_ok=True)
        rows = "\n".join(f"| {d} | {t} | {w} | {p} | {s} |" for d, t, w, p, s in SEED)
        n.write_text("---\ntags: [progress, timetable]\n---\n# Timetable\n\n_Your week. Change it here, on the hub's Schedule page, "
                     "or just tell the tutor (\"move my Monday study block to 4pm\"). Computer Architecture and IFP times aren't on "
                     "their public unit pages: add them from your university timetable._\n\n"
                     f"## Uni timetable\n\n{UNI_HEAD}\n{rows}\n\n## My study blocks\n\n{MINE_HEAD}\n\n## Changes\n", encoding="utf-8")
    return n


def _rows(raw: str, section: str) -> list[list[str]]:
    body = raw.replace("\r\n", "\n").split(f"\n## {section}\n", 1)
    if len(body) < 2:
        return []
    out = []
    for line in body[1].split("\n## ", 1)[0].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells and cells[0] in DAYS:
            out.append(cells)
    return out


def week(vault: Path = VAULT) -> dict:
    raw = _note(vault).read_text(encoding="utf-8")
    uni = [{"day": r[0], "time": r[1], "what": r[2], "where": r[3] if len(r) > 3 else "", "source": r[4] if len(r) > 4 else "", "uni": True}
           for r in _rows(raw, "Uni timetable")]
    mine = [{"day": r[0], "time": r[1], "what": r[2], "uni": False} for r in _rows(raw, "My study blocks")]
    changes = raw.replace("\r\n", "\n").split("\n## Changes\n", 1)
    log = [x[2:] for x in changes[1].splitlines() if x.startswith("- ")] if len(changes) > 1 else []
    blocks = sorted(uni + mine, key=lambda b: (DAYS.index(b["day"]), b["time"]))
    return {"note": NOTE.as_posix(), "blocks": blocks, "changes": log[-8:]}


def _write_section(vault: Path, section: str, head: str, rows: list[list[str]]) -> None:
    n = _note(vault)
    raw = n.read_text(encoding="utf-8").replace("\r\n", "\n")
    rows = sorted(rows, key=lambda r: (DAYS.index(r[0]), r[1]))
    table = head + ("\n" + "\n".join("| " + " | ".join(r) + " |" for r in rows) if rows else "")
    pre, rest = raw.split(f"\n## {section}\n", 1)
    after = rest.split("\n## ", 1)
    n.write_text(pre + f"\n## {section}\n\n{table}\n" + ("\n## " + after[1] if len(after) > 1 else ""), encoding="utf-8")


def change_log(vault: Path, text: str) -> None:
    n = _note(vault)
    n.write_text(n.read_text(encoding="utf-8").rstrip("\n") + f"\n- {dt.date.today()}: {' '.join(text.split())}\n", encoding="utf-8")


def add(vault: Path, day: str, time: str, what: str, uni: bool = False, where: str = "", source: str = "") -> dict:
    day, time = day_of(day), time_of(time)
    section, head = ("Uni timetable", UNI_HEAD) if uni else ("My study blocks", MINE_HEAD)
    rows = [r for r in _rows(_note(vault).read_text(encoding="utf-8"), section) if not (r[0] == day and r[1] == time)]
    rows.append([day, time, what.strip()] + ([where.strip(), source.strip() or "told the tutor"] if uni else []))
    _write_section(vault, section, head, rows)
    change_log(vault, f"{'uni' if uni else 'study'} block {day} {time}: {what.strip()}")
    return week(vault)


def remove(vault: Path, day: str, time: str) -> dict:
    day, time = day_of(day), time_of(time)
    raw = _note(vault).read_text(encoding="utf-8")
    hit = False
    for section, head in (("Uni timetable", UNI_HEAD), ("My study blocks", MINE_HEAD)):
        rows = _rows(raw, section)
        keep = [r for r in rows if not (r[0] == day and r[1] == time)]
        if len(keep) != len(rows):
            _write_section(vault, section, head, keep)
            hit = True
    if not hit:
        raise ValueError(f"Nothing on {day} at {time}.")
    change_log(vault, f"removed {day} {time}")
    return week(vault)


# ---------------------------------------------------------------- deadlines (module _Overview.md frontmatter)
def _overview(vault: Path, module: str) -> Path:
    p = vault / "Modules" / module / "_Overview.md"
    if not p.exists():
        raise ValueError(f"No module called '{module}'.")
    return p


def add_deadline(vault: Path, module: str, name: str, date: str, weight: str = "") -> None:
    dt.date.fromisoformat(date)   # a real date, YYYY-MM-DD
    p = _overview(vault, module)
    raw = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    fm_end = raw.index("\n---", 4)
    fm, rest = raw[:fm_end], raw[fm_end:]
    entry = f'  - {{name: "{name}", date: {date}, weight: "{weight}"}}'
    fm = "\n".join(x for x in fm.split("\n") if not re.match(rf'\s+- \{{name: "{re.escape(name)}"', x))
    fm = re.sub(r"^deadlines:\s*(\[\])?\s*$", "deadlines:", fm, flags=re.M) if "\ndeadlines:" in fm else fm + "\ndeadlines:"
    lines = fm.split("\n")
    k = next(i for i, x in enumerate(lines) if x.startswith("deadlines:"))
    j = k + 1
    while j < len(lines) and lines[j].startswith("  "):
        j += 1
    lines.insert(j, entry)
    p.write_text("\n".join(lines) + rest, encoding="utf-8")


def remove_deadline(vault: Path, module: str, name: str) -> None:
    p = _overview(vault, module)
    raw = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    new = "\n".join(x for x in raw.split("\n") if not re.match(rf'\s+- \{{name: "?{re.escape(name)}"?[,}}]', x))
    if new == raw:
        raise ValueError(f"No deadline called '{name}' in {module}.")
    p.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    a = sub.add_parser("add")
    a.add_argument("--day", required=True)
    a.add_argument("--time", required=True)
    a.add_argument("--what", required=True)
    a.add_argument("--uni", action="store_true", help="a timetabled class rather than a study block")
    a.add_argument("--where", default="")
    a.add_argument("--source", default="")
    r = sub.add_parser("remove")
    r.add_argument("--day", required=True)
    r.add_argument("--time", required=True)
    sub.add_parser("note").add_argument("text")
    d = sub.add_parser("deadline")
    d.add_argument("action", choices=["add", "remove"])
    d.add_argument("--module", required=True)
    d.add_argument("--name", required=True)
    d.add_argument("--date", default="")
    d.add_argument("--weight", default="")
    x = ap.parse_args()
    import journal
    try:
        if x.cmd == "add":
            add(VAULT, x.day, x.time, x.what, x.uni, x.where, x.source)
            journal.log(VAULT, "timetable", f"Timetable: {x.day} {x.time} {x.what}", NOTE.as_posix())
        elif x.cmd == "remove":
            remove(VAULT, x.day, x.time)
            journal.log(VAULT, "timetable", f"Timetable: removed {x.day} {x.time}", NOTE.as_posix())
        elif x.cmd == "note":
            change_log(VAULT, x.text)
        elif x.cmd == "deadline":
            if x.action == "add":
                add_deadline(VAULT, x.module, x.name, x.date, x.weight)
            else:
                remove_deadline(VAULT, x.module, x.name)
            journal.log(VAULT, "timetable", f"Deadline {x.action}: {x.module} {x.name} {x.date}", f"Modules/{x.module}/_Overview.md")
    except ValueError as e:
        sys.exit(str(e))
    for b in week(VAULT)["blocks"]:
        print(f"{b['day']} {b['time']}  {b['what']}{' @ ' + b['where'] if b.get('where') else ''}{'' if b['uni'] else '  (study)'}")
