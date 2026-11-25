"""Today's revision plan: a few realistic sessions that fit the time available, each with the reason it was chosen.

Inputs are measured, never guessed: mastery and tests from the concept notes, FSRS due cards, open mistakes,
deadlines recorded in each module's _Overview.md (none recorded → no urgency boost, and the plan says so), and
lecture release dates. Plan state (time available, done / skipped sessions) is in Progress/planner.json.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from pathlib import Path
from urllib.parse import quote

HORIZON = 42          # days: a deadline further away than this doesn't raise urgency yet
MAX_SESSIONS = 6
SKILL_DAYS = (0, 2, 4)  # Mon/Wed/Fri: skills practice spaced through the week, not crammed


def load_state(vault: Path) -> dict:
    f = vault / "Progress" / "planner.json"
    s = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    s.setdefault("settings", {"minutes": 120})
    s.setdefault("days", {})
    return s


def save_state(vault: Path, s: dict):
    f = vault / "Progress" / "planner.json"
    # keep the last 60 days of history only
    s["days"] = dict(sorted(s["days"].items())[-60:])
    f.write_text(json.dumps(s, indent=1), encoding="utf-8")


def retest_due(m: dict, today: dt.date) -> bool:
    """Open mistakes come back daily; ones answered correctly wait two days, so the next retest tests memory
    (the same rule as tools/mistakes.py, kept here so the planner has no imports of its own)."""
    if m["status"] == "fixed":
        return False
    last = max((r["date"] for r in m.get("retests", [])), default="")
    if m["status"] != "improving" or not last:
        return last != str(today)
    return (today - dt.date.fromisoformat(last)).days >= 2


def weight_of(d: dict) -> float:
    """The assessment's share of the unit as a fraction ('50%' → 0.5); practice (0%) still counts a little."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*%", str(d.get("weight", "")))
    return max(0.15, float(m.group(1)) / 100) if m else 0.5


def urgency(module: str, deadlines: list[dict]) -> tuple[float, str]:
    """1 = no deadline soon; rises as a deadline gets close, in proportion to how much of the unit it's worth
    (× the unit's credits when recorded): a 100% exam pulls harder than a 10% assignment or a 0% formative."""
    best, why = 1.0, ""
    for d in deadlines:
        if d["module"] != module or d["days"] < 0 or d["days"] > HORIZON:
            continue
        u = 1 + 2 * weight_of(d) * (d.get("credits") or 20) / 20 * (1 - d["days"] / HORIZON)
        if u > best:
            best, why = u, f"{d['name']} in {d['days']} day{'s' if d['days'] != 1 else ''}"
    return best, why


def band_of(c: dict) -> str:
    """The band to plan by: the learner model's estimate for today when there is one, else the note's own."""
    if c.get("est") is None:
        return c["band"]
    return "weak" if c["est"] < 50 else "shaky" if c["est"] < 80 else "strong"


def score(c: dict, deadlines: list[dict], blocks: dict[str, int], recent: set[str],
          overconfident: set[str] = frozenset()) -> tuple[float, list[str]]:
    why = []
    vals = [v for v in (c["mastery"], c["code"]) if v is not None]
    if c.get("est") is not None:      # the learner model's estimate for today (forgetting included)
        s = (100 - c["est"]) / 100
        why.append(f"about {c['est']}% today (likely {c['est_low']}-{c['est_high']}%)")
    elif not vals:
        s = 0.6
        why.append("not tested yet")
    else:
        low = min(vals)
        s = (100 - low) / 100
        why.append(f"{c['band']} ({low}%)")
    if c.get("fading"):
        s += 0.3
        why.append(f"fading: {c['known']}% when last tested, not seen for {c['days_since']} days")
    elif c["due"]:
        s += 0.3
        why.append(f"due for a retest (last tested {c['days_since']} days ago)")
    if c.get("est") is not None and c.get("evidence_days", 2) < 2 and c["est"] >= 60:
        s += 0.15
        why.append("only tested on one day so far: a retest on a different day shows whether it stuck")
    if c["gaps"]:
        s += min(0.45, 0.15 * len(c["gaps"]))
        why.append(f"{len(c['gaps'])} open mistake{'s' if len(c['gaps']) > 1 else ''}")
    if blocks.get(c["name"]):
        s += min(0.3, 0.1 * blocks[c["name"]])
        why.append(f"{blocks[c['name']]} weak or untested topic{'s build' if blocks[c['name']] > 1 else ' builds'} on it")
    if c["name"] in overconfident:
        s += 0.3
        why.append("you were sure of an answer here but lost marks")
    if c["lecture"] in recent and c["band"] == "untested":
        s += 0.3
        why.append("from a recent lecture")
    u, uwhy = urgency(c["module"], deadlines)
    if uwhy:
        why.append(uwhy)
    return s * u, why


def build(concepts: list[dict], deadlines: list[dict], due_cards: int, open_mistakes: list[dict],
          recent_lectures: set[str], minutes: int, done: set[str], skipped: set[str], today: dt.date,
          results: list[dict] = (), skills: list[dict] = (), catchup: list[dict] = (), paths: list[dict] = (),
          sheet_modules: tuple[str, ...] = ()) -> dict:
    # confident but wrong (marked "sure", under half the marks): a hidden misconception worth going back to
    overconfident = {k for r in results if r.get("confidence") == "sure" and r["of"] and r["marks"] / r["of"] < 0.5
                     for k in r["concepts"]}
    by_name = {c["name"]: c for c in concepts}
    blocks: dict[str, int] = {}
    for c in concepts:
        if band_of(c) in ("weak", "untested"):
            for p in c["prereqs"]:
                if p in by_name and band_of(by_name[p]) != "strong":
                    blocks[p] = blocks.get(p, 0) + 1
    sessions = []
    if due_cards:
        m = max(5, min(30, math.ceil(due_cards * 0.3)))
        sessions.append({"id": f"{today}-cards", "kind": "cards", "title": f"Review {due_cards} flashcards", "minutes": m,
                         "why": "due today on your spaced-repetition schedule; short daily reviews keep what you've learned",
                         "href": "#/cards"})
    retest = [x for x in open_mistakes if retest_due(x, today)]
    if retest:
        k = min(3, len(retest))
        sessions.append({"id": f"{today}-mistakes", "kind": "mistakes", "title": f"Retest {k} mistake{'s' if k > 1 else ''}",
                         "minutes": 5 * k, "why": "a mistake counts as fixed after correct retests on two separate days, on fresh questions"
                         + (f"; {sum(1 for x in retest if x.get('repeats'))} of yours are repeats" if any(x.get("repeats") for x in retest) else ""),
                         "href": "#/mistakes"})
    for d in deadlines:   # an assessment within a week: practise under exam conditions
        if 0 <= d["days"] <= 7:
            sessions.append({"id": f"{today}-mock-{d['module']}", "kind": "mock", "title": f"Timed practice for {d['name']}",
                             "minutes": 30, "module": d["module"], "href": "#/papers",
                             "why": f"{d['name']} is in {d['days']} day{'s' if d['days'] != 1 else ''}: answer questions in the real "
                                    "format and time limit, then mark them, rather than re-reading notes"})
    for d in deadlines:   # the last two days before an exam: go over the mistake log (and the notes sheet, where one is allowed)
        if 0 < d["days"] <= 2 and not re.search(r"coursework|assignment|formative", d.get("name") or "", re.I):
            sheet = d["module"] in sheet_modules
            sessions.append({"id": f"{today}-lastday-{d['module']}", "kind": "mistakes",
                             "title": f"{d['module']}: your mistake log" + (" and notes sheet" if sheet else ""), "minutes": 40,
                             "module": d["module"], "href": f"#/notes-sheet?module={d['module'].replace(' ', '%20')}" if sheet else "#/mistakes",
                             "why": f"{d['name']} is in {d['days']} day{'s' if d['days'] != 1 else ''}: the marks left to win are in the "
                                    "mistakes you have already made, so retest each open one"
                                    + (" and check the rule behind it is on your sheet" if sheet else "") + " rather than starting anything new"})
    # an exam with a date: today's share of the learn path, so the whole path is cleared a week before it
    # (recomputed from what is left each day, so a missed day just raises the number)
    on_path: set[str] = set()   # these modules get no separate "catch up on lecture X": the path is in teaching order
    for f in sorted(paths, key=lambda f: f["pace"]["days"])[:2]:
        pc = f["pace"]
        if pc["days"] > HORIZON or (not pc["left"] and not pc["reviews"]):
            continue
        n = max(1, min(4, pc["per_day"])) if pc["left"] else 0
        title = (f"Learn path: clear {n} topic{'s' if n != 1 else ''} in {f['module']}" if n
                 else f"Learn path: review {pc['reviews']} slipping topic{'s' if pc['reviews'] != 1 else ''} in {f['module']}")
        on_path.add(f["module"])
        sessions.append({"id": f"{today}-path-{f['module']}", "kind": "path", "title": title, "minutes": 15 * max(1, n),
                         "module": f["module"], "href": "#/path",
                         "why": pc["say"] + (f" Next: {f['next']}." if f.get("next") else "")})
    # lectures already given but not ticked Studied (oldest first, one per module, at most two a day): reading the
    # lecture's notes and doing its worksheet comes before practising topics from it
    seen_mod: set[str] = set()
    for lec in sorted(catchup, key=lambda l: (l.get("date") or "9999", l["name"])):
        if len(seen_mod) >= 2 or lec["module"] in seen_mod or lec["module"] in on_path:
            continue
        seen_mod.add(lec["module"])
        sessions.append({"id": f"{today}-catchup-{lec['name']}", "kind": "catchup", "title": f"Catch up: {lec['name']}",
                         "minutes": 30, "module": lec["module"], "path": lec["path"],
                         "href": f"#/note?path={quote(lec['path'])}&seq={quote(lec['module'])}",
                         "why": f"given in week {lec['week']}{' (' + lec['date'] + ')' if lec.get('date') else ''} and not ticked "
                                f"Studied yet ({lec['behind']} behind in {lec['module']}); read the notes, do its worksheet or "
                                "exercises, then tick it. Already covered it? Just tick it on the lecture or Schedule page"})
    # skills beyond the marks: a short session on spaced days, unless an assessment is 3 days away or less
    exam_close = any(0 <= d["days"] <= 3 for d in deadlines)
    if skills and today.weekday() in SKILL_DAYS and not exam_close:
        def last(sk):
            return max((e["date"] for e in sk.get("evidence", [])), default="")
        sk = min(skills, key=lambda k: (k["level"], last(k), k["id"]))
        seen = last(sk)
        sessions.append({"id": f"{today}-skill-{sk['id']}", "kind": "skill", "title": f"Skill: {sk['name']}", "minutes": 20,
                         "module": sk.get("unit") or "", "href": "#/skills",
                         "why": f"{sk['why']} You're at level {sk['level']} ({sk['level_name']})"
                                + (f", last practised {seen}" if seen else ", not practised yet")})
    ranked = sorted(((score(c, deadlines, blocks, recent_lectures, overconfident), c) for c in concepts), key=lambda t: -t[0][0])
    used = sum(s["minutes"] for s in sessions if s["id"] not in skipped)
    per_module: dict[str, int] = {}
    for (s, why), c in ranked:
        if len(sessions) >= MAX_SESSIONS or used >= minutes:
            break
        if used + (25 if band_of(c) in ("untested", "weak") else 15) > minutes + 5:
            continue   # doesn't fit; a shorter session further down might
        if per_module.get(c["module"], 0) >= 2:   # interleave modules rather than block one subject all day
            continue
        if band_of(c) == "untested":
            kind, mins, title, mode = "learn", 25, f"Learn {c['name']}", "teach"
        elif band_of(c) == "weak":
            kind, mins, title, mode = "practise", 25, f"Practise {c['name']}", "exam"
        else:
            kind, mins, title, mode = "recall", 15, f"Quick retrieval: {c['name']}", "revise"
        sid = f"{today}-{kind}-{c['name']}"
        sessions.append({"id": sid, "kind": kind, "title": title, "minutes": mins, "concept": c["name"], "module": c["module"],
                         "path": c["path"], "mode": mode, "why": "; ".join(why), "score": round(s, 2)})
        if sid not in skipped:
            used += mins
            per_module[c["module"]] = per_module.get(c["module"], 0) + 1
    for s in sessions:
        s["done"] = s["id"] in done
        s["skipped"] = s["id"] in skipped
    no_dates = sorted({c["module"] for c in concepts} - {d["module"] for d in deadlines})
    return {"date": str(today), "minutes": minutes, "planned": sum(s["minutes"] for s in sessions if not s["skipped"]),
            "sessions": sessions, "no_deadlines": no_dates}
