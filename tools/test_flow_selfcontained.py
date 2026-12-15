"""Cards make sense on their own: named idea, attached figure/example, 'Explain X' fallback; cached packs audited."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from flow import selfcontained as sc, reader

IDEA = {"id": "i1", "topic": "Boolean Algebra", "label": "De Morgan's law: ¬(x ∧ y) ≡ ¬x ∨ ¬y", "terms": ["De Morgan's law"], "where": "x"}


def make(card, vault=Path("."), idea=IDEA, note=""):
    return sc.make_self_contained(dict(card), idea, vault, "M", None, note)


def test_idea_is_named_in_the_prompt():
    c = make({"type": "written", "prompt": "Complete ¬(x ∧ y) ≡ ¬x _ ¬y with the right connective.", "expected": "∨"})
    assert "De Morgan's law" in c["prompt"]


def test_diagram_reference_gets_the_slide(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "_cov", lambda v, m: {"topics": {"Boolean Algebra": {"slides": [{"path": "Modules/M/a.pdf", "page": 7, "ideas": ["i1"]}]}}})
    monkeypatch.setattr(reader, "_slide_ok", lambda v, p: True)
    c = make({"type": "written", "prompt": "What does the diagram show about De Morgan's law, as shown?", "expected": "x"})
    assert c["ctx"]["figure"]["label"] == "Slide p.7" and "crop=1" in c["ctx"]["figure"]["png"]


def test_diagram_without_slide_says_press_o(monkeypatch):
    monkeypatch.setattr(reader, "_cov", lambda v, m: {})
    c = make({"type": "written", "prompt": "What does the diagram show about De Morgan's law?", "expected": "x"})
    assert "press O" in c["ctx"]["figure"]["label"]


def test_example_above_shows_the_example():
    note = "- De Morgan's law: ¬(x ∧ y) ≡ ¬x ∨ ¬y\n- Example: ¬(1 ∧ 0) = ¬1 ∨ ¬0 = 1\n"
    c = make({"type": "written", "prompt": "In the example above, why is the result 1?", "expected": "x"}, note=note)
    assert "¬(1 ∧ 0)" in c["ctx"]["earlier"]


def test_unfixable_falls_back_to_explain():
    idea = dict(IDEA, label="De Morgan's law: negate and swap the connective.")
    c = make({"type": "written", "prompt": "What does it do?", "expected": "x"}, idea=idea)
    assert c["prompt"] == "Explain De Morgan's law in one sentence." or c["ctx"].get("earlier")


def test_cloze_is_named_and_recall_has_context():
    c = make({"type": "cloze", "text": "a {{1}} b", "blanks": [["x"]], "prompt": "Fill the gap."})
    assert c["prompt"].startswith("De Morgan's law") and c["ctx"]["summary"]


def test_cached_packs_audit():
    vault = Path(__file__).resolve().parent.parent
    r = sc.audit(vault)
    print(r)
    assert r["cards"] > 0 and r["failed"] == r["fixed"] + r["need_ai"]


def test_context_text_is_rendered_as_maths_with_spaces(tmp_path):
    """The Refers-to line, context line, recall line, Expected/Statement text: no '$' or '\\cmd' left, {a} shown, words not run together."""
    import re
    from test_flow_fixes_1212 import _render
    idea = {"id": "i", "topic": "Sets", "terms": ["Singleton sets"], "where": "x",
            "label": "Confusing an element $a$ with the singleton set $\\{a\\}$ is a common mistake."}
    ctx = make({"type": "written", "prompt": "In the example above, what is wrong?", "expected": "x"}, idea=idea,
               note="- Confusing an element $a$ with the singleton set $\\{a\\}$ is a common mistake.\n- Example: $a \\in \\{a\\}$ but $a \\neq \\{a\\}$\n")["ctx"]
    slots = [f"Refers to {ctx['earlier']}", f"{ctx['concept']}: {ctx['summary']}", f"**{ctx['concept']}:** {ctx['summary']}",
             "**Expected:** $\\{a\\}$ is a set, $a$ is not _[course: x.pdf p.2]_", "Confusing an element $a$ with the singleton set $\\{a\\}$"]
    out = _render(tmp_path, [{"text": t} for t in slots])
    for src, vis in zip(slots, out):
        assert "$" not in vis and not re.search(r"\\[A-Za-z{}]", vis), (src, vis)
    assert "{a}" in out[4] and "element a with" in out[4].replace("​", "") or "element" in out[4]
    assert re.search(r"element\s+a\s+with", out[4]), out[4]
