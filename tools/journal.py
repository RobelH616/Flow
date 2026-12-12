"""A record of everything the student does, in Obsidian: a daily journal note and a portfolio built from all of it.

Every action the hub sees (lecture studied, pages read, annotation, problem solved, project milestone, roadmap tick,
paper marked, GitHub push, tutor topic…) is one line in `Journal/YYYY-MM-DD.md` (and `Progress/journal.jsonl`),
linked to the note it's about and tagged with the skills it shows. `Progress/Portfolio.md` is rebuilt from the journal
and the hub's other records (results, skills evidence, coding, projects, books, roadmap): what they've done, grouped by
skill, project, book and month, so a personal statement or CV can be written from evidence, with links to each piece.

    python tools/journal.py log reading "Read Understanding Deep Learning, pages 10-25" --link "Library/UDL.md" --skill dsa
    python tools/journal.py portfolio      # rewrite Progress/Portfolio.md
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
LOG = Path("Progress") / "journal.jsonl"
PORTFOLIO = Path("Progress") / "Portfolio.md"
KIND_NAMES = {"lecture": "Studied", "reading": "Reading", "annotation": "Book note", "coding": "Coding", "project": "Project",
              "roadmap": "Roadmap", "paper": "Paper", "github": "GitHub", "tutor": "Tutor", "book": "Library",
              "timetable": "Timetable", "skill": "Skill", "lesson": "Lesson", "teachback": "Teach-back", "careers": "Careers",
              "cards": "Flashcards", "study": "Study time", "algorithms": "Algorithms"}


def _day_note(vault: Path, day: dt.date) -> Path:
    n = vault / "Journal" / f"{day}.md"
    if not n.exists():
        n.parent.mkdir(exist_ok=True)
        n.write_text(f"---\ntags: [journal]\ndate: {day}\n---\n# {day:%A %d %B %Y}\n\n## Log\n", encoding="utf-8")
    return n


def load(vault: Path = VAULT) -> list[dict]:
    f = vault / LOG
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []


def log(vault: Path, kind: str, text: str, link: str = "", skills=(), key: str = "", when: dt.datetime | None = None) -> dict:
    """One thing the student did. With `key`, today's entry with the same key is replaced instead of added (so
    reading a book all evening is one line that grows: "pages 10-58", not fifty lines)."""
    now = when or dt.datetime.now()
    e = {"at": f"{now:%Y-%m-%d %H:%M}", "kind": kind, "text": text.strip(), "link": link, "skills": list(skills), "key": key}
    rows = load(vault)
    today = f"{now:%Y-%m-%d}"
    if key:
        rows = [r for r in rows if not (r.get("key") == key and r["at"][:10] == today)]
    rows.append(e)
    (vault / LOG).parent.mkdir(parents=True, exist_ok=True)
    (vault / LOG).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    n = _day_note(vault, now.date())
    target = f"[[{Path(link).with_suffix('').as_posix()}|{Path(link).stem}]]" if link.endswith(".md") else ""
    tags = "".join(f" #skill/{s}" for s in skills)
    line = f"- {now:%H:%M} · **{KIND_NAMES.get(kind, kind)}** · {e['text']}{' · ' + target if target else ''}{tags}"
    raw = n.read_text(encoding="utf-8")
    if key and f"<!--{key}-->" in raw:
        raw = re.sub(rf"^.*<!--{re.escape(key)}-->\s*$", line + f" <!--{key}-->", raw, count=1, flags=re.M)
    else:
        raw = raw.rstrip("\n") + "\n" + line + (f" <!--{key}-->" if key else "") + "\n"
    n.write_text(raw, encoding="utf-8")
    return e


def backfill(vault: Path = VAULT) -> int:
    """Once: put what the vault already records (before the journal existed) into the journal, with the original
    dates: tutor chats, marked answers, skills evidence, solved problems, projects started."""
    import collections
    have = {(r["kind"], r["text"]) for r in load(vault)}
    todo = []
    for f in sorted((vault / "Chats").glob("*.md")):
        m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d)(\d\d) (.*)", f.stem)
        if m:
            todo.append((dt.datetime.fromisoformat(f"{m[1]} {m[2]}:{m[3]}"), "tutor", f"Talked with the tutor about: {m[4][:90]}", f.relative_to(vault).as_posix(), ()))
    by = collections.defaultdict(list)
    for r in _jsonl(vault, "Progress/results.jsonl"):
        by[(r["date"][:10], r.get("paper") or r.get("source", ""))].append(r)
    for (day, paper), rs in by.items():
        todo.append((dt.datetime.fromisoformat(rs[-1]["date"]), "paper", f"Marked {Path(paper).stem or paper}: {sum(r['marks'] for r in rs):g}/"
                     f"{sum(r['of'] for r in rs):g} over {len(rs)} part{'s' if len(rs) != 1 else ''} ({rs[-1].get('module', '')})",
                     paper if paper.endswith(".md") else "", ()))
    sk = json.loads((vault / "Progress" / "skills.json").read_text(encoding="utf-8")) if (vault / "Progress" / "skills.json").exists() else {}
    for e in sk.get("evidence", []):
        todo.append((dt.datetime.fromisoformat(e["date"] + " 12:00"), "skill", e["what"], "", (e["skill"],)))
    coding = json.loads((vault / "Progress" / "coding.json").read_text(encoding="utf-8")) if (vault / "Progress" / "coding.json").exists() else {}
    for site, done in (coding.get("solved") or {}).items():
        for pid, v in done.items():
            if v.get("at"):
                todo.append((dt.datetime.fromtimestamp(v["at"]), "coding", f"Solved {v.get('title') or pid} ({site})", "", ("dsa",)))
    for rd in (vault / "Projects").glob("*/README.md"):
        m = re.search(r"^created: (\d{4}-\d\d-\d\d)", rd.read_text(encoding="utf-8"), re.M)
        t = re.search(r'^title:\s*"?(.*?)"?\s*$', rd.read_text(encoding="utf-8"), re.M)
        if m:
            todo.append((dt.datetime.fromisoformat(m[1] + " 12:00"), "project", f"Started the project {t[1] if t else rd.parent.name}",
                         rd.relative_to(vault).as_posix(), ()))
    lj = vault / "Library" / "library.json"
    for b in json.loads(lj.read_text(encoding="utf-8")) if lj.exists() else []:
        if b.get("added"):
            todo.append((dt.datetime.fromisoformat(str(b["added"]) + " 12:00"), "book", f"Added {b['title']} to the Library", "", ()))
    n = 0
    for when, kind, text, link, skills in sorted(todo):
        if (kind, text.strip()) not in have:
            log(vault, kind, text, link, skills, when=when)
            n += 1
    return n


def _jsonl(vault: Path, rel: str) -> list[dict]:
    f = vault / rel
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []


def portfolio_text(vault: Path = VAULT) -> str:
    sys.path.insert(0, str(Path(__file__).parent))
    import skills as skill_map
    rows = load(vault)
    res = _jsonl(vault, "Progress/results.jsonl")
    sk = skill_map.summary(vault)
    coding = json.loads((vault / "Progress" / "coding.json").read_text(encoding="utf-8")) if (vault / "Progress" / "coding.json").exists() else {}
    solved = {s: len(v) for s, v in (coding.get("solved") or {}).items() if v}
    lines = ["---", "tags: [progress, portfolio]", f"updated: {dt.date.today()}", "---", "# Portfolio", "",
             "_Rebuilt by the hub from your journal (`Journal/`) and its other records. Everything here links to the note "
             "it came from: use it for your personal statement, CV and interviews._", ""]
    days = sorted({r["at"][:10] for r in rows})
    marks = sum(r["marks"] for r in res), sum(r["of"] for r in res)
    lines += ["## At a glance", "",
              f"- **Active days recorded:** {len(days)}" + (f" (since {days[0]})" if days else ""),
              f"- **Lectures studied:** {sum(r['kind'] == 'lecture' for r in rows)}",
              f"- **Exam-style questions marked:** {len(res)}" + (f", {round(100 * marks[0] / marks[1])}% of marks" if marks[1] else ""),
              f"- **Problems solved:** {sum(solved.values())}" + (" (" + ", ".join(f"{k} {v}" for k, v in sorted(solved.items())) + ")" if solved else ""),
              f"- **Roadmap tasks done:** {sum(r['kind'] == 'roadmap' and r['text'].startswith('Done') for r in rows)}", ""]
    # skills: level, the evidence recorded for it, and journal entries that show it
    lines += ["## Skills", ""]
    by_skill = defaultdict(list)
    for r in rows:
        for s in r.get("skills", []):
            by_skill[s].append(r)
    for s in sorted(sk, key=lambda x: (-x["level"], x["name"])):
        ev, js = s["evidence"], by_skill.get(s["id"], [])
        if not (s["level"] or ev or js):
            continue
        lines.append(f"### {s['name']}: level {s['level']} ({s['level_name']})")
        lines += [f"- {e['date']}: {e['what']}" + (f" ({e['source']})" if e.get("source") else "") for e in ev]
        lines += [f"- {r['at'][:10]}: {r['text']}" + (f" ([[{Path(r['link']).with_suffix('').as_posix()}|{Path(r['link']).stem}]])" if r.get("link", "").endswith(".md") else "")
                  for r in js[-6:]]
        lines.append("")
    # projects and books
    projs = sorted((vault / "Projects").glob("*/README.md"))
    if projs:
        lines += ["## Projects", ""]
        for rd in projs:
            raw = rd.read_text(encoding="utf-8")
            title = (re.search(r'^title:\s*"?(.*?)"?\s*$', raw, re.M) or [None, rd.parent.name])[1]
            ms = re.findall(r"^- \[([ xX])\] (.*)$", raw.split("## Milestones", 1)[1] if "## Milestones" in raw else "", re.M)
            done = [m[1] for m in ms if m[0] != " "]
            lines.append(f"- **[[{rd.parent.relative_to(vault).as_posix()}/README|{title}]]**: {len(done)}/{len(ms)} milestones"
                         + (f"; done: {'; '.join(done[:4])}" if done else ""))
        lines.append("")
    books = [r for r in rows if r["kind"] == "reading"]
    if books:
        last = {}
        for r in books:
            last[r.get("link") or r["text"]] = r
        lines += ["## Reading", ""] + [f"- {r['at'][:10]}: {r['text']}" for r in last.values()] + [""]
    # month by month
    if rows:
        lines += ["## Month by month", ""]
        by_month = defaultdict(list)
        for r in rows:
            by_month[r["at"][:7]].append(r)
        for mth in sorted(by_month, reverse=True):
            c = Counter(KIND_NAMES.get(r["kind"], r["kind"]) for r in by_month[mth])
            lines.append(f"### {dt.date.fromisoformat(mth + '-01'):%B %Y}")
            lines.append(", ".join(f"{k} ×{v}" for k, v in c.most_common()))
            keep = [r for r in by_month[mth] if r["kind"] in ("project", "coding", "roadmap", "paper", "github", "book")][-8:]
            lines += [f"- {r['at'][:10]}: {r['text']}" for r in keep]
            lines.append("")
    return "\n".join(lines) + "\n"


def write_portfolio(vault: Path = VAULT) -> str:
    text = portfolio_text(vault)
    (vault / PORTFOLIO).parent.mkdir(parents=True, exist_ok=True)
    (vault / PORTFOLIO).write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("log", help="record something the student did")
    a.add_argument("kind", choices=sorted(KIND_NAMES))
    a.add_argument("text")
    a.add_argument("--link", default="")
    a.add_argument("--skill", action="append", default=[])
    sub.add_parser("portfolio", help="rewrite Progress/Portfolio.md")
    x = ap.parse_args()
    if x.cmd == "log":
        print(log(VAULT, x.kind, x.text, x.link, x.skill))
    else:
        print(write_portfolio(VAULT))
