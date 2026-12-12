"""Mastery per topic, with uncertainty and forgetting, plus the prerequisite graph.

For each topic the model keeps three numbers, all explainable from the evidence trail:

    known      how much of the topic the student could do when last tested: a weighted share of marks with a
               weak 50% prior, so one lucky answer can't read as mastery (1 right = 67%, 5 right = 86%)
    retention  the chance it is still there today, from a forgetting curve whose stability grows only when the
               topic is answered well on SEPARATE days (ten right answers in one sitting count once)
    now        known x retention: the best guess at the share of marks they would get today

The curve is FSRS's power law, R(t) = (1 + 19/81 * t/S)^-0.5, where stability S is the number of days until
retention falls to 90%. Parameters are plain constants below; tune them against real data once there is some.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections import defaultdict
from pathlib import Path

from .events import Evidence

PRIOR_A = PRIOR_B = 1.0      # the weak 50% prior (worth two items of evidence)
MIN_EVIDENCE = 0.5           # less than this (e.g. one or two flashcards) is not enough to estimate a topic at all
SAME_DAY = 0.7               # each further item on a topic in one day counts 0.7x the one before
EVIDENCE_HALF_LIFE = 60.0    # days: old evidence says less about today
S_FIRST = 3.0                # stability (days) after the first good day on a topic
S_GROWTH = 1.5               # a good day after a full interval multiplies stability by 1 + this
S_LAPSE = 0.4                # a bad day multiplies it by this
S_MAX = 180.0
GOOD_DAY, BAD_DAY = 0.6, 0.4  # a day's weighted score at or above / below these counts as a pass / a lapse
DAY_MIN_WEIGHT = 0.3         # less evidence than this in a day (e.g. one flashcard) doesn't move stability
TARGET_RETENTION = 0.85      # a topic is due when retention falls to this
WEAK, STRONG = 0.5, 0.8
STRONG_FLOOR = 0.6           # "strong" also needs the low end of the range above this
BLOCKING = 0.6               # a prerequisite below this (or untested) holds its dependents back
Z80 = 1.2816                 # 80% interval


def _rank(x: float) -> int:
    return 0 if x < WEAK else 1 if x < STRONG else 2


def retention(stability: float, days: float) -> float:
    return (1 + 19 / 81 * max(0.0, days) / max(stability, 1e-6)) ** -0.5


def days_until(stability: float, target: float = TARGET_RETENTION) -> float:
    """Days after the last test at which retention falls to `target`."""
    return stability * 81 / 19 * (target ** -2 - 1)


def estimate(evidence: list[Evidence], today: dt.date) -> dict:
    """One topic's estimate from its evidence (any order)."""
    ev = sorted(evidence, key=lambda e: e.when)
    if sum(e.weight for e in ev) < MIN_EVIDENCE:
        return {"band": "untested", "known": None, "now": None, "low": None, "high": None, "retention": None,
                "stability": None, "evidence": 0.0, "items": len(ev), "days": 0, "last": None, "due": None, "fading": False}
    a, b = PRIOR_A, PRIOR_B
    per_day: dict[dt.date, list[Evidence]] = defaultdict(list)
    for e in ev:
        per_day[e.day].append(e)
    stability, last_day, day_scores = None, None, []
    for day in sorted(per_day):
        age = max(0, (today - day).days)
        recency = 0.5 ** (age / EVIDENCE_HALF_LIFE)
        num = den = 0.0
        # the most informative items first, so repetition is what gets discounted
        for i, e in enumerate(sorted(per_day[day], key=lambda e: -e.weight)):
            w = e.weight * max(0.1, SAME_DAY ** i)
            num, den = num + w * e.score, den + w
            a += w * recency * e.score
            b += w * recency * (1 - e.score)
        score = num / den if den else 0.0
        day_scores.append((day, score, den))
        if den >= DAY_MIN_WEIGHT:
            if score >= GOOD_DAY:
                gap = (day - last_day).days if last_day else 0
                stability = S_FIRST if stability is None else min(S_MAX, stability * (1 + S_GROWTH * min(1.0, gap / stability)))
            elif score < BAD_DAY:
                stability = max(1.0, (stability or S_FIRST) * S_LAPSE)
            elif stability is None:
                stability = 1.5
            last_day = day
    last = max(per_day)
    stability = stability or 1.0
    known = a / (a + b)
    sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
    keep = retention(stability, (today - last).days)
    now, low, high = known * keep, max(0.0, known - Z80 * sd) * keep, min(1.0, known + Z80 * sd) * keep
    band = "weak" if now < WEAK else "strong" if now >= STRONG and low >= STRONG_FLOOR else "shaky"
    due = last + dt.timedelta(days=max(1, round(days_until(stability))))
    return {"band": band, "known": round(known, 3), "now": round(now, 3), "low": round(low, 3), "high": round(high, 3),
            "retention": round(keep, 3), "stability": round(stability, 1), "evidence": round(a + b - PRIOR_A - PRIOR_B, 2),
            "items": len(ev), "days": len(per_day), "last": last.isoformat(), "due": due.isoformat(),
            # time alone has dropped it a band since it was last tested
            "fading": _rank(now) < _rank(known)}


# ---------------------------------------------------------------- the topic graph
LINK = re.compile(r"\[\[([^\]|#]+)")


def graph(vault: Path) -> dict[str, dict]:
    """Every concept note: its module, lecture and prerequisite links (only links that resolve to a note)."""
    notes = {}
    for p in sorted(vault.glob("Modules/*/Concepts/**/*.md")):   # notes in sub-folders count too
        t = p.read_text(encoding="utf-8", errors="replace")
        fm = t[4:t.find("\n---", 4)] if t.startswith("---\n") and "\n---" in t[4:] else ""
        m = re.search(r"^prereqs:(.*?)(?=^\w[\w-]*:|\Z)", fm, re.M | re.S)
        lec = re.search(r"^lecture:(.*)$", fm, re.M)
        notes[p.stem] = {"module": p.parent.parent.name, "path": p.relative_to(vault).as_posix(),
                         "prereqs": LINK.findall(m.group(1)) if m else [],
                         "lecture": (LINK.findall(lec.group(1)) or [""])[0] if lec else ""}
    for name, n in notes.items():
        n["prereqs"] = [p for p in dict.fromkeys(n["prereqs"]) if p in notes and p != name]
    unlocks: dict[str, list[str]] = defaultdict(list)
    for name, n in notes.items():
        for p in n["prereqs"]:
            unlocks[p].append(name)
    for name, n in notes.items():
        n["unlocks"] = sorted(unlocks.get(name, []))
    return notes


def _holds_back(t: dict) -> bool:
    return t["now"] is None or t["now"] < BLOCKING


def roots(name: str, topics: dict[str, dict], depth: int = 4) -> list[str]:
    """What to fix first under a weak topic: the deepest prerequisites that have been tested and are weak (nothing
    weak beneath them). If none has been tested, the direct prerequisites that are untested. Safe on cycles."""
    found, seen = [], {name}

    def walk(n: str, d: int) -> bool:
        """True if a tested-weak topic was found at or under n's prerequisites."""
        hit = False
        for p in topics[n]["prereqs"]:
            if p in seen:
                continue
            seen.add(p)
            under = walk(p, d - 1) if d > 1 else False
            weak = topics[p]["now"] is not None and topics[p]["now"] < BLOCKING
            if weak and not under:
                found.append(p)
            hit = hit or weak or under
        return hit

    walk(name, depth)
    if not found:
        found = [p for p in topics[name]["prereqs"] if topics[p]["now"] is None]
    return sorted(found, key=lambda p: topics[p]["now"] or 0)[:4]


def build(vault: Path, evidence: list[Evidence], today: dt.date | None = None) -> dict:
    """The whole model: {topics: {name: estimate + graph facts}, modules: {...}, built: date}."""
    today = today or dt.date.today()
    by_topic: dict[str, list[Evidence]] = defaultdict(list)
    for e in evidence:
        by_topic[e.topic].append(e)
    topics = {}
    for name, n in graph(vault).items():
        topics[name] = n | estimate(by_topic.get(name, []), today)
    for name, t in topics.items():
        t["blocked_by"] = [p for p in t["prereqs"] if _holds_back(topics[p]) and topics[p]["now"] is not None]
        t["untested_prereqs"] = [p for p in t["prereqs"] if topics[p]["now"] is None]
        t["fix_first"] = roots(name, topics) if (t["now"] is not None and t["now"] < BLOCKING) else []
    modules = {}
    for mod in sorted({t["module"] for t in topics.values()}):
        ts = [t for t in topics.values() if t["module"] == mod]
        tested = [t for t in ts if t["now"] is not None]
        modules[mod] = {"topics": len(ts), "tested": len(tested),
                        "bands": {b: sum(1 for t in ts if t["band"] == b) for b in ("untested", "weak", "shaky", "strong")},
                        "fading": sum(1 for t in ts if t["fading"]),
                        "due": sum(1 for t in tested if t["due"] <= today.isoformat())}
    unknown = sorted(set(by_topic) - set(topics))   # evidence filed under a name with no note: shown, never dropped silently
    return {"built": today.isoformat(), "topics": topics, "modules": modules, "unmatched": unknown}


def explain(name: str, evidence: list[Evidence], today: dt.date | None = None) -> str:
    """The evidence trail behind one topic's number, for the student to check."""
    today = today or dt.date.today()
    ev = sorted((e for e in evidence if e.topic == name), key=lambda e: e.when)
    est = estimate(ev, today)
    if not ev:
        return f"{name}: nothing marked yet, so there is no estimate."
    lines = [f"{name}: about {est['now']:.0%} today (likely {est['low']:.0%} to {est['high']:.0%}); "
             f"{est['known']:.0%} when last tested on {est['last']}, {est['retention']:.0%} retained since "
             f"(stability {est['stability']:g} days, {est['days']} separate day{'s' if est['days'] != 1 else ''} of evidence). "
             f"Due again {est['due']}."]
    for e in ev[-12:]:
        lines.append(f"- {e.when:%Y-%m-%d} {e.kind:<5} {e.score:.0%} (weight {e.weight:.2f}) {e.source}")
    if len(ev) > 12:
        lines.insert(1, f"({len(ev) - 12} earlier item{'s' if len(ev) - 12 != 1 else ''} not shown)")
    return "\n".join(lines)
