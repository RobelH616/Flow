"""The mistake log: every meaningful mistake as a record, so repeats show up and each one gets retested until fixed.

Records live in Progress/mistakes.json. Each one also keeps the one-line `## Gaps` entry in its concept note (papers
and the tutor read those).

A mistake is "fixed" only when it has been answered correctly on fresh questions on TWO SEPARATE DAYS, the last at
least two days after it was made (or last got wrong): getting it right twice in the sitting where it was explained
shows it was understood, not that it stuck. Until then it is "improving" and comes back for a retest. A fixed mistake
that turns up again is a relapse: the new record says so and the old one is marked.

Each record also carries a diagnosis: `category` (the kind of error), `pattern` (how it went wrong, from
learner/patterns.py: the same pattern in two topics is one weakness), `misconception` (a short reusable slug for the
wrong idea), `root_concept` (the prerequisite it really came from, which the learner model then marks down) and
`working` (a link to the working it was diagnosed from).

    python tools/mistakes.py add --concept "Two's Complement" --question "..." --mine "..." --expected "..." \
        --category method --why "..." --followup "..." --source "[[2026-10-24 Quiz 1]]" \
        [--pattern sign-error] [--misconception carry-out-means-overflow] [--root-concept "Binary Addition"] [--working "![[x.png]]"]
    python tools/mistakes.py result <id> correct|wrong
    python tools/mistakes.py list [--open] [--concept NAME] [--due]
    python tools/mistakes.py patterns          the pattern list, and the misconceptions named so far
    python tools/mistakes.py recheck           re-apply the fixed rule to old records (run once after upgrading)
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import threading
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
from cardgate import similar  # noqa: E402
from learner import patterns  # noqa: E402

FIX_DAYS = 2    # correct retests on this many separate days...
FIX_SPAN = 2    # ...the last at least this many days after the mistake (or the last wrong retest)

CATEGORIES = {
    "concept": "misunderstood the idea",
    "recall": "forgot or misremembered a fact / definition",
    "method": "wrong method or a step missing",
    "calculation": "slip in working / arithmetic",
    "notation": "wrong notation or convention",
    "incomplete": "right idea, but missing points that carry marks",
    "misread": "answered a different question",
    "code-logic": "code: wrong logic",
    "code-edge": "code: missed an edge case",
    "code-memory": "code: memory / pointers",
    "time": "ran out of time",
}
_lock = threading.Lock()


def _file(vault: Path) -> Path:
    return vault / "Progress" / "mistakes.json"


def load(vault: Path = VAULT) -> list[dict]:
    f = _file(vault)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def save(vault: Path, items: list[dict]):
    f = _file(vault)
    f.parent.mkdir(exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def concept_note(vault: Path, concept: str) -> Path | None:
    hits = sorted(vault.glob(f"Modules/*/Concepts/{concept}.md"))
    return hits[0] if hits else None


def gap_line(m: dict) -> str:
    return f"- {m['date']}: {m['summary']}" + (f" ({m['source']})" if m.get("source") else "")


def _add_gap(note: Path, line: str):
    t = note.read_text(encoding="utf-8")
    if line in t:
        return
    if "## Gaps" not in t:
        t = t.replace("## Flashcards", "## Gaps\n-\n\n## Flashcards", 1) if "## Flashcards" in t else t.rstrip() + "\n\n## Gaps\n-\n"
    t = re.sub(r"(## Gaps\n)(-\s*\n)?", lambda m: m.group(1) + line + "\n", t, count=1)
    note.write_text(t, encoding="utf-8")


def _remove_gap(note: Path, line: str):
    t = note.read_text(encoding="utf-8")
    if line + "\n" in t:
        t = t.replace(line + "\n", "", 1)
        if re.search(r"## Gaps\n(?=\n|## |\Z)", t):
            t = re.sub(r"## Gaps\n(?=\n|## |\Z)", "## Gaps\n-\n", t, count=1)
        note.write_text(t, encoding="utf-8")


def streak(m: dict) -> list[dict]:
    """The correct retests since the mistake was made or last got wrong."""
    run = []
    for r in m.get("retests", []):
        run = run + [r] if r.get("correct") else []
    return run


def status_of(m: dict) -> str:
    """open -> improving -> fixed, from the retest history alone (see the module docstring for the rule)."""
    run = streak(m)
    if not run:
        return "open"
    wrong = [r["date"] for r in m.get("retests", []) if not r.get("correct")]
    start = dt.date.fromisoformat(max(wrong) if wrong else m["date"])
    days = sorted({r["date"] for r in run})
    spaced = len(days) >= FIX_DAYS and (dt.date.fromisoformat(days[-1]) - start).days >= FIX_SPAN
    return "fixed" if spaced else "improving"


def retest_due(m: dict, today: dt.date | None = None) -> bool:
    """Is it time to retest this one? Open: yes (once a day). Improving: two days after the last retest."""
    today = today or dt.date.today()
    if m["status"] == "fixed":
        return False
    last = max((r["date"] for r in m.get("retests", [])), default="")
    if m["status"] == "open" or not last:
        return last != today.isoformat()
    return (today - dt.date.fromisoformat(last)).days >= FIX_SPAN


def add(vault: Path, concept: str, question: str, mine: str, expected: str, category: str, why: str = "",
        followup: str = "", source: str = "", module: str = "", confidence: str = "", summary: str = "",
        pattern: str = "", misconception: str = "", root_concept: str = "", working: str = "",
        today: dt.date | None = None) -> dict:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    note = concept_note(vault, concept)
    pattern, misconception = patterns.slug(pattern), patterns.slug(misconception)
    with _lock:
        items = load(vault)
        # the same mistake again: the same named misconception (in ANY topic), or in this topic a similar question,
        # or the same kind of error explained the same way
        prev = [i for i in items if (misconception and i.get("misconception") == misconception) or
                (i["concept"] == concept and
                 (similar(i["question"], question) >= 0.5 or
                  (i["category"] == category and why and similar(i["why"], why) >= 0.4)))]
        relapse = bool(prev) and prev[-1]["status"] == "fixed"
        if relapse:
            prev[-1]["relapsed"] = f"{today or dt.date.today()}"
        m = {"id": hashlib.sha1(f"{concept}|{question}|{dt.datetime.now()}".encode()).hexdigest()[:10],
             "date": f"{today or dt.date.today()}", "module": module or (note.parent.parent.name if note else ""),
             "concept": concept, "note": note.relative_to(vault).as_posix() if note else "",
             "question": question.strip(), "mine": mine.strip(), "expected": expected.strip(), "category": category,
             "why": why.strip(), "followup": followup.strip(), "source": source.strip(), "confidence": confidence,
             "summary": (summary or f"{CATEGORIES[category]}: {why or question}").strip()[:200],
             "status": "open", "correct_retests": 0, "retests": [], "repeat_of": prev[-1]["id"] if prev else "",
             "repeats": (prev[-1].get("repeats", 0) + 1) if prev else 0, "relapse": relapse,
             "pattern": pattern, "misconception": misconception, "root_concept": root_concept.strip(),
             "working": working.strip()}
        m["pattern"] = m["pattern"] or patterns.guess(m)
        items.append(m)
        save(vault, items)
    if note:
        _add_gap(note, gap_line(m))
    return m


def card_miss(vault: Path, note_rel: str, q: str, a: str) -> dict:
    """A forgotten flashcard. Missing the same card again counts as a repeat of its open record, not a new one."""
    concept = Path(note_rel).stem
    with _lock:
        items = load(vault)
        open_ = next((i for i in items if i["concept"] == concept and i["question"] == q.strip() and i["status"] != "fixed"), None)
        if open_:
            open_["repeats"] += 1
            open_["correct_retests"] = 0
            open_["status"] = "open"
            save(vault, items)
            return open_
    return add(vault, concept, q, "(didn't recall it)", a or "(see the card)", "recall", source="flashcards",
               summary=f"flashcard missed: {q}")


def result(vault: Path, mid: str, correct: bool, note_text: str = "", today: dt.date | None = None) -> dict:
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        m["retests"].append({"date": f"{today or dt.date.today()}", "correct": correct, "note": note_text})
        m["correct_retests"] = len(streak(m))
        m["status"] = status_of(m)
        save(vault, items)
    if m["status"] == "fixed" and m["note"]:
        _remove_gap(vault / m["note"], gap_line(m))
    return m


def recheck(vault: Path) -> list[dict]:
    """Re-apply the fixed rule to every record. Ones marked fixed under the old rule (two correct retests, even in one
    sitting) go back to "improving" and get their Gaps line back, so they are retested on a later day."""
    changed = []
    with _lock:
        items = load(vault)
        for m in items:
            new = status_of(m)
            if new != m["status"]:
                m["status"] = new
                changed.append(m)
            m.setdefault("pattern", patterns.guess(m))
        save(vault, items)
    for m in changed:
        if m["note"] and (vault / m["note"]).exists():
            (_remove_gap if m["status"] == "fixed" else _add_gap)(vault / m["note"], gap_line(m))
    return changed


def make_card(vault: Path, mid: str) -> dict:
    """The student turns a mistake into a flashcard (their own choice, so it goes straight into the note)."""
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        if not m["note"]:
            raise ValueError("this mistake isn't linked to a concept note")
        note = vault / m["note"]
        q = re.sub(r"\s+", " ", m["question"]).replace("::", ":")
        a = re.sub(r"\s+", " ", m["expected"]).replace("::", ":")
        line = f"{q}::{a}"
        t = note.read_text(encoding="utf-8")
        if line not in t:
            if "#flashcards" not in t:
                t = t.rstrip() + "\n\n## Flashcards\n#flashcards\n"
            note.write_text(t.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
        m["card"] = True
        save(vault, items)
        return m


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    for f in ("concept", "question", "mine", "expected", "category"):
        p.add_argument("--" + f, required=True)
    for f in ("why", "followup", "source", "module", "confidence", "summary", "pattern", "misconception", "root-concept", "working"):
        p.add_argument("--" + f, default="")
    p = sub.add_parser("result"); p.add_argument("id"); p.add_argument("outcome", choices=["correct", "wrong"]); p.add_argument("--note", default="")
    p = sub.add_parser("list"); p.add_argument("--open", action="store_true"); p.add_argument("--concept", default="")
    p.add_argument("--due", action="store_true")
    sub.add_parser("patterns"); sub.add_parser("recheck")
    a = ap.parse_args()
    if a.cmd == "add":
        m = add(VAULT, a.concept, a.question, a.mine, a.expected, a.category, a.why, a.followup, a.source, a.module,
                a.confidence, a.summary, a.pattern, a.misconception, a.root_concept, a.working)
        print(f"recorded {m['id']}" + (f" · REPEAT ({m['repeats']}× before, last {m['repeat_of']})" if m["repeats"] else "")
              + (" · RELAPSE: this was marked fixed before, so say so and go deeper than last time" if m["relapse"] else "")
              + (f" · pattern {m['pattern']}" if m["pattern"] else "")
              + ("" if m["note"] else " · ⚠️ no concept note with that name, so no Gaps line was written"))
    elif a.cmd == "result":
        m = result(VAULT, a.id, a.outcome == "correct", a.note)
        print(f"{m['id']}: {m['status']} ({m['correct_retests']} correct retest(s) in a row"
              + ("; it needs a correct retest on a later day before it counts as fixed)" if m["status"] == "improving" else ")"))
    elif a.cmd == "patterns":
        print("Patterns (use the id with --pattern):")
        for pid, (what, _) in patterns.PATTERNS.items():
            print(f"  {pid}: {what}")
        cat = patterns.catalogue(VAULT)
        print("Misconceptions named so far (reuse the slug with --misconception when it's the same wrong idea):"
              if cat else "No misconceptions named yet: choose a short slug for each wrong idea, e.g. carry-out-means-overflow.")
        for s, c in cat.items():
            print(f"  {s} (x{c['count']}, {c['open']} open; {', '.join(c['topics'][:3])}): {c['statement'][:110]}")
    elif a.cmd == "recheck":
        for m in recheck(VAULT):
            print(f"{m['id']} {m['concept']}: now {m['status']}")
    else:
        for m in load(VAULT):
            if (a.open and m["status"] == "fixed") or (a.concept and m["concept"] != a.concept) or (a.due and not retest_due(m)):
                continue
            print(f"{m['id']} [{m['status']}] {m['concept']} · {m['category']}{' · repeat' if m['repeats'] else ''}: {m['summary'][:100]}")
            if m["followup"]:
                print(f"    retest: {m['followup'][:140]}")
