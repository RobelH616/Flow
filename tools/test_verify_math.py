"""Run: uvx --with sympy pytest -q tools/test_verify_math.py"""
import subprocess
import sys
from pathlib import Path

TOOL = str(Path(__file__).parent / "verify_math.py")


def run(*args) -> str:
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, encoding="utf-8")
    return r.stdout + r.stderr


KMAP = ["--vars", "a,b,c,d", "--minterms", "0,1,2,5,8,9,10"]


def test_minimal_answer_is_accepted():
    assert "CORRECT function. Also minimal" in run("check-min", "b'c' + b'd' + a'c'd", *KMAP)


def test_juxtaposed_primes_mean_and_of_literals():
    # a'bc'd is a'∧b∧c'∧d (minterm 5), not a'∧(b∧c)'∧d
    assert "CORRECT function. But NOT minimal: 8 literals" in run("check-min", "b'c' + b'd' + a'bc'd", *KMAP)


def test_wrong_cover_is_caught_with_a_counterexample():
    assert "WRONG" in run("check-min", "b'c'", *KMAP)


def test_de_morgan_and_converse():
    assert "EQUIVALENT" in run("equiv", "¬(x ∧ y)", "¬x ∨ ¬y")
    assert "NOT EQUIVALENT" in run("equiv", "x → y", "y → x")


def test_affirming_the_consequent_is_invalid():
    assert "INVALID" in run("entails", "p → q", "q", "--conclusion", "p")
    assert "VALID" in run("entails", "p → q", "p", "--conclusion", "q")


def test_lecture_overflow_example():
    out = run("add", "0111", "0001")
    assert "= 1000" in out and "OVERFLOW" in out
    assert "no overflow" in run("add", "1111", "0001")


def test_number_representations():
    out = run("num", "-5", "--bits", "8")
    assert "two's complement:  11111011" in out and "sign-magnitude:    10000101" in out


def test_relation_properties():
    out = run("relation", "{(1,1),(2,2),(3,3),(1,2),(2,3)}", "--on", "{1,2,3}")
    assert "transitive no" in out and "(1,3)" in out
