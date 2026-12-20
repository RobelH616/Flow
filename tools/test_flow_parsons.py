"""Parsons from lecture code (engines/parsons.py, flow/parsons.py), its place in Practice, its zero weight as
evidence, and the programming ladder (flow/ladder.py). The sandbox is faked: run results are given per program."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import results  # noqa: E402
import mistakes  # noqa: E402
from flow import ladder, practice  # noqa: E402
from flow import parsons as store  # noqa: E402
from flow.templates.engines import parsons as P  # noqa: E402
from learner import events  # noqa: E402
from test_flow_practice import M, T1, make_vault, setup_function  # noqa: E402,F401

C_SRC = """#include <stdio.h>

// add up an array
int sum(int a[], int n) {
  int s = 0;
  for (int i = 0; i < n; i++) {
    s += a[i];
  }
  return s;
}

int main(void) {
  int a[] = {1, 2, 3};
  printf("%d\\n", sum(a, 3));
}
"""

HS_SRC = """module Main where

total :: [Int] -> Int
total [] = 0
total (x:xs) = x + total xs

main :: IO ()
main = print (total [1, 2, 3])
"""


def fake_runner(src_ok="6"):
    """Run a program 'by reading it': the true sum function prints 6; anything else prints something else."""
    def run_one(lang, code):
        if "--" in code and "for" in code:
            return {"ok": False, "out": "(stopped after 20 s: an infinite loop?)"}
        good = (C_SRC if lang == "c" else HS_SRC)
        norm = lambda s: [l.strip() for l in s.split("\n") if l.strip() and not l.strip().startswith(("//", "--"))]  # noqa: E731
        if norm(code) == norm(good):
            return {"ok": True, "out": src_ok}
        need = ["int s = 0;", "s += a[i];", "return s;"]
        if lang == "c" and all(x in code for x in need) and "i < n" in code and "i++" in code and " - " not in code \
                and "[1]" not in code and code.index(need[0]) < code.index(need[1]) < code.index(need[2]):
            return {"ok": True, "out": src_ok}    # another order that still works
        return {"ok": True, "out": "7"}
    return run_one, (lambda progs: [run_one(l, c) for l, c in progs])


def test_engine_self_test_and_function_finding():
    P.self_test()
    assert [f["name"] for f in P.c_functions(C_SRC)] == ["sum"]
    assert [f["name"] for f in P.hs_functions(HS_SRC)] == ["total"]


def test_build_has_one_or_two_named_broken_lines_and_hides_nothing_of_the_body():
    c = P.build(C_SRC, "c", random.Random(4))
    assert 1 <= c["spare"] <= 2
    assert sorted(c["lines"]) == sorted(c["order"] + [b["line"] for b in c["broken"]])
    from flow.templates import misconceptions as mc
    assert all(b["misconception"] in mc.REGISTRY and b["why"] for b in c["broken"])
    assert "// add up an array" not in c["order"]   # comments left out


def test_check_keeps_only_broken_lines_that_change_the_output():
    _, batch = fake_runner()
    c = P.check(P.build(C_SRC, "c", random.Random(4)), batch)
    assert c and c["output_key"] == "6" and c["spare"] >= 1
    # a sandbox where every broken version still prints 6: nothing to tell apart, so no card
    same = lambda progs: [{"ok": True, "out": "6"} for _ in progs]   # noqa: E731
    assert P.check(P.build(C_SRC, "c", random.Random(4)), same) is None
    # the original doesn't build: no card
    broken = lambda progs: [{"ok": False, "out": "error"} for _ in progs]   # noqa: E731
    assert P.check(P.build(C_SRC, "c", random.Random(4)), broken) is None


def test_marked_by_running_not_by_order():
    run, batch = fake_runner()
    c = P.check(P.build(C_SRC, "c", random.Random(4)), batch)
    assert P.mark(c, c["order"], run)["correct"]
    # declare s first in a different spot that still works: right, although the order differs
    alt = list(c["order"])
    assert P.mark(c, alt, run)["correct"]
    b = c["broken"][0]
    wrong = c["order"][:b["of"]] + [b["line"]] + c["order"][b["of"] + 1:]
    r = P.mark(c, wrong, run)
    assert not r["correct"] and r["used_broken"][0]["misconception"] == b["misconception"]
    # a missing line: the program prints something else
    assert not P.mark(c, c["order"][:-2] + c["order"][-1:], run)["correct"]


def test_store_refuses_finished_units_and_admits_released_code(tmp_path):
    v = make_vault(tmp_path)
    f = v / "Modules" / M / "Sources" / "sum.c"
    f.parent.mkdir(parents=True)
    f.write_text(C_SRC, encoding="utf-8")
    _, batch = fake_runner()
    assert store.admit(v, "Imperative and Functional Programming", T1, f, run_batch=batch) == []
    ids = store.admit(v, M, T1, f, run_batch=batch)
    assert len(ids) == 1 and store.for_topic(v, M, T1)[0]["file"].endswith("sum.c")
    pub = store.public(store.get(v, M, ids[0]))
    assert set(pub) >= {"lines", "spare", "prompt"} and "order" not in pub and "program" not in pub and "broken" not in pub


def test_practice_serves_parsons_records_it_as_scaffold_and_names_the_misconception(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=0)
    monkeypatch.setattr(practice, "_typed_checks", lambda vault, module, topic: [])
    f = v / "Modules" / M / "Sources" / "sum.c"
    f.parent.mkdir(parents=True)
    f.write_text(C_SRC, encoding="utf-8")
    run, batch = fake_runner()
    store.admit(v, M, T1, f, run_batch=batch)
    monkeypatch.setattr(store, "mark", lambda c, given, run_=None: P.mark(c, given, run))
    card = practice.start(v, M, "all", 10, "tutor", "unused")
    assert card["type"] == "parsons" and card["divider"] is True
    assert "pq" not in card and "\"order\":" not in json.dumps(card) and "program" not in card
    p = practice.PENDING[card["card_id"]]
    b = p["pq"]["broken"][0]
    wrong = p["pq"]["order"][:b["of"]] + [b["line"]] + p["pq"]["order"][b["of"] + 1:]
    out = practice.answer(v, card["card_id"], wrong, 20, "sure")
    assert out["feedback"]["correct"] is False and out["feedback"]["misconception"] == b["misconception"].replace("_", "-")
    row = results.load(v)[-1]
    assert row["source"] == "flow-parsons" and row["type"] == "code" and row["paper"].startswith("parsons:")
    assert events.kind_of(row["source"]) == "scaffold" and events.WEIGHTS["scaffold"] == 0
    m = mistakes.load(v)[-1] if hasattr(mistakes, "load") else None
    if m:
        assert m.get("misconception") == b["misconception"].replace("_", "-")


def test_ladder_counts_only_unaided_traces_parsons_then_scratch(tmp_path):
    v = tmp_path
    add = lambda q, t, src, ok=True, **kw: results.add(v, q, [T1], t, 1 if ok else 0, 1, module=M, source=src, **kw)  # noqa: E731
    s = ladder.status(v, M, T1)
    assert s["next"] == "trace" and not s["done"]
    add("t1", "trace", "flow-practice")
    add("t2", "trace", "flow-practice-ask")          # Ask was open: not a rung
    add("t3", "trace", "flow-practice", ok=False)    # wrong: not a rung
    add("t4", "trace", "algo")
    assert ladder.status(v, M, T1)["rungs"][0]["have"] == 2
    add("t5", "trace", "flow-practice-timed")
    s = ladder.status(v, M, T1)
    assert s["rungs"][0]["done"] and s["next"] == "parsons"
    results.add(v, "p-x", [T1], "code", 1, 1, paper="parsons:sum.c", module=M, source="flow-parsons")
    s = ladder.status(v, M, T1)
    assert s["next"] == "scratch" and s["rungs"][2]["have"] == 0     # a Parsons is not from scratch
    add("c1", "code", "check-code")
    assert ladder.status(v, M, T1)["done"]
