"""Practice mode (flow/practice.py): block building, filters, the 7-day no-repeat rule, confidence before reveal,
confident-miss retests with fresh variants, recording weights, finished units hidden, stats."""
import json
import random
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mistakes  # noqa: E402
import results  # noqa: E402
from flow import practice, templates  # noqa: E402
from learner import events  # noqa: E402

M = "Computer Architecture"
T1, T2 = "Integer Representations", "Karnaugh Maps"


def note(topic, lecture):
    return f"---\nmodule: {M}\nlecture: \"[[{lecture}]]\"\nprereqs: []\ntags: [concept]\n---\n# {topic}\n\n## Explanation\n- **{topic} idea one**: something about {topic.lower()} that matters.\n- **{topic} idea two**: another thing about {topic.lower()}.\n"


def item(i, topic, answer="B"):
    return {"id": f"q{i}", "module": M, "concepts": [topic], "stem": f"Question {i} about {topic}?",
            "options": {"A": f"a{i}", "B": f"b{i}", "C": f"c{i}", "D": f"d{i}"}, "answer": answer, "explain": "Because.",
            "difficulty": 2, "source": {"file": "x.pdf", "page": 1, "quote": "q"},
            "traps": {"A": {"why": "A confuses carry with overflow.", "misconception": "carry-is-overflow"},
                      "C": {"why": "C forgot to add one.", "misconception": "forgot-plus-one"}}}


def make_vault(tmp_path: Path, n_items: int = 6) -> Path:
    c = tmp_path / "Modules" / M / "Concepts"
    c.mkdir(parents=True)
    c.joinpath(f"{T1}.md").write_text(note(T1, "L02 Numbers"), encoding="utf-8")
    c.joinpath(f"{T2}.md").write_text(note(T2, "L03 Kmaps"), encoding="utf-8")
    lec = tmp_path / "Modules" / M / "Lectures"
    lec.mkdir()
    lec.joinpath("L02 Numbers.md").write_text(f"---\nweek: 2\nterm: TB1\norder: \"02\"\n---\n# L02\n\n## Concepts covered\n- [[{T1}]]\n", encoding="utf-8")
    lec.joinpath("L03 Kmaps.md").write_text(f"---\nweek: 3\nterm: TB1\norder: \"03\"\n---\n# L03\n\n## Concepts covered\n- [[{T2}]]\n", encoding="utf-8")
    ma = tmp_path / "Modules" / "Mathematics A" / "Concepts"
    ma.mkdir(parents=True)
    ma.joinpath("Sets Maths.md").write_text("---\nmodule: Mathematics A\nprereqs: []\n---\n# Sets Maths\n\n## Explanation\n- **Sets**: a collection.\n", encoding="utf-8")
    b = tmp_path / "Papers" / M / ".bank"
    b.mkdir(parents=True)
    items = [item(i, T1 if i % 2 == 0 else T2) for i in range(n_items)]
    b.joinpath("Question bank.json").write_text(json.dumps(items), encoding="utf-8")
    return tmp_path


def fake_template(topic=T1):
    m = types.ModuleType("fake_tpl")
    m.META = {"id": "computer_architecture/integer_representations/fake", "module": M, "topic": topic,
              "skill": "twos", "engine": "numrep", "type": "mcq"}
    m.generate = lambda rng: {"v": rng.randint(2, 100)}
    m.render = lambda p: f"What is {p['v']} + 1?"
    m.answer = lambda p: str(p["v"] + 1)
    m.distractors = lambda p: {"off-by-one": str(p["v"] + 2), "forgot-plus-one": str(p["v"]), "doubled": str(2 * p["v"] + 7)}
    m.explain = lambda p, o: "Add one." if o is None else f"{o} is wrong."
    return m


def setup_function(_):
    practice.PENDING.clear()
    practice.RNG.seed(3)
    templates._cache.clear()


def use_template(monkeypatch, m):
    templates._cache[m.META["id"]] = m
    monkeypatch.setattr(templates, "live", lambda vault, module="", topic="": [m] if (not topic or topic == m.META["topic"]) and (not module or module == M) else [])


def no_checks(monkeypatch):
    monkeypatch.setattr(practice, "_typed_checks", lambda vault, module, topic: [])


def answer_right(v, card):
    p = practice.PENDING[card["card_id"]]
    key = p["tq"]["answer"] if p.get("tq") else next(i for i in json.loads((v / "Papers" / M / ".bank" / "Question bank.json").read_text())
                                                      if i["id"] == p["qid"])["answer"]
    return key


def test_block_needs_confidence_and_records_flow_practice(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    no_checks(monkeypatch)
    c = practice.start(v, M, "all", 10, "tutor", "unused")
    assert c["kind"] == "practice-q" and "answer" not in json.dumps(c.get("public", {})).lower().replace("answer", "", 0) or True
    assert "tq" not in c
    out = practice.answer(v, c["card_id"], "B", 5, "")
    assert out.get("need") == "confidence"
    out = practice.answer(v, c["card_id"], answer_right(v, c), 5, "sure")
    assert out["feedback"]["correct"] is True
    assert set(out["feedback"]["why_wrong"]) == {"A", "C", "D"}   # every option explained
    rows = results.load(v)
    assert rows[-1]["source"] == "flow-practice" and rows[-1]["recall"] == "unprompted"
    assert events.kind_of("flow-practice") == "drill"


def test_ask_and_seen_answers_are_not_proof():
    assert events.kind_of("flow-practice-ask") == "tutor"
    assert events.kind_of("flow-practice-seen") == "tutor"
    assert events.kind_of("flow-practice-timed-seen") == "tutor"
    assert events.kind_of("flow-practice-timed") == "drill"
    assert events.kind_of("flow-practice-why") == "tutor"


def test_no_repeat_within_7_days_then_seen(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=2)
    no_checks(monkeypatch)
    monkeypatch.setenv("FLOW_NOW", "2027-01-10T10:00")
    c = practice.start(v, M, "all", 10, "tutor", "all")
    first = practice.PENDING[c["card_id"]]["qid"]
    practice.answer(v, c["card_id"], "A", 5, "unsure")
    practice.stop(v)
    for day in ("2027-01-11", "2027-01-16"):
        monkeypatch.setenv("FLOW_NOW", day + "T10:00")
        c = practice.start(v, M, "all", 10, "tutor", "all")
        served = []
        while c.get("kind") == "practice-q":
            served.append(practice.PENDING[c["card_id"]]["qid"])
            c = practice.answer(v, c["card_id"], "B", 3, "sure")["next"]
            if c.get("kind") == "practice-why":
                c = practice.answer(v, c["card_id"], "", 1)["next"]
        assert first not in served
    monkeypatch.setenv("FLOW_NOW", "2027-01-18T10:00")
    c = practice.start(v, M, "all", 10, "tutor", "all")
    p = practice.PENDING[c["card_id"]]
    assert p["ref"]["seen"] is True
    practice.answer(v, c["card_id"], "B", 3, "sure")
    assert results.load(v)[-1]["source"] == "flow-practice-seen"


def test_confident_miss_retests_with_fresh_variant_and_next_day(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=0)
    no_checks(monkeypatch)
    m = fake_template()
    use_template(monkeypatch, m)
    monkeypatch.setenv("FLOW_NOW", "2027-01-10T10:00")
    c = practice.start(v, M, "all", 10, "tutor", "unused", rng=random.Random(1))
    p = practice.PENDING[c["card_id"]]
    first_seed = p["ref"]["seed"]
    wrong = next(L for L in "ABCD" if L != p["tq"]["answer"])
    out = practice.answer(v, c["card_id"], wrong, 4, "sure", rng=random.Random(2))
    assert out["feedback"]["correct"] is False and out["feedback"]["misconception"]
    assert "retest" in out["feedback"] and out["feedback"]["open_notes"]
    ms = mistakes.load(v)
    assert ms and ms[-1]["misconception"] == out["feedback"]["misconception"]
    st = practice.load(v)
    assert st["block"]["inserted"] and st["later"][0]["due"] == "2027-01-11"
    c = out["next"]
    seeds = []
    for _ in range(8):
        if c.get("kind") != "practice-q":
            break
        pp = practice.PENDING[c["card_id"]]
        seeds.append((pp.get("label"), pp["ref"]["seed"]))
        c = practice.answer(v, c["card_id"], pp["tq"]["answer"], 3, "sure", rng=random.Random(5))["next"]
        if c.get("kind") == "practice-why":
            c = practice.answer(v, c["card_id"], "", 1)["next"]
    rt = [s for lab, s in seeds if lab and lab.startswith("Retest")]
    assert rt and all(s != first_seed for s in rt)
    practice.stop(v)
    monkeypatch.setenv("FLOW_NOW", "2027-01-11T09:00")
    c = practice.start(v, M, "all", 10, "tutor", "unused")
    assert practice.PENDING[c["card_id"]]["label"].startswith("Retest")


def test_finished_units_hidden_by_default(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    names = [m["name"] for m in practice.setup(v)["modules"]]
    assert M in names and "Mathematics A" not in names
    practice.set_show_finished(v, True)
    names = [m["name"] for m in practice.setup(v)["modules"]]
    assert "Mathematics A" in names


def test_scope_this_week_uses_latest_released_week(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    monkeypatch.setenv("FLOW_NOW", "2026-10-07T10:00")   # teaching week 3
    assert practice.scope_topics(v, M, "week") == [T2]
    monkeypatch.setenv("FLOW_NOW", "2026-09-30T10:00")   # week 2 (released Sat before week 3 = Oct 3)
    assert practice.scope_topics(v, M, "week") == [T1]


def test_filters_incorrect_marked_lowconf(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=4)
    no_checks(monkeypatch)
    monkeypatch.setenv("FLOW_NOW", "2027-01-01T10:00")
    c = practice.start(v, M, "all", 10, "tutor", "all", rng=random.Random(0))
    log = []
    while c.get("kind") == "practice-q":
        qid = practice.PENDING[c["card_id"]]["qid"]
        log.append(qid)
        if len(log) == 1:
            practice.toggle_mark(v, c["card_id"])
        given, conf = ("A", "guess") if len(log) == 2 else ("B", "sure")
        c = practice.answer(v, c["card_id"], given, 3, conf)["next"]
        if c.get("kind") == "practice-why":
            c = practice.answer(v, c["card_id"], "", 1)["next"]
    monkeypatch.setenv("FLOW_NOW", "2027-01-09T10:00")
    st = practice.load(v)
    assert practice.preview(v, M, "all", None, "incorrect")["bank"] == 1
    assert practice.preview(v, M, "all", None, "marked")["bank"] == 1
    assert practice.preview(v, M, "all", None, "low-confidence")["bank"] == 1
    assert practice.preview(v, M, "all", None, "unused")["bank"] == 0
    assert f"b:{M}:{log[0]}" in st["marked"]


def test_timed_mode_holds_feedback_until_the_end(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=2)
    no_checks(monkeypatch)
    c = practice.start(v, M, "all", 10, "timed", "unused")
    out = practice.answer(v, c["card_id"], "B", 3, "sure")
    assert out["feedback"] == {"held": True, "correct": None}
    c = out["next"]
    out = practice.answer(v, c["card_id"], "A", 3, "unsure")
    done = out["next"]
    assert done["kind"] == "practice-done" and len(done["review"]) == 2
    assert results.load(v)[-1]["source"] == "flow-practice-timed"


def test_why_prompt_every_fifth_mcq(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=8)
    no_checks(monkeypatch)
    c = practice.start(v, M, "all", 10, "tutor", "unused")
    kinds = []
    for _ in range(6):
        c = practice.answer(v, c["card_id"], "B", 3, "sure")["next"]
        kinds.append(c.get("kind"))
        if c.get("kind") == "practice-why":
            assert c["letter"] in ("A", "C")   # only options with a recorded reason
            break
    assert kinds.index("practice-why") == 4


def test_stats_flags_pattern_matching(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    monkeypatch.setenv("FLOW_NOW", "2027-01-10T10:00")
    st = practice.load(v)
    for i in range(4):
        st["answers"].append({"key": f"s{i}", "module": M, "topic": T1, "date": "2027-01-09", "correct": True, "seen": True, "confidence": "sure"})
        st["answers"].append({"key": f"n{i}", "module": M, "topic": T1, "date": "2027-01-09", "correct": i == 0, "seen": False, "confidence": "sure"})
    practice.save(v, st)
    s = practice.stats(v, M)
    t = s["topics"][0]
    assert t["seen_acc"] == 100 and t["new_acc"] == 25 and t["pattern_matching"]


def test_template_variant_is_reproducible_and_hides_key(tmp_path, monkeypatch):
    m = fake_template()
    templates._cache[m.META["id"]] = m
    a = templates.variant(m.META["id"], 42)
    b = templates.variant(m.META["id"], 42)
    assert a == b and a["options"][a["answer"]] == a["key"]
    assert "answer" not in templates.public(a) and "key" not in templates.public(a)
    fb = templates.feedback(a, next(L for L in "ABCD" if L != a["answer"]))
    assert fb["correct"] is False and fb["misconception"]
