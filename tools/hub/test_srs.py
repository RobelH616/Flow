"""Tests for srs.py. Run: uvx --with fsrs==6.3.2 pytest -q tools/hub/test_srs.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from srs import Deck  # noqa: E402

NOTE = """---
mastery:
---
# Two's Complement

## Flashcards
#flashcards
How do you negate a two's complement number?::Flip all bits, then add 1
8-bit range?::−128 to 127
NAND:::NOT-AND
"""


def make_vault(tmp_path, note=NOTE):
    p = tmp_path / "Modules" / "Computer Architecture" / "Concepts" / "Two's Complement.md"
    p.parent.mkdir(parents=True)
    p.write_text(note, encoding="utf-8")
    return p


class Clock:
    def __init__(self):
        self.t = dt.datetime(2026, 10, 24, 10, 0, tzinfo=dt.timezone.utc)

    def __call__(self):
        return self.t


def test_scan_reads_cards_and_two_way_cards_without_touching_notes(tmp_path):
    p = make_vault(tmp_path)
    before = p.read_bytes()
    cards = Deck(tmp_path).scan()
    assert len(cards) == 4                      # 2 basic + 1 two-way (2 directions)
    assert {c["q"] for c in cards if c["reverse"]} == {"NOT-AND"}
    assert p.read_bytes() == before             # notes are never modified


def test_review_is_deterministic_under_a_fixed_clock(tmp_path):
    make_vault(tmp_path)
    results = []
    for _ in range(2):
        d = Deck(tmp_path, now=Clock())
        (tmp_path / "Progress" / "flashcards" / "state.json").unlink(missing_ok=True)
        (tmp_path / "Progress" / "flashcards" / "reviews.jsonl").unlink(missing_ok=True)
        d = Deck(tmp_path, now=Clock())
        c = d.scan()[0]
        results.append(d.review(c, "easy", "r1")["next"])
    assert results[0] == results[1] == "8d"    # FSRS default params, no fuzz: Easy on a new card → 8 days


def test_duplicate_review_requests_count_once(tmp_path):
    make_vault(tmp_path)
    d = Deck(tmp_path, now=Clock())
    c = d.scan()[0]
    d.review(c, "good", "same-id")
    assert d.review(c, "good", "same-id") == {"duplicate": True}
    assert sum(1 for e in d._log() if e["type"] == "review") == 1


def test_undo_restores_previous_state(tmp_path):
    make_vault(tmp_path)
    d = Deck(tmp_path, now=Clock())
    c = d.scan()[0]
    d.review(c, "good", "a")
    after_first = dict(d.state["cards"][c["id"]])
    d.review(c, "again", "b")
    d.undo()
    assert d.state["cards"][c["id"]]["fsrs"] == after_first["fsrs"]
    d.undo()
    assert c["id"] not in d.state["cards"]      # back to a brand-new card
    assert d.undo() is None


def test_new_card_limit_and_one_new_card_per_concept(tmp_path):
    make_vault(tmp_path)
    d = Deck(tmp_path, now=Clock())
    q = d.queue()
    assert q["new"] == 1                        # siblings from the same note are buried
    d.state["settings"]["new_per_day"] = 0
    assert Deck.queue(d)["new"] == 0


def test_learning_card_comes_back_when_due(tmp_path):
    make_vault(tmp_path)
    clock = Clock()
    d = Deck(tmp_path, now=clock)
    c = d.scan()[0]
    d.review(c, "again", "x")
    assert c["id"] not in {x["id"] for x in d.queue()["cards"] if x["status"] != "new"}
    clock.t += dt.timedelta(minutes=2)
    assert c["id"] in {x["id"] for x in d.queue()["cards"]}


def test_edited_question_keeps_its_history(tmp_path):
    p = make_vault(tmp_path)
    d = Deck(tmp_path, now=Clock())
    c = d.scan()[0]
    d.review(c, "good", "a")
    p.write_text(NOTE.replace("How do you negate", "How do you NEGATE"), encoding="utf-8")
    d2 = Deck(tmp_path, now=Clock())
    new = next(x for x in d2.scan() if "NEGATE" in x["q"])
    assert d2.info(new)["reps"] == 1


def test_leech_gets_suspended(tmp_path):
    make_vault(tmp_path)
    clock = Clock()
    d = Deck(tmp_path, now=clock)
    c = d.scan()[0]
    d.review(c, "easy", "start")
    for i in range(6):
        clock.t += dt.timedelta(days=30)
        d.review(c, "again", f"lapse{i}")
        clock.t += dt.timedelta(days=1)
        d.review(c, "easy", f"recover{i}")
    assert d.info(c)["status"] == "suspended" and d.info(c)["leech"]


def test_day_rolls_over_at_4am_local(tmp_path):
    make_vault(tmp_path)
    d = Deck(tmp_path, now=Clock())
    start = d.day_start().astimezone()
    assert start.hour == 4
