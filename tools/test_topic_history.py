import json

import topic_history


def setup(vault):
    c = vault / "Modules" / "CA" / "Concepts"
    c.mkdir(parents=True)
    (c / "Two's Complement.md").write_text("---\nmastery: 40\ncode:\ntested: 2\n---\nx", encoding="utf-8")
    (c / "Sets.md").write_text("---\nmastery:\ntested: 0\n---\nx", encoding="utf-8")
    p = vault / "Progress"
    (p / "flashcards").mkdir(parents=True)
    (p / "results.jsonl").write_text(json.dumps({"date": "2026-10-25 10:00", "source": "paper", "paper": "Papers/CA/Quiz 1.md",
        "q": "Q2", "concepts": ["Two's Complement"], "marks": 0, "of": 2, "confidence": "sure"}) + "\n", encoding="utf-8")
    (p / "mistakes.json").write_text(json.dumps([{"id": "m1", "concept": "Two's Complement", "status": "open", "repeats": 1,
        "question": "-3 in 4 bits", "mine": "1011", "expected": "1101", "why": "flipped the bits but forgot to add 1",
        "retests": [{"result": "wrong"}]}]), encoding="utf-8")
    (p / "flashcards" / "reviews.jsonl").write_text(json.dumps({"type": "review", "grade": "again",
        "after": {"path": "Modules/CA/Concepts/Two's Complement.md", "q": "How do you negate in two's complement?"}}) + "\n", encoding="utf-8")


def test_history_has_answers_misconceptions_and_misses(tmp_path):
    setup(tmp_path)
    h = topic_history.history(["Two's Complement"], tmp_path)
    assert "mastery 40" in h and "0/2" in h and "confident but wrong" in h
    assert "forgot to add 1" in h and "REPEATED" in h and "retests ✗" in h
    assert "flashcard missed 1×" in h and "head-on" in h


def test_untouched_topic_says_so_and_names_are_found_loosely(tmp_path):
    setup(tmp_path)
    assert "nothing attempted yet" in topic_history.history(["Sets"], tmp_path)
    assert topic_history.concepts_in("why does twos complement overflow?", tmp_path) == ["Two's Complement"]
