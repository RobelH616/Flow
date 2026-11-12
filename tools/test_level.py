"""Run: uvx pytest -q -p no:cacheprovider tools/test_level.py"""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import results  # noqa: E402
from learner import cli, events, level, model  # noqa: E402
from learner.events import Evidence  # noqa: E402

TODAY = dt.date(2026, 11, 10)


def ev(days_ago, score, kind="tutor", recall="", check="", hour=10, topic="T"):
    when = dt.datetime.combine(TODAY - dt.timedelta(days=days_ago), dt.time(hour))
    return Evidence(topic, when, score, events.WEIGHTS[kind], kind, "test", "", recall, check)


def lv(evidence, seen=False):
    return level.level(model.estimate(evidence, TODAY), evidence, seen)


def test_nothing_at_all_is_level_0_and_a_studied_lecture_is_level_1():
    assert lv([])["level"] == 0
    assert lv([], seen=True)["level"] == 1
    assert lv([ev(0, 1.0, kind="card")])["level"] == 1   # one flashcard: met it, no estimate


def test_under_half_is_level_2():
    got = lv([ev(1, 0.0, kind="drill"), ev(0, 0.0, kind="drill"), ev(0, 1.0, kind="drill", hour=11)])
    assert got["level"] == 2 and "50%" in got["need"]


def test_many_right_answers_in_one_sitting_stay_at_level_3():
    one_day = [ev(0, 1.0, kind="drill", hour=h) for h in range(9, 17)]
    got = lv(one_day)
    assert got["level"] == 3 and "separate day" in got["need"]


def test_level_4_needs_two_separate_days_and_one_answer_from_memory():
    told = [ev(d, 1.0, recall="prompted", hour=h) for d in (6, 4, 2, 0) for h in (10, 11, 12)]
    assert model.estimate(told, TODAY)["now"] >= model.STRONG
    got = lv(told)
    assert got["level"] == 3 and "from memory" in got["need"]          # always straight after being told
    assert lv(told + [ev(0, 1.0, recall="unprompted", hour=14)])["level"] == 4
    assert lv([ev(d, 1.0, kind="drill", hour=h) for d in (6, 4, 2, 0) for h in (10, 11)])["level"] == 4   # drills are from memory


def test_a_tutor_cannot_reach_level_4_with_unrecorded_recall():
    plain = [ev(d, 1.0, hour=h) for d in (6, 4, 2, 0) for h in (10, 11, 12)]   # tutor answers with no --recall given
    assert lv(plain)["level"] == 3


def test_forgetting_lowers_the_level_without_any_new_answer():
    good = [ev(d, 1.0, kind="drill", hour=h) for d in (6, 4, 2) for h in (10, 11, 12)]
    assert lv(good)["level"] == 4
    old = [Evidence(e.topic, e.when - dt.timedelta(days=120), e.score, e.weight, e.kind, e.source, "", e.recall, e.check) for e in good]
    assert lv(old)["level"] < 4


def test_a_failed_retest_wipes_the_proof_until_it_is_earned_again():
    good = [ev(d, 1.0, kind="drill", hour=h) for d in (9, 7, 5) for h in (10, 11, 12)]
    assert lv(good)["level"] == 4
    failed = good + [ev(3, 0.0, recall="unprompted", check="retest")]
    got = lv(failed)
    assert got["level"] <= 3 and (got["level"] < 3 or "failed a re-test" in got["need"])
    back = failed + [ev(d, 1.0, kind="drill", hour=h) for d in (2, 1, 0) for h in (10, 11, 12)]
    assert lv(back)["level"] == 4


def test_level_5_needs_an_edge_case_and_a_teach_back_on_top_of_level_4():
    base = [ev(d, 1.0, kind="drill", hour=h) for d in (6, 4, 2) for h in (10, 11, 12)]
    assert lv(base + [ev(1, 1.0, recall="unprompted", check="edge")])["level"] == 4
    assert lv(base + [ev(1, 1.0, recall="unprompted", check="teach")])["level"] == 4
    assert lv(base + [ev(1, 1.0, recall="unprompted", check="edge"), ev(0, 0.9, recall="unprompted", check="teach")])["level"] == 5
    assert lv(base + [ev(1, 0.5, recall="unprompted", check="edge"), ev(0, 0.9, recall="unprompted", check="teach")])["level"] == 4   # edge case not answered well


def test_flashcards_and_retries_never_count_as_checks():
    cards = [ev(d, 1.0, kind="card", hour=h) for d in (6, 4, 2, 0) for h in range(9, 15)]
    retries = [ev(d, 1.0, kind="retry", hour=h) for d in (6, 4, 2, 0) for h in (9, 10, 11, 12)]
    assert lv(cards + retries)["level"] <= 3


def test_the_map_is_printed_from_the_levels_and_marks_the_focus():
    levels = {"A": {"level": 4, "name": "independent", "need": "for level 5: an edge-case question"},
              "Bee": {"level": 0, "name": "unaware", "need": "study its lecture"}}
    text = level.skill_map(levels, ["A", "Bee", "Missing"], "Bee")
    assert text.splitlines()[0].startswith("A    ████████░░ 4/5 independent")
    assert text.splitlines()[1].endswith("<- current focus") and "Missing" not in text


def model_of(rows):
    """A tiny model: topic -> estimate, as model.build would give, for retests()."""
    return {"topics": {n: {"module": "M"} | model.estimate(e, TODAY) for n, e in rows.items()}}


def test_retests_pick_known_topics_not_checked_lately_most_forgotten_first():
    rows = {"Fresh": [ev(0, 1.0, kind="drill", topic="Fresh", hour=h) for h in (9, 10)],
            "Old": [ev(20, 1.0, kind="drill", topic="Old", hour=h) for h in (9, 10)],
            "Older": [ev(40, 1.0, kind="drill", topic="Older", hour=h) for h in (9, 10)],
            "NeverKnown": [ev(30, 0.0, kind="drill", topic="NeverKnown", hour=h) for h in (9, 10)],
            "Untested": []}
    m = model_of(rows)
    levels = {n: level.level(m["topics"][n], rows[n]) for n in rows}
    got = [r["topic"] for r in level.retests(m, levels, "M", TODAY)]
    assert got == ["Older", "Old"]
    assert [r["topic"] for r in level.retests(m, levels, "M", TODAY, exclude=("Older",))] == ["Old"]
    assert level.retests(m, levels, "Another module", TODAY) == []


def final_row(concepts, marks, of, day="2026-11-10", check="final"):
    return {"date": f"{day} 10:00", "concepts": concepts, "marks": marks, "of": of, "check": check}


def test_the_final_test_is_decided_in_code():
    day, topics = "2026-11-10", ["A", "B"]
    passed = level.final_result([final_row(["A"], 2, 2), final_row(["B"], 1, 1), final_row(["A", "B"], 4, 5)], topics, day)
    assert passed["passed"] and passed["marks"] == 7 and passed["of"] == 8
    assert not level.final_result([final_row(["A"], 2, 2), final_row(["A"], 5, 5)], topics, day)["passed"]   # B never asked
    low = level.final_result([final_row(["A"], 1, 2), final_row(["B"], 1, 2), final_row(["A", "B"], 2, 4)], topics, day)
    assert not low["passed"] and "80% needed" in low["why"]
    zero = level.final_result([final_row(["A"], 4, 4), final_row(["B"], 0, 1), final_row(["A", "B"], 5, 5)], topics, day)
    assert not zero["passed"] and "no marks on: B" in zero["why"]
    no_integrative = level.final_result([final_row(["A"], 2, 2), final_row(["B"], 2, 2)], topics, day)
    assert not no_integrative["passed"] and "integrative" in no_integrative["why"]
    assert not level.final_result([final_row(["A"], 2, 2, day="2026-11-09"), final_row(["B"], 2, 2, check="check")], topics, day)["passed"]
    assert level.final_result([final_row(["A"], 3, 3)], ["A"], day)["passed"]   # one topic: no integrative question to ask for


def test_results_rows_carry_recall_and_check_into_the_levels(tmp_path):
    d = tmp_path / "Modules" / "M" / "Concepts"
    d.mkdir(parents=True)
    (d / "T.md").write_text('---\nmodule: M\nlecture: "[[L1]]"\nprereqs:\n---\n# T\n', encoding="utf-8")
    lec = tmp_path / "Modules" / "M" / "Lectures"
    lec.mkdir()
    (lec / "L1.md").write_text("---\nstudied: 2026-11-01\n---\n## Concepts covered\n- [[T]]\n- [[U]]\n", encoding="utf-8")
    (d / "U.md").write_text('---\nmodule: M\nlecture: "[[L1]]"\nprereqs:\n---\n# U\n', encoding="utf-8")
    (tmp_path / "Progress").mkdir()
    r = results.add(tmp_path, "q1", ["T"], "short", 1, 1, module="M", source="tutor", recall="unprompted", check="retest")
    assert r["recall"] == "unprompted" and r["check"] == "retest"
    plain = results.add(tmp_path, "q2", ["T"], "short", 1, 1, module="M", source="tutor")
    assert "recall" not in plain and "check" not in plain          # old-style rows stay as they were
    got = [e for e in events.load(tmp_path) if e.topic == "T"]
    assert (got[0].recall, got[0].check, got[1].recall) == ("unprompted", "retest", "")
    m = cli.current(tmp_path)
    assert m["levels"]["T"]["level"] == 3 and m["levels"]["U"]["level"] == 1   # U: its lecture is ticked studied, nothing answered
    json.dumps(m["levels"])   # goes into model.json


def test_bad_recall_or_check_is_refused(tmp_path):
    (tmp_path / "Progress").mkdir()
    for kw in ({"recall": "maybe"}, {"check": "vibes"}):
        try:
            results.add(tmp_path, "q", ["T"], "short", 1, 1, module="M", source="tutor", **kw)
            assert False, "should have been refused"
        except ValueError:
            pass
