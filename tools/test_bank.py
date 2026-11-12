"""Run: uvx pytest -q tools/test_bank.py"""
import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from learner import bank, events, generate, model  # noqa: E402

TODAY = dt.date.today()
PAGE = "A set is an unordered collection of distinct elements. A relation R on A is reflexive if (a, a) is in R for every a in A."


def page_text(file, page):
    return PAGE if (file, page) == ("07-sets.pdf", 3) else ""


def q(stem="Which statement about the set {1, 2, 3} is true?", answer="B", concepts=("Sets",), difficulty=2, solves=("B",), **over):
    item = {"stem": stem, "options": {"A": "It equals <1,2,3>", "B": "It equals {3, 2, 1}", "C": "It has an order", "D": "It may repeat 1"},
            "answer": answer, "explain": "Sets are unordered.", "concepts": list(concepts), "difficulty": difficulty,
            "traps": {"C": {"misconception": "sets-are-ordered", "why": "treats a set as having the order it is written in", "pattern": "confused-terms"}},
            "source": {"file": "07-sets.pdf", "page": 3, "quote": "A set is an unordered collection of distinct elements"},
            "verification": {"solves": [{"by": "blind", "answer": s} for s in solves]}}
    return item | over


def vault(tmp_path, topics=("Sets", "Relations")):
    d = tmp_path / "Modules" / "Maths" / "Concepts"
    d.mkdir(parents=True)
    for t in topics:
        pre = '\n  - "[[Sets]]"' if t == "Relations" else ""
        (d / f"{t}.md").write_text(f"---\nmodule: Maths\nprereqs:{pre}\nmastery:\ncode:\ntested: 0\nlast_tested:\ntags: [concept, mastery/untested]\n---\n# {t}\n\n## Gaps\n-\n",
                                   encoding="utf-8")
    return tmp_path


TOPICS = {"Sets", "Relations"}


# ---------------------------------------------------------------- the gate
def test_a_verified_well_formed_question_passes():
    assert bank.gate(q(), TOPICS, page_text) == []


def test_unverified_questions_are_refused():
    assert any("not verified" in r for r in bank.gate(q(solves=()), TOPICS, page_text))


def test_a_disagreeing_solve_rejects_even_when_another_agrees():
    assert any("disagreed" in r for r in bank.gate(q(solves=("B", "C")), TOPICS, page_text))


def test_computation_can_verify_and_a_mismatch_rejects():
    ok = q(solves=(), verification={"computed": {"cmd": ["sets"], "expect": "{1, 4}", "output": "result: {1, 4}"}})
    assert bank.gate(ok, TOPICS, page_text) == []
    off = q(verification={"solves": [{"by": "blind", "answer": "B"}], "computed": {"cmd": ["sets"], "expect": "{1, 4}", "output": "result: {2}"}})
    assert any("computed result" in r for r in bank.gate(off, TOPICS, page_text))


def test_quote_must_be_on_the_cited_page():
    assert any("quote not found" in r for r in bank.gate(q(source={"file": "07-sets.pdf", "page": 4, "quote": "A set is an unordered collection of distinct elements"}), TOPICS, page_text))
    assert any("quote not found" in r for r in bank.gate(q(source={"file": "07-sets.pdf", "page": 3, "quote": "A set is an ordered list of things"}), TOPICS, page_text))


def test_malformed_questions_are_refused():
    two_same = q()
    two_same["options"]["D"] = "it has  an ORDER"
    reasons = lambda item: " | ".join(bank.gate(item, TOPICS, page_text))  # noqa: E731
    assert "same thing" in reasons(two_same)
    assert "A-D" in reasons(q(answer="E"))
    assert "not in the vault" in reasons(q(concepts=("Made Up Topic",)))
    assert "trap B" in reasons(q(traps={"B": {"why": "x"}}))
    assert "too close" in " | ".join(bank.gate(q(), TOPICS, page_text, existing=[q()]))


def test_formulas_that_differ_by_a_symbol_are_different_options():
    item = q()
    item["options"] = {"A": "p ∧ q", "B": "p ∨ q", "C": "p ⇒ q", "D": "¬p ∧ q"}
    assert bank.gate(item, TOPICS, page_text) == []


def test_admit_keeps_the_good_and_records_the_rejected(tmp_path):
    out = bank.admit(tmp_path, "Maths", [q(), q(stem="What makes a relation on A reflexive, exactly?", solves=("A",))], TOPICS, page_text)
    assert len(out["admitted"]) == 1 and len(out["rejected"]) == 1
    saved = bank.load(tmp_path, "Maths")
    assert len(saved) == 1 and saved[0]["id"] and saved[0]["traps"]["C"]["misconception"] == "sets-are-ordered"
    rej = json.loads((tmp_path / "Papers" / "Maths" / ".bank" / "rejected.json").read_text(encoding="utf-8"))
    assert "disagreed" in rej[0]["reasons"][0]
    assert bank.admit(tmp_path, "Maths", [q()], TOPICS, page_text)["admitted"] == []      # the same question again


# ---------------------------------------------------------------- choosing
def items(n_sets=4, n_rel=4):
    out = []
    for i in range(n_sets):
        out.append(q(stem=f"Sets question number {i} about unordered collections?", difficulty=1 + i % 3) | {"id": f"s{i}", "module": "Maths"})
    for i in range(n_rel):
        out.append(q(stem=f"Relations question number {i} on reflexive pairs?", concepts=("Relations",), difficulty=1 + i % 3) | {"id": f"r{i}", "module": "Maths"})
    return out


def the_model(tmp_path, evidence):
    return model.build(vault(tmp_path), evidence, TODAY)


def ev(topic, score, days_ago=1, n=4):
    return [events.Evidence(topic, dt.datetime.combine(TODAY - dt.timedelta(days=days_ago + i), dt.time(10)), score, 1.0, "exam", "t") for i in range(n)]


def test_weak_topics_get_most_of_a_drill_but_strong_ones_keep_a_share(tmp_path):
    m = the_model(tmp_path, ev("Sets", 1.0) + ev("Relations", 0.0))
    chosen = bank.pick(items(6, 6), m, set(), {}, 4, TODAY, random.Random(1))
    topics = [i["concepts"][0] for i in chosen]
    assert topics.count("Relations") == 2 and topics.count("Sets") == 2      # two per topic at most; coverage kept
    chosen = bank.pick(items(6, 6), m, set(), {}, 2, TODAY, random.Random(1))
    assert [i["concepts"][0] for i in chosen] == ["Relations", "Relations"]


def test_difficulty_sits_just_above_the_level(tmp_path):
    m = the_model(tmp_path, ev("Relations", 0.0))
    easy, hard = items(0, 3)[0], items(0, 3)[2]
    assert easy["difficulty"] == 1 and hard["difficulty"] == 3
    assert bank.want(easy, m, set(), [], TODAY) > bank.want(hard, m, set(), [], TODAY)


def test_recently_correct_questions_are_not_asked_again_and_wrong_ones_come_back(tmp_path):
    m = the_model(tmp_path, [])
    it = items(1, 0)[0]
    right = [{"date": f"{TODAY - dt.timedelta(days=3)} 10:00", "marks": 1, "of": 1}]
    wrong = [{"date": f"{TODAY - dt.timedelta(days=3)} 10:00", "marks": 0, "of": 1}]
    old = [{"date": f"{TODAY - dt.timedelta(days=30)} 10:00", "marks": 1, "of": 1}]
    today = [{"date": f"{TODAY} 09:00", "marks": 0, "of": 1}]
    w = lambda h: bank.want(it, m, set(), h, TODAY)  # noqa: E731
    assert w(right) == 0 and w(today) == 0 and w(wrong) > w([]) and w(old) > 0


def test_questions_that_trap_a_live_misconception_are_preferred(tmp_path):
    m = the_model(tmp_path, [])
    it = items(1, 0)[0]
    assert bank.want(it, m, {"sets-are-ordered"}, [], TODAY) > bank.want(it, m, set(), [], TODAY)
    assert bank.want(it, m, {"confused-terms"}, [], TODAY) > bank.want(it, m, set(), [], TODAY)


def test_diagnostic_asks_one_question_per_untested_topic_foundations_first(tmp_path):
    m = the_model(tmp_path, [])
    chosen = bank.diagnostic(items(3, 3), m, {}, 25, random.Random(2))
    assert [i["concepts"][0] for i in chosen] == ["Sets", "Relations"]       # Relations builds on Sets
    assert all(i["difficulty"] == 2 for i in chosen)
    m = the_model(tmp_path / "x", ev("Sets", 1.0))
    assert [i["concepts"][0] for i in bank.diagnostic(items(3, 3), m, {}, 25)] == ["Relations"]


# ---------------------------------------------------------------- marking
def test_marking_logs_the_result_diagnoses_the_trap_and_never_leaks_the_answer_first(tmp_path):
    v = vault(tmp_path)
    item = bank.admit(v, "Maths", [q()], TOPICS, page_text)["admitted"][0]
    assert set(bank.public(item)) == {"id", "stem", "options", "module"}
    r = bank.mark(v, "Maths", item["id"], "c", "sure", 12.0)
    assert r["correct"] is False and r["answer"] == "B" and "order it is written in" in r["diagnosis"]
    rows = [json.loads(x) for x in (v / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["source"] == "drill" and rows[0]["module"] == "Maths" and rows[0]["confidence"] == "sure" and rows[0]["marks"] == 0
    m = json.loads((v / "Progress" / "mistakes.json").read_text(encoding="utf-8"))[0]
    assert m["misconception"] == "sets-are-ordered" and m["pattern"] == "confused-terms" and m["concept"] == "Sets"
    note = (v / "Modules" / "Maths" / "Concepts" / "Sets.md").read_text(encoding="utf-8")
    assert "treats a set as having the order" in note and "mastery: 36" in note        # one wrong drill answer against the 50% prior, not 0
    assert bank.alive_labels(v) == {"sets-are-ordered"}
    r2 = bank.mark(v, "Maths", item["id"], "B")
    assert r2["correct"] and len(bank.history([json.loads(x) for x in (v / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()], "Maths")[item["id"]]) == 2


# ---------------------------------------------------------------- the generation pipeline (model calls faked)
def test_quotes_match_despite_pdf_spacing():
    assert bank.quote_found("A function f: A → B is surjective iff", "Definition:“Onto” orsurjectivefunctions\nA functionf:A→Bis surjective iff∀b∈B")
    assert not bank.quote_found("is surjective", "A function is surjective iff")       # too short to prove anything


def test_blind_solve_never_sees_the_answer_and_unsure_counts_as_disagreement():
    a, b, c = q(), q(stem="Second question about reflexive relations on a set?"), q(stem="Third question that nobody answers at all?")
    for x in (a, b, c):
        x["verification"] = {}
    seen = {}

    def fake(system, prompt, schema):
        seen["prompt"] = prompt
        return {"answers": [{"n": 1, "answer": "b", "sure": True}, {"n": 2, "answer": "B", "sure": False, "problem": "A and B both hold"}]}

    generate.solve_blind("Maths", [a, b, c], [{"file": "07-sets.pdf", "page": 3, "text": PAGE}], caller=fake)
    assert "Sets are unordered." not in seen["prompt"] and '"answer"' not in seen["prompt"] and "It equals {3, 2, 1}" in seen["prompt"]
    assert [x["verification"]["solves"][0]["answer"] for x in (a, b, c)] == ["B", "?", "?"]
    assert bank.gate(a, TOPICS, page_text) == []
    assert any("disagreed" in r for r in bank.gate(b, TOPICS, page_text)) and any("disagreed" in r for r in bank.gate(c, TOPICS, page_text))


def test_compute_runs_only_known_checkers_and_feeds_the_gate():
    good = q(solves=()) | {"compute": {"args": ["sets", "A={1,2}", "B={2,4}", "--expr", "A ∩ B"], "expect": "{2}"}}
    generate.compute(good, runner=lambda args: "A ∩ B = {2}\n")
    assert "compute" not in good and bank.gate(good, TOPICS, page_text) == []
    wrong = q(solves=()) | {"compute": {"args": ["sets", "A={1,2}", "B={2,4}", "--expr", "A ∩ B"], "expect": "{1}"}}
    generate.compute(wrong, runner=lambda args: "A ∩ B = {2}\n")
    assert any("computed result" in r for r in bank.gate(wrong, TOPICS, page_text))
    evil = q() | {"compute": {"args": ["rm", "-rf", "/"], "expect": "x"}}
    generate.compute(evil, runner=lambda args: 1 / 0)                                  # never run: not a known checker
    assert "computed" not in evil["verification"]


def test_imported_questions_get_no_free_pass(tmp_path, monkeypatch):
    v = vault(tmp_path)
    mine = [q(solves=()) | {"verification": {"solves": [{"by": "me", "answer": "B"}]}},          # a self-declared check is thrown away
            q(stem="Is the relation {(1,1),(2,2)} on {1,2} reflexive, and why exactly?", concepts=("Relations",), solves=())]
    f = tmp_path / "mine.json"
    f.write_text(json.dumps(mine), encoding="utf-8")
    monkeypatch.setattr(generate, "pages_for", lambda module, topics, k=3: [{"file": "07-sets.pdf", "page": 3, "text": PAGE}])
    monkeypatch.setattr(generate, "page_text", page_text)
    monkeypatch.setattr(generate, "call", lambda s, p, sch: {"answers": [{"n": 1, "answer": "B", "sure": True}, {"n": 2, "answer": "C", "sure": True}]})
    out = generate.import_file(v, "Maths", f, log=lambda *_: None)
    assert out == {"drafted": 2, "admitted": 1, "rejected": 1}
    saved = bank.load(v, "Maths")
    assert saved[0]["origin"] == "imported" and saved[0]["verification"]["solves"][0]["by"].startswith("blind second solve")


def test_lecturer_questions_are_preferred_a_little(tmp_path):
    m = the_model(tmp_path, [])
    it = items(1, 0)[0]
    assert bank.want(it | {"origin": "lecturer"}, m, set(), [], TODAY) > bank.want(it, m, set(), [], TODAY)


def test_unseen_lecturer_questions_go_in_first_and_more_so_near_the_exam(tmp_path):
    m = the_model(tmp_path, ev("Sets", 1.0) + ev("Relations", 0.0))
    pool = items(8, 8)
    for i in pool[:6]:                       # six of the strong topic's questions are the lecturers' own
        i["origin"] = "lecturer"
    count = lambda chosen: sum(1 for i in chosen if i.get("origin") == "lecturer")  # noqa: E731
    far = [count(bank.pick(pool, m, set(), {}, 6, TODAY, random.Random(s))) for s in range(8)]
    near = [count(bank.pick(pool, m, set(), {}, 6, TODAY, random.Random(s), exam_days=10)) for s in range(8)]
    assert min(far) >= 2 and min(near) >= 2 and sum(near) >= sum(far)
    seen = {i["id"]: [{"date": "2026-10-01 10:00", "marks": 0, "of": 1}] for i in pool[:6]}
    again = bank.pick(pool, m, set(), seen, 6, TODAY, random.Random(1))
    assert len(again) == 4 and [i["concepts"][0] for i in again].count("Relations") == 2   # met already: the usual choice (two per topic)
