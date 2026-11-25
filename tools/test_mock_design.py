"""Run: uvx --with pyyaml --with pytest pytest -q tools/test_mock_design.py

Personal mocks: gated on every lecture being learnt, designed from the learner model (fix / probe / maintain /
sharpen, per strand), filled from unseen verified bank questions, topped up by the generator, rendered in the
blueprint's format, marked by tools/mock.py with a purpose report, and counted as seen for Drill."""
import datetime as dt
import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import mock  # noqa: E402
import mock_design as md  # noqa: E402
from learner import bank  # noqa: E402

TODAY = dt.date(2026, 12, 14)
M = "Imperative and Functional Programming"
BP = """---
mock: {questions: 6, minutes: 30, marks_per_question: 1, options: "multiple choice"}
scoring: {correct: 1, abstain: 0, wrong: 0}
strands:
  - {name: Haskell, lectures: "^F", questions: 4}
  - {name: C, lectures: "^C", questions: 2}
past_papers:
  - "Modules/%s/Sources/mock-answers.pdf"
---
# blueprint
""" % M


def topic(lecture, now, fading=False, retention=None, unlocks=()):
    return {"module": M, "lecture": lecture, "now": now, "fading": fading, "retention": retention, "due": None,
            "unlocks": list(unlocks)}


MODEL = {"topics": {
    "Folds": topic("F06 Folds", 0.3),
    "Recursion": topic("F03 Recursion", 0.9),
    "Lists": topic("F02 Lists", 0.85, fading=True, retention=0.6),
    "Type Classes": topic("F07 Type Classes", None, unlocks=["x", "y"]),
    "Pointers": topic("C11 Pointers", 0.5),
    "Printf": topic("C01 Procedures", 0.95),
}}


def q(stem, concept, diff=2, answer="B", traps=None, origin=None):
    item = {"stem": stem, "options": {"A": "a", "B": "b", "C": "c", "D": "d"}, "answer": answer, "explain": "because B.",
            "concepts": [concept], "difficulty": diff, "traps": traps or {}, "source": {"file": "x.pdf", "page": 1, "quote": "q"}}
    if origin:
        item["origin"] = origin
    return {**item, "id": bank.item_id(item), "module": M}


def vault(tmp_path, studied=True):
    lec = tmp_path / "Modules" / M / "Lectures"
    lec.mkdir(parents=True)
    for i, name in enumerate(["F02 Lists", "F03 Recursion", "F06 Folds", "F07 Type Classes", "C01 Procedures", "C11 Pointers"]):
        (lec / f"{name}.md").write_text(f"---\norder: \"{i:02d}\"\nterm: TB1\n{'studied: 2026-12-10' if studied else ''}\n---\n# {name}\n", encoding="utf-8")
    (tmp_path / "Modules" / M / "Exam blueprint.md").write_text(BP, encoding="utf-8")
    (tmp_path / "Progress").mkdir()
    (tmp_path / "Progress" / "mistakes.json").write_text(json.dumps([
        {"id": "m1", "module": M, "concept": "Folds", "status": "open", "date": "2026-12-12", "misconception": "foldr-is-left-assoc"},
        {"id": "m2", "module": M, "concept": "Printf", "status": "fixed", "date": "2026-12-01"}]), encoding="utf-8")
    return tmp_path


def bp_dict(tmp_path):
    return md.blueprint(tmp_path, M)


def test_gate_needs_every_lecture(tmp_path):
    v = vault(tmp_path, studied=False)
    g = md.learnt(v, M)
    assert not g["ok"] and g["studied"] == 0 and g["total"] == 6
    with pytest.raises(PermissionError):
        md.build(v, M, generator=lambda *a: {}, importer=lambda p: {}, model_fn=lambda: MODEL, today=TODAY, log=lambda s: None)


def test_blueprint_strands_and_abstain(tmp_path):
    v = vault(tmp_path)
    b = bp_dict(v)
    assert b["questions"] == 6 and [s["questions"] for s in b["strands"]] == [4, 2] and b["minutes"] == 30
    (v / "Modules" / M / "Exam blueprint.md").write_text('---\nmock: {questions: 32, minutes: 60, options: "A-D + E (I do not want any marks)"}\n---\n', encoding="utf-8")
    b = bp_dict(v)
    assert b["scoring"]["abstain_letter"] == "E" and b["scoring"]["penalty_if_confirmed"] == 1
    assert len(b["strands"]) == 1 and b["strands"][0]["questions"] == 32


def test_classify_purposes():
    assert md.classify(topic("F", None), [], TODAY) == "probe"
    assert md.classify(topic("F", 0.9), [{"x": 1}], TODAY) == "fix"            # an open mistake beats a high estimate
    assert md.classify(topic("F", 0.4), [], TODAY) == "fix"
    assert md.classify(topic("F", 0.9, fading=True), [], TODAY) == "maintain"
    assert md.classify(topic("F", 0.9), [], TODAY) == "sharpen"


def test_design_respects_strands_caps_and_misconceptions(tmp_path):
    v = vault(tmp_path)
    ms = json.loads((v / "Progress" / "mistakes.json").read_text())
    d = md.design(MODEL, ms, {"foldr-is-left-assoc"}, M, bp_dict(v), TODAY, random.Random(1))
    slots = d["slots"]
    assert len(slots) == 6
    assert sum(s["strand"] == "Haskell" for s in slots) == 4 and sum(s["strand"] == "C" for s in slots) == 2
    assert all(s["topic"] in ("Pointers", "Printf") for s in slots if s["strand"] == "C")
    folds = [s for s in slots if s["topic"] == "Folds"]
    assert folds and all(s["purpose"] == "fix" and s["misconception"] == "foldr-is-left-assoc" for s in folds)
    assert len(folds) <= 3
    assert {s["purpose"] for s in slots} >= {"fix"}
    by_topic = {}
    for s in slots:
        by_topic[s["topic"]] = by_topic.get(s["topic"], 0) + 1
    assert all(n <= 3 for n in by_topic.values())


def test_counts_spill_to_purposes_with_room():
    c = md._counts(10, {"fix": 2, "probe": 0, "maintain": 10, "sharpen": 10})
    assert c["fix"] == 2 and c["probe"] == 0 and sum(c.values()) == 10


def test_fill_prefers_trap_lecturer_and_unseen():
    slots = [{"n": 1, "strand": "Haskell", "topic": "Folds", "purpose": "fix", "difficulty": 2, "misconception": "foldr-is-left-assoc"}]
    plain_q = q("Plain folds question?", "Folds")
    trap_q = q("Trap folds question?", "Folds", traps={"A": {"misconception": "foldr-is-left-assoc"}})
    seen_q = q("Seen folds question?", "Folds", traps={"A": {"misconception": "foldr-is-left-assoc"}}, origin="lecturer")
    filled, missing = md.fill(slots, [plain_q, trap_q, seen_q], {seen_q["id"]}, random.Random(0))
    assert not missing and filled[0]["item"]["id"] == trap_q["id"]
    filled, missing = md.fill(slots, [seen_q], {seen_q["id"]})
    assert missing and not filled


def _bank(v, items):
    f = bank.bank_file(v, M)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(items), encoding="utf-8")


def test_build_tops_up_imports_renders_marks_and_reports(tmp_path, monkeypatch):
    v = vault(tmp_path)
    (v / "Modules" / M / "Sources").mkdir()
    (v / "Modules" / M / "Sources" / "mock-answers.pdf").write_bytes(b"%PDF")
    _bank(v, [q("Which fold is right associative?", "Folds", traps={"A": {"misconception": "foldr-is-left-assoc", "why": "thinks foldl"}}),
              q("What does a pointer hold?", "Pointers")])
    calls = {"gen": [], "imp": []}

    def importer(pdf):
        calls["imp"].append(pdf)
        items = bank.load(v, M) + [q("Lecturer question about lists?", "Lists", origin="lecturer")]
        items[-1]["source"] = {"path": pdf, "page": 1, "quote": "q"}
        _bank(v, items)
        return {"drafted": 1, "admitted": 1}

    def generator(topics, per_topic):
        calls["gen"].append((list(topics), per_topic))
        items = bank.load(v, M)
        for t in topics:
            for k in range(per_topic):
                items.append(q(f"Generated question {k} on {t} number {len(items)}?", t, diff=1 + k % 3))
        _bank(v, items)
        return {"drafted": len(topics) * per_topic, "admitted": len(topics) * per_topic}

    monkeypatch.setattr(md, "VAULT", v)
    out = md.build(v, M, generator=generator, importer=importer, model_fn=lambda: MODEL, today=TODAY,
                   rng=random.Random(3), log=lambda s: None)
    assert calls["imp"] == ["Modules/%s/Sources/mock-answers.pdf" % M]
    assert calls["gen"], "the bank alone couldn't fill 6 slots, so the generator must have been asked"
    assert out["questions"] == 6 and out["short"] == 0
    paper = v / out["paper"]
    text = paper.read_text(encoding="utf-8")
    key = json.loads(mock.key_path(paper).read_text(encoding="utf-8"))
    assert "type: mock" in text and "status: ready" in text and "## Part: Haskell" in text and "## Part: C" in text
    assert "Which fold is right associative?" in text
    assert list(key["questions"]) == [f"Q{i}" for i in range(1, 7)]
    assert all(v_["purpose"] in md.ORDER and v_["bank_id"] for v_ in key["questions"].values())
    assert "B)" in text and key["questions"]["Q1"]["answer"] == "B"
    assert (paper.parent / ".schemes" / f"{paper.stem} - design.json").exists()
    # importing again is skipped: the lecturer's paper is already in the bank
    calls["imp"].clear()

    # sit it: every answer B except one wrong → marked by mock.py, with the purpose report and the mistake logged
    body = text
    for i in range(1, 7):
        body = body.replace(f"<!-- answer:Q{i} -->\n\n<!-- /answer -->", f"<!-- answer:Q{i} -->\n{'A' if i == 1 else 'B'}\n<!-- /answer -->")
    paper.write_text(body, encoding="utf-8")
    res = mock.mark(v, paper, today=TODAY)
    assert res["got"] == 5 and res["total"] == 6
    marked = (paper.parent / f"{paper.stem} - Marked.md").read_text(encoding="utf-8")
    assert "## What this mock was for" in marked

    # those bank questions now count as seen: Drill and the next mock won't serve them fresh
    import results
    hist = md.bank_history(v, results.load(v), M)
    assert {k["bank_id"] for k in key["questions"].values()} <= set(hist)
    assert {k["bank_id"] for k in key["questions"].values()} <= md.used_in_mocks(v, M)

    # a second mock reuses none of the first one's questions
    out2 = md.build(v, M, generator=generator, importer=importer, model_fn=lambda: MODEL, today=TODAY,
                    rng=random.Random(4), log=lambda s: None)
    key2 = json.loads(mock.key_path(v / out2["paper"]).read_text(encoding="utf-8"))
    assert not ({x["bank_id"] for x in key2["questions"].values()} & {x["bank_id"] for x in key["questions"].values()})
    assert calls["imp"] == []
    assert out2["paper"] != out["paper"]


def test_build_shortens_when_nothing_can_be_written(tmp_path):
    v = vault(tmp_path)
    (v / "Modules" / M / "Exam blueprint.md").write_text(BP.replace('  - "Modules/%s/Sources/mock-answers.pdf"\n' % M, ""), encoding="utf-8")
    _bank(v, [q("Folds one?", "Folds"), q("Folds two?", "Folds", diff=3), q("Pointers one?", "Pointers")])
    out = md.build(v, M, generator=lambda t, n: {"drafted": 0, "admitted": 0}, importer=lambda p: {}, model_fn=lambda: MODEL,
                   today=TODAY, rng=random.Random(0), log=lambda s: None)
    assert out["questions"] == 3 and out["short"] == 3
    text = (v / out["paper"]).read_text(encoding="utf-8")
    assert "Shorter than the real exam" in text and "time_limit: 15 min" in text


def test_report_groups_by_purpose():
    key = {"design": "x", "questions": {"Q1": {"purpose": "fix", "topic": "Folds"}, "Q2": {"purpose": "sharpen", "topic": "Recursion"}}}
    out = {"rows": [{"q": "Q1", "marks": 0, "of": 1, "status": "wrong"}, {"q": "Q2", "marks": 1, "of": 1, "status": "correct"}]}
    r = md.report(key, out)
    assert "fix a weak spot | 0/1 | still weak" in r and "push a strong topic further | 1/1 | sharpened" in r
    assert "Weak spots still open:** [[Folds]]" in r
