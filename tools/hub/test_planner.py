"""Run: uvx pytest -q tools/hub/test_planner.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import planner  # noqa: E402

TODAY = dt.date(2026, 10, 25)


def concept(name, module="CA", mastery=None, band="untested", due=False, gaps=(), prereqs=(), lecture="L01"):
    return {"name": name, "module": module, "mastery": mastery, "code": None, "band": band, "due": due, "days_since": 9,
            "gaps": list(gaps), "prereqs": list(prereqs), "lecture": lecture, "path": f"Modules/{module}/Concepts/{name}.md"}


def plan(cs, deadlines=(), due_cards=0, mistakes=(), minutes=120, done=(), skipped=()):
    return planner.build(cs, list(deadlines), due_cards, list(mistakes), set(), minutes, set(done), set(skipped), TODAY)


def test_fits_the_time_available():
    cs = [concept(f"T{i}") for i in range(10)]
    p = plan(cs, minutes=60)
    assert p["planned"] <= 65


def test_weak_topic_with_mistakes_beats_strong_topic():
    cs = [concept("Strong", mastery=90, band="strong"), concept("Weak", mastery=30, band="weak", gaps=["x"])]
    titles = [s["title"] for s in plan(cs, minutes=25)["sessions"]]
    assert titles == ["Practise Weak"]


def test_assessed_deadline_raises_its_module():
    cs = [concept("A", module="CA"), concept("B", module="Maths")]
    d = [{"module": "Maths", "name": "Maths exam", "days": 10, "weight": "100%"}]
    first = [s for s in plan(cs, deadlines=d, minutes=25)["sessions"] if s["kind"] == "learn"][0]
    assert first["concept"] == "B" and "Maths exam in 10 days" in first["why"]


def test_no_more_than_two_sessions_per_module_in_a_row():
    cs = [concept(f"CA{i}") for i in range(5)] + [concept("M1", module="Maths")]
    mods = [s["module"] for s in plan(cs, minutes=600)["sessions"]]
    assert mods.count("CA") == 2 and "Maths" in mods


def test_due_cards_and_mistakes_come_first():
    m = [{"status": "open", "retests": [], "repeats": 1}]
    kinds = [s["kind"] for s in plan([concept("A")], due_cards=40, mistakes=m)["sessions"]]
    assert kinds[:2] == ["cards", "mistakes"]


def test_skipped_sessions_free_up_time():
    cs = [concept(f"T{i}") for i in range(6)]
    first = plan(cs, minutes=50)
    skipped = {first["sessions"][0]["id"]}
    again = plan(cs, minutes=50, skipped=skipped)
    assert len([s for s in again["sessions"] if not s["skipped"]]) == len(first["sessions"])


def test_modules_without_dates_are_reported():
    assert plan([concept("A", module="IFP")])["no_deadlines"] == ["IFP"]


def test_confident_but_wrong_topic_is_prioritised():
    cs = [concept("Calm", module="CA"), concept("Trap", module="Maths")]
    r = [{"confidence": "sure", "marks": 0, "of": 2, "concepts": ["Trap"]}]
    first = [s for s in planner.build(cs, [], 0, [], set(), 25, set(), set(), TODAY, r)["sessions"] if s["kind"] == "learn"][0]
    assert first["concept"] == "Trap" and "sure" in first["why"]


def test_skill_session_on_spaced_days_only():
    sk = [{"id": "git", "name": "Git", "level": 0, "level_name": "Not started", "why": "x.", "unit": "", "evidence": []},
          {"id": "sql", "name": "SQL", "level": 1, "level_name": "Guided", "why": "y.", "unit": "", "evidence": []}]
    monday, tuesday = dt.date(2026, 10, 26), dt.date(2026, 10, 27)
    on = planner.build([], [], 0, [], set(), 120, set(), set(), monday, (), sk)
    off = planner.build([], [], 0, [], set(), 120, set(), set(), tuesday, (), sk)
    assert [s["title"] for s in on["sessions"]] == ["Skill: Git"]   # lowest level first
    assert off["sessions"] == []


def test_no_skill_session_right_before_an_assessment():
    sk = [{"id": "git", "name": "Git", "level": 0, "level_name": "Not started", "why": "x.", "unit": "", "evidence": []}]
    exam = [{"module": "CA", "name": "Formative", "days": 2, "weight": "0%"}]
    p = planner.build([], exam, 0, [], set(), 120, set(), set(), dt.date(2026, 10, 26), (), sk)
    assert not any(s["kind"] == "skill" for s in p["sessions"])


def test_heavier_assessment_pulls_harder():
    big, _ = planner.urgency("A", [{"module": "A", "name": "Exam", "days": 10, "weight": "100%"}])
    small, _ = planner.urgency("A", [{"module": "A", "name": "Assignment", "days": 10, "weight": "10%"}])
    practice, _ = planner.urgency("A", [{"module": "A", "name": "Formative", "days": 10, "weight": "0% (practice)"}])
    assert big > small > 1 and small >= practice > 1


def test_learner_model_estimate_and_fading_drive_the_plan():
    known = concept("Known", mastery=95, band="strong") | {"est": 55, "est_low": 40, "est_high": 70, "known": 85,
                                                           "fading": True, "evidence_days": 3}
    fresh = concept("Fresh", mastery=60, band="shaky") | {"est": 60, "est_low": 45, "est_high": 75, "known": 60,
                                                          "fading": False, "evidence_days": 3}
    s = plan([fresh, known], minutes=15)["sessions"]
    assert s[0]["concept"] == "Known" and "fading" in s[0]["why"] and "about 55% today" in s[0]["why"]
    weak_now = concept("Slipped", mastery=90, band="strong") | {"est": 40, "est_low": 30, "est_high": 50, "known": 80, "fading": True, "evidence_days": 2}
    assert plan([weak_now], minutes=25)["sessions"][0]["title"] == "Practise Slipped"      # planned by today's estimate, not the old number


def test_improving_mistakes_wait_two_days_before_the_next_retest():
    m = {"status": "improving", "retests": [{"date": str(TODAY - dt.timedelta(days=1)), "correct": True}], "repeats": 0}
    assert not any(s["kind"] == "mistakes" for s in plan([], mistakes=[m])["sessions"])
    m["retests"][0]["date"] = str(TODAY - dt.timedelta(days=2))
    assert any(s["kind"] == "mistakes" for s in plan([], mistakes=[m])["sessions"])


def test_learn_path_session_for_a_dated_exam():
    f = {"module": "Maths", "next": "Sets", "with_questions": 10,
         "pace": {"days": 30, "left": 40, "per_day": 2, "reviews": 0, "say": "40 topics to clear in 23 days: 2 a day."}}
    far = {"module": "CA", "next": "X", "with_questions": 5, "pace": {"days": 200, "left": 9, "per_day": 1, "reviews": 0, "say": "far"}}
    done = {"module": "ST", "next": "", "with_questions": 5, "pace": {"days": 20, "left": 0, "per_day": 0, "reviews": 0, "say": "done"}}
    s = [x for x in planner.build([], [], 0, [], set(), 120, set(), set(), TODAY, paths=[f, far, done])["sessions"] if x["kind"] == "path"]
    assert [x["title"] for x in s] == ["Learn path: clear 2 topics in Maths"] and "Next: Sets" in s[0]["why"] and s[0]["minutes"] == 30


def test_no_separate_catch_up_for_a_module_on_the_learn_path():
    f = {"module": "Maths", "next": "Sets", "with_questions": 10, "pace": {"days": 30, "left": 40, "per_day": 2, "reviews": 0, "say": "x"}}
    lecs = [{"name": "L1", "module": "Maths", "path": "a.md", "week": 1, "behind": 3}, {"name": "C1", "module": "CA", "path": "b.md", "week": 1, "behind": 2}]
    s = planner.build([], [], 0, [], set(), 120, set(), set(), TODAY, catchup=lecs, paths=[f])["sessions"]
    assert [x["kind"] for x in s] == ["path", "catchup"] and s[1]["module"] == "CA"


def test_the_last_two_days_before_an_exam_go_to_the_mistake_log_and_the_sheet():
    cs = [concept("A", module="Maths"), concept("B", module="ST")]
    d = [{"module": "Maths", "name": "Maths exam", "days": 2, "weight": "100%"},
         {"module": "ST", "name": "ST test", "days": 1, "weight": "50%"},
         {"module": "CA", "name": "CA coursework", "days": 1, "weight": "30%"}]
    p = planner.build(cs, d, 0, [], set(), 240, set(), set(), TODAY, sheet_modules=("Maths",))
    last = {s["module"]: s for s in p["sessions"] if s["id"].startswith(f"{TODAY}-lastday-")}
    assert set(last) == {"Maths", "ST"}                       # an exam or test, never coursework
    assert last["Maths"]["href"] == "#/notes-sheet?module=Maths" and "notes sheet" in last["Maths"]["title"]
    assert last["ST"]["href"] == "#/mistakes" and "sheet" not in last["ST"]["title"]
    far = planner.build(cs, [{"module": "Maths", "name": "Maths exam", "days": 9, "weight": "100%"}], 0, [], set(), 240, set(), set(), TODAY)
    assert not [s for s in far["sessions"] if "lastday" in s["id"]]
