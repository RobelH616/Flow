"""Run: uvx pytest -q tools/test_mistakes.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import mistakes  # noqa: E402
from learner import patterns  # noqa: E402

D0 = dt.date(2026, 11, 2)


def day(n):
    return D0 + dt.timedelta(days=n)

NOTE = "# Two's Complement\n\n## Gaps\n-\n\n## Flashcards\n#flashcards\n"


def vault(tmp_path):
    n = tmp_path / "Modules" / "CA" / "Concepts" / "Two's Complement.md"
    n.parent.mkdir(parents=True)
    n.write_text(NOTE, encoding="utf-8")
    return n


def test_add_writes_record_and_gap_line(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Is 0111+0001 an overflow in 4-bit two's complement?", "No",
                     "Yes: two positives give a negative", "concept", why="used the carry-out to detect overflow")
    assert m["module"] == "CA" and m["repeats"] == 0
    assert m["summary"] in n.read_text(encoding="utf-8")


def test_similar_mistake_is_flagged_as_repeat(tmp_path):
    vault(tmp_path)
    mistakes.add(tmp_path, "Two's Complement", "Is 0111+0001 an overflow in 4-bit two's complement?", "No", "Yes", "concept",
                 why="used the carry-out to detect overflow")
    again = mistakes.add(tmp_path, "Two's Complement", "Does 0110+0011 overflow in 4-bit two's complement?", "No", "Yes",
                         "concept", why="looked at the carry-out to detect overflow")
    assert again["repeats"] == 1


def test_unrelated_mistake_same_category_is_not_a_repeat(tmp_path):
    vault(tmp_path)
    mistakes.add(tmp_path, "Two's Complement", "Is 0111+0001 an overflow?", "No", "Yes", "concept", why="used the carry-out")
    other = mistakes.add(tmp_path, "Two's Complement", "What is the range of 8-bit values?", "-127..127", "-128..127",
                         "concept", why="thought zero has two representations")
    assert other["repeats"] == 0


def test_correct_retests_on_two_separate_days_fix_it_and_remove_the_gap(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method", why="forgot to add 1", today=D0)
    assert mistakes.result(tmp_path, m["id"], True, today=day(1))["status"] == "improving"
    assert mistakes.result(tmp_path, m["id"], True, today=day(3))["status"] == "fixed"
    assert m["summary"] not in n.read_text(encoding="utf-8")
    assert "## Gaps\n-\n" in n.read_text(encoding="utf-8")


def test_right_twice_in_the_same_sitting_is_not_fixed(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method", today=D0)
    mistakes.result(tmp_path, m["id"], True, today=D0)
    got = mistakes.result(tmp_path, m["id"], True, today=D0)
    assert got["status"] == "improving" and got["correct_retests"] == 2
    assert m["summary"] in n.read_text(encoding="utf-8")
    assert not mistakes.retest_due(got, D0) and not mistakes.retest_due(got, day(1)) and mistakes.retest_due(got, day(2))
    assert mistakes.result(tmp_path, m["id"], True, today=day(2))["status"] == "fixed"


def test_wrong_retest_resets_progress(tmp_path):
    vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method", today=D0)
    mistakes.result(tmp_path, m["id"], True, today=day(1))
    got = mistakes.result(tmp_path, m["id"], False, today=day(3))
    assert got["status"] == "open" and got["correct_retests"] == 0
    mistakes.result(tmp_path, m["id"], True, today=day(4))          # the two days now count from the wrong retest
    assert mistakes.result(tmp_path, m["id"], True, today=day(4))["status"] == "improving"
    assert mistakes.result(tmp_path, m["id"], True, today=day(5))["status"] == "fixed"


def test_recheck_reopens_mistakes_fixed_in_one_sitting(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method", today=D0)
    items = mistakes.load(tmp_path)
    items[0] |= {"status": "fixed", "correct_retests": 2, "retests": [{"date": str(D0), "correct": True, "note": ""}] * 2}
    del items[0]["pattern"]                                         # an old record, from before patterns existed
    mistakes.save(tmp_path, items)
    n.write_text(NOTE, encoding="utf-8")
    assert [x["status"] for x in mistakes.recheck(tmp_path)] == ["improving"]
    assert m["summary"] in n.read_text(encoding="utf-8") and "pattern" in mistakes.load(tmp_path)[0]
    assert mistakes.recheck(tmp_path) == []


def test_same_misconception_in_another_topic_is_a_repeat_and_a_fixed_one_coming_back_is_a_relapse(tmp_path):
    vault(tmp_path)
    (tmp_path / "Modules" / "CA" / "Concepts" / "Overflow.md").write_text(NOTE, encoding="utf-8")
    a = mistakes.add(tmp_path, "Two's Complement", "Is 0111+0001 an overflow?", "No", "Yes", "concept",
                     why="used the carry-out", misconception="Carry-out means overflow", today=D0)
    assert a["misconception"] == "carry-out-means-overflow" and not a["relapse"]
    mistakes.result(tmp_path, a["id"], True, today=day(1))
    mistakes.result(tmp_path, a["id"], True, today=day(3))
    b = mistakes.add(tmp_path, "Overflow", "When does unsigned addition overflow vs signed?", "same rule", "different rules",
                     "concept", misconception="carry-out-means-overflow", today=day(9))
    assert b["repeats"] == 1 and b["relapse"] and mistakes.load(tmp_path)[0]["relapsed"] == str(day(9))
    cat = patterns.catalogue(tmp_path)["carry-out-means-overflow"]
    assert cat["count"] == 2 and cat["open"] == 1 and cat["topics"] == ["Two's Complement", "Overflow"]


def test_patterns_are_guessed_conservatively_and_recur_across_topics(tmp_path):
    vault(tmp_path)
    (tmp_path / "Modules" / "CA" / "Concepts" / "Sequences.md").write_text(NOTE, encoding="utf-8")
    a = mistakes.add(tmp_path, "Sequences", "B=<5,6,7>: write B_{1,...,2}", "6,7", "<6,7>", "notation",
                     why="wrote bare values without angle brackets")
    b = mistakes.add(tmp_path, "Two's Complement", "Write -3 in 4 bits", "1101b", "1101", "concept", why="used the wrong notation for binary")
    c = mistakes.add(tmp_path, "Two's Complement", "What is the range?", "-7..7", "-8..7", "concept", why="thought zero has two forms")
    d = mistakes.add(tmp_path, "Sequences", "Index of the last element of a length-n sequence?", "n", "n-1", "concept",
                     why="x", pattern="Off by one")
    assert (a["pattern"], b["pattern"], c["pattern"], d["pattern"]) == ("notation", "notation", "", "off-by-one")
    rec = patterns.recurring(tmp_path)
    assert [(p["id"], p["count"], p["topics"]) for p in rec] == [("notation", 2, ["Sequences", "Two's Complement"])]
    mistakes.card_miss(tmp_path, "Modules/CA/Concepts/Sequences.md", "q?", "a")     # a missed card is not a pattern
    assert len(patterns.recurring(tmp_path)) == 1


def test_make_card_appends_one_line(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101 in 4-bit two's complement", "1010", "1011", "method")
    mistakes.make_card(tmp_path, m["id"])
    mistakes.make_card(tmp_path, m["id"])
    assert n.read_text(encoding="utf-8").count("Negate 0101 in 4-bit two's complement::1011") == 1
