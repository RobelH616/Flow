"""Run: uvx --with sympy pytest -q -p no:cacheprovider tools/test_math_equiv.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import math_equiv

E, D, U = "equivalent", "different", "unparsed"


@pytest.mark.parametrize(("student", "expected", "verdict"), [
    # equivalent forms score as correct
    ("x^2-1", "(x-1)(x+1)", E), ("1/2", "0.5", E), ("50%", "1/2", E), (r"\frac{2}{4}", "0.5", E),
    ("sqrt(8)", "2*sqrt(2)", E), ("2x+3", "3+2*x", E), ("{3,1,2}", "{1,2,3}", E), ("{1,1,2}", "{2,1}", E),
    ("x=2 or x=-3", "{-3,2}", E), ("x = 2, -3", "x=-3 or x=2", E), ("2, -3", "{-3,2}", E),
    ("p → q", "¬p ∨ q", E), ("¬(p ∧ q)", "¬p ∨ ¬q", E), ("p xor q", "p ⊕ q", E),
    ("p ↔ q", "(p and q) or (not p and not q)", E), ("p -> q", "not p or q", E), ("p <-> q", "q <-> p", E),
    ("log(8)/log(2)", "3", E), ("log_2(8)", "3", E), ("ln(e^3)", "3", E),
    ("C(5,2)", "10", E), ("5 choose 2", "10", E), (r"\binom{5}{2}", "10", E), ("7 mod 3", "1", E), ("4!", "24", E),
    ("(x+1)(x-1)", "x²−1", E), (r"\sqrt{4}", "2", E), ("π", "pi", E), ("3/4", "0.75", E), ("0.50", "1/2", E),
    ("n!", "factorial(n)", E), ("|x|", "Abs(x)", E), ("|x|", "sqrt(x^2)", E), ("sin(x)^2+cos(x)^2", "1", E),
    ("x=3", "3", E), ("3", "x = 3", E), ("2x+1=7", "x=3", E), ("x^2 = 4", "x = 2 or x = -2", E),
    ("1 < x <= 3", "x>1 and x<=3", E), ("x >= 2", "2 <= x", E), ("2x < 6", "x < 3", E),
    ("[1,3)", "[1,3)", E), ("(-∞,2]", "(-oo,2]", E), ("(1,2)", "(1,2)", E), ("(1, 1/2)", "(1, 0.5)", E),
    ("0.333", "1/3", E), ("0.6667", "2/3", E), ("1.414", "sqrt(2)", E), ("3.14", "pi", E),
    ("sqrt(2)", "2^(1/2)", E), (r"$\frac{x^{2}}{2}$", "x**2/2", E), (r"\dfrac{1}{\sqrt{2}}", "sqrt(2)/2", E),
    ("x*y + y*x", "2 x y", E), ("2(x+1)", "2x + 2", E), ("1/(x+1) + 1", "(x+2)/(x+1)", E), ("y = 2x + 1", "2x - y + 1 = 0", E),
    # shown different
    ("x^2", "2x", D), ("(1,2)", "(2,1)", D), ("0.3", "1/3", D), ("0.334", "1/3", D), ("0.33", "1/3", D),
    ("p → q", "q → p", D), ("p -> q", "q -> p", D), ("[1,3)", "[1,3]", D), ("x<2", "x<=2", D), ("{1,2}", "{1,3}", D), ("{1,2}", "{1,2,3}", D),
    ("2", "3", D), ("x", "|x|", D), ("x = 2", "x = 2 or x = -2", D), ("1/3", "0.3", D), ("(1,2,3)", "(1,2)", D),
    ("sqrt(x^2)", "x", D), ("x+1", "x-1", D), ("3.15", "pi", D),
    # not maths, unsafe or undecidable: never guessed
    ("it is three", "3", U), ("", "3", U), ("   ", "3", U), ("__import__('os')", "1", U), ("os.system('x')", "1", U),
    ("x" * 400, "1", U), ("foo(x)", "1", U), ("three", "3", U), ("xy", "x*y", U), ("p → q", "3", U),
    ("lambda: 1", "1", U), ("[1, 2", "[1,2]", U), ("3 because 1+2", "3", U), ("2 +", "2", U),
])
def test_cases(student, expected, verdict):
    got = math_equiv.compare(student, expected)
    assert got["verdict"] == verdict, got


def test_malicious_input_never_executes(tmp_path):
    marker = tmp_path / "ran"
    for bad in (f"__import__('os').system('echo hi > {marker.as_posix()}')", f"open('{marker.as_posix()}','w')",
                "().__class__.__bases__", "eval('1')", "exec('x=1')", "`ls`"):
        assert math_equiv.compare(bad, "1")["verdict"] == U
        assert math_equiv.compare("1", bad)["verdict"] == U
    assert not marker.exists()


def test_a_different_answer_comes_with_a_counterexample():
    got = math_equiv.compare("x^2", "2x")
    assert "differ at x = " in got["how"]
    assert "true" in math_equiv.compare("p → q", "q → p")["how"]


def test_unparsed_says_which_answer_and_why():
    assert "student's answer" in math_equiv.compare("it is three", "3")["how"]
    assert "expected answer" in math_equiv.compare("3", "three")["how"]


def test_form_checks():
    bad = math_equiv.compare("2/4", "1/2", "simplified_fraction")
    assert bad["verdict"] == E and bad["form_ok"] is False and "not in the form" in bad["how"]
    assert math_equiv.compare("1/2", "0.5", "simplified_fraction")["form_ok"] is True
    assert math_equiv.compare("0.5", "1/2", "simplified_fraction")["form_ok"] is False
    assert math_equiv.compare("4/2", "2", "integer")["form_ok"] is False
    assert math_equiv.compare("2", "4/2", "integer")["form_ok"] is True
    assert math_equiv.compare("(x-1)(x+1)", "x^2-1", "expanded")["form_ok"] is False
    assert math_equiv.compare("x^2-1", "(x-1)(x+1)", "expanded")["form_ok"] is True
    assert math_equiv.compare("(x-1)(x+1)", "x^2-1", "factorised")["form_ok"] is True
    assert math_equiv.compare("x^2-1", "(x-1)(x+1)", "factorised")["form_ok"] is False
    assert math_equiv.compare("1/2", "1/2")["form_ok"] is True


def test_the_whole_run_is_quick():
    import time
    t = time.time()
    for _ in range(20):
        math_equiv.compare("(x+1)^3", "x^3+3x^2+3x+1")
    assert time.time() - t < 20
