import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cram  # noqa: E402

TODAY = dt.date(2026, 12, 4)


def lecs(prefix, n, topics=4, studied=0):
    return [{"name": f"{prefix}{i:02d}", "path": f"Modules/X/Lectures/{prefix}{i:02d}.md", "term": "TB1",
             "studied": "2026-12-01" if i < studied else "", "concepts": [f"{prefix}{i}-{k}" for k in range(topics)]}
            for i in range(n)]


def cfg(**kw):
    c = cram.load_settings(Path("/nonexistent"))
    c.update(kw)
    return c


def items(p, kind, module=None):
    return [(d["date"], i) for d in p["days"] for i in d["items"] if i["kind"] == kind and (module is None or i["module"] == module)]


def test_everything_learnt_by_learn_by_and_in_order():
    mods = {cram.ST: lecs("W", 10), cram.MA: lecs("M", 11), cram.IFP: lecs("C", 35)}
    p = cram.plan(mods, cfg(), TODAY)
    for m, s in p["modules"].items():
        assert s["on_track"], m
        got = [i["lecture"] for _, i in items(p, "learn", m)]
        assert got == [l["name"] for l in mods[m]]          # teaching order, nothing skipped
    assert all(d <= "2026-12-13" for d, _ in items(p, "learn"))
    assert cram.CA not in p["modules"]                      # left out of the December plan


def test_parallel_weights_until_wed_9():
    mods = {cram.ST: lecs("W", 10), cram.MA: lecs("M", 11), cram.IFP: lecs("C", 35)}
    p = cram.plan(mods, cfg(), TODAY)
    first = p["days"][1]   # Sat 5 Dec: all three modules learn in parallel, Software Tools most
    mins = {m: sum(i["minutes"] for i in first["items"] if i["module"] == m) for m in mods}
    assert all(mins[m] > 0 for m in mods)
    assert mins[cram.ST] >= mins[cram.MA] >= mins[cram.IFP]


def test_studied_lectures_drop_out_and_practice_starts_when_learnt():
    mods = {cram.ST: lecs("W", 3, studied=3), cram.MA: lecs("M", 2), cram.IFP: lecs("C", 2)}
    p = cram.plan(mods, cfg(), TODAY)
    assert not items(p, "learn", cram.ST)
    assert items(p, "practice", cram.ST)[0][0] == "2026-12-04"
    assert all(d < "2026-12-10" or i["what"].startswith("Warm-up") for d, i in items(p, "practice", cram.ST))


def test_exam_days_and_safety_date():
    mods = {cram.ST: lecs("W", 1), cram.MA: lecs("M", 1), cram.IFP: lecs("C", 1)}
    p = cram.plan(mods, cfg(), TODAY)
    day = {d["date"]: d for d in p["days"]}
    assert day["2026-12-10"]["cap"] == 300 and cram.ST in day["2026-12-10"]["exams"]
    assert any(i.get("safe") for i in day["2026-12-16"]["items"])
    assert cram.MA in day["2026-12-17"]["exams"] and cram.IFP in day["2026-12-18"]["exams"]
    assert p["days"][-1]["date"] == "2026-12-18"


def test_tonight_only_gets_the_evening_and_days_off():
    mods = {cram.ST: lecs("W", 10), cram.MA: lecs("M", 11), cram.IFP: lecs("C", 35)}
    p = cram.plan(mods, cfg(days_off=["2026-12-05"]), TODAY, now=dt.datetime(2026, 12, 4, 21, 30))
    assert p["days"][0]["cap"] == 120
    assert p["days"][1]["cap"] == 0 and not p["days"][1]["items"]


def test_behind_is_reported():
    mods = {cram.ST: lecs("W", 10), cram.MA: lecs("M", 11), cram.IFP: lecs("C", 60, topics=10)}
    p = cram.plan(mods, cfg(), TODAY)
    assert not p["modules"][cram.IFP]["on_track"]
    assert any(i.get("late") for _, i in items(p, "learn", cram.IFP))


def test_fixes_come_first_today():
    mods = {cram.ST: lecs("W", 2), cram.MA: lecs("M", 2), cram.IFP: lecs("C", 2)}
    p = cram.plan(mods, cfg(), TODAY, fixes=[{"module": cram.ST, "topic": "Pipes", "path": "x.md"}])
    assert [i for i in p["days"][0]["items"] if i["kind"] != "exam"][0]["kind"] == "fix"
    assert "Re-learn [[Pipes]]" in cram.note(p)
