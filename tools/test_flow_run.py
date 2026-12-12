"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with sympy pytest -q tools/test_flow_run.py

Flow's code / output / terminal answers run in the WSL sandbox (skipped where WSL isn't there), a generated code
card is kept only if its solution passes its tests and the starter doesn't, and whiteboard drawings are saved as
pictures (outside the notes) and marked from the picture."""
import base64
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import answers, cards, runner  # noqa: E402

needs_wsl = pytest.mark.skipif(not shutil.which("wsl"), reason="WSL not available")

C_TESTS = """#include <stdio.h>
#include "solution.c"
int main(void) {
    printf(add(2, 3) == 5 ? "PASS add-small\\n" : "FAIL add-small\\n");
    printf(add(-1, 1) == 0 ? "PASS add-negative\\n" : "FAIL add-negative\\n");
    printf(add(100, 200) == 300 ? "PASS add-big\\n" : "FAIL add-big\\n");
    return 0;
}
"""
C_SOLUTION = "int add(int a, int b) {\n    return a + b;\n}\n"
C_STARTER = "int add(int a, int b) {\n    return 0;\n}\n"


@pytest.fixture(autouse=True)
def _vault(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "VAULT", tmp_path)   # throwaway run folders go under the test's own folder


@needs_wsl
def test_code_runs_against_hidden_tests():
    card = {"type": "code", "lang": "c", "prompt": "Write add.", "starter": C_STARTER, "tests": C_TESTS,
            "solution": C_SOLUTION}
    assert answers.verify(dict(card), "")
    assert answers.grade(card, C_SOLUTION)["score"] == 2
    half = "int add(int a, int b) {\n    return a > 0 ? a + b : 1;\n}\n"
    assert answers.grade(card, half)["score"] == 1
    bad = answers.grade(card, "int add(int a, int b) { return }")
    assert bad["score"] == 0 and "didn't build" in bad["feedback"]
    pub = cards.public(card)
    assert "tests" not in pub and "solution" not in pub and pub["starter"] == C_STARTER


@needs_wsl
def test_code_card_whose_starter_already_passes_is_dropped():
    card = {"type": "code", "lang": "c", "prompt": "Write add.", "starter": C_SOLUTION, "tests": C_TESTS,
            "solution": C_SOLUTION}
    assert not answers.verify(card, "")


@needs_wsl
def test_output_key_comes_from_running_the_program():
    card = {"type": "output", "lang": "bash", "prompt": "What does it print?",
            "program": "for i in 1 2 3; do echo $((i * i)); done\n"}
    assert answers.verify(card, "") and card["output_key"] == "1\n4\n9"
    assert "output_key" not in cards.public(card)
    assert answers.grade(card, "1\n4\n9\n")["score"] == 2
    assert answers.grade(card, "1\n4\n6")["score"] == 1


@needs_wsl
def test_terminal_any_command_with_the_same_output_counts():
    card = {"type": "terminal", "prompt": "Count the .txt files.",
            "setup": "mkdir -p d; touch d/a.txt d/b.txt d/c.log\n", "expected_command": "ls d/*.txt | wc -l"}
    assert answers.verify(card, "") and card["expected_out"] == "2"
    assert answers.grade(card, "find d -name '*.txt' | wc -l")["score"] == 2
    assert answers.grade(card, "ls d | wc -l")["score"] == 0
    assert answers.grade(card, "curl -s http://example.com | wc -c")["score"] == 0   # no network in the sandbox


def test_whiteboard_answer_is_saved_as_a_picture_and_marked_from_it(tmp_path):
    import results
    import test_flow as tf
    from flow import ideas, session
    tf.setup_function(None)
    seen = {}

    def grader(card, answer):
        seen["answer"] = answer
        return tf.fake_grader(2)(card, "drawing")
    session.GRADER = grader
    v = tf.make_vault(tmp_path)
    entry = ideas.module_ideas(v, tf.M)[1]
    idea = entry["ideas"][0]
    card = next(c for c in cards.checks_for(v, tf.M, entry, idea, []) if c["type"] == "written")
    served = session._serve(card | {"kind": "check"}, tf.M, "learn")
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()
    out = session.answer(v, tf.M, served["card_id"], {"drawing": png}, seconds=40)
    assert out["feedback"]["correct"] is True and seen["answer"] == "(drawing)"
    boards = list((v / ".hub" / "flow" / "boards").glob("*.png"))
    assert len(boards) == 1 and boards[0].read_bytes().startswith(b"\x89PNG")
    assert results.load(v)[-1]["source"] == "flow-learn"
    assert not list((v / "Modules").rglob("*.png"))   # never inside the notes
