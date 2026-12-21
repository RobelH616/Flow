"""The template admission gate (flow/templates/gate.py): offline checks over 200 seeds, AI checks only with --ai,
live only when both pass for this exact file."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import templates as T  # noqa: E402
from flow.templates import gate  # noqa: E402

GOOD = '''
import sys
from pathlib import Path
META = {"id": "unit/topic_a/good", "module": "Unit", "topic": "Topic A", "skill": "add", "engine": "numrep",
        "type": "mcq", "requires": ["Topic A"], "framing": "add"}
from flow.templates import misconceptions as mc

def generate(rng):
    return {"a": rng.randint(5, 50), "b": rng.randint(5, 50)}

def render(p):
    return f"What is {p['a']} + {p['b']}?"

def answer(p):
    return str(p["a"] + p["b"])

def distractors(p):
    k = p["a"] + p["b"]
    return mc.pick({"off_by_one": mc.off_by_one(k), "forgot_order_matters": k * 2, "order_matters_wrongly": k + 10}, k)

def explain(p, option):
    return "Add them." if option is None else f"{option} is not the sum."

def self_test():
    assert answer({"a": 2, "b": 3}) == "5"
'''

BAD = GOOD.replace('"id": "unit/topic_a/good"', '"id": "unit/topic_a/bad"').replace(
    'return mc.pick({"off_by_one": mc.off_by_one(k), "forgot_order_matters": k * 2, "order_matters_wrongly": k + 10}, k)',
    'return {"off-by-one": str(k + 1), "made-up": str(k), "x": str(k + 2)}')


def setup(tmp_path, monkeypatch):
    here = tmp_path / "templates"
    d = here / "unit" / "topic_a"
    d.mkdir(parents=True)
    (d / "good.py").write_text(GOOD, encoding="utf-8")
    (d / "bad.py").write_text(BAD, encoding="utf-8")
    monkeypatch.setattr(T, "HERE", here)
    monkeypatch.setattr(gate, "HERE", here)
    T._cache.clear()
    v = tmp_path / "vault"
    (v / "Modules" / "Unit" / "Concepts").mkdir(parents=True)
    (v / "Modules" / "Unit" / "Concepts" / "Topic A.md").write_text("# Topic A\n", encoding="utf-8")
    return v


def test_offline_passes_good_and_names_the_flaw_in_bad(tmp_path, monkeypatch):
    v = setup(tmp_path, monkeypatch)
    assert gate.offline(v, "unit/topic_a/good") == []
    bad = gate.offline(v, "unit/topic_a/bad")
    assert any(x in b for b in bad for x in ("key is not exactly one option", "named misconception", "two options are the same",
                                                          "options (needs 4"))


def test_not_live_without_ai_checks_then_live_with_them(tmp_path, monkeypatch):
    v = setup(tmp_path, monkeypatch)
    st = gate.run(v, log=lambda *_: None)
    assert st["unit/topic_a/good"]["offline_ok"] and not st["unit/topic_a/good"]["live"]
    assert not T.live(v, "Unit")

    def solver(system, prompt, schema):   # a blind solver that reads the sums and answers correctly
        import re
        out = []
        for n, (a, b, opts) in enumerate(re.findall(r"What is (\d+) \+ (\d+)\?\n((?:[A-D]\. .*\n?){4})", prompt), 1):
            k = str(int(a) + int(b))
            letter = next(l for l, t in re.findall(r"([A-D])\. (.*)", opts) if t.strip() == k)
            out.append({"n": n, "answer": letter, "sure": True})
        return {"answers": out}

    monkeypatch.setattr("learner.generate.pages_for", lambda *a, **k: [])
    st = gate.run(v, tid="unit/topic_a/good", ai=True, caller=solver,
                  asker=lambda m, q: (0, "Verified. lec-02_n.pdf p.14 says add the numbers."), log=lambda *_: None)
    rec = st["unit/topic_a/good"]
    assert rec["live"] and rec["cite"] == "lec-02_n.pdf p.14"
    assert [m.META["id"] for m in T.live(v, "Unit")] == ["unit/topic_a/good"]


def test_a_wrong_blind_solve_keeps_it_held(tmp_path, monkeypatch):
    v = setup(tmp_path, monkeypatch)
    monkeypatch.setattr("learner.generate.pages_for", lambda *a, **k: [])
    st = gate.run(v, tid="unit/topic_a/good", ai=True,
                  caller=lambda s, p, sc: {"answers": [{"n": i, "answer": "Z", "sure": True} for i in range(1, 6)]},
                  asker=lambda m, q: (0, "x.pdf p.1"), log=lambda *_: None)
    assert not st["unit/topic_a/good"]["live"]
    assert any("blind solve" in r for r in st["unit/topic_a/good"]["reasons"])


def test_editing_the_file_resets_its_ai_checks(tmp_path, monkeypatch):
    v = setup(tmp_path, monkeypatch)
    st = T.status(v)
    st["unit/topic_a/good"] = {"hash": "old", "solve_ok": True, "cite": "x p.1"}
    T.status_file(v).parent.mkdir(parents=True, exist_ok=True)
    T.status_file(v).write_text(__import__("json").dumps(st), encoding="utf-8")
    st = gate.run(v, tid="unit/topic_a/good", log=lambda *_: None)
    assert not st["unit/topic_a/good"]["live"] and "solve_ok" not in st["unit/topic_a/good"]


def test_unreleased_topic_is_held(tmp_path, monkeypatch):
    v = setup(tmp_path, monkeypatch)
    (v / "Modules" / "Unit" / "Concepts" / "Topic A.md").unlink()
    assert any("not released" in b for b in gate.offline(v, "unit/topic_a/good"))
