"""The learn path: a module's topics in teaching order, each behind a gate that only evidence can open.

The idea is DeepTutor's "mastery path" (HKUDS/DeepTutor, Apache-2.0), rebuilt on this hub's learner model; no code
was copied. What is taken from it:

  - the gate is decided here in code, never by a tutor's impression or the student's feeling;
  - what comes next is computed from what has been cleared, not kept as a position that can drift;
  - only independent work counts: questions answered unaided (drills, mocks, papers). Answers given inside a
    tutor chat, where help was at hand, never open a gate.

A topic is
    cleared   when it has at least GATE_ITEMS independent answers and the last RECENT of them average GATE or more
    secured   when it is cleared, was answered on two separate days, and is still likely remembered
    slipping  when it was cleared but has probably been forgotten since (retention under SLIPPING): review it
    started   when there is any marked work on it (tutor answers included) but the gate isn't open
    new       otherwise

Next up = the first topic in teaching order that isn't cleared and whose prerequisites in the same module are all
cleared (a prerequisite that has no questions in the bank can't hold anything back).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import model
from .events import Evidence

GATE = 0.8
GATE_ITEMS = 3
RECENT = 5
SLIPPING = 0.7
INDEPENDENT = ("exam", "drill", "retry")


def natural(s: str) -> tuple:
    """'2' before '10': digit runs compare as numbers (an `order:` of 10 used to sort before 2)."""
    return tuple((0, int(x), "") if x.isdigit() else (1, 0, x.lower()) for x in re.findall(r"\d+|\D+", s or ""))


def lecture_order(vault: Path, module: str) -> dict[str, tuple[str, list[str]]]:
    """lecture name -> (its `order:` key, the topics it lists under 'Concepts covered', in teaching order)."""
    out = {}
    for p in (vault / "Modules" / module / "Lectures").glob("*.md"):
        t = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'^order:\s*"?([^"\n]*)"?\s*$', t, re.M)
        sec = re.search(r"## Concepts covered\n(.*?)(?:\n## |\Z)", t, re.S)
        out[p.stem] = ((m.group(1).strip() if m else "") or f"zz-{p.stem}", model.LINK.findall(sec.group(1)) if sec else [])
    return out


def ordered(vault: Path, module: str, topics: dict[str, dict]) -> list[tuple[str, str]]:
    """The module's topics as (name, lecture), in teaching order: lecture release order, then the lecture's own
    order, with any prerequisite on the path moved ahead of the topic that needs it.

    A topic belongs to the module if its note is in the module's folder OR one of the module's lectures lists it
    (topic names are shared across modules, so e.g. Truth Tables can be taught in Maths A with its note elsewhere)."""
    lec = lecture_order(vault, module)
    home: dict[str, str] = {}
    for name, (order, listed) in sorted(lec.items(), key=lambda kv: natural(kv[1][0])):
        for n in listed:
            if n in topics:
                home.setdefault(n, name)
    for n, t in topics.items():
        if t["module"] == module:
            home.setdefault(n, t["lecture"])

    def key(n):
        order, listed = lec.get(home[n], ("zzz", []))
        return (natural(order), listed.index(n) if n in listed else 999, n)

    out, placed = [], set()

    def place(n, trail=()):
        if n in placed or n in trail:
            return
        for p in sorted((p for p in topics[n]["prereqs"] if p in home), key=key):
            place(p, trail + (n,))
        placed.add(n)
        out.append((n, home[n]))

    for n in sorted(home, key=key):
        place(n)
    return out


def state(t: dict, evidence: list[Evidence], today: dt.date) -> dict:
    """One topic's gate state from its independent evidence only."""
    ind = sorted((e for e in evidence if e.kind in INDEPENDENT), key=lambda e: e.when)
    est = model.estimate(ind, today)
    recent = [e.score for e in ind[-RECENT:]]
    level = sum(recent) / len(recent) if recent else None
    cleared = len(ind) >= GATE_ITEMS and level >= GATE
    kept = est["retention"] if est["retention"] is not None else 1.0
    if cleared:
        s = "slipping" if kept < SLIPPING else "secured" if est["days"] >= 2 and kept >= model.TARGET_RETENTION else "cleared"
    else:   # in progress as soon as anything on it has been marked, though only independent work opens the gate
        s = "started" if evidence else "new"
    return {"state": s, "answered": len(ind), "right": sum(1 for e in ind if e.score >= 0.99),
            "practised": sum(1 for e in evidence if e.kind not in INDEPENDENT),
            "level": None if level is None else round(level, 2), "retention": est["retention"], "days": est["days"],
            "need": "" if cleared else gate_need(len(ind), level)}


def gate_need(n: int, level: float | None) -> str:
    if n < GATE_ITEMS:
        left = GATE_ITEMS - n
        return f"answer {left} more question{'s' if left != 1 else ''} on your own"
    return f"{round(100 * (level or 0))}% over your last {min(n, RECENT)} answers, {round(100 * GATE)}% needed: keep going until it holds"


def build(vault: Path, module: str, m: dict, evidence: list[Evidence], bank_counts: dict[str, int],
          today: dt.date | None = None) -> dict:
    """The whole path for a module: every topic with its state, grouped by lecture, and what to do next."""
    today = today or dt.date.today()
    topics = m["topics"]
    by_topic: dict[str, list[Evidence]] = {}
    for e in evidence:
        by_topic.setdefault(e.topic, []).append(e)
    order = ordered(vault, module, topics)
    on_path = {n for n, _ in order}
    rows = []
    for n, lecture in order:
        t = topics[n]
        rows.append({"name": n, "path": t["path"], "lecture": lecture, "questions": bank_counts.get(n, 0),
                     "prereqs": [p for p in t["prereqs"] if p in on_path]} | state(t, by_topic.get(n, []), today))
    done = {r["name"] for r in rows if r["state"] in ("cleared", "secured", "slipping")}
    askable = {r["name"] for r in rows if r["questions"]}
    nxt = None
    for r in rows:
        r["blocked_by"] = [p for p in r["prereqs"] if p not in done and p in askable]
        if nxt is None and r["name"] not in done and not r["blocked_by"]:
            nxt = r
    reviews = [r["name"] for r in rows if r["state"] == "slipping"]
    return {"module": module, "topics": rows, "cleared": len(done), "secured": sum(1 for r in rows if r["state"] == "secured"),
            "total": len(rows), "next": nxt["name"] if nxt else "", "reviews": reviews,
            "no_questions": [r["name"] for r in rows if not r["questions"]]}


def gate_questions(items: list[dict], topic: str, hist: dict[str, list[dict]], n: int = GATE_ITEMS,
                   today: dt.date | None = None) -> list[dict]:
    """Questions for a topic's gate: never one answered today; unseen first, then ones last got wrong, then the
    oldest correct ones (a fresh question is better evidence than a repeated one)."""
    today = (today or dt.date.today()).isoformat()

    def rank(i):
        h = hist.get(i["id"], [])
        if not h:
            return (0, i.get("difficulty", 2), i["id"])
        return (1 if h[-1]["marks"] < h[-1]["of"] else 2, h[-1]["date"], i["id"])

    pool = [i for i in items if topic in i["concepts"] and not any(r["date"][:10] == today for r in hist.get(i["id"], []))]
    return sorted(pool, key=rank)[:n]
