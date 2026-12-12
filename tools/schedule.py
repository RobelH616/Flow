"""The teaching calendar: which week it is, and which lecture each module has reached, from the units' own schedules.

Sources (no guessing: a lecture with no source for its timing is shown without a date):
- Term: teaching week 1 starts Mon 21 Sep 2026; week 6 is reading week (all four units skip it: the Software Tools
  repo's schedule says "6 | Reading Week", Mathematics A's says "two each in weeks 1-5 and two each in weeks 7-11").
- Computer Architecture: the lecture's week (lec-07 → week 7), from tools/lecture_order.py.
- Imperative and Functional Programming: the unit site's dates (`released:`), else its week.
- Software Tools: the TB1/TB2 tables in the unit repo's README (cached in tools/.cache/software-tools); W06 Testing
  is week 7, and W11 onwards is TB2 (next term, dates not known yet).
- Mathematics A: cs-uob.github.io/COMS10014 materials + schedule pages: session n is the Monday (odd) or Wednesday
  (even) lecture, sessions 1-10 in weeks 1-5 and 11-20 in weeks 7-11.

    python tools/schedule.py          # where each module is up to this week
"""
from __future__ import annotations
import os

import datetime as dt
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
TERM_START = dt.date(2026, 9, 21)   # Monday of teaching week 1 (TB1 2026/27)
READING_WEEK = 6
TB1_WEEKS = 12                      # week 12: Software Tools test; then the December exams
# Until then the unit sites still carry LAST year's TB2 material (which may differ this year), so the sync skips
# TB2 material. Not an official date: just a point in the Christmas break by which this year's should be up.
TB2_MATERIAL_FROM = dt.date(2027, 1, 1)


def tb2_material_ok(day: dt.date | None = None) -> bool:
    return (day or dt.date.today()) >= TB2_MATERIAL_FROM


ST_README = VAULT / "tools" / ".cache" / "software-tools" / "README.md"


def teaching_week(day: dt.date | None = None) -> int:
    """Teaching week of a date (week 1 = TERM_START's week; 0 or less before term)."""
    return ((day or dt.date.today()) - TERM_START).days // 7 + 1


def week_start(week: int) -> dt.date:
    return TERM_START + dt.timedelta(weeks=week - 1)


RELEASE_LEAD = dt.timedelta(days=2)   # a week's material comes in on the Saturday before, to prepare over the weekend


def released_week(day: dt.date | None = None) -> int:
    """The latest teaching week whose material is in (this week, or next week from its Saturday)."""
    return teaching_week((day or dt.date.today()) + RELEASE_LEAD)


def week_reached(week: int | None, day: dt.date | None = None) -> bool:
    """Has teaching week `week` been reached? Material from later weeks is held back (the unit sites publish the whole
    term in advance). Unknown week = reached, so nothing is hidden by mistake."""
    return week is None or week <= released_week(day)


# the day a module's lectures are given, where the unit says (for lectures with no date of their own):
# Software Tools repo README (TB1): "All lectures are delivered on Tuesdays at 11:00"
LECTURE_WEEKDAY = {"Software Tools": 1}


def lecture_day(module: str, lec: dict) -> tuple[str, bool]:
    """(date, exact): the lecture's own date if the unit site gives one, else the unit's lecture day in its week,
    else the Monday of its week with exact=False (shown as "this week", never as a made-up day)."""
    if lec.get("released"):
        return str(lec["released"])[:10], True
    if lec.get("week") is None or lec.get("term") == "TB2":
        return "", False
    start = week_start(int(lec["week"]))
    if module in LECTURE_WEEKDAY:
        return str(start + dt.timedelta(days=LECTURE_WEEKDAY[module])), True
    return str(start), False


def st_weeks(readme: Path = ST_README) -> dict[int, tuple[str, int]]:
    """Software Tools: lecture folder number → (term, teaching week), from the repo's TB1 and TB2 schedule tables."""
    if not readme.exists():
        return {}
    out, term = {}, ""
    for line in readme.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"##\s*(TB\d)\s+Schedule", line)
        if m:
            term = m.group(1)
            continue
        m = re.match(r"\|\s*(\d+)\s*\|\s*\[[^\]]*\]\(\./(\d+)-", line)
        if m and term:
            out[int(m.group(2))] = (term, int(m.group(1)))
    return out


def maths_session(n: int) -> tuple[int, dt.date]:
    """Mathematics A session n → (teaching week, lecture date): Mon/Wed lectures, two a week, skipping reading week."""
    week = (n + 1) // 2 + (1 if n > 10 else 0)
    return week, week_start(week) + dt.timedelta(days=0 if n % 2 else 2)


def status(lectures: list[dict], today: dt.date | None = None) -> dict:
    """Where a module should be up to. Each lecture: {name, week, released, term}. Returns the index of the last
    lecture already given (should be up to), the next one, and today's teaching week."""
    today = today or dt.date.today()
    wk = teaching_week(today)

    def given(l: dict) -> bool | None:
        if l.get("term") == "TB2":
            return False
        if l.get("released"):
            return dt.date.fromisoformat(str(l["released"])[:10]) <= today
        if l.get("week") is not None:   # undated: due once its teaching week has started
            return int(l["week"]) <= wk
        return None
    flags = [given(l) for l in lectures]
    last = max((i for i, f in enumerate(flags) if f), default=-1)
    nxt = next((i for i in range(last + 1, len(lectures)) if flags[i] is False), None)
    return {"week": wk, "reading_week": wk == READING_WEEK, "upto": last, "next": nxt}


def find_lecture(vault: Path, text: str) -> Path:
    """A lecture note by its path, or by (part of) its name across all modules, if exactly one matches."""
    p = vault / text
    if p.suffix == ".md" and p.parent.name == "Lectures" and p.exists():
        return p
    hits = [n for n in vault.glob("Modules/*/Lectures/*.md") if text.lower() in n.stem.lower()]
    if len(hits) != 1:
        raise ValueError(f"No lecture matches '{text}'." if not hits else
                         f"'{text}' matches {len(hits)} lectures: " + " | ".join(h.stem for h in hits[:6]))
    return hits[0]


def set_studied(vault: Path, note: Path, done: bool = True) -> str:
    """Tick (or untick) a lecture as studied: `studied: <date>` in its Obsidian note's frontmatter."""
    raw = note.read_text(encoding="utf-8")
    fm = re.match(r"---\r?\n(.*?)\r?\n---", raw, re.S)
    if not fm:
        raise ValueError("That lecture note has no frontmatter.")
    lines = [x for x in fm.group(1).splitlines() if not x.startswith("studied:")]
    if done:
        lines.append(f"studied: {dt.date.today()}")
    note.write_text(raw[:fm.start(1)] + "\n".join(lines) + raw[fm.end(1):], encoding="utf-8")
    return str(dt.date.today()) if done else ""


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("studied", help="tick a lecture as studied (by name or path), or --undo")
    s.add_argument("lecture", nargs="+")
    s.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    if a.cmd == "studied":
        sys.path.insert(0, str(Path(__file__).parent))
        import journal
        for name in a.lecture:
            try:
                n = find_lecture(VAULT, name)
            except ValueError as e:
                print(e)
                continue
            set_studied(VAULT, n, not a.undo)
            if not a.undo:
                journal.log(VAULT, "lecture", f"Studied {n.stem} ({n.parent.parent.name})", n.relative_to(VAULT).as_posix())
            print(f"{'unticked' if a.undo else 'studied'}: {n.stem}")
    else:
        print(f"Teaching week {teaching_week()}{' (reading week)' if teaching_week() == READING_WEEK else ''}")
        print("Software Tools weeks:", st_weeks())
        print("Maths A sessions:", [(n, *maths_session(n)) for n in (1, 10, 11, 20)])
