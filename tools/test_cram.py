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
        assert sorted(got) == sorted(l["name"] for l in mods[m])          # nothing skipped
    assert all(d <= "2026-12-13" for d, _ in items(p, "learn"))
    assert cram.CA not in p["modules"]                      # left out of the December plan


def test_parallel_by_learning_left_per_day():
    mods = {cram.ST: lecs("W", 10), cram.MA: lecs("M", 11), cram.IFP: lecs("C", 35)}
    p = cram.plan(mods, cfg(), TODAY)
    first = p["days"][1]   # Sat 5 Dec: all three learn in parallel, each by what it has left per day to its learn-by
    mins = {m: sum(i["minutes"] for i in first["items"] if i["module"] == m) for m in mods}
    assert all(mins[m] > 0 for m in mods)
    assert p["modules"][cram.ST]["finish"] <= "2026-12-07"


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
    assert day["2026-12-10"]["cap"] == 360 and cram.ST in day["2026-12-10"]["exams"]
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


def test_haskell_and_c_in_parallel():
    mods = {cram.ST: lecs("W", 2), cram.MA: lecs("M", 2), cram.IFP: lecs("C", 6) + lecs("F", 3)}
    p = cram.plan(mods, cfg(), TODAY)
    got = [i["lecture"] for _, i in items(p, "learn", cram.IFP)]
    assert got[:4] == ["F00", "C00", "C01", "F01"]               # alternating by share of minutes, each strand in order
    assert [g for g in got if g[0] == "F"] == ["F00", "F01", "F02"]
    half = got[: len(got) // 2]
    assert sum(g[0] == "F" for g in half) in (1, 2)              # Haskell isn't left to the end


def test_work_already_done_counts_as_in_progress(tmp_path):
    """2026-12-05: topics explained, tested or opened count; the lecture is in progress (never ticked for you),
    only its uncovered topics are timed, and a lecture with every topic covered just needs the check and Done."""
    cfg = cram.load_settings(tmp_path)
    ls = [{"name": "C01 A", "path": "a.md", "term": "TB1", "studied": "", "order": "01", "concepts": ["X", "Y"]},
          {"name": "C02 B", "path": "b.md", "term": "TB1", "studied": "", "order": "02", "concepts": ["P", "Q", "R", "S"]},
          {"name": "C03 C", "path": "c.md", "term": "TB1", "studied": "", "order": "03", "concepts": ["T"]}]
    items = cram.lecture_items("M", ls, cfg, {"X", "Y", "Q"})
    assert [i["status"] for i in items] == ["finish", "in progress", "new"]
    assert items[1]["todo"] == ["P", "R", "S"] and items[1]["done"] == ["Q"]
    assert items[1]["minutes"] == 3 * cfg["min_per_concept"] + cfg["check_min"]
    # 2026-12-06: only ticked Done or tested counts; opened or explained doesn't; nothing before fresh_start counts
    (tmp_path / "Saved" / "Explanations").mkdir(parents=True)
    (tmp_path / "Saved" / "Explanations" / "X.md").write_text("x", encoding="utf-8")
    (tmp_path / "Progress").mkdir()
    (tmp_path / "Progress" / "results.jsonl").write_text('{"date": "2026-12-04 20:00", "concepts": ["Y"], "marks": 1, "of": 1}\n'
                                                       '{"date": "2026-12-06 09:00", "concepts": ["R"], "marks": 2, "of": 3}\n'
                                                       # 2026-12-07: a failed test (1/3) doesn't count as done
                                                       '{"date": "2026-12-06 09:00", "concepts": ["P"], "marks": 1, "of": 1}\n'
                                                       '{"date": "2026-12-06 09:01", "concepts": ["P"], "marks": 0, "of": 1}\n'
                                                       '{"date": "2026-12-06 09:02", "concepts": ["P"], "marks": 0, "of": 1}\n', encoding="utf-8")
    cram.mark_seen("Q", tmp_path)
    cram.mark_done("S", vault=tmp_path, when=cram.dt.datetime(2026, 12, 6, 10, 0))
    cov = cram.covered(tmp_path)
    assert set(cov) == {"Y", "R", "S"} and cov["Y"]["how"] == ["tested"] and cov["S"]["how"] == ["done"]
    cram.save_settings({"fresh_start": "2026-12-06 02:30"}, tmp_path)
    assert set(cram.covered(tmp_path)) == {"R", "S"}
    cram.mark_done("S", False, tmp_path)
    assert set(cram.covered(tmp_path)) == {"R"}


def test_deadline_driven_split_finishes_st_in_three_days(tmp_path):
    cfg = cram.load_settings(tmp_path)
    mods = {}
    for m, pre, n in ((cram.ST, "W", 10), (cram.MA, "M", 11), (cram.IFP, "C", 20)):
        mods[m] = [{"name": f"{pre}{i:02d} L", "path": f"{pre}{i}.md", "term": "TB1", "studied": "", "order": f"{i:02d}",
                    "concepts": [f"{pre}{i}-{k}" for k in range(4)]} for i in range(n)]
    p = cram.plan(mods, cfg, dt.date(2026, 12, 5))
    assert p["modules"][cram.ST]["finish"] <= "2026-12-07"
    assert p["modules"][cram.MA]["finish"] <= "2026-12-11" and p["modules"][cram.IFP]["finish"] <= "2026-12-11"
