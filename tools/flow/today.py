"""Today: what to do today, in order, as short blocks with time estimates (Flow's first tab).

Order (the brief): Prime for the next lectures -> Close-outs for lectures attended -> due Relearns -> the Review queue
(20-30 min across modules) -> this week's Practice target -> the weekend quiz -> the coding ladder (-> the mock
series and Beyond-uni tracks add theirs). A block is listed only when it has something to do; each is <= ~25 min
and starts with one press. Minutes come from the measured pace: the median seconds a question took in
results.jsonl over the last 30 days for that kind of block, else lecture.PACE (the measured medians it was set from).
"""
from __future__ import annotations

import datetime as dt
import statistics
from pathlib import Path

BLOCK_MAX_MIN = 25
REVIEW_Q = 30                # the Review queue's size (review.LIMIT): ~20-30 min
PRACTICE_TARGET = 60         # questions a week across the current units (Settings can change it: practice.json)
PRACTICE_BLOCK = 20
FALLBACK_S = {"prime": 30, "closeout": 40, "relearn": 35, "review": 45, "practice": 45, "quiz": 23, "ladder": 90}
SOURCES = {"prime": ("flow-prime",), "closeout": ("flow-closeout",), "relearn": ("flow-relearn", "flow-review"),
           "review": ("flow-review",), "practice": ("flow-practice",), "quiz": ("flow-quiz",),
           "ladder": ("flow-parsons", "flow-practice")}


def pace(rows: list[dict], kind: str, today: dt.date) -> float:
    """Median seconds per question for this kind of block (needs 10 timed answers in 30 days, else the default)."""
    from . import lecture
    cut = (today - dt.timedelta(days=30)).isoformat()
    xs = [float(r["seconds"]) for r in rows if r.get("seconds") and str(r.get("date", ""))[:10] >= cut
          and str(r.get("source", "")).startswith(SOURCES.get(kind, ("-",))) and 2 <= float(r["seconds"]) <= 900]
    if len(xs) >= 10:
        return statistics.median(xs)
    return FALLBACK_S.get(kind) or lecture.PACE["quiz"]


def _mins(n: int, sec: float) -> int:
    return max(1, round(n * sec / 60))


def week_practice(rows: list[dict], today: dt.date) -> int:
    wk = today.isocalendar()[:2]
    n = 0
    for r in rows:
        s = str(r.get("source", ""))
        if s.startswith("flow-practice") and not s.endswith("-why"):
            try:
                if dt.date.fromisoformat(str(r["date"])[:10]).isocalendar()[:2] == wk:
                    n += 1
            except (KeyError, ValueError):
                pass
    return n


def blocks(vault: Path, now: dt.date | None = None) -> dict:
    import results
    from . import ladder, loop, practice
    from . import parsons as parsons_store
    today = now or loop.today()
    rows = results.load(vault)
    st = loop.load(vault)
    pst = practice.load(vault)
    mods = [m["name"] for m in practice.active_modules(vault, pst | {"show_finished": False}) if not m["finished"]]
    out: list[dict] = []

    # 1. Prime: the next lecture of each unit (5 placement questions, zero weight)
    for m in mods:
        p = loop.prime_next(vault, m, st)
        if p:
            out.append({"id": f"prime|{m}|{p['lecture']}", "kind": "prime", "title": f"Prime: {p['lecture']}",
                        "module": m, "why": "A few questions before the lecture, so you know what to listen for (not marked).",
                        "minutes": _mins(loop.PRIME_N[1], pace(rows, "prime", today)),
                        "start": {"loop": "prime", "module": m, "lecture": p["lecture"]}})
    # 2. Close-outs for lectures attended
    for m in mods:
        for c in loop.closeouts_due(vault, m, st)[:2]:
            closed = st["closeout"].get(f"{m}|{c['lecture']}", {}).get("ideas", {})
            try:
                n = min(loop.CLOSEOUT_Q, sum(i["need"] for i in loop.lecture_ideas(vault, m, c["lecture"]) if i["id"] not in closed))
            except Exception:
                n = loop.CLOSEOUT_Q
            if not n:
                continue
            out.append({"id": f"closeout|{m}|{c['lecture']}", "kind": "closeout", "title": f"Close-out: {c['lecture']}",
                        "module": m, "why": f"Attended {c['attended']}: lock it in the same day, each idea to criterion.",
                        "minutes": min(BLOCK_MAX_MIN, _mins(n, pace(rows, "closeout", today))),
                        "start": {"loop": "closeout", "module": m, "lecture": c["lecture"]}})
    # 3. Relearns due (days 2-3 / 7 / 14-21 after a close-out)
    for m in mods:
        n = len(loop.relearn_due(st, today, m))
        if n:
            out.append({"id": f"relearn|{m}", "kind": "relearn", "title": f"Relearn: {n} idea{'s' if n != 1 else ''}",
                        "module": m, "why": "Spaced re-checks of what you closed out, before it fades.",
                        "minutes": min(BLOCK_MAX_MIN, _mins(n, pace(rows, "relearn", today))),
                        "start": {"loop": "relearn", "module": m}})
    # 4. Review queue across modules
    try:
        from . import review
        n = min(REVIEW_Q, len(review.build(vault, "*")))
    except Exception:
        n = 0
    if n:
        out.append({"id": "review", "kind": "review", "title": f"Review: {n} due", "module": "",
                    "why": "Due flashcards, ideas and mistake re-tests, mixed across your units.",
                    "minutes": min(30, _mins(n, pace(rows, "review", today))), "start": {"mode": "review"}})
    # 5. This week's Practice target
    target = int(pst.get("weekly_target") or PRACTICE_TARGET)
    done = week_practice(rows, today)
    if mods and done < target:
        n = min(PRACTICE_BLOCK, target - done)
        n = 10 if n <= 10 else 20
        out.append({"id": "practice", "kind": "practice", "title": f"Practice: {n} questions", "module": mods[0],
                    "why": f"{done} of this week's {target} done.", "progress": [done, target],
                    "minutes": min(BLOCK_MAX_MIN, _mins(n, pace(rows, "practice", today))),
                    "start": {"practice": {"module": mods[0], "scope": "all", "n": n, "filter": "unused"}}})
    # 6. Weekend quiz (Sat / Sun, once a week per unit)
    if today.weekday() >= 5:
        for m in mods:
            if not loop.quiz_done_this_week(st, m):
                out.append({"id": f"quiz|{m}", "kind": "quiz", "title": f"Weekly quiz: {m}", "module": m,
                            "why": "Timed, 60% this week and 40% earlier weeks.",
                            "minutes": _mins(loop.QUIZ_N, pace(rows, "quiz", today)), "start": {"loop": "quiz", "module": m}})
    # 7. Coding ladder: the first programming topic of a current unit whose ladder isn't done
    for m in mods:
        for r in practice.topic_rows(vault, m, pst):
            if not parsons_store.for_topic(vault, m, r["topic"]):
                continue
            s = ladder.status(vault, m, r["topic"], rows)
            if s["done"]:
                continue
            rung = next(x for x in s["rungs"] if x["id"] == s["next"])
            out.append({"id": f"ladder|{m}|{r['topic']}", "kind": "ladder", "title": f"Coding ladder: {r['topic']}",
                        "module": m, "why": f"Next: {rung['label']} ({rung['have']}/{rung['need']}).",
                        "minutes": min(BLOCK_MAX_MIN, _mins(max(1, rung["need"] - rung["have"]), pace(rows, "ladder", today))),
                        "start": {"practice": {"module": m, "scope": "all", "n": 10, "filter": "all", "topics": [r["topic"]]}}})
            break
    # the mock series (Phase 6) and Beyond-uni tracks (Phase 7) add theirs: module.today_blocks(vault, today, rows)
    import importlib
    for name in EXTRA:
        try:
            out.extend(importlib.import_module(f"flow.{name}").today_blocks(vault, today, rows))
        except ModuleNotFoundError:
            pass
        except Exception as e:   # a broken extra must never hide the day
            print("flow today:", name, e)
    return {"date": today.isoformat(), "blocks": out, "minutes": sum(b["minutes"] for b in out)}


EXTRA = ("mockseries", "tracks")
