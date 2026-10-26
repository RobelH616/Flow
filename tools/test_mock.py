import json

import mastery
import mock
import results


def make(vault):
    c = vault / "Modules" / "ST" / "Concepts"
    c.mkdir(parents=True)
    for name, m in (("Git Basics", "60"), ("SQL Joins", "")):
        (c / f"{name}.md").write_text(f"---\nmastery: {m}\ncode:\ntested: {1 if m else 0}\nlast_tested:\ntags: [concept, mastery/{'shaky' if m else 'untested'}]\n---\n# {name}\n\n## Gaps\n-\n", encoding="utf-8")
    d = vault / "Papers" / "ST"
    (d / ".schemes").mkdir(parents=True)
    (d / ".attempts").mkdir()
    (vault / "Progress").mkdir()
    paper = d / "2026-10-27 Mock 1.md"
    paper.write_text("---\nmodule: ST\nstatus: unattempted\nscore:\n---\n"
                     "Q1\n<!-- answer:Q1 -->\nB\n<!-- /answer -->\nQ2\n<!-- answer:Q2 -->\nc\n<!-- /answer -->\n"
                     "Q3\n<!-- answer:Q3 -->\nE\n<!-- /answer -->\nQ4\n<!-- answer:Q4 -->\nA, C\n<!-- /answer -->\n", encoding="utf-8")
    (d / ".schemes" / "2026-10-27 Mock 1 - key.json").write_text(json.dumps({
        "scoring": {"abstain_letter": "E", "penalty_if_confirmed": 1},
        "questions": {"Q1": {"answer": "B", "concepts": ["Git Basics"], "explain": "x"},
                      "Q2": {"answer": "A", "concepts": ["Git Basics"], "explain": "y"},
                      "Q3": {"answer": "D", "concepts": ["SQL Joins"]},
                      "Q4": {"answer": "C,A", "concepts": ["SQL Joins"]}}}), encoding="utf-8")
    (d / ".attempts" / "2026-10-27 Mock 1.json").write_text(json.dumps({"parts": {"Q1": {"confidence": "sure", "seconds": 40},
        "Q2": {"confidence": "guess"}, "Q4": {"confidence": "unsure"}}}), encoding="utf-8")
    return paper


def test_mark_scores_logs_updates_mastery_and_mistakes(tmp_path):
    paper = make(tmp_path)
    out = mock.mark(tmp_path, paper)
    assert (out["got"], out["total"], out["wrong"], out["abstained"]) == (2, 4, 1, 1)
    assert out["penalised"] == 1                       # 2 right - 1 wrong × 1
    rows = results.load(tmp_path)
    assert len(rows) == 4 and all(r["source"] == "mock" and r["attempt"] == 1 for r in rows)
    assert next(r for r in rows if r["q"] == "Q1")["confidence"] == "sure"
    git = mastery.note_path(tmp_path, "Git Basics").read_text(encoding="utf-8")
    assert "mastery: 56" in git and "tested: 2" in git          # round(0.6*60 + 0.4*50)
    sql = mastery.note_path(tmp_path, "SQL Joins").read_text(encoding="utf-8")
    assert "mastery: 50" in sql and "mastery/shaky" in sql      # untested → score
    assert "Q2" in (tmp_path / "Progress" / "mistakes.json").read_text(encoding="utf-8")
    assert "status: marked" in paper.read_text(encoding="utf-8")
    assert "2/4 (50%)" in (paper.parent / "2026-10-27 Mock 1 - Marked.md").read_text(encoding="utf-8")


def test_letters_ignores_working_and_reads_lowercase():
    assert mock.letters("B\nbecause a is wrong") == {"B"}
    assert mock.letters("a c") == {"A", "C"}
    assert mock.letters("I think it is a trick") == set()


def test_coaching_says_when_E_pays(tmp_path):
    rows = [{"confidence": "guess", "status": s} for s in ("wrong", "wrong", "correct", "wrong")]
    tips = mock.coaching(rows, {"abstain_letter": "E", "penalty_if_confirmed": 1})
    assert tips and "E would have scored more" in tips[0]
