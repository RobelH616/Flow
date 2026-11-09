"""Where the student would land if the exam were today, and the pace needed to be ready in time.

Both are deliberately blunt about what isn't known. The forecast is a RANGE: its low end assumes every untested
topic scores at chance and every tested one at the bottom of its range; its high end assumes untested topics go as
well as the tested ones do at the top of theirs. With little tested the range is wide, which is the honest answer.

The pace is recomputed from what is left every time it is asked for, so falling behind simply raises tomorrow's
number: there is no schedule to drift out of date.
"""
from __future__ import annotations

import datetime as dt
import math

CHANCE = 0.25        # four-option multiple choice
RESERVE_DAYS = 7     # the last week before an exam is for mocks and review, not new topics
ENOUGH_COVERAGE = 0.5
MAX_PER_DAY = 4      # more new topics a day than this is not a plan


def forecast(path: dict, topics: dict[str, dict]) -> dict:
    """path = learner.path.build(...); topics = the learner model's topics."""
    names = [r["name"] for r in path["topics"]]
    tested = [topics[n] for n in names if topics[n]["now"] is not None]
    n, k = len(names), len(tested)
    if not n:
        return {"topics": 0, "tested": 0, "coverage": 0, "enough": False, "on_tested": None, "low": None, "high": None, "mid": None}
    on_tested = sum(t["now"] for t in tested) / k if k else None
    high_untested = max(CHANCE, sum(t["high"] for t in tested) / k) if k else CHANCE
    low = (sum(t["low"] for t in tested) + (n - k) * CHANCE) / n
    high = (sum(t["high"] for t in tested) + (n - k) * high_untested) / n
    out = {"topics": n, "tested": k, "coverage": round(k / n, 2), "enough": k / n >= ENOUGH_COVERAGE,
           "on_tested": None if on_tested is None else round(100 * on_tested),
           "low": round(100 * low), "high": round(100 * high), "mid": round(50 * (low + high))}
    weakest = sorted(tested, key=lambda t: t["now"])[:3]
    out["costing"] = [n for n in names if topics[n] in weakest and topics[n]["now"] < 0.8]
    return out


def pace(path: dict, exam: dt.date | None, today: dt.date | None = None) -> dict | None:
    """Topics to clear per day to have the whole path cleared a week before the exam."""
    if not exam:
        return None
    today = today or dt.date.today()
    days = (exam - today).days
    if days < 0:
        return None
    left = path["total"] - path["cleared"]
    learn_days = max(1, days - RESERVE_DAYS)
    per_day = left / learn_days
    return {"exam": exam.isoformat(), "days": days, "left": left, "learn_days": learn_days,
            "per_day": math.ceil(per_day) if left else 0, "exact": round(per_day, 1),
            "reviews": len(path["reviews"]), "tight": per_day > MAX_PER_DAY,
            "final_week": days <= RESERVE_DAYS,
            "say": say(left, days, learn_days, per_day, len(path["reviews"]))}


def say(left: int, days: int, learn_days: int, per_day: float, reviews: int) -> str:
    if not left:
        return f"Every topic is cleared with {days} days to go: keep them secured with drills and mocks."
    if days <= RESERVE_DAYS:
        return (f"{days} days to go and {left} topics still not cleared: do mocks, and clear the ones that cost you marks "
                "rather than trying to cover everything.")
    need = math.ceil(per_day)
    line = f"{left} topics to clear in {learn_days} days (keeping the last week for mocks): {need} a day."
    if per_day > MAX_PER_DAY:
        line += f" That is more than {MAX_PER_DAY} a day, so test out of what you already know first and put the time into the rest."
    if reviews:
        line += f" {reviews} cleared topic{'s are' if reviews != 1 else ' is'} slipping: review those first."
    return line
