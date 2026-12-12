"""Put every lecture note in the order it was released.

Writes `week:` (teaching week), `released:` (date, when the unit site gives one) and `order:` (a sort key) into
each lecture note's frontmatter. The Study Hub lists lectures by `order` and links each note to the next one.

Where the week comes from, per module (no guessing: if nothing below matches, the note is left without a week):
- Computer Architecture: the week in the source names (lec-05-* → week 5); chapter notes (Ch0) go first.
- Software Tools: the TB1/TB2 schedule tables in the unit repo README (tools/schedule.py; W06 is week 7, W11+ is TB2).
- Mathematics A: <NN> is the session (two a week, Mon/Wed, skipping reading week; tools/schedule.py).
- Units added with tools/new_module.py: their `week_pattern` (tools/config/modules.json) on the name, then the source.
- Imperative and Functional Programming: the unit's own schedule (uob-coms10016.github.io imperative.js and
  functional.js), matched by the lecture's PDF (COMS10016_NN) or the code files its notes were made from.

    python tools/lecture_order.py            # update all modules
"""
from __future__ import annotations
import os

import datetime as dt
import re
import sys
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).parent))
import schedule as term  # noqa: E402  (term calendar + the Software Tools / Maths A unit schedules)
import modules  # noqa: E402  (units added with tools/new_module.py)
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
IFP_SITE = "https://uob-coms10016.github.io/2026/"
CACHE = VAULT / "tools" / ".cache" / "coms10016"


def fetch(name: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / name
    try:
        req = urllib.request.Request(IFP_SITE + name, headers={"User-Agent": "Mozilla/5.0 (study-hub)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            f.write_bytes(r.read())
    except Exception:
        pass  # offline: use the last copy
    return f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""


def schedule(js: str) -> list[dict]:
    """Rows of the unit site's `activities` table: week, date (if any), title, and every URL in the row.
    Weeks come from the `//WEEK NN` comments when present, otherwise from the fixed `activityNum` rows per week."""
    if not js:
        return []
    per_week = int(re.search(r"activityNum\s*=\s*(\d+)", js).group(1))
    body = re.split(r"(?:var|const)\s+activities\s*=\s*\[", js, 1)[1]
    body = body[:body.index("\n];")]
    rows, week, i = [], None, 0
    for line in body.splitlines():
        s = line.strip()
        m = re.match(r"//\s*WEEK\s*(\d+)", s)
        if m:
            week = int(m.group(1))
            continue
        if not s.startswith("["):
            continue  # commented-out rows and blank lines don't take a slot
        cells = re.findall(r'"([^"]*)"', s)
        wk = week if week is not None else i // per_week + 1
        i += 1
        if len(cells) < 4:
            continue
        d = re.search(r"(\d\d)/(\d\d)/(\d\d)", cells[1])
        rows.append({"week": wk, "date": f"20{d.group(3)}-{d.group(2)}-{d.group(1)}" if d else "",
                     "title": re.sub(r"<[^>]+>|&amp;", " ", cells[2]).strip(),
                     "files": [u.rsplit("/", 1)[-1] for u in cells if u.startswith(("http", "./"))],
                     "urls": [u for u in cells if u.startswith("http")]})
    return rows


def site_current_week(js: str) -> int | None:
    """The lecturer's `currentWeek` on the COMS10016 unit site: content is released up to this week."""
    m = re.search(r"currentWeek\s*=\s*(\d+)", js or "")
    return int(m.group(1)) if m else None


def frontmatter(text: str) -> tuple[str, str]:
    if text.startswith("---\n"):
        end = text.index("\n---", 4)
        return text[4:end], text[end:]
    return "", "\n---\n" + text


def set_fields(path: Path, fields: dict):
    text = path.read_text(encoding="utf-8")
    fm, rest = frontmatter(text)
    for k, v in fields.items():
        line = f"{k}: {v}"
        fm = re.sub(rf"^{k}:.*$", line, fm, flags=re.M) if re.search(rf"^{k}:", fm, re.M) else fm.rstrip("\n") + "\n" + line
    new = "---\n" + fm.strip("\n") + rest
    if new != text:
        path.write_text(new, encoding="utf-8")


def week_simple(module: str, name: str, source: str) -> int | None:
    if module == "Computer Architecture":
        if name.startswith("Ch"):
            return 0
        m = re.match(r"L(\d+)", name) or re.search(r"lec-(\d\d)", source) or re.search(r"week (\d+)", source)
        return int(m.group(1)) if m else None
    return None


def week_st(name: str) -> tuple[int | None, str]:
    """Software Tools: W<NN> is the repo's lecture folder; its week (and term) come from the README's schedule tables,
    which skip reading week (W06 Testing is week 7) and put W11 onwards in TB2."""
    m = re.match(r"W(\d+)", name)
    term_week = term.st_weeks().get(int(m.group(1))) if m else None
    return (term_week[1], term_week[0]) if term_week else (None, "")


def week_maths(name: str) -> tuple[int | None, str]:
    """Mathematics A: <NN>-topic is the session; two sessions a week (Mon/Wed), skipping reading week."""
    m = re.match(r"(\d+)-", name)
    if not m:
        return None, ""
    week, day = term.maths_session(int(m.group(1)))
    return week, str(day)


def week_ifp(name: str, source: str, rows: list[dict]) -> tuple[int | None, str]:
    """Match a COMS10016 note to its schedule row: the C lecture PDF number, else the code files named in its source."""
    m = re.match(r"C(\d+)", name)
    if m:
        n = int(m.group(1))
        for r in rows:
            if any(re.fullmatch(rf"COMS10016_0?{n}(_\w+)?\.pdf", f) for f in r["files"]):
                return r["week"], r["date"]
        return None, ""
    # the first code file a note was made from is its main one (e.g. ADTsBP.hs → the "ADTs" lecture's ADTsBPpt1.hs)
    main = re.search(r"([A-Za-z0-9_]+)\.hs", source)
    if main:
        stem = main.group(1).lower()
        for r in rows:
            if any(f.lower().endswith(".hs") and (f.lower()[:-3].startswith(stem) or stem.startswith(f.lower()[:-3]))
                   for f in r["files"]):
                return r["week"], r["date"]
    # otherwise match the topic against the lecture titles ("Recursion" → "Pattern Matching and Recursion")
    topic = {w[:7] for w in re.findall(r"[a-z]{4,}", re.sub(r"^F\d+\s*", "", name).lower())}
    best = max(rows, key=lambda r: len(topic & {w[:7] for w in re.findall(r"[a-z]{4,}", r["title"].lower())}), default=None)
    if best and topic & {w[:7] for w in re.findall(r"[a-z]{4,}", best["title"].lower())}:
        return best["week"], best["date"]
    return None, ""


def main():
    imp = schedule(fetch("imperative.js"))
    fun = schedule(fetch("functional.js"))
    registered = modules.load(VAULT)
    # The imperative timetable sometimes repeats a slot by mistake (2026: C19 "Input & Output" dated Fri 06/11, the
    # same slot as C17 Sorting, though it comes after C18 on Mon 09/11). Lecture numbers are the teaching order, so a
    # C lecture is never dated before a lower-numbered one: it takes the latest earlier date instead.
    c_dates: dict[int, str] = {}
    ifp = VAULT / "Modules" / "Imperative and Functional Programming" / "Lectures"
    for p in sorted(ifp.glob("C*.md")):
        n = re.match(r"C(\d+)", p.stem)
        if n:
            fm, _ = frontmatter(p.read_text(encoding="utf-8"))
            src = (re.search(r"^source:\s*(.*)$", fm, re.M) or [None, ""])[1]
            c_dates[int(n.group(1))] = week_ifp(p.stem, src, imp)[1] or ""
    latest = ""
    for n in sorted(c_dates):
        if c_dates[n] and c_dates[n] < latest:
            print(f"  C{n:02d}: unit site date {c_dates[n]} is before an earlier lecture's ({latest}); using {latest}")
            c_dates[n] = latest
        latest = max(latest, c_dates[n])
    for ov in sorted(VAULT.glob("Modules/*/_Overview.md")):
        module = ov.parent.name
        notes = sorted((ov.parent / "Lectures").glob("*.md"))
        for p in notes:
            fm, _ = frontmatter(p.read_text(encoding="utf-8"))
            src = (re.search(r"^source:\s*(.*)$", fm, re.M) or [None, ""])[1]
            date, term = "", "TB1"
            if module == "Imperative and Functional Programming":
                week, date = week_ifp(p.stem, src, imp if p.stem.startswith("C") else fun)
                cn = re.match(r"C(\d+)", p.stem)
                if cn and date and c_dates.get(int(cn.group(1))):
                    date = c_dates[int(cn.group(1))]
            elif module == "Software Tools":
                week, term = week_st(p.stem)
            elif module == "Mathematics A":
                week, date = week_maths(p.stem)
            elif module in registered:   # added with new_module.py: its week pattern; TB2 units sort after TB1
                week = modules.week_of(registered[module], p.stem, src)
                term = "TB2" if registered[module].get("tb") == 2 else "TB1"
            else:
                week = week_simple(module, p.stem, src)
            if week is None:
                print(f"  ? {module} / {p.stem}: no week found, left unordered")
                continue
            # within a week: dated lectures by date, then C before F (imperative runs Mon/Fri, functional Tue/Thu), then
            # name; next term's lectures (TB2) after all of this term's
            order = f"{'T2-' if term == 'TB2' else ''}{week:02d}-{date or '9999'}-{p.stem}"
            fields = {"week": week, "term": term, "order": f'"{order}"'}
            if date and date < "2026-09":   # later weeks still carry last year's dates on the unit site: not real
                date = ""
            if date:
                fields["released"] = date
            set_fields(p, fields)
            print(f"  {module} / {p.stem}: week {week}{' · ' + date if date else ''}")


if __name__ == "__main__":
    main()
