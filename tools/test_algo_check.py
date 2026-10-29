"""Tests for tools/algo_check.py (run: uvx pytest tools/test_algo_check.py)."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import algo_check as ac  # noqa: E402


def test_sorts_match_the_lecture_test_and_python():
    # sort.c test(): {5, 7, 3, 1, 4} → {1, 3, 4, 5, 7} for every algorithm
    for alg in ("selection", "insertion", "quick", "merge"):
        assert ac.trace(alg, [5, 7, 3, 1, 4])["result"] == [1, 3, 4, 5, 7]
    r = random.Random(1)
    for _ in range(200):
        xs = [r.randrange(20) for _ in range(r.randrange(0, 15))]   # duplicates included
        for alg in ("selection", "insertion", "quick", "merge"):
            assert ac.trace(alg, xs)["result"] == sorted(xs), (alg, xs)


def test_lecture_selection_sort_is_not_the_textbook_one():
    # sort.c swaps whenever xs[i] > xs[m], so pass 1 on 5,7,3,1,4 gives 4,5,3,1,7 (textbook: 5,4,3,1,7)
    assert ac.trace("selection", [5, 7, 3, 1, 4])["steps"][0]["array"] == [4, 5, 3, 1, 7]


def test_binary_search_slide_walkthrough():
    # lectures 8-9 p.16: 'a'..'o', target 'f': mid 7, 3, 5; end 14 → 6; start 0 → 4; found in 3 comparisons
    letters = [chr(c) for c in range(ord("a"), ord("p"))]
    t = ac.trace("binary", letters, "f", "slides")
    assert [s["mid"] for s in t["steps"]] == [7, 3, 5] and t["result"] == 5
    assert [(s["start"], s["end"]) for s in t["steps"]] == [(0, 14), (0, 6), (4, 6)]
    code = ac.trace("binary", letters, "f")          # search.c: end = n exclusive
    assert code["steps"][0]["end"] == 15 and code["result"] == 5
    assert ac.trace("binary", letters, "z")["result"] == -1


def test_check_trace_finds_first_wrong_step():
    good = "4,5,3,1,7 | 1,4,3,5,7 | 1,3,4,5,7 | 1,3,4,5,7".split("|")
    assert ac.check_trace("selection", [5, 7, 3, 1, 4], good)["all_correct"]
    bad = ["5,4,3,1,7", "1,4,3,5,7", "1,3,4,5,7", "1,3,4,5,7"]       # the textbook first pass
    r = ac.check_trace("selection", [5, 7, 3, 1, 4], bad)
    assert r["first_wrong"] == 1 and r["correct_steps"] == 3
    short = ac.check_trace("insertion", [5, 7, 3, 1, 4], ["5,7,3,1,4"])
    assert short["first_wrong"] == 2 and not short["all_correct"]


def test_graph_traversals_follow_listed_order():
    g = ac.parse_graph("A:B,C; B:D; C:D,E; D:; E:")
    assert ac.trace("bfs", g, "A")["result"] == ["A", "B", "C", "D", "E"]
    assert ac.trace("dfs", g, "A")["result"] == ["A", "B", "D", "C", "E"]
    assert ac.check_trace("dfs", g, ["A, B, D, C, E"], "A")["all_correct"]


def test_growth_classes():
    want = {("selection", "best"): "O(n^2)", ("insertion", "best"): "O(n)", ("insertion", "worst"): "O(n^2)",
            ("merge", "worst"): "O(n log n)", ("quick", "random"): "O(n log n)", ("binary", "worst"): "O(log n)",
            ("binary", "best"): "O(1)", ("linear", "worst"): "O(n)", ("bfs", "worst"): "O(n)"}
    for (alg, case), cls in want.items():
        assert ac.growth_builtin(alg, case)["class"] == cls, (alg, case)


def test_quicksort_worst_case_is_quadratic():
    # lecture 17 p.13: O(n^2) in the worst case. Reversed input is NOT it for a middle pivot; the adversary is.
    xs = ac.quick_killer(64)
    assert sorted(xs) == list(range(64))
    assert ac.growth_builtin("quick", "worst", sizes=[16, 32, 64, 128, 256, 512])["class"] == "O(n^2)"


def test_fit_and_answer_normalising():
    assert ac.fit([(n, 3 * n * n + 5) for n in (8, 16, 32, 64, 128, 256)])["class"] == "O(n^2)"
    assert ac.fit([(n, 7) for n in (8, 16, 32, 64)])["class"] == "O(1)"
    for s, c in (("O(n²)", "O(n^2)"), ("O(log(n))", "O(log n)"), ("O(n*log(n))", "O(n log n)"), ("O(n)", "O(n)"),
                 ("big O(1)", "O(1)"), ("O(n lg n)", "O(n log n)")):
        assert ac.norm_class(s) == c, s
