# /// script
# requires-python = ">=3.11"
# dependencies = ["sympy>=1.13"]
# ///
"""Compute, don't trust: check answer keys and student answers for questions that have one exact answer.

Used by make-paper (every answer key with a computable answer) and mark-paper (checking the student's working).
Accepts the lectures' notation: ∧ · & * and   ∨ + | or   ¬ ~ ! not (or a postfix ')   ⊕ ^ xor   → ⇒ ->   ↔ ⇔ <->
Constants 0/1 (or ⊤/⊥, true/false). Variables: letters/words with optional digits or _ (x, y1, x_2).

    uv run tools/verify_math.py minimise --vars a,b,c,d --minterms 0,1,2,5,8,9,10 [--dontcares 7,15]
    uv run tools/verify_math.py check-min "b'c' + b'd' + a'c'd" --vars a,b,c,d --minterms 0,1,2,5,8,9,10
    uv run tools/verify_math.py equiv "¬(x ∧ y)" "¬x ∨ ¬y"
    uv run tools/verify_math.py table "(x ∧ y) ⊕ z" [--vars x,y,z]
    uv run tools/verify_math.py entails "p → q" "p" --conclusion "q"       (is the argument valid?)
    uv run tools/verify_math.py num -5 --bits 8                           (all representations of a value)
    uv run tools/verify_math.py bits 11111011 [--bits 8]                  (what a bit pattern means)
    uv run tools/verify_math.py add 0111 0001                             (n-bit addition: carry, overflow)
    uv run tools/verify_math.py relation "{(1,2),(2,3),(1,1)}" --on "{1,2,3}"
    uv run tools/verify_math.py sets "A={1,2,3}" "B={2,4}" --expr "(A ∪ B) \\ (A ∩ B)"
"""
from __future__ import annotations

import argparse
import itertools
import re
import sys

from sympy import And, Implies, Not, Or, Symbol, Xor, Equivalent, false, simplify_logic, true
from sympy.logic import POSform, SOPform
from sympy.logic.inference import satisfiable

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------- Boolean expressions in course notation
TOKEN = re.compile(r"\s*(?:(<->|↔|⇔|->|→|⇒)|([∧·&*]|\band\b)|([∨+|]|\bor\b)|([⊕^]|\bxor\b)|([¬~!]|\bnot\b)|(')|(\()|(\))"
                   r"|([01⊤⊥]|\btrue\b|\bfalse\b)|([A-Za-z][A-Za-z0-9_]*))")


def tokens(s: str) -> list[tuple[str, str]]:
    out, i = [], 0
    s = s.strip()
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m or m.end() == i:
            if s[i].isspace():
                i += 1
                continue
            raise SystemExit(f"can't read {s[i:]!r} in {s!r}")
        kinds = ["iff_imp", "and", "or", "xor", "not", "prime", "(", ")", "const", "var"]
        k = next(kinds[j] for j, g in enumerate(m.groups()) if g is not None)
        out.append((k, m.group(0).strip()))
        i = m.end()
    return out


class Parser:
    """Precedence (lowest first): ↔, →, ∨, ⊕, ∧ (also implicit, as in 'ab' meaning a∧b), ¬, postfix '."""

    def __init__(self, s: str, known: list[str] | None = None):
        known = set(known or [])
        self.t, self.i = [], 0
        for k, v in tokens(s):
            # "a'bc'd" with variables a,b,c,d: "bc" is b then c, so split it before primes are applied
            if k == "var" and known and v not in known and all(ch in known for ch in v):
                self.t += [("var", ch) for ch in v]
            else:
                self.t.append((k, v))
        self.vars: dict[str, Symbol] = {}

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def parse(self):
        e = self.iff()
        if self.i != len(self.t):
            raise SystemExit(f"unexpected {self.peek()[1]!r}")
        return e

    def iff(self):
        e = self.imp()
        while self.peek()[1] in ("<->", "↔", "⇔"):
            self.take()
            e = Equivalent(e, self.imp())
        return e

    def imp(self):
        e = self.or_()
        if self.peek()[1] in ("->", "→", "⇒"):
            self.take()
            return Implies(e, self.imp())   # right-associative
        return e

    def or_(self):
        e = self.xor()
        while self.peek()[0] == "or":
            self.take()
            e = Or(e, self.xor())
        return e

    def xor(self):
        e = self.and_()
        while self.peek()[0] == "xor":
            self.take()
            e = Xor(e, self.and_())
        return e

    def and_(self):
        e = self.unary()
        while self.peek()[0] == "and" or self.peek()[0] in ("var", "const", "(", "not"):   # implicit AND: a b, a(b+c)
            if self.peek()[0] == "and":
                self.take()
            e = And(e, self.unary())
        return e

    def unary(self):
        if self.peek()[0] == "not":
            self.take()
            return Not(self.unary())
        e = self.atom()
        while self.peek()[0] == "prime":
            self.take()
            e = Not(e)
        return e

    def atom(self):
        k, v = self.take() if self.i < len(self.t) else (None, None)
        if k == "(":
            e = self.iff()
            if self.take()[0] != ")":
                raise SystemExit("missing )")
            return e
        if k == "const":
            return true if v in ("1", "⊤", "true") else false
        if k == "var":
            return self.vars.setdefault(v, Symbol(v))
        raise SystemExit(f"expected a variable, constant or ( but got {v!r}")


def expr(s: str, known: list[str] | None = None):
    p = Parser(s, known)
    e = p.parse()
    return e, p.vars


def order(names, given: str | None) -> list[str]:
    return [v.strip() for v in given.split(",")] if given else sorted(names)


def evaluate(e, syms: dict[str, Symbol], values: dict[str, int]) -> int:
    return int(bool(e.subs({syms[k]: bool(v) for k, v in values.items() if k in syms})))


def rows(names: list[str]):
    for bits in itertools.product((0, 1), repeat=len(names)):
        yield dict(zip(names, bits))


def literals(e) -> int:
    """Literal count of an SoP/PoS expression (each occurrence of a variable, negated or not)."""
    return len(re.findall(r"[A-Za-z][A-Za-z0-9_]*", str(e)))


def fmt(e) -> str:
    """sympy's &, |, ~ written in the lectures' symbols."""
    return str(e).replace("&", "∧").replace("|", "∨").replace("~", "¬")


# ---------------------------------------------------------------- commands
def cmd_minimise(a):
    names = order([], a.vars)
    syms = [Symbol(n) for n in names]
    mins, dcs = ints(a.minterms), ints(a.dontcares)
    sop, pos = SOPform(syms, mins, dcs), POSform(syms, mins, dcs)
    print(f"Variables (MSB first): {', '.join(names)}  ·  minterms {mins}" + (f"  ·  don't cares {dcs}" if dcs else ""))
    print(f"Minimal SoP: {fmt(sop)}   ({literals(sop)} literals)")
    print(f"Minimal PoS: {fmt(pos)}   ({literals(pos)} literals)")
    print("Note: a function can have more than one minimal form; check a different-looking answer with check-min.")


def cmd_check_min(a):
    names = order([], a.vars)
    e, syms = expr(a.expression, names)
    unknown = set(syms) - set(names)
    if unknown:
        raise SystemExit(f"variables {sorted(unknown)} aren't in --vars")
    mins, dcs = set(ints(a.minterms)), set(ints(a.dontcares))
    wrong = []
    for i, r in enumerate(rows(names)):
        if i in dcs:
            continue
        want, got = int(i in mins), evaluate(e, syms, r)
        if want != got:
            wrong.append((i, r, want, got))
    best = SOPform([Symbol(n) for n in names], sorted(mins), sorted(dcs))
    if wrong:
        print(f"WRONG: differs from the function on {len(wrong)} row(s), e.g. minterm {wrong[0][0]} "
              f"({', '.join(f'{k}={v}' for k, v in wrong[0][1].items())}): should be {wrong[0][2]}, gives {wrong[0][3]}")
    else:
        n, m = literals(e), literals(best)
        print("CORRECT function." + (f" Also minimal ({n} literals)." if n <= m else
                                     f" But NOT minimal: {n} literals, a minimal SoP has {m}: {fmt(best)}"))


def cmd_equiv(a):
    known = order([], a.vars) if a.vars else None
    e1, s1 = expr(a.left, known)
    e2, s2 = expr(a.right, known)
    names = sorted(set(s1) | set(s2))
    syms = {**s1, **s2}
    for r in rows(names):
        x, y = evaluate(e1, syms, r), evaluate(e2, syms, r)
        if x != y:
            print(f"NOT EQUIVALENT: with {', '.join(f'{k}={v}' for k, v in r.items())} the left gives {x}, the right {y}")
            return
    print(f"EQUIVALENT (all {2 ** len(names)} rows agree). Simplest form: {fmt(simplify_logic(e1))}")


def cmd_table(a):
    e, syms = expr(a.expression, order([], a.vars) if a.vars else None)
    names = order(syms, a.vars)
    print(" ".join(names) + " | " + a.expression)
    for r in rows(names):
        print(" ".join(str(r[n]).rjust(len(n)) for n in names) + " | " + str(evaluate(e, syms, r)))
    ms = [i for i, r in enumerate(rows(names)) if evaluate(e, syms, r)]
    print(f"minterms: Σm({', '.join(map(str, ms))})")


def cmd_entails(a):
    prem = [expr(p)[0] for p in a.premises]
    concl = expr(a.conclusion)[0]
    model = satisfiable(And(*prem, Not(concl)))
    if model is False:
        print("VALID: the conclusion follows from the premises (no row makes the premises true and the conclusion false).")
    else:
        print("INVALID: counterexample " + ", ".join(f"{k}={int(bool(v))}" for k, v in sorted(model.items(), key=str)))


def ints(s: str | None) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", s or "")]


def reps(v: int, n: int):
    lo2, hi2 = -(1 << (n - 1)), (1 << (n - 1)) - 1
    print(f"Value {v} in {n} bits:")
    print(f"  unsigned:          {format(v, f'0{n}b') if 0 <= v < (1 << n) else 'not representable (range 0..' + str((1 << n) - 1) + ')'}")
    print(f"  two's complement:  {format(v & ((1 << n) - 1), f'0{n}b') if lo2 <= v <= hi2 else f'not representable (range {lo2}..{hi2})'}")
    print(f"  sign-magnitude:    {('1' if v < 0 else '0') + format(abs(v), f'0{n - 1}b') if abs(v) <= (1 << (n - 1)) - 1 else 'not representable'}")
    print(f"  ones' complement:  {format((v if v >= 0 else ~(-v)) & ((1 << n) - 1), f'0{n}b') if abs(v) <= (1 << (n - 1)) - 1 else 'not representable'}")
    if -(1 << (n - 1)) <= v < (1 << n):
        kind = "unsigned pattern" if v >= 0 else "two's complement pattern"
        print(f"  hex ({kind}): 0x{(v & ((1 << n) - 1)):0{(n + 3) // 4}X}")


def cmd_num(a):
    v = int(a.value, 0)
    reps(v, a.bits)


def cmd_bits(a):
    b = a.pattern.replace(" ", "").replace("_", "")
    n = a.bits or len(b)
    b = b.zfill(n)
    u = int(b, 2)
    tc = u - (1 << n) if b[0] == "1" else u
    sm = -int(b[1:], 2) if b[0] == "1" else int(b[1:], 2)
    oc = -(((1 << n) - 1) ^ u) if b[0] == "1" else u
    print(f"{b} ({n} bits): unsigned {u} · two's complement {tc} · sign-magnitude {sm} · ones' complement {oc} · hex 0x{u:0{(n + 3) // 4}X}")


def cmd_add(a):
    x, y = a.x.replace(" ", ""), a.y.replace(" ", "")
    n = a.bits or max(len(x), len(y))
    x, y = x.zfill(n), y.zfill(n)
    ux, uy = int(x, 2), int(y, 2)
    s = ux + uy + a.carry_in
    r = format(s & ((1 << n) - 1), f"0{n}b")
    carry = s >> n
    sx, sy, sr = (int(v[0]) for v in (x, y, r))
    overflow = int(sx == sy and sr != sx)
    tc = lambda b: int(b, 2) - (1 << n) if b[0] == "1" else int(b, 2)
    print(f"  {x}\n+ {y}" + (f" + carry-in {a.carry_in}" if a.carry_in else "") + f"\n= {r}   carry-out {carry}")
    print(f"unsigned: {ux} + {uy} = {s} → result {int(r, 2)}" + ("  (carry-out 1: unsigned overflow)" if carry else ""))
    print(f"two's complement: {tc(x)} + {tc(y)} → result {tc(r)}" +
          ("  (OVERFLOW: same-sign inputs, result has the other sign)" if overflow else "  (no overflow)"))


def parse_set(s: str) -> set:
    s = s.strip()
    if not (s.startswith("{") and s.endswith("}")):
        raise SystemExit(f"write sets like {{1,2,3}}, got {s!r}")
    inner = s[1:-1].strip()
    if not inner:
        return set()
    if inner.startswith("("):
        return {tuple(x.strip() for x in t.split(",")) for t in re.findall(r"\(([^)]*)\)", inner)}
    return {x.strip() for x in inner.split(",")}


def cmd_relation(a):
    R = parse_set(a.pairs)
    A = parse_set(a.on) if a.on else {x for p in R for x in p}
    refl = all((x, x) in R for x in A)
    irr = not any((x, x) in R for x in A)
    sym = all((y, x) in R for x, y in R)
    anti = all(not ((y, x) in R and x != y) for x, y in R)
    trans = all((x, w) in R for x, y in R for z, w in R if y == z)
    print(f"On {{{', '.join(sorted(A))}}}: reflexive {yes(refl)} · irreflexive {yes(irr)} · symmetric {yes(sym)} · "
          f"antisymmetric {yes(anti)} · transitive {yes(trans)}")
    print(f"equivalence relation {yes(refl and sym and trans)} · partial order {yes(refl and anti and trans)}")
    if not trans:
        bad = next(((x, y, w) for x, y in R for z, w in R if y == z and (x, w) not in R))
        print(f"  not transitive: ({bad[0]},{bad[1]}) and ({bad[1]},{bad[2]}) but no ({bad[0]},{bad[2]})")
    C = set(R)
    while True:
        new = {(x, w) for x, y in C for z, w in C if y == z} - C
        if not new:
            break
        C |= new
    print("transitive closure: {" + ", ".join(f"({x},{y})" for x, y in sorted(C)) + "}")


def yes(b: bool) -> str:
    return "yes" if b else "no"


def cmd_sets(a):
    env = {}
    for d in a.defs:
        name, val = d.split("=", 1)
        env[name.strip()] = frozenset(parse_set(val))
    e = a.expr
    # the lectures' symbols → Python set operators; nothing else is allowed through
    e = e.replace("∪", "|").replace("∩", "&").replace("\\", "-").replace("−", "-").replace("Δ", "^").replace("⊕", "^")
    if not re.fullmatch(r"[\sA-Za-z_|&\-^()]*", e) or not set(re.findall(r"[A-Za-z_]+", e)) <= set(env):
        raise SystemExit("only set names and ∪ ∩ \\ − Δ ( ) are allowed in --expr")
    r = eval(e, {"__builtins__": {}}, env)  # noqa: S307 (whitelisted above: names and set operators only)
    print("{" + ", ".join(sorted(r, key=lambda x: (len(x), x))) + "}" + f"   (cardinality {len(r)})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("minimise"); p.add_argument("--vars", required=True); p.add_argument("--minterms", required=True); p.add_argument("--dontcares")
    p = sub.add_parser("check-min"); p.add_argument("expression"); p.add_argument("--vars", required=True); p.add_argument("--minterms", required=True); p.add_argument("--dontcares")
    p = sub.add_parser("equiv"); p.add_argument("left"); p.add_argument("right"); p.add_argument("--vars")
    p = sub.add_parser("table"); p.add_argument("expression"); p.add_argument("--vars")
    p = sub.add_parser("entails"); p.add_argument("premises", nargs="*"); p.add_argument("--conclusion", required=True)
    p = sub.add_parser("num"); p.add_argument("value"); p.add_argument("--bits", type=int, default=8)
    p = sub.add_parser("bits"); p.add_argument("pattern"); p.add_argument("--bits", type=int)
    p = sub.add_parser("add"); p.add_argument("x"); p.add_argument("y"); p.add_argument("--bits", type=int); p.add_argument("--carry-in", type=int, default=0)
    p = sub.add_parser("relation"); p.add_argument("pairs"); p.add_argument("--on")
    p = sub.add_parser("sets"); p.add_argument("defs", nargs="+"); p.add_argument("--expr", required=True)
    a = ap.parse_args()
    globals()["cmd_" + a.cmd.replace("-", "_")](a)


if __name__ == "__main__":
    main()
