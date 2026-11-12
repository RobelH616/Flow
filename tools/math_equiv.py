# /// script
# requires-python = ">=3.11"
# dependencies = ["sympy>=1.13"]
# ///
"""Mark a typed maths answer by checking that it is mathematically EQUIVALENT to the expected one (SymPy), so that
x^2-1 and (x-1)(x+1), 1/2 and 0.5 and 50%, {3,1,2} and {1,2,3}, or p → q and ¬p ∨ q all score as correct.

    uv run tools/math_equiv.py "<student answer>" "<expected answer>" [--form NAME] [--json]

It prints EQUIVALENT, DIFFERENT or UNPARSED and the reason.

    EQUIVALENT  proved equal (or, where said, equal at every test point)
    DIFFERENT   shown unequal, with a counterexample where there is one
    UNPARSED    the answer couldn't be read as maths, or the comparison couldn't be decided. This means: mark it
                yourself (the tutor/model), never guess. It is always the answer for prose, unknown names and
                anything unsafe.

Accepted: typed maths (2x+3, (x+1)(x-1), x^2, 3/4, 0.75, 75%, sqrt(2), |x|, n!, pi, e, ln, log, log_2(8), sin/cos/tan,
C(5,2), "5 choose 2", "7 mod 3"), unicode (× ÷ · − √ π ≤ ≥ ≠ ² ³ ∞), simple LaTeX (\\frac, \\sqrt, \\cdot, \\times,
\\binom, \\le, ^{..}, \\left/\\right, $..$), equations and inequalities in one variable ("2x + 1 = 7", "1 < x <= 3"),
solution lists ("x = 2 or x = -3", "2, -3"), sets {..}, ordered tuples (..), intervals such as [1, 3) (only when the
expected answer is clearly an interval), and propositional logic written with ∧ ∨ ¬ → ↔ ⊕, -> <-> or the words
and/or/not/implies/xor (via verify_math.py). Boolean algebra in the a'b + c style is NOT read here (+ and juxtaposition
mean arithmetic): use `uv run tools/verify_math.py equiv` for that.
Variables are single letters; a longer unknown word makes the answer UNPARSED rather than a guess.

A decimal equals an exact non-terminating value (1/3, √2, π) only if it is that value correctly rounded to the digits
written, with at least 3 significant figures. --form simplified_fraction | integer | expanded | factorised reports
whether an equivalent answer is also in that form (form_ok).

Never uses eval on raw input: answers are reduced to a small character set and whitelisted names before SymPy's
parser sees them. First drafted by Codex (delegated), then rewritten after review; the idea is the user's.
"""
from __future__ import annotations

import argparse
import decimal
import json
import math
import random
import re
import sys
import threading
from pathlib import Path

import sympy as sp
from sympy.parsing.sympy_parser import convert_xor, implicit_multiplication_application, parse_expr, standard_transformations

TRANSFORMS = standard_transformations + (convert_xor, implicit_multiplication_application)
FUNCS = {"sqrt": sp.sqrt, "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "log": sp.log, "ln": sp.log, "exp": sp.exp,
         "binomial": sp.binomial, "factorial": sp.factorial, "Abs": sp.Abs, "Mod": sp.Mod, "root": sp.root}
CONSTS = {"pi": sp.pi, "e": sp.E, "oo": sp.oo}
GLOBALS = {"__builtins__": {}, "Integer": sp.Integer, "Rational": sp.Rational, "Float": sp.Float, "Symbol": sp.Symbol}
ALLOWED = re.compile(r"[0-9A-Za-z_+\-*/^(), .!]*")
FORMS = ("", "simplified_fraction", "integer", "expanded", "factorised")
LOGIC = re.compile(r"[∧∨¬→⇒↔⇔⊕⊤⊥]|<->|->|\b(?:and|or|not|implies|xor|iff)\b", re.I)
RELATION = re.compile(r"<=|>=|!=|=|<|>")
TIMEOUT = 6.0
POINTS = 12


class Unreadable(ValueError):
    pass


# ---------------------------------------------------------------- reading
def normalise(s: str) -> str:
    """Unicode and LaTeX to plain typed maths. Raises Unreadable for anything empty, overlong or unsafe."""
    if not isinstance(s, str) or not s.strip():
        raise Unreadable("it is empty")
    if len(s) > 300:
        raise Unreadable("it is longer than 300 characters")
    if "__" in s or "`" in s or re.search(r"\b(?:lambda|import|eval|exec)\b", s) or re.search(r"(?<!\d)\.(?!\d)|\d\.(?!\d)", s.replace("...", "")):
        raise Unreadable("it isn't written as maths")
    s = s.strip().strip("$").strip()
    for a, b in (("×", "*"), ("·", "*"), ("÷", "/"), ("−", "-"), ("–", "-"), ("√", "sqrt"), ("π", "pi"), ("≤", "<="), ("≥", ">="),
                 ("≠", "!="), ("∞", "oo"), ("∅", "{}"), ("²", "^2"), ("³", "^3"), ("%", "/100"),
                 ("\\left", ""), ("\\right", ""), ("\\cdot", "*"), ("\\times", "*"), ("\\div", "/"), ("\\leq", "<="), ("\\geq", ">="),
                 ("\\neq", "!="), ("\\le", "<="), ("\\ge", ">="), ("\\ne", "!="), ("\\pi", "pi"), ("\\infty", "oo"),
                 ("\\emptyset", "{}"), ("\\varnothing", "{}"), ("\\{", "{"), ("\\}", "}"), ("\\ln", "ln"), ("\\log", "log"),
                 ("\\sin", "sin"), ("\\cos", "cos"), ("\\tan", "tan"), ("\\,", " "), ("\\ ", " "), ("**", "^")):
        s = s.replace(a, b)
    s = re.sub(r"\binf(?:inity)?\b", "oo", s)
    for _ in range(4):   # innermost first, so nested \frac and \sqrt work
        s = re.sub(r"\\d?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"((\1)/(\2))", s)
        s = re.sub(r"\\sqrt\s*\[([^\]]+)\]\s*\{([^{}]*)\}", r"root(\2,\1)", s)
        s = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"sqrt(\1)", s)
        s = re.sub(r"\\binom\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"binomial(\1,\2)", s)
        s = re.sub(r"\^\s*\{([^{}]*)\}", r"^(\1)", s)
    s = re.sub(r"\blog_?\{?(\d+)\}?\s*\(([^()]*)\)", r"(log(\2)/log(\1))", s)
    s = re.sub(r"(\w+)\s+choose\s+(\w+)", r"binomial(\1,\2)", s, flags=re.I)
    s = re.sub(r"\b(?:nCr|C)\s*\(([^(),]+),([^(),]+)\)", r"binomial(\1,\2)", s)
    s = re.sub(r"(\w+|\([^()]*\))\s+mod\s+(\w+|\([^()]*\))", r"Mod(\1,\2)", s, flags=re.I)
    return s.strip()


def expression(s: str) -> sp.Expr:
    """One plain expression (already normalised) as a SymPy expression."""
    for _ in range(4):
        s = re.sub(r"\|([^|]+)\|", r"Abs(\1)", s)
    s = re.sub(r"(\w+|\([^()]*\))!", r"factorial(\1)", s)
    if "\\" in s or not ALLOWED.fullmatch(s):
        bad = re.sub(r"[0-9A-Za-z_+\-*/^(), .!]", "", s)[:10]
        raise Unreadable(f"it has notation I can't read ({bad or 'unknown'})")
    names = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", s))
    unknown = sorted(n for n in names if n not in FUNCS and n not in CONSTS and not re.fullmatch(r"[A-Za-z]", n))
    if unknown:
        raise Unreadable(f"'{unknown[0]}' isn't a name I know (variables are single letters)")
    local = dict(FUNCS) | {n: sp.Symbol(n, real=True) for n in names if len(n) == 1} | CONSTS
    try:
        out = parse_expr(s, local_dict=local, global_dict=GLOBALS, transformations=TRANSFORMS)
    except Exception as e:
        raise Unreadable(f"it doesn't parse ({str(e).splitlines()[0][:60]})") from None
    if not isinstance(out, sp.Expr) or out.has(sp.zoo, sp.nan):
        raise Unreadable("it isn't a single expression")
    return out


def top_split(s: str, sep: str = ",") -> list[str]:
    depth, out, start = 0, [], 0
    for i, ch in enumerate(s):
        depth += (ch in "({[") - (ch in ")}]")
        if depth == 0 and ch == sep:
            out.append(s[start:i].strip())
            start = i + 1
    return out + [s[start:].strip()]


def relation(s: str):
    """'2x + 1 = 7' or '1 < x <= 3' as a SymPy relation (or a conjunction of them)."""
    bits = RELATION.split(s)
    ops = RELATION.findall(s)
    if len(bits) > 3 or any(not b.strip() for b in bits):
        raise Unreadable("the relation isn't one I can read")
    vals = [expression(b.strip()) for b in bits]
    make = {"=": sp.Eq, "!=": sp.Ne, "<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}
    rels = [make[op](a, b) for a, op, b in zip(vals, ops, vals[1:])]
    return sp.And(*rels) if len(rels) > 1 else rels[0]


def read(s: str, interval: bool = False) -> tuple[str, object]:
    """(kind, value): kind is number | expression | equation | set | tuple | interval | logic."""
    n = normalise(s)
    has_rel = bool(RELATION.search(n.replace("<->", " ").replace("->", " ")))   # an arrow is not an inequality
    if LOGIC.search(n) and not has_rel:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import verify_math
        try:
            got = verify_math.expr(n)
            return "logic", got[0] if isinstance(got, tuple) else got
        except BaseException as e:   # its parser exits on bad input
            raise Unreadable(f"the logic doesn't parse ({str(e)[:60]})") from None
    if n in ("{}", "{ }"):
        return "set", []
    if n.startswith("{") and n.endswith("}") and top_split(n[1:-1]) is not None and _balanced(n[1:-1]):
        return "set", [read(x) for x in top_split(n[1:-1])]
    if interval and len(n) > 2 and n[0] in "[(" and n[-1] in "])" and len(top_split(n[1:-1])) == 2 and _balanced(n[1:-1]):
        a, b = top_split(n[1:-1])
        return "interval", (n[0] == "[", expression(a), expression(b), n[-1] == "]")
    if "[" in n or "]" in n or "{" in n or "}" in n:
        raise Unreadable("the brackets aren't a set or interval I can read")
    parts = re.split(r"\s+(?:or|and)\s+|,", n) if (re.search(r"\s(?:or|and)\s", n) and has_rel and "<" not in n and ">" not in n) else None
    if parts is None and "," in n and not (n.startswith("(") and n.endswith(")") and _balanced(n[1:-1])) and len(top_split(n)) > 1:
        parts = top_split(n)
    if parts:   # a solution list: "x = 2 or x = -3", "x = 2, -3", "2, -3"
        vals = []
        for p in parts:
            m = re.fullmatch(r"\s*[A-Za-z]\s*=\s*(.+)", p)
            vals.append(read(m.group(1) if m else p))
        return "set", vals
    if has_rel:
        if re.search(r"\s(?:or|and)\s", n):
            pieces = [relation(p) for p in re.split(r"\s+and\s+", n)] if " or " not in n else None
            if not pieces:
                raise Unreadable("I can't read 'or' between inequalities")
            return "equation", sp.And(*pieces)
        return "equation", relation(n)
    if n.startswith("(") and n.endswith(")") and _balanced(n[1:-1]) and len(top_split(n[1:-1])) > 1:
        return "tuple", [read(x) for x in top_split(n[1:-1])]
    v = expression(n)
    return ("expression" if v.free_symbols else "number"), v


def _balanced(s: str) -> bool:
    depth = 0
    for ch in s:
        depth += (ch in "({[") - (ch in ")}]")
        if depth < 0:
            return False
    return depth == 0


# ---------------------------------------------------------------- deciding
def with_timeout(fn, *args):
    """fn(*args), or None if it takes longer than TIMEOUT seconds (SymPy can spin on odd input)."""
    box: list = []
    t = threading.Thread(target=lambda: box.append(fn(*args)), daemon=True)
    t.start()
    t.join(TIMEOUT)
    return box[0] if box else None


def _proved_zero(d: sp.Expr) -> bool:
    return any(f(d) == 0 for f in (sp.simplify, sp.expand, sp.trigsimp, lambda e: sp.simplify(sp.expand_log(e, force=True))))


def same_value(a: sp.Expr, b: sp.Expr) -> tuple[str, str]:
    """Two expressions: proved equal, shown different at a point, or undecided."""
    try:
        if a == b or with_timeout(_proved_zero, a - b):
            return "equivalent", "the same after simplifying"
    except Exception:
        pass
    syms = sorted(a.free_symbols | b.free_symbols, key=lambda x: x.name)
    if not syms:
        try:
            diff = abs(complex(sp.N(a - b, 40)))
        except Exception:
            return "unparsed", "the two values couldn't be compared"
        return ("different", f"{sp.nsimplify(a) if a.is_Rational else sp.N(a, 8)} is not {sp.nsimplify(b) if b.is_Rational else sp.N(b, 8)}") \
            if diff > 1e-25 else ("unparsed", "the values agree to 25 places but couldn't be proved equal")
    rng, good = random.Random(34159), 0
    for _ in range(200):
        sub = {x: sp.Rational(rng.randint(-12, 12), rng.randint(1, 7)) for x in syms}
        try:
            x, y = complex(sp.N(a.subs(sub), 30)), complex(sp.N(b.subs(sub), 30))
        except Exception:
            continue
        if not all(map(math.isfinite, (x.real, x.imag, y.real, y.imag))):
            continue
        if abs(x - y) > 1e-9 * max(1.0, abs(x), abs(y)):
            at = ", ".join(f"{k} = {v}" for k, v in sub.items())
            return "different", f"they differ at {at}: {sp.N(a.subs(sub), 6)} against {sp.N(b.subs(sub), 6)}"
        good += 1
        if good >= POINTS:
            return "equivalent", f"equal at {good} test points (not proved symbolically)"
    return "unparsed", "couldn't find enough points to compare them at"


def decimal_rule(student_text: str, a: sp.Expr, b: sp.Expr) -> tuple[str, str] | None:
    """A typed decimal against an exact value that doesn't terminate: correctly rounded, 3+ significant figures."""
    text = student_text.strip().strip("$").replace("−", "-").strip()
    if not re.fullmatch(r"[+-]?\d*\.\d+", text) or b.free_symbols or not b.is_real:
        return None
    if b.is_Rational and not (set(sp.factorint(b.q)) - {2, 5}):
        return None   # terminating: compared exactly
    places = len(text.split(".")[1])
    sig = len(text.lstrip("+-").replace(".", "").lstrip("0"))
    want = decimal.Decimal(str(sp.N(b, 60))).quantize(decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP)
    if decimal.Decimal(text) != want:
        return "different", f"{text} is not {sp.sstr(b)} rounded to {places} decimal place{'s' if places != 1 else ''} ({want})"
    if sig < 3:
        return "different", f"{text} is too rough for {sp.sstr(b)}: give it exactly, or to at least 3 significant figures"
    return "equivalent", f"{sp.sstr(b)} correctly rounded to {places} decimal places"


def solution_set(rel, var):
    s = sp.solveset(rel, var, domain=sp.S.Reals) if not isinstance(rel, sp.And) else \
        sp.Intersection(*[sp.solveset(r, var, domain=sp.S.Reals) for r in rel.args])
    return s


def _plain(s) -> bool:
    return not s.atoms(sp.ConditionSet, sp.ImageSet) and not isinstance(s, (sp.ConditionSet, sp.ImageSet))


def same(a: tuple, b: tuple, a_text: str = "") -> tuple[str, str]:
    (ka, va), (kb, vb) = a, b
    if ka == "set" and kb == "equation" or ka == "equation" and kb == "set" or (ka in ("number", "expression") and kb == "equation") \
            or (ka == "equation" and kb in ("number", "expression")) or (ka == "set" and kb in ("number",)) or (ka == "number" and kb == "set"):
        # a bare value or a list of values against an equation or a set: compare as solution sets
        sa, sb = _as_values(a), _as_values(b)
        if sa is None or sb is None:
            return "unparsed", "one is an equation I couldn't solve to compare with the other"
        return same(("set", sa), ("set", sb))
    if ka == "logic" or kb == "logic":
        if ka != kb:
            return "unparsed", "only one of them is a logic formula"
        from sympy.logic.inference import satisfiable
        return ("equivalent", "the same truth table") if not satisfiable(sp.Xor(va, vb)) else \
            ("different", "their truth tables differ, e.g. when " + ", ".join(f"{k} is {'true' if v else 'false'}"
                                                                           for k, v in sorted(satisfiable(sp.Xor(va, vb)).items(), key=lambda kv: str(kv[0]))))
    if ka == "set" and kb == "set":
        left = list(vb)
        for x in va:
            hit = next((i for i, y in enumerate(left) if same(x, y)[0] == "equivalent"), None)
            if hit is None:
                if any(same(x, y)[0] == "unparsed" for y in left):
                    return "unparsed", "couldn't compare the elements"
                if any(same(x, y)[0] == "equivalent" for y in vb):
                    continue   # a repeated element: sets ignore duplicates
                return "different", "the elements differ"
            left.pop(hit)
        left = [y for y in left if not any(same(x, y)[0] == "equivalent" for x in va)]
        return ("equivalent", "the same elements") if not left else ("different", "the elements differ")
    if ka == "tuple" and kb == "tuple":
        if len(va) != len(vb):
            return "different", "they have different lengths"
        for i, (x, y) in enumerate(zip(va, vb), 1):
            v, how = same(x, y)
            if v != "equivalent":
                return v, f"position {i}: {how}"
        return "equivalent", "the same in every position"
    if ka == "interval" and kb == "interval":
        lo, hi = same_value(va[1], vb[1]), same_value(va[2], vb[2])
        if "unparsed" in (lo[0], hi[0]):
            return "unparsed", "couldn't compare the endpoints"
        if lo[0] == "different" or hi[0] == "different":
            return "different", "the endpoints differ"
        return ("equivalent", "the same interval") if (va[0], va[3]) == (vb[0], vb[3]) else ("different", "an endpoint is open in one and closed in the other")
    if ka == "equation" and kb == "equation":
        syms = sorted(va.free_symbols | vb.free_symbols, key=lambda x: x.name)
        if len(syms) != 1:
            if isinstance(va, sp.Eq) and isinstance(vb, sp.Eq):   # same equation up to a constant factor
                ra, rb = va.lhs - va.rhs, vb.lhs - vb.rhs
                ratio = with_timeout(sp.simplify, ra / rb) if rb != 0 else None
                if ratio is not None and ratio.is_number and ratio != 0 and ratio.is_finite:
                    return "equivalent", "the same equation, rearranged"
            return "unparsed", "equations in more than one variable need marking by hand"
        try:
            sa, sb = with_timeout(solution_set, va, syms[0]), with_timeout(solution_set, vb, syms[0])
        except Exception:
            sa = sb = None
        if sa is None or sb is None or not _plain(sa) or not _plain(sb):
            return "unparsed", "couldn't solve both to compare them"
        if sa == sb or (sa - sb == sp.S.EmptySet and sb - sa == sp.S.EmptySet):
            return "equivalent", f"the same solutions ({sp.sstr(sa)})"
        return "different", f"the solutions differ: {sp.sstr(sa)} against {sp.sstr(sb)}"
    if ka in ("number", "expression") and kb in ("number", "expression"):
        rule = decimal_rule(a_text, va, vb) if a_text else None
        return rule or same_value(va, vb)
    return "different" if {ka, kb} <= {"set", "tuple", "interval", "number"} and ka != kb else "unparsed", f"one is a {ka} and the other a {kb}"


def _as_values(x: tuple) -> list | None:
    """An equation's solutions, a set's elements or a single value, as a list of (kind, value)."""
    kind, v = x
    if kind == "set":
        return v
    if kind in ("number", "expression"):
        return [x]
    syms = sorted(v.free_symbols, key=lambda s: s.name)
    if len(syms) != 1:
        return None
    try:
        s = with_timeout(solution_set, v, syms[0])
    except Exception:
        return None
    return [("number", e) for e in s] if isinstance(s, sp.FiniteSet) else None


def form_ok(text: str, value, form: str) -> bool:
    n = re.sub(r"\s+", "", normalise(text))
    if form == "integer":
        return bool(re.fullmatch(r"[+-]?\d+", n))
    if form == "simplified_fraction":
        m = re.fullmatch(r"\(?\(?([+-]?\d+)\)?/\(?(\d+)\)?\)?", n)
        return bool(re.fullmatch(r"[+-]?\d+", n)) or bool(m and int(m.group(2)) > 1 and math.gcd(int(m.group(1)), int(m.group(2))) == 1)
    if not isinstance(value, sp.Expr):
        return False
    if form == "expanded":
        return sp.expand(value) == value
    if form == "factorised":
        return isinstance(value, (sp.Mul, sp.Pow, sp.Symbol, sp.Number)) and (sp.factor(value) == value or sp.expand(value) != value)
    return True


def compare(student: str, expected: str, require_form: str = "") -> dict:
    """{"verdict": equivalent | different | unparsed, "how": why, "kind": what it was read as, "form_ok": bool}."""
    out = {"verdict": "unparsed", "how": "", "kind": "", "form_ok": True}
    if require_form not in FORMS:
        return out | {"how": f"unknown form '{require_form}'"}
    try:
        # an interval only when the expected answer clearly is one: an infinity, or a square bracket at either end
        hint = bool(re.search(r"oo|∞|inf", str(expected))) or bool(re.match(r"^\s*\$?\s*(\[.*\)|\(.*\]|\[.*\])\s*\$?\s*$", str(expected)))
        b = read(expected, interval=hint)
    except Unreadable as e:
        return out | {"how": f"could not read the expected answer: {e}"}
    except Exception as e:
        return out | {"how": f"could not read the expected answer ({type(e).__name__})"}
    try:
        a = read(student, interval=b[0] == "interval")
    except Unreadable as e:
        return out | {"how": f"could not read the student's answer: {e}"}
    except Exception as e:
        return out | {"how": f"could not read the student's answer ({type(e).__name__})"}
    try:
        verdict, how = same(a, b, student)
    except Exception as e:
        return out | {"how": f"could not compare them ({type(e).__name__})", "kind": b[0]}
    out |= {"verdict": verdict, "how": how, "kind": b[0]}
    if verdict == "equivalent" and require_form:
        try:
            out["form_ok"] = form_ok(student, a[1], require_form)
        except Exception:
            out["form_ok"] = False
        if not out["form_ok"]:
            out["how"] += f"; but it is not in the form asked for ({require_form.replace('_', ' ')})"
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("student")
    ap.add_argument("expected")
    ap.add_argument("--form", default="", choices=FORMS)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = compare(a.student, a.expected, a.form)
    print(json.dumps(r, ensure_ascii=False) if a.json else f"{r['verdict'].upper()}: {r['how']}")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
