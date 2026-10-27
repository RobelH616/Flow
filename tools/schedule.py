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

import datetime as dt
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(__file__).resolve().parents[1]
TERM_START = dt.date(2026, 9, 21)   # Monday of teaching week 1 (TB1 2026/27)
READING_WEEK = 6
TB1_WEEKS = 12                      # week 12: Software Tools test; then the December exams
ST_README = VAULT / "tools" / ".cache" / "software-tools" / "README.md"


def teaching_week(day: dt.date | None = None) -> int:
    """Teaching week of a date (week 1 = TERM_START's week; 0 or less before term)."""
    return ((day or dt.date.today()) - TERM_START).days // 7 + 1


def week_start(week: int) -> dt.date:
    return TERM_START + dt.timedelta(weeks=week - 1)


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


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent / "hub"))
    print(f"Teaching week {teaching_week()}{' (reading week)' if teaching_week() == READING_WEEK else ''}")
    print("Software Tools weeks:", st_weeks())
    print("Maths A sessions:", [(n, *maths_session(n)) for n in (1, 10, 11, 20)])
