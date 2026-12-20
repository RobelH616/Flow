"""Adapters around the repository Boolean-expression checker."""
from __future__ import annotations
import re
import verify_math
from sympy import Symbol
from sympy.logic import SOPform

def evaluate(expr_str,values):
    e,s=verify_math.expr(expr_str,list(values));return verify_math.evaluate(e,s,values)
def truth_table(expr_str,vars):return [evaluate(expr_str,r) for r in verify_math.rows(vars)]
def minterms(expr_str,vars):return [i for i,v in enumerate(truth_table(expr_str,vars)) if v]
def equivalent(a,b):
    ea,sa=verify_math.expr(a);eb,sb=verify_math.expr(b); names=sorted(set(sa)|set(sb)); syms={**sa,**sb}
    return all(verify_math.evaluate(ea,syms,r)==verify_math.evaluate(eb,syms,r) for r in verify_math.rows(names))
def _lecture(e):
    """Render a SymPy SoP in the course's postfix-complement notation."""
    def atom(x):
        if x.func.__name__ == "Not":
            return str(x.args[0]) + "'"
        return str(x)
    def term(x):
        return "".join(atom(y) for y in x.args) if x.func.__name__ == "And" else atom(x)
    return " + ".join(term(x) for x in e.args) if e.func.__name__ == "Or" else term(e)
def minimal_sop(vars,minterms,dontcares=()):return _lecture(SOPform([Symbol(x) for x in vars],list(minterms),list(dontcares)))
def literal_count(expression):return len(re.findall(r"[A-Za-z][A-Za-z0-9_]*",expression))
def random_expr(rng,vars,depth):
    if depth<=0:return rng.choice(vars) if rng.randrange(3) else "¬"+rng.choice(vars)
    op=rng.choice((" ∧ "," ∨ "," ⊕ "));return "("+random_expr(rng,vars,depth-1)+op+random_expr(rng,vars,depth-1)+")"
def self_test():
    assert evaluate("a ∧ ¬b",{"a":1,"b":0})==1 and truth_table("a ∨ b",["a","b"])==[0,1,1,1]
    assert equivalent("¬(a ∧ b)","¬a ∨ ¬b") and minterms("a ∧ b",["a","b"])==[3]
    assert equivalent(minimal_sop(["a","b"],[1,2,3]),"a + b")
