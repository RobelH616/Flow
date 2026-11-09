"""Run: uvx pytest -q tools/test_forecast.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from learner import forecast  # noqa: E402

TODAY = dt.date(2026, 11, 10)


def path(names, cleared=0, reviews=()):
    return {"topics": [{"name": n} for n in names], "total": len(names), "cleared": cleared, "reviews": list(reviews)}


def t(now=None, low=None, high=None):
    return {"now": now, "low": low, "high": high}


def test_nothing_tested_gives_a_wide_range_from_chance_and_says_not_enough():
    f = forecast.forecast(path("ABCD"), {n: t() for n in "ABCD"})
    assert (f["low"], f["high"], f["tested"], f["enough"], f["on_tested"]) == (25, 25, 0, False, None)


def test_range_narrows_as_more_is_tested():
    topics = {"A": t(0.8, 0.7, 0.9), "B": t(), "C": t(), "D": t()}
    few = forecast.forecast(path("ABCD"), topics)
    assert few["low"] == round(100 * (0.7 + 3 * 0.25) / 4) and few["high"] == 90 and not few["enough"] and few["on_tested"] == 80
    topics |= {"B": t(0.8, 0.7, 0.9), "C": t(0.6, 0.5, 0.7)}
    more = forecast.forecast(path("ABCD"), topics)
    assert more["high"] - more["low"] < few["high"] - few["low"] and more["enough"] and more["coverage"] == 0.75
    assert more["costing"] == ["C"]


def test_pace_is_what_is_left_over_the_days_before_the_final_week():
    p = forecast.pace(path([str(i) for i in range(50)], cleared=8), dt.date(2026, 12, 14), TODAY)
    assert (p["days"], p["left"], p["learn_days"], p["per_day"], p["tight"]) == (34, 42, 27, 2, False)
    assert "2 a day" in p["say"]
    behind = forecast.pace(path([str(i) for i in range(50)], cleared=8), dt.date(2026, 11, 24), TODAY)
    assert behind["per_day"] == 6 and behind["tight"] and "test out" in behind["say"]


def test_pace_in_the_final_week_and_when_done_and_without_a_date():
    last = forecast.pace(path("ABCD", cleared=1), dt.date(2026, 11, 14), TODAY)
    assert last["final_week"] and "do mocks" in last["say"]
    done = forecast.pace(path("ABCD", cleared=4, reviews=["A"]), dt.date(2026, 12, 14), TODAY)
    assert done["per_day"] == 0 and "Every topic is cleared" in done["say"]
    assert forecast.pace(path("AB"), None, TODAY) is None and forecast.pace(path("AB"), dt.date(2026, 11, 1), TODAY) is None
