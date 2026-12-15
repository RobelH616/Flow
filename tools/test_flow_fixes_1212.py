"""Sat 12 Dec fixes: no card-label questions, maths always rendered, cloze key after marking + synonyms/typos,
no idea repeated in a sitting."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import test_flow as tf
from test_study import M, setup_function, teardown_function, vault, walk  # noqa: F401
from flow import answers, cards, ideas, session, study

HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------- 1. the question names the real concept
def test_a_card_label_is_never_the_term_asked_about():
    idea = {"id": "x", "topic": "Duality and Complements", "label": "**Why it works:** each axiom's dual is also an axiom.",
            "where": "explanation", "terms": []}
    c = cards.note_check(idea, "")
    assert "Why it works:" not in c["prompt"] and "Duality and Complements" in c["prompt"]
    idea2 = dict(idea, label="**Rule 2 (unambiguous):** the answer must not depend on who asks.", topic="Propositions")
    assert "Propositions" in cards.note_check(idea2, "")["prompt"]
    idea3 = dict(idea, label="**Bracket Expressions**: match one character from the set.")
    assert cards.note_check(idea3, "")["prompt"] == "In a sentence or two: what is Bracket Expressions, and what does it do?"


def test_no_prompt_has_a_label_then_comma_or_a_cut_with_ellipsis(tmp_path):
    v = vault(tmp_path)
    labels = ["**Why it works:** a.", "**Example:** b is c.", "**Watch out:** d", "**In the exam:** e f g h i j",
              "Functional completeness means a set of functions can express every Boolean function at all"]
    prompts = []
    for e in ideas.module_ideas(v, M):
        note = (v / e["note"]).read_text(encoding="utf-8")
        for i in e["ideas"] + [dict(e["ideas"][0], label=l, terms=[]) for l in labels]:
            c = cards.note_check(i, note)
            if c:
                prompts.append(c["prompt"])
    assert prompts
    for p in prompts:
        assert not re.search(r"[A-Za-z)]:\s*,", p), p
        bare = re.sub(r"`[^`]*`", "", p)   # `[...]` in code is notation, not a cut
        assert "…" not in bare and "..." not in bare, p


# ---------------------------------------------------------------- 2. maths rendered everywhere
def _render(tmp_path, items):
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    f = tmp_path / "items.json"
    f.write_text(json.dumps(items), encoding="utf-8")
    r = subprocess.run([node, str(HERE / "hub" / "render_check.js"), str(HERE / "hub" / "static"), str(f)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


SAMPLES = [  # real prompts and gaps from the 12 Dec session, plus bare-LaTeX ones
    {"text": "fill the gap. $\\neg(x \\wedge y) \\equiv \\neg x {{1}} \\neg y$", "blanks": True},
    {"text": "fill the gap. and distributes over {{1}}, as $\\cdot$ does over $+$.", "blanks": True},
    {"text": "fill in the gap: swap $\\wedge \\to \\vee$ and $1 \\to 0$; $x$ is {{1}}.", "blanks": True},
    {"text": "Simplify \\neg x \\wedge y using De Morgan.", "blanks": False},
    {"text": "Which is equivalent to \\neg(p \\lor q)?", "blanks": False},
    {"text": "Show that (A \\cap B) \\subseteq A for all sets.", "blanks": False},
    {"text": "Recall: {{1}} is the dual of \\wedge.", "blanks": True},
    {"text": "Let A_1 = {1,2}. What is µ_{A ∪ B^C}(x)?", "blanks": False},
]


def test_no_backslash_command_survives_rendering(tmp_path):
    out = _render(tmp_path, SAMPLES)
    for src, vis in zip(SAMPLES, out):
        assert not re.search(r"\\[A-Za-z]+", vis), (src["text"], vis)
        assert "$" not in vis, (src["text"], vis)
        if src["blanks"]:
            assert "[BLANK0]" in vis, (src["text"], vis)   # the gap survives, even one that sat inside $...$
    assert "¬" in out[3] and "∧" in out[3] and "De Morgan" in out[3]   # prose kept, maths rendered


def test_quiz_and_recall_cards_render_through_the_maths_renderer():
    player = (HERE / "hub" / "static" / "flow" / "player.js").read_text(encoding="utf-8")
    cloze = (HERE / "hub" / "static" / "flow" / "widgets" / "cloze.js").read_text(encoding="utf-8")
    rec = player[player.index("function drawRecall"):player.index("function drawEndQuiz")]
    assert "renderBlanks" in rec and "esc(x)" not in rec
    assert "renderBlanks" in cloze and ": esc(p)" not in cloze


# ---------------------------------------------------------------- 3. cloze: key after marking, synonyms, typos
def test_a_wrong_cloze_sends_back_the_key_for_each_blank():
    card = {"type": "cloze", "text": "phi or not phi is {{1}} and phi and not phi is {{2}}.",
            "blanks": [["valid"], ["unsatisfiable"]]}
    assert "blanks" not in cards.public(card)   # never sent before marking
    g = answers.cloze(card, ["true", "unsatisfiable"])
    assert g["score"] == 1
    b = g["blanks"]
    assert b[0] == {"n": 1, "given": "true", "key": "valid", "ok": False} and b[1]["ok"]


def test_synonyms_and_one_letter_typos_score_right():
    card = {"type": "cloze", "text": "{{1}} / {{2}} / {{3}}", "blanks": [["valid"], ["unsatisfiable"], ["evaluable"]]}
    assert answers.cloze(card, ["tautology", "contradiction", "avaluable"])["score"] == 2
    assert answers.cloze(card, ["a tautology", "inconsistent", "evaluable"])["score"] == 2
    assert answers.cloze(card, ["satisfiable", "valid", "evaluate"])["score"] == 0   # a real difference stays wrong
    assert not answers.blank_ok("true", ["tree"])   # short words: no typo allowance


def test_study_feedback_for_a_cloze_carries_the_key(tmp_path, monkeypatch):
    v = vault(tmp_path)
    p = {"type": "cloze", "text": "it is {{1}}.", "blanks": [["valid"]], "module": M, "topic": "T", "idea": "i1",
         "role": "check", "engine": "study", "prompt": "Fill in the gap: from what you just read."}
    session.PENDING["c1"] = dict(p)
    out = study.answer(v, "c1", session.PENDING["c1"], ["wrong"], 5)
    fb = out["feedback"]
    assert fb["blanks"][0]["key"] == "valid" and fb["blanks"][0]["given"] == "wrong" and "valid" in fb["expected"]
    js = (HERE / "hub" / "static" / "flow" / "player.js").read_text(encoding="utf-8")
    assert "Blank ${b.n}:** you wrote" in js and '"Continue"' in js


# ---------------------------------------------------------------- 4. no idea twice in a sitting
def test_a_30_card_run_never_repeats_an_idea(tmp_path):
    v = vault(tmp_path, study_s={"teach_pace": "fast"})
    seen, card = [], study.next_card(v)
    for _ in range(30):
        k = card.get("kind")
        if k == "explain" and card.get("chunk", 1) == 1 and not card.get("reteach"):
            seen.append(("teach", card["iid"]))
        if k == "recall" or card.get("skim"):
            seen.append(("recap", card["iid"]))
        if k in ("topic-start", "explain", "pretrain"):
            card = study.advance(v, card.get("card_id", ""), 20)
        elif k == "check":
            card = session.answer(v, M, card["card_id"], tf.right_answer(card), seconds=8)["next"]
        elif k == "recall":
            card = study.advance(v, "", 5)
        else:
            break
    assert seen
    assert len(seen) == len(set(seen)), seen
    assert len({i for _, i in seen if _ == "recap"}) == sum(1 for t, _ in seen if t == "recap")


def test_a_skim_whose_enter_was_lost_is_not_shown_again(tmp_path):
    st = {"ideas": {}, "session": {"day": "2026-12-11"}}
    s = st["session"]
    a = {"id": "a1", "label": "Swap each 1 for 0."}
    twin = {"id": "a2", "label": "Swap each 1 for 0"}
    study._mark_seen(s, a)
    seen = study._seen(st, s)
    assert "a1" in seen["ids"] and study._textkey(twin["label"]) in seen["text"]
