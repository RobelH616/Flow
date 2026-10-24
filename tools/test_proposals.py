"""Run: uvx pytest -q tools/test_proposals.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import proposals  # noqa: E402

NOTE = "# Two's Complement\n\n## Gaps\n- \n\n## Flashcards\n#flashcards\nHow do you negate a two's complement number?::Flip all bits, then add 1\n"
CITED = ["The 8-bit two's complement range is from minus 128 to plus 127 inclusive."]


def vault(tmp_path):
    n = tmp_path / "Modules" / "CA" / "Concepts" / "Two's Complement.md"
    n.parent.mkdir(parents=True)
    n.write_text(NOTE, encoding="utf-8")
    return n


def test_good_cards_are_auto_approved_and_duplicates_are_not(tmp_path):
    n = vault(tmp_path)
    c = proposals.propose(tmp_path, n, "CA", "L02", [
        {"q": "What is the range of 8-bit two's complement?", "a": "−128 to 127", "evidence": "8-bit two's complement range is from minus 128 to plus 127"},
        {"q": "How do you negate a two's complement number?", "a": "Flip bits, add 1", "evidence": ""},   # duplicate of the hand-written card
    ], CITED, "lec-02")
    assert c["ok"] == 1 and c["reject"] == 1 and c["approved"] == 1
    text = n.read_text(encoding="utf-8")
    assert text.count("What is the range of 8-bit two's complement?::−128 to 127") == 1
    assert "Flip bits, add 1" not in text
    assert [i["gate"]["verdict"] for i in proposals.pending(tmp_path)] == ["reject"]   # only the duplicate is left, hidden


def test_ungrounded_card_is_held_and_manual_approve_is_idempotent(tmp_path):
    n = vault(tmp_path)
    proposals.propose(tmp_path, n, "CA", "L02", [{"q": "What is the range of 16-bit two's complement numbers?", "a": "−32768 to 32767",
                                                  "evidence": "sixteen bit values span a much larger interval overall"}], CITED, "lec-02")
    held = proposals.pending(tmp_path)
    assert len(held) == 1   # evidence not in the lecture text, so it waits for the student
    pid = held[0]["id"]
    proposals.decide(tmp_path, pid, "approve", a="−32768 to +32767")
    proposals.decide(tmp_path, pid, "approve")
    text = n.read_text(encoding="utf-8")
    assert text.count("What is the range of 16-bit two's complement numbers?::−32768 to +32767") == 1
    assert "How do you negate a two's complement number?::Flip all bits, then add 1" in text   # hand-written card untouched
    assert proposals.pending(tmp_path) == []


def test_rejected_cards_are_not_proposed_again(tmp_path):
    n = vault(tmp_path)
    card = [{"q": "Why is two's complement preferred for ALUs?", "a": "One zero; normal addition works", "evidence": ""}]   # no evidence: held
    proposals.propose(tmp_path, n, "CA", "L02", card, CITED, "lec-02")
    proposals.decide(tmp_path, proposals.pending(tmp_path)[0]["id"], "reject")
    again = proposals.propose(tmp_path, n, "CA", "L02", card, CITED, "lec-02")
    assert again["skipped"] == 1 and proposals.pending(tmp_path) == []
