"""Tests for tools/algo_practice.py (run: uvx pytest tools/test_algo_practice.py)."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import algo_check as ac  # noqa: E402
import algo_practice as ap  # noqa: E402


def concept(vault: Path, name: str):
    d = vault / "Modules" / ap.MODULE / "Concepts"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"---\ntags: [concept]\n---\n# {name}\n\n## Gaps\n", encoding="utf-8")


def test_question_hides_the_answer_and_right_trace_scores_full(tmp_path):
    q = ap.new_question(tmp_path, "trace", "insertion", random.Random(3))
    assert "answer" not in q and "steps" not in q and q["steps_expected"] >= 4
    want = [", ".join(map(str, s["array"])) for s in ac.trace("insertion", q["data"])["steps"]]
    r = ap.mark(tmp_path, q["id"], want, confidence="sure")
    assert r["all_correct"] and r["marks"] == r["of"] == len(want)
    rows = [json.loads(l) for l in (tmp_path / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["type"] == "trace" and rows[-1]["concepts"] == ["Insertion Sort"] and rows[-1]["confidence"] == "sure"
    assert "Insertion Sort" in (tmp_path / ap.LOG).read_text(encoding="utf-8")


def test_wrong_trace_goes_to_mistakes_and_gaps(tmp_path):
    concept(tmp_path, "Selection Sort")
    q = ap.new_question(tmp_path, "trace", "selection", random.Random(5))
    r = ap.mark(tmp_path, q["id"], ["1, 2, 3"], confidence="sure")
    assert not r["all_correct"] and r["first_wrong"] == 1
    m = json.loads((tmp_path / "Progress" / "mistakes.json").read_text(encoding="utf-8"))
    m = m if isinstance(m, list) else m.get("items", m)
    assert m[-1]["concept"] == "Selection Sort" and m[-1]["category"] == "method"
    note = (tmp_path / "Modules" / ap.MODULE / "Concepts" / "Selection Sort.md").read_text(encoding="utf-8")
    assert "Trace log" in note or "trace" in note.lower()


def test_question_is_answered_once(tmp_path):
    q = ap.new_question(tmp_path, "growth", "binary", random.Random(1))
    assert "answer" not in q and "O(log n)" in q["options"]
    ap.mark(tmp_path, q["id"], answer="O(log n)")
    try:
        ap.mark(tmp_path, q["id"], answer="O(log n)")
        assert False, "a second attempt must be a new question"
    except FileNotFoundError:
        pass


def test_complexity_marking(tmp_path):
    concept(tmp_path, "Merge Sort")
    for seed in range(6):
        q = ap.new_question(tmp_path, "growth", "merge", random.Random(seed))
        r = ap.mark(tmp_path, q["id"], answer="O(n log n)")
        assert r["correct"], seed
    q = ap.new_question(tmp_path, "growth", "merge", random.Random(9))
    r = ap.mark(tmp_path, q["id"], answer="O(n^2)")
    assert not r["correct"] and r["answer"] == "O(n log n)"


def test_binary_questions_have_a_consistent_variant(tmp_path):
    for seed in range(20):
        q = ap.new_question(tmp_path, "trace", "binary", random.Random(seed))
        assert q["variant"] in ("code", "slides") and q["target"]
        assert ("end = n," in q["text"]) == (q["variant"] == "code")
