"""Run: uvx pytest -q tools/test_cardgate.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cardgate import check  # noqa: E402

CITED = ["The negation of a two's complement number is computed by flipping all bits and then adding one to the result."]


def card(q, a, ev="negation is computed by flipping all bits and then adding one"):
    return {"q": q, "a": a, "evidence": ev}


def test_good_grounded_card_passes():
    r = check(card("How do you negate an n-bit two's complement integer?", "Flip all bits, then add 1"), [], CITED)
    assert r["verdict"] == "ok", r


def test_duplicate_is_rejected():
    existing = ["How do you negate an n-bit two's complement integer?"]
    r = check(card("How do you negate an n-bit two's complement integer?", "Flip all bits, add 1"), existing, CITED)
    assert r["verdict"] == "reject"


def test_vague_double_barrelled_and_leaky_cards_are_flagged():
    assert "question is vague (too short)" in check(card("Negation?", "Flip bits, add 1"), [], CITED)["reasons"]
    assert "asks two things at once" in check(card("What is overflow and why does it happen?", "x"), [], CITED)["reasons"]
    r = check(card("Two's complement negation means flip all bits then add 1: what is it?", "flip all bits then add 1"), [], CITED)
    assert "answer is mostly given away in the question" in r["reasons"]


def test_unsupported_evidence_is_flagged():
    r = check(card("What does the ALU do?", "Arithmetic and logic", ev="the moon is made of cheese and rock"), [], CITED)
    assert any("doesn't match" in x for x in r["reasons"])
    r = check(card("What does the ALU do?", "Arithmetic and logic", ev=""), [], CITED)
    assert "no evidence quote from the lecture files" in r["reasons"]


def test_secrets_and_private_data_are_rejected():
    assert check(card("My password: hunter2?", "yes"), [], CITED)["verdict"] == "reject"
    assert check(card("Email the lecturer at someone@bristol.ac.uk?", "ok"), [], CITED)["verdict"] == "reject"


def test_broken_markup_and_links_are_flagged():
    r = check(card("What is $x \\wedge y when x=1?", "y", ev=""), [], [])
    assert "broken maths/code formatting" in r["reasons"]
    assert "contains a link" in check(card("Where are the notes for lab 3?", "https://example.com"), [], [])["reasons"]
