"""Skills beyond the marks: the abilities a strong CS graduate has, tracked by evidence rather than self-rating.

The map follows the four first-year units and what builds on them (the year 2 software team project for a real client,
concurrency, OOP), plus what employers test (data structures and algorithms, debugging, git, code review).
A skill's level is the highest level that recorded evidence shows; Claude records evidence when it marks work
(check-code's "level up" step, the tutor) and only for things the student did themselves.

State: Progress/skills.json. Readable copy for Obsidian: Progress/Skills.md (regenerated on every change).

    python tools/skills.py evidence git "Resolved a merge conflict in a feature branch" --level 2 --source "[[002-x]]"
    python tools/skills.py list
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import sys
import threading
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])

LEVELS = ["Not started", "Guided", "Independent", "Fluent", "Builder"]
LEVEL_HELP = {
    1: "can do it with hints or a worked example to follow",
    2: "solves typical problems unaided",
    3: "fast and clean; can explain trade-offs and review someone else's work",
    4: "has used it in a project they designed and built themselves",
}
# id, name, area, why it matters, where the course covers it
SKILLS = [
    ("c-memory", "C and memory", "Programming", "Pointers, malloc/free and Valgrind-clean code: the base for systems, concurrency and architecture units.", "Imperative and Functional Programming"),
    ("functional", "Functional design", "Programming", "Types, recursion, higher-order functions and folds: transfers to every modern language.", "Imperative and Functional Programming"),
    ("dsa", "Data structures and algorithms", "Foundations", "Choosing the right structure and reasoning about complexity: core of later units and of every technical interview.", "Imperative and Functional Programming"),
    ("debugging", "Systematic debugging", "Engineering", "Reproduce, isolate, read the error, use gdb/Valgrind: the skill that most separates fast engineers from slow ones.", "Software Tools"),
    ("testing", "Testing", "Engineering", "Unit tests, edge cases and property-based tests: expected in the year 2 team project and in any job.", "Software Tools"),
    ("git", "Git and collaboration", "Engineering", "Branches, merges, pull requests and clear commits: daily work in the year 2 team project for a real client.", "Software Tools"),
    ("shell", "Linux and the shell", "Engineering", "Pipelines, regex and scripts: automating your own work.", "Software Tools"),
    ("sql", "Databases and SQL", "Engineering", "Schema design and joins: almost every real application stores data.", "Software Tools"),
    ("web", "Web fundamentals", "Engineering", "HTTP, HTML/CSS and JavaScript: the stack most client projects use.", "Software Tools"),
    ("hardware", "Digital logic and hardware", "Foundations", "Logic, Verilog and data-paths: how the machine really runs your code.", "Computer Architecture"),
    ("proof", "Proof and discrete maths", "Foundations", "Writing rigorous arguments: algorithms, correctness and theory units depend on it.", "Mathematics A"),
    ("code-review", "Reading and reviewing code", "Professional", "Understanding unfamiliar code and giving precise review comments.", ""),
    ("explaining", "Explaining technical ideas", "Professional", "Explaining clearly in writing and out loud: exams, interviews, documentation and teamwork.", ""),
]
_lock = threading.Lock()


def _file(vault: Path) -> Path:
    return vault / "Progress" / "skills.json"


def load(vault: Path = VAULT) -> dict:
    f = _file(vault)
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return {"evidence": data.get("evidence", [])}


def save(vault: Path, data: dict):
    f = _file(vault)
    f.parent.mkdir(exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    write_note(vault, data)


def summary(vault: Path = VAULT) -> list[dict]:
    ev = load(vault)["evidence"]
    out = []
    for sid, name, area, why, unit in SKILLS:
        mine = [e for e in ev if e["skill"] == sid]
        level = max((e.get("level") or 0 for e in mine), default=0)
        out.append({"id": sid, "name": name, "area": area, "why": why, "unit": unit, "level": level,
                    "level_name": LEVELS[level], "next": LEVEL_HELP.get(level + 1, ""),
                    "evidence": sorted(mine, key=lambda e: e["date"], reverse=True)[:5], "count": len(mine)})
    return out


def add_evidence(vault: Path, skill: str, what: str, level: int | None = None, source: str = "") -> dict:
    ids = [s[0] for s in SKILLS]
    if skill not in ids:
        raise SystemExit(f"unknown skill '{skill}'; one of: {', '.join(ids)}")
    if level is not None and not 0 <= level <= 4:
        raise SystemExit("level must be 0-4")
    with _lock:
        data = load(vault)
        e = {"date": dt.date.today().isoformat(), "skill": skill, "what": what.strip(), "level": level, "source": source}
        data["evidence"].append(e)
        save(vault, data)
    try:   # the student's record (Journal/ + portfolio) gets it too
        sys.path.insert(0, str(Path(__file__).parent))
        import journal
        journal.log(vault, "skill", f"{dict((s[0], s[1]) for s in SKILLS)[skill]}: {e['what']}" + (f" (level {level})" if level is not None else ""),
                    source.strip("[]") + ".md" if source.startswith("[[") else "", (skill,))
    except Exception:
        pass
    return e


def write_note(vault: Path, data: dict | None = None):
    rows = summary(vault)
    lines = ["---", "tags: [progress, skills]", f"updated: {dt.date.today().isoformat()}", "---",
             "# Skills", "",
             "Skills beyond the marks, levelled by evidence of what you've actually done (written by `tools/skills.py`; "
             "edit `Progress/skills.json`, not this note).", "",
             "Levels: " + " · ".join(f"{i} {n}" for i, n in enumerate(LEVELS)), ""]
    for area in dict.fromkeys(r["area"] for r in rows):
        lines += [f"## {area}", ""]
        for r in (r for r in rows if r["area"] == area):
            lines.append(f"- **{r['name']}** (`{r['id']}`): level {r['level']}, {r['level_name']}. {r['why']}")
            lines += [f"  - {e['date']}: {e['what']}{' (level ' + str(e['level']) + ')' if e.get('level') else ''}"
                      f"{' ' + e['source'] if e.get('source') else ''}" for e in r["evidence"]]
        lines.append("")
    (vault / "Progress" / "Skills.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("evidence", help="record something the student did that shows a skill")
    a.add_argument("skill")
    a.add_argument("what")
    a.add_argument("--level", type=int, help="the level this shows (1-4), per LEVEL_HELP")
    a.add_argument("--source", default="")
    sub.add_parser("list")
    sub.add_parser("note", help="rewrite Progress/Skills.md")
    args = ap.parse_args()
    if args.cmd == "evidence":
        e = add_evidence(VAULT, args.skill, args.what, args.level, args.source)
        print(f"recorded for {e['skill']}: {e['what']}")
    elif args.cmd == "note":
        write_note(VAULT)
    else:
        for r in summary(VAULT):
            print(f"{r['id']:12} {r['level']} {r['level_name']:12} {r['count']} evidence  {r['name']}")


if __name__ == "__main__":
    main()
