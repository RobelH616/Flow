"""The mistake log: every meaningful mistake as a record, so repeats show up and each one gets retested until fixed.

Records live in Progress/mistakes.json. Each one also keeps the one-line `## Gaps` entry in its concept note (papers
and the tutor read those). A mistake is "fixed" after two correct retests on fresh questions; then its Gaps line is
removed, as the mastery rules in CLAUDE.md say.

    python tools/mistakes.py add --concept "Two's Complement" --question "..." --mine "..." --expected "..." \
        --category method --why "..." --followup "..." --source "[[2026-10-24 Quiz 1]]"
    python tools/mistakes.py result <id> correct|wrong
    python tools/mistakes.py list [--open] [--concept NAME]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import threading
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VAULT / "tools"))
from cardgate import similar  # noqa: E402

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


def add(vault: Path, concept: str, question: str, mine: str, expected: str, category: str, why: str = "",
        followup: str = "", source: str = "", module: str = "", confidence: str = "", summary: str = "") -> dict:
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {', '.join(CATEGORIES)}")
    note = concept_note(vault, concept)
    with _lock:
        items = load(vault)
        # the same mistake again: same concept, and a similar question, or the same kind of error explained the same way
        prev = [i for i in items if i["concept"] == concept and
                (similar(i["question"], question) >= 0.5 or
                 (i["category"] == category and why and similar(i["why"], why) >= 0.4))]
        m = {"id": hashlib.sha1(f"{concept}|{question}|{dt.datetime.now()}".encode()).hexdigest()[:10],
             "date": f"{dt.date.today()}", "module": module or (note.parent.parent.name if note else ""),
             "concept": concept, "note": note.relative_to(vault).as_posix() if note else "",
             "question": question.strip(), "mine": mine.strip(), "expected": expected.strip(), "category": category,
             "why": why.strip(), "followup": followup.strip(), "source": source.strip(), "confidence": confidence,
             "summary": (summary or f"{CATEGORIES[category]}: {why or question}").strip()[:200],
             "status": "open", "correct_retests": 0, "retests": [], "repeat_of": prev[-1]["id"] if prev else "",
             "repeats": (prev[-1].get("repeats", 0) + 1) if prev else 0}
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


def result(vault: Path, mid: str, correct: bool, note_text: str = "") -> dict:
    with _lock:
        items = load(vault)
        m = next(i for i in items if i["id"] == mid)
        m["retests"].append({"date": f"{dt.date.today()}", "correct": correct, "note": note_text})
        if correct:
            m["correct_retests"] += 1
            m["status"] = "fixed" if m["correct_retests"] >= 2 else "improving"
        else:
            m["correct_retests"] = 0
            m["status"] = "open"
        save(vault, items)
    if m["status"] == "fixed" and m["note"]:
        _remove_gap(vault / m["note"], gap_line(m))
    return m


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
    for f in ("why", "followup", "source", "module", "confidence", "summary"):
        p.add_argument("--" + f, default="")
    p = sub.add_parser("result"); p.add_argument("id"); p.add_argument("outcome", choices=["correct", "wrong"]); p.add_argument("--note", default="")
    p = sub.add_parser("list"); p.add_argument("--open", action="store_true"); p.add_argument("--concept", default="")
    a = ap.parse_args()
    if a.cmd == "add":
        m = add(VAULT, a.concept, a.question, a.mine, a.expected, a.category, a.why, a.followup, a.source, a.module,
                a.confidence, a.summary)
        print(f"recorded {m['id']}" + (f" · REPEAT ({m['repeats']}× before, last {m['repeat_of']})" if m["repeats"] else "")
              + ("" if m["note"] else " · ⚠️ no concept note with that name, so no Gaps line was written"))
    elif a.cmd == "result":
        m = result(VAULT, a.id, a.outcome == "correct", a.note)
        print(f"{m['id']}: {m['status']} ({m['correct_retests']} correct retest(s) in a row)")
    else:
        for m in load(VAULT):
            if (a.open and m["status"] == "fixed") or (a.concept and m["concept"] != a.concept):
                continue
            print(f"{m['id']} [{m['status']}] {m['concept']} · {m['category']}{' · repeat' if m['repeats'] else ''}: {m['summary'][:100]}")
            if m["followup"]:
                print(f"    retest: {m['followup'][:140]}")
