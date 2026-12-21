"""Phase 4: the per-lecture content pipeline (flow/pipeline.py) and the strict bank checks (generate.run_strict).
No real AI calls: drafters, solvers, proposers and importers are fakes."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import pipeline, practice, spend  # noqa: E402
from learner import bank, generate  # noqa: E402
from test_flow_practice import M, T1, T2, make_vault, setup_function  # noqa: E402,F401


def q(stem="What is 2+2 in binary?", ans="B", traps=True):
    tr = {L: {"misconception": f"slip-{L}", "why": "x", "pattern": ""} for L in "ACD"} if traps else {}
    return {"stem": stem, "options": {"A": "11", "B": "100", "C": "101", "D": "110"}, "answer": ans, "concepts": [T1],
            "explain": "4 = 100", "difficulty": 2, "traps": tr, "source": {"path": "x.pdf", "page": 1, "quote": "q"}}


def solver(answers, stem_only=False):
    def call(system, prompt, schema, model=""):
        assert model == "opus" and "stem_only" in json.dumps(schema)
        return {"answers": [{"n": i, "answer": a, "sure": a != "?", "stem_only": stem_only} for i, a in enumerate(answers, 1)]}
    return call


def test_three_blind_solves_all_recorded_and_must_agree():
    qs = [q()]
    generate.solve_strict(M, qs, [], caller=solver(["B"]))
    v = qs[0]["verification"]
    assert len(v["solves"]) == 3 and all(s["answer"] == "B" for s in v["solves"])
    assert generate.strict_problems(qs[0]) == []
    calls = iter([["B"], ["?"], ["B"]])       # one solver found two defensible options -> unsure -> "?"
    qs = [q()]
    generate.solve_strict(M, qs, [], caller=lambda *a, **k: solver(next(calls))(*a, **k))
    assert [s["answer"] for s in qs[0]["verification"]["solves"]] == ["B", "?", "B"]   # the gate rejects any "?"


def test_stem_only_and_untied_distractors_are_rejected():
    qs = [q()]
    generate.solve_strict(M, qs, [], caller=solver(["B"], stem_only=True))
    assert any("stem alone" in b for b in generate.strict_problems(qs[0]))
    bad = q(traps=False)
    bad["verification"] = {"solves": [], "stem_only": [False]}
    assert sum("not tied to a misconception" in b for b in generate.strict_problems(bad)) == 3


def test_run_strict_drafts_on_sonnet_and_only_good_ones_pass_the_gate(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    seen = {}

    def drafter():
        seen["called"] = True
        return [q("Stem one?"), q("Stem two?", traps=False)], []
    monkeypatch.setattr(generate, "compute", lambda q: None)
    monkeypatch.setattr(bank, "admit", lambda vault, module, items, names, pt: {"admitted": items, "rejected": []})
    out = generate.run_strict(v, M, [T1], 2, log=lambda *a: None, caller=solver(["B", "B"]), drafter=drafter)
    assert seen["called"] and out == {"drafted": 2, "admitted": 1, "rejected": 1}
    src = Path(generate.__file__).read_text(encoding="utf-8")
    assert 'model="sonnet"' in src   # drafting on Sonnet


def test_paper_imports_are_kept_out_of_drill_and_practice(tmp_path):
    v = make_vault(tmp_path, n_items=4)
    f = v / "Papers" / M / ".bank" / "Question bank.json"
    items = json.loads(f.read_text())
    for i in items:
        i["reserved"] = "mock"
    f.write_text(json.dumps(items))
    got = bank.pick(bank.load(v, M), {}, set(), {}, 4)
    assert got == []
    refs = [r for rs in practice.pool(v, M, [T1, T2], "all", practice.load(v)).values() for r in rs]
    assert not any(r["src"] == "bank" for r in refs)


def _pipe_vault(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault: True)
    monkeypatch.setattr(spend, "capped", lambda vault: False)
    return v


def test_first_run_is_a_baseline_then_only_new_lectures_run(tmp_path, monkeypatch):
    v = _pipe_vault(tmp_path, monkeypatch)
    ran = []
    steps = {n: (lambda n: lambda vault, m, lec, log: ran.append((n, lec)) or f"done {n}")(n) for n in pipeline.STEPS}
    assert pipeline.run(v, log=lambda *a: None, steps=steps) == []          # baseline: no back-fill spend
    assert ran == [] and pipeline.todo(v) == []
    lec = v / "Modules" / M / "Lectures" / "L04 Adders.md"
    lec.write_text("---\nweek: 4\nterm: TB1\n---\n# L04\n", encoding="utf-8")
    out = pipeline.run(v, log=lambda *a: None, steps=steps)
    assert [o["lecture"] for o in out] == ["L04 Adders"]
    assert [n for n, _ in ran] == list(pipeline.STEPS)
    assert pipeline.todo(v) == []
    assert pipeline.notices(v)[0]["notice"] == "done ready"
    ran.clear()
    pipeline.run(v, log=lambda *a: None, steps=steps)                         # idempotent
    assert ran == []


def test_finished_units_get_nothing(tmp_path, monkeypatch):
    v = _pipe_vault(tmp_path, monkeypatch)
    ma = v / "Modules" / "Mathematics A" / "Lectures"
    ma.mkdir(parents=True)
    ma.joinpath("01 Sets.md").write_text("---\nweek: 1\nterm: TB1\n---\n# 01\n", encoding="utf-8")
    assert "Mathematics A" not in pipeline.current_units(v)
    assert all(m != "Mathematics A" for m, _ in pipeline.todo(v))


def test_spend_cap_pauses_and_resumes_next_sync(tmp_path, monkeypatch):
    v = _pipe_vault(tmp_path, monkeypatch)
    pipeline.set_baseline(v, log=lambda *a: None)
    (v / "Modules" / M / "Lectures" / "L04 Adders.md").write_text("---\nweek: 4\nterm: TB1\n---\n# L04\n", encoding="utf-8")
    ok = {"v": True}
    ran = []

    def step(n):
        def f(vault, m, lec, log):
            ran.append(n)
            if n == "bank":
                ok["v"] = False   # the bank step used up the budget
            return f"done {n}"
        return f
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault: ok["v"])
    steps = {n: step(n) for n in pipeline.STEPS}
    pipeline.run(v, log=lambda *a: None, steps=steps)
    assert ran == ["pack", "bank"]
    rec = pipeline.load(v)["lectures"][f"{M}|L04 Adders"]
    assert rec["steps"]["templates"].startswith("paused") and not rec.get("ready")
    ok["v"] = True
    ran.clear()
    pipeline.run(v, log=lambda *a: None, steps=steps)
    assert ran == ["templates", "worksheets", "papers", "prime", "ready"]


def test_bank_step_targets_only_that_lectures_topics(tmp_path, monkeypatch):
    v = _pipe_vault(tmp_path, monkeypatch)
    asked = []

    def gen(vault, module, topics, per, log=print):
        asked.append((tuple(topics), per))
        return {"admitted": 0}
    res = pipeline.step_bank(v, M, "L02 Numbers", lambda *a: None, target=15, gen=gen)
    assert asked == [((T1,), 5)] and res.startswith("done")   # only L02's topic; stops when nothing got through


def test_papers_imported_once_and_reserved(tmp_path, monkeypatch):
    v = _pipe_vault(tmp_path, monkeypatch)
    src = v / "Modules" / M / "Sources"
    src.mkdir(parents=True)
    (src / "mock-exam-2025.pdf").write_bytes(b"%PDF")
    (src / "lec-01_n.pdf").write_bytes(b"%PDF")
    got = []
    imp = lambda pdf: got.append(pdf) or {"admitted": 3}
    assert pipeline.step_papers(v, M, "L02 Numbers", lambda *a: None, importer=imp).startswith("done (3")
    assert got == [f"Modules/{M}/Sources/mock-exam-2025.pdf"]
    assert pipeline.step_papers(v, M, "L03 Kmaps", lambda *a: None, importer=imp).startswith("skipped")
    assert len(got) == 1
    assert "reserve" in generate.import_paper.__code__.co_varnames


def test_worksheet_questions_are_practice_items_marked_by_the_student(tmp_path, monkeypatch):
    from flow import worksheets
    v = make_vault(tmp_path, n_items=0)
    monkeypatch.setattr(practice, "_typed_checks", lambda vault, module, topic: [])
    d = v / ".hub" / "flow" / "worksheets"
    d.mkdir(parents=True)
    (d / f"{M}.json").write_text(json.dumps({"w02": {"lecture": "L02 Numbers", "name": "Worksheet 2", "file": "w.pdf",
                                                     "questions": [{"n": 1, "topic": T1, "idea": "", "core": True}]}}))
    monkeypatch.setattr(worksheets, "questions", lambda vault, sh: [{"n": 1, "stars": 1, "text": "Encode -3 in 4 bits.", "solution": "1101"}])
    c = practice.start(v, M, "all", 5, "tutor", "all")
    assert c["type"] == "worksheet" and "1101" not in json.dumps(c)            # the solution is never sent first
    assert practice.reveal(v, c["card_id"], "")["need"] == "confidence"
    assert practice.answer(v, c["card_id"], {"self": "right"}, 30, "sure").get("need") == "self"   # reveal first
    assert practice.reveal(v, c["card_id"], "sure")["solution"] == "1101"
    out = practice.answer(v, c["card_id"], {"self": "partial"}, 30, "sure")
    assert out["feedback"]["score"] == 1
    rows = [json.loads(x) for x in (v / "Progress" / "results.jsonl").read_text().splitlines()]
    assert rows[-1]["source"].startswith("flow-worksheet") and rows[-1].get("self_marked", True)
