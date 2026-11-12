"""The 0-5 skill level of each topic: one more way of reading the learner model, never a second record.

Nothing here is stored. A level is computed from the same evidence as the model's estimate (marked answers, with
how each was earned), so it can't drift from it, and a tutor can't raise it by saying so.

    0  unaware            no evidence, and its lecture isn't ticked as studied
    1  heard of it        the lecture is studied or something on it was answered, but too little to estimate
    2  can follow along   estimated under 50% today
    3  can do with help   50% or more today, but not yet shown independently (or the proof below is missing)
    4  independent        80% or more today AND at least CHECKS good answers on SEPARATE days, at least one of them
                          unprompted recall (a drill, mock or paper; or a tutor question asked cold, not straight
                          after being told), with no failed re-test since
    5  can teach it       level 4 AND an edge-case question answered well AND a teach-back that passed

"Today" includes forgetting, so a level falls by itself as a topic fades. A failed unannounced re-test wipes the
proof: the two good answers on separate days have to be earned again after it.

The scale and the rules "a level rises only after 2+ independent checks, one of them unprompted recall" and "a failed
review lowers it" are from Jane Street's socratic-tutor skill (janestreet/agent_skills, MIT). Everything else (the
estimate with forgetting, separate days, what counts as unprompted) is this hub's learner model. No code was copied.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from . import model
from .events import Evidence

NAMES = ["unaware", "heard of it", "can follow along", "can do with help", "independent", "can teach it"]
CHECKS = 2             # good answers on separate days needed for level 4
GOOD = 0.8             # an answer scoring this share of its marks or more is a good one
FAILED = 0.6           # a re-test scoring under this has failed
RETEST_AFTER = 5       # days since a topic was last checked before an unannounced re-test is worth asking
FINAL_PASS = 0.8       # share of the final mixed test's marks needed to pass (and no subskill at zero)
UNAIDED = ("exam", "drill")          # from memory by construction
CHECKED = ("exam", "drill", "tutor")  # what counts as a check at all (not a retry of the same question, not a flashcard)


def unprompted(e: Evidence) -> bool:
    return e.kind in UNAIDED or (e.kind == "tutor" and e.recall == "unprompted")


def level(t: dict, evidence: list[Evidence], seen: bool = False) -> dict:
    """One topic: {level, name, why, need}. `t` is the topic's estimate from model.estimate/build."""
    ev = sorted((e for e in evidence if e.kind in CHECKED), key=lambda e: e.when)
    fails = [e for e in ev if e.check == "retest" and e.score < FAILED]
    since = [e for e in ev if not fails or e.when > fails[-1].when]
    good = [e for e in since if e.score >= GOOD]
    days = sorted({e.day for e in good})
    recalled = any(unprompted(e) for e in good)
    now = t.get("now")

    def out(n: int, why: str, need: str) -> dict:
        return {"level": n, "name": NAMES[n], "why": why, "need": need}

    if now is None:
        if seen or evidence:
            return out(1, "met, but not enough marked answers to estimate", "answer a few questions on it")
        return out(0, "nothing studied or answered yet", "study its lecture, then take the placement questions")
    pct = f"{round(100 * now)}% today"
    if now < model.WEAK:
        return out(2, pct, "get to 50%: work through it with the tutor")
    proof = []
    if len(days) < CHECKS:
        left = CHECKS - len(days)
        proof.append(f"{left} more good answer{'s' if left != 1 else ''} on {'a separate day' if left == 1 else 'separate days'}")
    if not recalled:
        proof.append("one answer from memory (a drill, or a question asked cold)")
    if fails and proof:
        proof.insert(0, f"it failed a re-test on {fails[-1].day.isoformat()}, so the proof starts again")
    if now < model.STRONG or proof:
        need = ([f"reach 80% (now {round(100 * now)}%)"] if now < model.STRONG else []) + proof
        return out(3, pct + (f", {len(days)} good day{'s' if len(days) != 1 else ''} of {CHECKS}" if now >= model.STRONG else ""),
                   "; ".join(need))
    edge = any(e.check == "edge" for e in good)
    taught = any(e.check == "teach" for e in good)
    if edge and taught:
        return out(5, f"{pct}, edge case and teach-back passed", "keep it: it will be re-tested without warning")
    need = [x for x, have in (("an edge-case question", edge), ("a teach-back that passes", taught)) if not have]
    return out(4, f"{pct}, {len(days)} good days, recalled unprompted", "for level 5: " + " and ".join(need))


def studied_topics(vault: Path) -> set[str]:
    """Topics listed by a lecture the student has ticked as studied."""
    out: set[str] = set()
    for p in vault.glob("Modules/*/Lectures/*.md"):
        t = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^studied:\s*\S", t, re.M):
            sec = re.search(r"## Concepts covered\n(.*?)(?:\n## |\Z)", t, re.S)
            out.update(model.LINK.findall(sec.group(1)) if sec else [])
    return out


def all_levels(vault: Path, m: dict, evidence: list[Evidence]) -> dict[str, dict]:
    by: dict[str, list[Evidence]] = {}
    for e in evidence:
        by.setdefault(e.topic, []).append(e)
    seen = studied_topics(vault)
    return {n: level(t, by.get(n, []), n in seen) for n, t in m["topics"].items()}


def bar(n: int) -> str:
    return "█" * (2 * n) + "░" * (2 * (5 - n))


def skill_map(levels: dict[str, dict], names: list[str], focus: str = "") -> str:
    """The map the tutor shows after a level changes: one line per topic, from the code, not from the tutor."""
    width = max((len(n) for n in names if n in levels), default=0)
    return "\n".join(f"{n:<{width}}  {bar(levels[n]['level'])} {levels[n]['level']}/5 {levels[n]['name']}"
                     + (f"  (next: {levels[n]['need']})" if levels[n]["level"] < 5 else "")
                     + ("  <- current focus" if n == focus else "") for n in names if n in levels)


def retests(m: dict, levels: dict[str, dict], module: str = "", today: dt.date | None = None, n: int = 2,
            exclude: tuple[str, ...] = ()) -> list[dict]:
    """Topics worth an unannounced re-test now: once known (level 3+ or fading), not checked for RETEST_AFTER days
    or already past their due date; the ones most likely forgotten first."""
    today = today or dt.date.today()
    out = []
    for name, t in m["topics"].items():
        if (module and t["module"] != module) or name in exclude or t.get("now") is None or not t.get("last"):
            continue
        ago = (today - dt.date.fromisoformat(t["last"])).days
        if ago < 1 or (t.get("known") or 0) < model.WEAK:
            continue
        if levels[name]["level"] >= 3 or t["fading"]:
            if ago >= RETEST_AFTER or t["due"] <= today.isoformat():
                out.append({"topic": name, "level": levels[name]["level"], "days": ago, "retention": t["retention"]})
    return sorted(out, key=lambda r: (r["retention"], -r["days"]))[:n]


def final_result(rows: list[dict], topics: list[str], day: str) -> dict:
    """The final mixed test, decided here: results rows logged today with check=final. It passes with FINAL_PASS of
    the marks overall, every topic asked at least once, and no topic at zero."""
    mine = [r for r in rows if r.get("check") == "final" and r.get("date", "")[:10] == day and set(r.get("concepts") or []) & set(topics)]
    got, of = sum(r["marks"] for r in mine), sum(r["of"] for r in mine)
    # each topic needs a question of its own; the integrative problem doesn't stand in for one
    per = {t: [r for r in mine if set(r["concepts"]) & set(topics) == {t}] for t in topics}
    missing = [t for t, rs in per.items() if not rs]
    zero = [t for t, rs in per.items() if rs and sum(r["marks"] for r in rs) == 0]
    integrative = any(len(set(r["concepts"]) & set(topics)) >= 2 for r in mine) or len(topics) == 1
    share = got / of if of else 0.0
    passed = bool(mine) and share >= FINAL_PASS and not missing and not zero and integrative
    why = [f"{got:g}/{of:g} marks ({round(100 * share)}%, {round(100 * FINAL_PASS)}% needed)"]
    if missing:
        why.append("not yet asked: " + ", ".join(missing))
    if zero:
        why.append("no marks on: " + ", ".join(zero))
    if not integrative:
        why.append("no integrative question yet (one logged with two or more of the topics)")
    return {"passed": passed, "marks": got, "of": of, "missing": missing, "zero": zero, "why": "; ".join(why)}
