"""Cram mode: the most marks per minute before an exam.

Inputs: minutes available, the exam date (cram.load_settings: real_exam, else exam), a bedtime.
  1. A ~10-minute diagnostic (bank.diagnostic) on topics never tested, if the bank has questions on them.
  2. Rank topics by gain = exam_weight x (TARGET - retention at the exam) / est_minutes, weak prerequisites boosted.
     exam_weight comes from `Exam blueprint.md` strands (questions per strand, shared over its lectures' topics);
     retention at the exam is the learner model's estimate carried forward on the same forgetting curve.
  3. Fill the time greedily: closed-book timed blocks at exam pace (blueprint minutes / questions), a re-teach
     card after each wrong answer, until the time or bedtime runs out. The final mock is the existing mock page.
Every answer is recorded with source flow-cram (drill evidence, unprompted, check).
"""
from __future__ import annotations

import datetime as dt
import random
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import cram  # noqa: E402
import mock_design  # noqa: E402
import results  # noqa: E402
from learner import bank, events, model  # noqa: E402

TARGET = 0.85
LEARN_MIN = 8          # an untested topic: first pass (cram.DEFAULTS min_per_concept)
BLOCK_Q = 4            # questions in a timed block on one topic
DIAG_MIN = 10
RNG = random.Random()


def exam_date(vault: Path, module: str) -> dt.date | None:
    m = cram.load_settings(vault)["modules"].get(module, {})
    d = m.get("real_exam") or m.get("exam")
    return dt.date.fromisoformat(d) if d else None


def pace(vault: Path, module: str) -> float:
    """Seconds per question at exam pace."""
    bp = mock_design.blueprint(vault, module)
    return round(60 * bp["minutes"] / max(1, bp["questions"]), 1)


def weights(vault: Path, module: str, topics: dict[str, dict]) -> dict[str, float]:
    """Share of the exam per topic, from the blueprint's strands (each strand's questions split over its topics)."""
    bp = mock_design.blueprint(vault, module)
    out: dict[str, float] = {}
    total = sum(int(s["questions"]) for s in bp["strands"]) or 1
    for s in bp["strands"]:
        pat = re.compile(str(s.get("lectures", ".*")))
        mine = [n for n, t in topics.items() if pat.search(t.get("lecture", "") or "")] or \
               ([n for n in topics] if s.get("lectures", ".*") == ".*" else [])
        for n in mine:
            out[n] = out.get(n, 0) + int(s["questions"]) / total / len(mine)
    even = 1 / max(1, len(topics))
    return {n: out.get(n, even) for n in topics}


def at_exam(t: dict, days: int) -> float:
    """The model's estimate for the topic, carried forward to the exam day (0 if never tested)."""
    if t.get("known") is None or not t.get("last"):
        return 0.0
    gap = days + (dt.date.today() - dt.date.fromisoformat(t["last"])).days
    return t["known"] * model.retention(t.get("stability") or 1.0, gap)


def rank(vault: Path, module: str, today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    ev = events.load(vault)
    mdl = model.build(vault, ev, today)
    topics = {n: t for n, t in mdl["topics"].items() if t.get("module") == module}
    w = weights(vault, module, topics)
    ex = exam_date(vault, module)
    days = max(0, (ex - today).days) if ex else 0
    out = []
    for n, t in topics.items():
        r = at_exam(t, days)
        if r >= TARGET:
            continue
        mins = LEARN_MIN if t.get("known") is None else BLOCK_Q * pace(vault, module) / 60 + 2
        g = w[n] * (TARGET - r) / mins
        if (t.get("now") is None or t["now"] < model.BLOCKING) and t.get("unlocks"):
            g *= 1 + 0.25 * len(t["unlocks"])   # a weak prerequisite holds others back
        out.append({"topic": n, "gain": round(g, 5), "weight": round(w[n], 3), "at_exam": round(r, 2),
                    "minutes": round(mins, 1), "untested": t.get("known") is None, "note": t.get("path", "")})
    return sorted(out, key=lambda x: -x["gain"])


def minutes_left(minutes: int, bedtime: str, now: dt.datetime | None = None) -> int:
    """The time asked for, cut at bedtime (HH:MM; after midnight counts as the same night)."""
    now = now or dt.datetime.now()
    if not bedtime:
        return minutes
    h, m = (int(x) for x in bedtime.split(":"))
    bed = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if bed <= now - dt.timedelta(hours=6):
        bed += dt.timedelta(days=1)
    return max(0, min(minutes, int((bed - now).total_seconds() // 60)))


def build(vault: Path, module: str, minutes: int, bedtime: str = "", now: dt.datetime | None = None) -> dict:
    """The session plan: [{kind: diagnostic|block, topic?, qids?, minutes}], greedy by gain."""
    now = now or dt.datetime.now()
    budget = minutes_left(minutes, bedtime, now)
    items = bank.load(vault, module)
    rows = results.load(vault)
    hist = bank.history(rows, module)
    ev = events.load(vault)
    mdl = model.build(vault, ev, now.date())
    steps, used = [], 0.0
    diag = bank.diagnostic(items, mdl, hist, n=max(1, int(DIAG_MIN * 60 // max(30, pace(vault, module)))), rng=RNG)
    if diag and budget >= 20:
        steps.append({"kind": "diagnostic", "qids": [i["id"] for i in diag], "minutes": DIAG_MIN})
        used += DIAG_MIN
    for r in rank(vault, module, now.date()):
        if used + r["minutes"] > budget:
            continue
        pool = [i for i in items if r["topic"] in i.get("concepts", [])]
        unseen = [i for i in pool if i["id"] not in hist] or pool
        RNG.shuffle(unseen)
        steps.append({"kind": "block", "topic": r["topic"], "qids": [i["id"] for i in unseen[:BLOCK_Q]],
                      "learn": r["untested"] or not unseen, "minutes": r["minutes"], "gain": r["gain"],
                      "at_exam": r["at_exam"], "weight": r["weight"]})
        used += r["minutes"]
    return {"module": module, "budget": budget, "planned": round(used), "pace": pace(vault, module),
            "exam": str(exam_date(vault, module) or ""), "bedtime": bedtime, "steps": steps,
            "started": now.isoformat(timespec="minutes")}


def where_to_look(vault: Path, module: str, n: int = 12) -> list[dict]:
    """Open book: the questions you were slowest on, with the page that answers each (from the bank's source)."""
    items = {i["id"]: i for i in bank.load(vault, module)}
    seen: dict[str, dict] = {}
    for r in results.load(vault):
        it = items.get(r.get("q", ""))
        if it and r.get("seconds") and r.get("module") == module:
            s = seen.setdefault(it["id"], {"secs": [], "wrong": 0})
            s["secs"].append(float(r["seconds"]))
            s["wrong"] += 0 if r.get("marks") == r.get("of") else 1
    out = []
    for qid, s in seen.items():
        it, src = items[qid], items[qid].get("source") or {}
        out.append({"topic": (it.get("concepts") or [""])[0], "stem": it["stem"][:140], "seconds": round(max(s["secs"])),
                    "wrong": s["wrong"], "file": src.get("file", ""), "page": src.get("page", "")})
    return sorted(out, key=lambda x: (-x["wrong"], -x["seconds"]))[:n]
