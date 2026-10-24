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


def test_proposals_never_touch_the_note_until_approved(tmp_path):
    n = vault(tmp_path)
    before = n.read_text(encoding="utf-8")
    c = proposals.propose(tmp_path, n, "CA", "L02", [
        {"q": "What is the range of 8-bit two's complement?", "a": "−128 to 127", "evidence": "8-bit two's complement range is from minus 128 to plus 127"},
        {"q": "How do you negate a two's complement number?", "a": "Flip bits, add 1", "evidence": ""},   # duplicate of the hand-written card
    ], CITED, "lec-02")
    assert c["ok"] == 1 and c["reject"] == 1
    assert n.read_text(encoding="utf-8") == before


def test_approve_appends_one_line_and_is_idempotent(tmp_path):
    n = vault(tmp_path)
    proposals.propose(tmp_path, n, "CA", "L02", [{"q": "What is the range of 8-bit two's complement?", "a": "−128 to 127",
                                                  "evidence": "8-bit two's complement range is from minus 128 to plus 127"}], CITED, "lec-02")
    pid = proposals.pending(tmp_path)[0]["id"]
    proposals.decide(tmp_path, pid, "approve", a="−128 to +127")
    proposals.decide(tmp_path, pid, "approve")
    text = n.read_text(encoding="utf-8")
    assert text.count("What is the range of 8-bit two's complement?::−128 to +127") == 1
    assert "How do you negate a two's complement number?::Flip all bits, then add 1" in text   # hand-written card untouched
    assert proposals.pending(tmp_path) == []


def test_rejected_cards_are_not_proposed_again(tmp_path):
    n = vault(tmp_path)
    card = [{"q": "Why is two's complement preferred for ALUs?", "a": "One zero; normal addition works", "evidence": ""}]
    proposals.propose(tmp_path, n, "CA", "L02", card, CITED, "lec-02")
    proposals.decide(tmp_path, proposals.pending(tmp_path)[0]["id"], "reject")
    again = proposals.propose(tmp_path, n, "CA", "L02", card, CITED, "lec-02")
    assert again["skipped"] == 1 and proposals.pending(tmp_path) == []
