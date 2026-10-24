"""Run: uvx pytest -q tools/test_mistakes.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import mistakes  # noqa: E402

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


def test_two_correct_retests_fix_it_and_remove_the_gap(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method", why="forgot to add 1")
    assert mistakes.result(tmp_path, m["id"], True)["status"] == "improving"
    assert mistakes.result(tmp_path, m["id"], True)["status"] == "fixed"
    assert m["summary"] not in n.read_text(encoding="utf-8")
    assert "## Gaps\n-\n" in n.read_text(encoding="utf-8")


def test_wrong_retest_resets_progress(tmp_path):
    vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101", "1010", "1011", "method")
    mistakes.result(tmp_path, m["id"], True)
    assert mistakes.result(tmp_path, m["id"], False)["status"] == "open"


def test_make_card_appends_one_line(tmp_path):
    n = vault(tmp_path)
    m = mistakes.add(tmp_path, "Two's Complement", "Negate 0101 in 4-bit two's complement", "1010", "1011", "method")
    mistakes.make_card(tmp_path, m["id"])
    mistakes.make_card(tmp_path, m["id"])
    assert n.read_text(encoding="utf-8").count("Negate 0101 in 4-bit two's complement::1011") == 1
