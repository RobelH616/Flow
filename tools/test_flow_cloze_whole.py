"""Quick-recall checks are whole sentences with proper spacing, from the note's wording first."""
import glob
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import clozefix, explain

VAULT = Path(__file__).resolve().parent.parent
NOTE = ("# Relations\n\n- **Inverse:** Unlike functions, *every* relation $R \\subseteq A \\times B$ has an inverse formed by reversing "
        "all ordered pairs.\n- **Why invert:** Relations do not have the restriction that every element of $A$ has exactly one element "
        "in $B$, so we can always invert them. Next point here.\n")
PAGE = ("2 Inverse of Relations\nRelations do not have the restriction that every element ofahas exactly one element inb, so we can always\n"
        "invert them.\nDefinition 2 (inverse of relation).")


def test_a_cut_fragment_becomes_the_whole_sentence_from_the_page_with_spaces():
    text = "Relations do not have the {{1}} that every element ofahas exactly one element inb, so we can always"
    got = clozefix.extend(text, [["restriction"]], ["# none\n", PAGE], vocab_extra=NOTE)
    assert got and got[1] == "page"
    s = got[0]
    assert "of a has" in s and "in b" in s and "{{1}}" in s and s.endswith("invert them.") and "Inverse of Relations" not in s


def test_the_notes_own_wording_is_preferred_over_the_page():
    text = "Relations do not have the {{1}} that every element of ahas exactly one element in b, so we can always"
    s, src = clozefix.extend(text, [["restriction"]], [NOTE, PAGE])
    assert src == "note" and "$A$" in s and "$B$" in s and s.endswith("invert them.") and "Next point" not in s


def test_a_sentence_going_on_to_a_formula_keeps_it():
    note = "- Inverse relation: formed by reversing all ordered pairs:\n$$R^{-1} = \\{(b, a) \\mid (a, b) \\in R\\}$$\n"
    s, _ = clozefix.extend("Inverse relation: formed by {{1}} all ordered pairs:", [["reversing"]], [note])
    assert "{{1}}" in s and "$$R^{-1}" in s


def test_unglue_only_splits_when_both_halves_are_words():
    v = clozefix._vocab("has exactly one element")
    assert clozefix.unglue("every element ofahas exactly one element inb,", v) == "every element of a has exactly one element in b,"
    assert clozefix.unglue("the topic is plain", v) == "the topic is plain"      # real words are left alone
    assert clozefix.unglue("a $x_{ofahas}$ b", v) == "a $x_{ofahas}$ b"          # never inside maths


def test_rejects_fragments_and_letters_glued_to_maths():
    assert not clozefix.acceptable("that every element of a has exactly one {{1}}, so we can always")
    assert not clozefix.acceptable("a map $f$is {{1}}.")
    assert clozefix.acceptable("a map $f$ is {{1}}.")
    assert clozefix.extend("so we can {{1}} always", [["invert"]], [NOTE]) is None


def test_check_idea_keeps_only_whole_checks():
    hits = [{"file": "10-relations.pdf", "page": 2, "text": PAGE, "path": "x"}]
    raw = {"chunks": [{"k": "claim", "text": "Relations can always be inverted."}], "checks": [
        {"chunk": 0, "text": "Relations do not have the {{1}} that every element ofahas exactly one element inb, so we can always",
         "blanks": [["restriction"]], "excerpt": 1}]}
    r = explain.check_idea(raw, hits, NOTE, "Relations", {"relations"})
    assert r["checks"], "the fragment should have been extended, not dropped"
    t = r["checks"][0]["text"]
    assert clozefix.acceptable(t) and "{{1}}" in t


def test_no_cached_check_is_a_fragment():
    files = [f for f in glob.glob(str(VAULT / ".hub/flow/explain/*/*/*.json")) if not f.endswith("_topic.json")]
    if not files:
        pytest.skip("no cached explanations")
    bad = []
    for f in files:
        for c in json.loads(Path(f).read_text(encoding="utf-8")).get("checks") or []:
            if not clozefix.acceptable(c["text"]):
                bad.append(c["text"][:80])
    assert not bad, f"{len(bad)} cached checks still fragments, e.g. {bad[:3]}"
