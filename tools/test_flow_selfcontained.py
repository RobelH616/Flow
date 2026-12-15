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


LONG = ("Let universe $U = \\{1, 2, ..., 10\\}$, $A = \\{1, 2, 3, 4\\}$ and $B = \\{3, 4, 5, 6\\}$. Then $A \\cup B = \\{1, 2, 3, 4, 5, 6\\}$, "
        "$A \\cap B = \\{3, 4\\}$ and $A^c = U \\setminus A = \\{5, 6, 7, 8, 9, 10\\}$, so $3 \\in A$ and $\\{3\\} \\subseteq B$.")


def test_clip_never_cuts_inside_maths():
    from flow import study, cards
    for n in range(20, len(LONG), 7):
        out = study.clip(LONG, n)
        body = out.rstrip("…")
        assert len(__import__("re").findall(r"(?<!\\)\$", body)) % 2 == 0, (n, out)
        if len(LONG) > n:
            assert out.endswith("…")
    cut = cards.full_text(LONG[:160], "")   # a label cut at 160 with no note to find: ends before the open $, with "…"
    assert len(__import__("re").findall(r"(?<!\\)\$", cut.rstrip("…"))) % 2 == 0


def test_source_topics_feedback_panels_render_whole_passage(tmp_path):
    """Each slot the panels fill (Source label + note spans, Topics idea label, feedback Expected/Statement, find result):
    rendered whole, nothing like '$' or '\\setminus' left, {1, 2} shown, spaces kept."""
    import re
    from test_flow_fixes_1212 import _render
    slots = [LONG, f"**Expected:** {LONG}", f"**Set Operations:** {LONG} _[course: sets.pdf p.3]_", "$\\{1, 2\\}$ is a set"]
    out = _render(tmp_path, [{"text": t} for t in slots])
    for src, vis in zip(slots, out):
        assert "$" not in vis and not re.search(r"\\[A-Za-z{}]", vis), (src[:60], vis)
    assert "{1, 2, ..., 10}" in out[0].replace("​", "") or "1,2,...,10" in re.sub(r"\s", "", out[0])
    assert re.search(r"universe\s+U", out[0]) and "{1, 2}" in re.sub(r"\s+", " ", out[3]).replace("​", "") or "{1,2}" in re.sub(r"\s", "", out[3])


def test_every_panel_routes_note_text_through_renderMd():
    d = Path(__file__).parent / "hub" / "static" / "flow"
    assert "data-md" in (d / "source.js").read_text(encoding="utf-8").split("fl-slabel")[1][:120]
    assert 'data-md=' in (d / "topics.js").read_text(encoding="utf-8") and "renderMd" in (d / "topics.js").read_text(encoding="utf-8")
    assert ">${esc(i.label" not in (d / "topics.js").read_text(encoding="utf-8")
    assert "renderMd" in (d / "find.js").read_text(encoding="utf-8")


NOTE = """# Set Operations

## Example
Let universe $U = \\{1, 2, 3, 4, 5, 6, 7, 8, 9, 10\\}$, $A = \\{1, 4, 7, 10\\}$, $B = \\{1, 2, 3, 4, 5\\}$, $C = \\{2, 4, 6, 8\\}$.
- $A^c = U \\setminus A = \\{2, 3, 5, 6, 8, 9\\}$
- $C \\setminus A = \\{2, 6, 8\\}$
- $B \\cap (C \\setminus A) = \\{1, 2, 3, 4, 5\\} \\cap \\{2, 6, 8\\} = \\{2\\}$

## Common mistakes
x
"""
EX = {"id": "ie", "topic": "Set Operations", "where": "example", "terms": [],
      "label": "Worked example: Let universe $U = \\{1, 2, 3, 4, 5, 6, 7, 8, 9, 10\\}$, $A = \\{1, 4, 7, 10\\}$, $B = \\{"}


def test_worked_example_card_shows_givens_and_asks_a_computable_step():
    from flow import cards, answers
    c = cards.note_check(EX, NOTE)
    assert c["type"] == "maths" and "Explain in one or two sentences" not in c["prompt"] and "Worked example" not in c["prompt"]
    assert "$A^c$" in c["prompt"]
    c = sc.make_self_contained(c, EX, Path("."), "M", None, NOTE)
    assert "$C = \\{2, 4, 6, 8\\}$" in c["ctx"]["earlier"] and "\\setminus" not in c["ctx"]["earlier"]   # givens only: no answer shown
    assert "$B \\cap (C \\setminus A)" in c["ctx"]["full"] and "…" not in c["ctx"]["full"]   # the whole example for the reveal
    for ans in ("{2,3,5,6,8,9}", "{9, 8, 6, 5, 3, 2}", "\\{2, 3, 5, 6, 8, 9\\}"):
        g = answers.maths(c, ans)
        assert g and g["score"] == 2, (ans, g)
    assert answers.maths(c, "{2,3,5,6,8}")["score"] == 0


def test_no_worked_example_prompt_or_name_anywhere():
    import json, re
    from flow import cards, ideas as ideas_mod
    vault = Path(__file__).resolve().parent.parent
    bad_prompts, bad_names, n = [], [], 0
    for m in ("Mathematics A", "Imperative and Functional Programming"):
        for e in ideas_mod.module_ideas(vault, m):
            note = (vault / e["note"]).read_text(encoding="utf-8", errors="replace")
            for i in e["ideas"] + e.get("deferred_ideas", []):
                n += 1
                nm = sc.idea_name(i)
                if nm.startswith("Worked example") or len(re.findall(r"(?<!\\)\$", nm)) % 2:
                    bad_names.append(nm)
                c = cards.note_check(i, note)
                if c and re.match(r"Explain in one or two sentences:\s*Worked example", c["prompt"]):
                    bad_prompts.append(c["prompt"])
        for f in (vault / ".hub" / "flow" / "cards" / m).glob("*.json"):
            for c in json.loads(f.read_text(encoding="utf-8")).get("ideas", {}).values():
                bad_prompts += [k["prompt"] for k in c.get("checks", []) if k["prompt"].startswith("Explain in one or two sentences: Worked example")]
    print(n, "ideas scanned")
    assert not bad_prompts and not bad_names, (bad_prompts[:3], bad_names[:3])
