"""Phase 5: Today (flow/today.py): blocks in the brief's order, minutes from the measured pace, only blocks that do
something, the weekly practice target and the weekend quiz."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import loop, practice, review, today  # noqa: E402
from test_flow_practice import M, T1, make_vault, setup_function  # noqa: E402,F401

MON, SAT = dt.date(2027, 1, 4), dt.date(2027, 1, 9)


def _v(tmp_path, monkeypatch, review_n=0):
    v = make_vault(tmp_path)
    monkeypatch.setenv("FLOW_NOW", "2027-01-04T10:00")
    monkeypatch.setattr(review, "build", lambda vault, module="*", limit=30: [{}] * review_n)
    monkeypatch.setattr(loop, "lecture_ideas", lambda vault, m, lec: [{"id": "a", "topic": T1, "label": "x", "need": 3},
                                                                       {"id": "b", "topic": T1, "label": "y", "need": 2}])
    return v


def kinds(d):
    return [b["kind"] for b in d["blocks"]]


def test_order_and_only_blocks_with_something_to_do(tmp_path, monkeypatch):
    v = _v(tmp_path, monkeypatch, review_n=12)
    lec = v / "Modules" / M / "Lectures" / "L02 Numbers.md"
    lec.write_text(lec.read_text().replace("week: 2", "week: 2\nattended: 2027-01-04"))
    st = loop.load(v)
    loop.add_relearn(st, {"id": "z", "topic": T1}, M, MON - dt.timedelta(days=2))
    loop.save(v, st)
    d = today.blocks(v, MON)
    assert kinds(d) == ["prime", "closeout", "relearn", "review", "practice"]   # no quiz on a Monday, no ladder (no Parsons)
    assert d["blocks"][0]["start"] == {"loop": "prime", "module": M, "lecture": "L03 Kmaps"}
    assert d["blocks"][1]["minutes"] == round(5 * 40 / 60)                     # 5 questions to criterion at the default pace
    assert all(b["minutes"] <= 30 for b in d["blocks"]) and d["minutes"] == sum(b["minutes"] for b in d["blocks"])


def test_nothing_due_means_no_blocks(tmp_path, monkeypatch):
    v = _v(tmp_path, monkeypatch)
    for f in (v / "Modules" / M / "Lectures").glob("*.md"):
        f.write_text(f.read_text().replace("term: TB1", "term: TB1\nstudied: 2027-01-01"))
    pst = practice.load(v)
    pst["weekly_target"] = 1
    practice.save(v, pst)
    rows = v / "Progress" / "results.jsonl"
    rows.parent.mkdir(exist_ok=True)
    rows.write_text(json.dumps({"date": "2027-01-04", "source": "flow-practice", "module": M, "concepts": [T1], "marks": 1, "of": 1}) + "\n")
    assert today.blocks(v, MON)["blocks"] == []


def test_minutes_use_the_measured_pace(tmp_path, monkeypatch):
    v = _v(tmp_path, monkeypatch, review_n=20)
    rows = [{"date": "2027-01-03", "source": "flow-review", "seconds": 90} for _ in range(12)]
    assert today.pace(rows, "review", MON) == 90
    assert today.pace(rows[:5], "review", MON) == today.FALLBACK_S["review"]   # too few: the default
    p = v / "Progress" / "results.jsonl"
    p.parent.mkdir(exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    rv = next(b for b in today.blocks(v, MON)["blocks"] if b["kind"] == "review")
    assert rv["minutes"] == 30   # 20 x 90 s = 30 min (the review block's cap)


def test_weekend_quiz_only_at_the_weekend_and_until_done(tmp_path, monkeypatch):
    v = _v(tmp_path, monkeypatch)
    assert "quiz" not in kinds(today.blocks(v, MON))
    assert "quiz" in kinds(today.blocks(v, SAT))
    st = loop.load(v)
    y, w, _ = SAT.isocalendar()
    st["quizzes"][f"{M}|{y}-W{w:02d}"] = {"pct": 80}
    loop.save(v, st)
    monkeypatch.setenv("FLOW_NOW", "2027-01-09T10:00")
    assert "quiz" not in kinds(today.blocks(v, SAT))


def test_practice_target_counts_this_weeks_practice(tmp_path, monkeypatch):
    rows = [{"date": "2027-01-04", "source": "flow-practice"}, {"date": "2027-01-05", "source": "flow-practice-timed"},
            {"date": "2027-01-05", "source": "flow-practice-why"}, {"date": "2027-01-01", "source": "flow-practice"}]
    assert today.week_practice(rows, dt.date(2027, 1, 6)) == 2


def test_finished_units_get_no_blocks(tmp_path, monkeypatch):
    v = _v(tmp_path, monkeypatch)
    ma = v / "Modules" / "Mathematics A" / "Lectures"
    ma.mkdir(parents=True)
    ma.joinpath("01 Sets.md").write_text("---\nweek: 2\nterm: TB1\nattended: 2027-01-04\n---\n# 01\n")
    assert all(b["module"] != "Mathematics A" for b in today.blocks(v, MON)["blocks"])
