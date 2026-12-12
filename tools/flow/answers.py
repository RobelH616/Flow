"""Instant, AI-free marking for Flow's typed answers. Each grader returns the same shape as grade.grade_written
({score 0/1/2, of 2, evidence, missing, misconception, feedback, abstain, votes}) or None when it can't decide
(e.g. a maths answer it can't read), in which case the AI grader marks it instead.

  cloze       {text with {{1}}.. blanks, blanks: [[accepted, ...], ...]}       all right 2, some 1
  maths       {prompt, expected, form?}                                         math_equiv.compare (sympy)
  boolean     {prompt, expected}  (lecture notation a'b + c)                    verify_math, every row of the table
  truthtable  {expression, vars}: the student fills the output column          key computed by verify_math
  sql         {schema (CREATE/INSERT script), expected_query}                   both run in an in-memory SQLite
  parsons     {lines (shown shuffled), order (the key)}                         exact 2, right first half 1
  trace       {algo_qid}: algo_practice's question                              algo_check runs the lecture code

Also `verify(card, page_text)`, used on generated typed checks before they are kept (see cards.verify_pack).
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

TYPES = ("cloze", "maths", "boolean", "truthtable", "sql", "parsons", "trace")
HIDDEN = {"blanks", "order", "expected_query", "algo_answer"}


def _g(score: int, feedback: str, missing: str = "", evidence: str = "", misconception: str = "") -> dict:
    return {"score": score, "of": 2, "evidence": evidence, "missing": missing, "misconception": misconception,
            "feedback": feedback, "abstain": False, "votes": 0}


def norm(s: str) -> str:
    s = str(s or "").strip().strip("`").strip()
    s = re.sub(r"\s+", " ", s).lower()
    return s.rstrip(".")


# ---------------------------------------------------------------- cloze
def cloze(card: dict, answer) -> dict:
    given = answer if isinstance(answer, list) else str(answer or "").split("\n")
    keys = card["blanks"]
    ok = [i < len(given) and norm(given[i]) in {norm(a) for a in alts} for i, alts in enumerate(keys)]
    n = sum(ok)
    wrong = [f"blank {i + 1}: {keys[i][0]}" for i, o in enumerate(ok) if not o]
    score = 2 if n == len(keys) else 1 if n else 0
    return _g(score, f"{n}/{len(keys)} blanks right.", "; ".join(wrong))


def cloze_expected(card: dict) -> str:
    out = card["text"]
    for i, alts in enumerate(card["blanks"], 1):
        out = out.replace("{{%d}}" % i, f"**{alts[0]}**")
    return out


# ---------------------------------------------------------------- maths
def maths(card: dict, answer) -> dict | None:
    import math_equiv
    r = math_equiv.compare(str(answer or ""), card["expected"], card.get("form", ""))
    if r["verdict"] == "unparsed":
        return None
    if r["verdict"] == "equivalent":
        return _g(2 if r["form_ok"] else 1, r["how"] or "Equivalent.", "" if r["form_ok"] else r["how"])
    return _g(0, r["how"] or "Not equivalent.", f"expected {card['expected']}")


def _bool_rows(expr: str, names: list[str] | None = None):
    import verify_math as vm
    e, syms = vm.expr(expr, names)
    names = names or sorted(syms)
    return [(r, vm.evaluate(e, syms, r)) for r in vm.rows(names)], names


def boolean(card: dict, answer) -> dict | None:
    import verify_math as vm
    try:
        e1, s1 = vm.expr(str(answer or ""))
        e2, s2 = vm.expr(card["expected"])
    except Exception:
        return None
    syms, names = {**s1, **s2}, sorted(set(s1) | set(s2))
    for r in vm.rows(names):
        x, y = vm.evaluate(e1, syms, r), vm.evaluate(e2, syms, r)
        if x != y:
            at = ", ".join(f"{k}={v}" for k, v in r.items())
            return _g(0, f"Not equivalent: with {at} yours gives {x}, the answer gives {y}.", f"expected {card['expected']}")
    return _g(2, "Equivalent: every row of the truth table agrees.")


# ---------------------------------------------------------------- truth table
def table_key(card: dict) -> list[int]:
    rows, _ = _bool_rows(card["expression"], card.get("vars"))
    return [v for _, v in rows]


def truthtable(card: dict, answer) -> dict:
    given = answer if isinstance(answer, list) else [c for c in str(answer or "") if c in "01"]
    key = table_key(card)
    bad = [i for i, k in enumerate(key) if i >= len(given) or str(given[i]) != str(k)]
    score = 2 if not bad else 1 if len(bad) <= max(1, len(key) // 4) else 0
    return _g(score, f"{len(key) - len(bad)}/{len(key)} rows right.", f"rows {', '.join(str(i + 1) for i in bad)} wrong" if bad else "")


# ---------------------------------------------------------------- SQL
SAFE = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def run_sql(schema: str, query: str, limit: int = 200) -> dict:
    """Run a query on a fresh in-memory copy of the schema. Only reading is allowed (no ATTACH, no writes)."""
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(schema)
        db.set_authorizer(lambda op, *a: sqlite3.SQLITE_OK if op in SAFE else sqlite3.SQLITE_DENY)
        db.set_progress_handler(lambda: 1, 2_000_000)   # stops a runaway query
        cur = db.execute(query.strip().rstrip(";"))
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(limit)
        return {"ok": True, "columns": cols, "rows": [list(r) for r in rows]}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    finally:
        db.close()


def sql(card: dict, answer) -> dict:
    want = run_sql(card["schema"], card["expected_query"])
    got = run_sql(card["schema"], str(answer or ""))
    if not got["ok"]:
        return _g(0, f"The query didn't run: {got['error']}", "a query that runs")
    ordered = bool(re.search(r"\border\s+by\b", card["expected_query"], re.I))
    a, b = got["rows"], want["rows"]
    same = a == b if ordered else sorted(map(repr, a)) == sorted(map(repr, b))
    if same:
        return _g(2, f"Right: the same {len(b)} row{'s' if len(b) != 1 else ''}.")
    if not ordered or sorted(map(repr, a)) != sorted(map(repr, b)):
        return _g(0, f"Different result: yours gave {len(a)} row(s), the answer gives {len(b)}.",
                  f"expected rows like {b[:3]}")
    return _g(1, "The right rows, in the wrong order.", "the ORDER BY")


# ---------------------------------------------------------------- Parsons
def parsons(card: dict, answer) -> dict:
    given = answer if isinstance(answer, list) else str(answer or "").split("\n")
    key = card["order"]
    if [norm(x) for x in given] == [norm(x) for x in key]:
        return _g(2, "Right order.")
    k = next((i for i, (a, b) in enumerate(zip(given, key)) if norm(a) != norm(b)), min(len(given), len(key)))
    return _g(1 if k >= (len(key) + 1) // 2 else 0, f"The first {k} line{'s' if k != 1 else ''} are in the right place.",
              f"line {k + 1} should be: {key[k]}" if k < len(key) else "")


# ---------------------------------------------------------------- trace (the lecture's own algorithms)
def trace(card: dict, answer, vault: Path | None = None) -> dict:
    import algo_check as ac
    steps = answer if isinstance(answer, list) else [s for s in str(answer or "").split("\n") if s.strip()]
    r = ac.check_trace(card["alg"], card["data"], steps, card.get("target"), card.get("variant", "code"))
    if r["all_correct"]:
        return _g(2, f"All {r['total_steps']} steps match the lecture's code.")
    fw = r["first_wrong"]
    row = r["rows"][fw - 1]
    exp = " ".join(row["expected"] or []) or "(no more steps)"
    return _g(1 if r["correct_steps"] * 2 >= r["total_steps"] else 0,
              f"{r['correct_steps']}/{r['total_steps']} steps right. The first one that differs is step {fw}.",
              f"step {fw} should be: {exp}")


def trace_expected(card: dict) -> str:
    import algo_check as ac
    t = ac.trace(card["alg"], card["data"], card.get("target"), card.get("variant", "code"))
    return "\n".join(f"{i}. {' '.join(ac._key(s))}" for i, s in enumerate(t["steps"], 1))


GRADERS = {"cloze": cloze, "maths": maths, "boolean": boolean, "truthtable": truthtable, "sql": sql,
           "parsons": parsons, "trace": trace}


def grade(card: dict, answer) -> dict | None:
    f = GRADERS.get(card.get("type"))
    if not f:
        return None
    try:
        return f(card, answer)
    except Exception as e:   # a broken key must not crash marking: let the AI grader judge it
        print("flow answers:", card.get("type"), e)
        return None


def expected_text(card: dict) -> str:
    """A readable answer key for feedback and the mistake log."""
    t = card.get("type")
    if t == "cloze":
        return cloze_expected(card)
    if t == "truthtable":
        return " ".join(map(str, table_key(card)))
    if t == "sql":
        return f"`{card['expected_query']}`"
    if t == "parsons":
        return "\n".join(card["order"])
    if t == "trace":
        return trace_expected(card)
    return str(card.get("expected", ""))


# ---------------------------------------------------------------- checking generated typed checks
def verify(card: dict, page: str) -> bool:
    """Keep a generated typed check only if its key can be trusted: computed, or found on the cited page."""
    from learner import bank
    t = card.get("type")
    try:
        if t == "cloze":
            filled = card["text"]
            for i, alts in enumerate(card["blanks"], 1):
                filled = filled.replace("{{%d}}" % i, alts[0])
            return 1 <= len(card["blanks"]) <= 4 and "{{" not in filled and bank.quote_found(filled, page)
        if t == "parsons":
            return 3 <= len(card["order"]) <= 10 and all(len(bank.squash(l)) >= 4 and bank.squash(l) in bank.squash(page) for l in card["order"]) \
                and len(set(map(norm, card["order"]))) == len(card["order"])
        if t == "sql":
            r = run_sql(card["schema"], card["expected_query"])
            return r["ok"] and bool(r["rows"]) and card["expected_query"].lstrip().lower().startswith(("select", "with"))
        if t == "truthtable":
            rows, names = _bool_rows(card["expression"], card.get("vars"))
            return 1 <= len(names) <= 4
        if t == "boolean":
            _bool_rows(card["expected"])
            return True
        if t == "maths":
            import math_equiv
            math_equiv.read(card["expected"])
            return True
    except Exception:
        return False
    return False
