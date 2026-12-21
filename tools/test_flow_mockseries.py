"""Phase 6: the adaptive mock series (flow/mockseries.py on top of mock_design): drivers, term-time scope,
coverage ledger, schedule, fix-up, held-back real paper, honest scoring. No AI calls."""
import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mock_design  # noqa: E402
from flow import loop, mockseries as MS, practice  # noqa: E402
from test_flow_practice import M, item, note, setup_function  # noqa: E402,F401

D = dt.date(2027, 1, 20)
TOPICS = {"L01 Bits": ["Bits", "Bytes", "Hex"], "L02 Logic": ["Gates", "Truth Tables", "De Morgan"], "L03 Later": ["Caches"]}


def vault(tmp_path, monkeypatch, n_per_topic=4, attended=("L01 Bits", "L02 Logic")):
    monkeypatch.setenv("FLOW_NOW", f"{D}T10:00")
    c = tmp_path / "Modules" / M / "Concepts"
    c.mkdir(parents=True)
    lec = tmp_path / "Modules" / M / "Lectures"
    lec.mkdir()
    items, k = [], 0
    for w, (L, ts) in enumerate(TOPICS.items(), 1):
        att = f"attended: {D - dt.timedelta(days=3)}\n" if L in attended else ""
        lec.joinpath(f"{L}.md").write_text(f"---\nweek: {w if L != 'L03 Later' else 3}\nterm: TB2\n{att}---\n# {L}\n\n## Concepts covered\n"
                                           + "".join(f"- [[{t}]]\n" for t in ts), encoding="utf-8")
        for t in ts:
            c.joinpath(f"{t}.md").write_text(note(t, L), encoding="utf-8")
            for _ in range(n_per_topic):
                items.append(item(k, t))
                k += 1
    (tmp_path / "Modules" / M / "_Overview.md").write_text("---\nexam: 2027-05-20\n---\n# CA\n", encoding="utf-8")
    b = tmp_path / "Papers" / M / ".bank"
    b.mkdir(parents=True)
    b.joinpath("Question bank.json").write_text(json.dumps(items), encoding="utf-8")
    return tmp_path


def model(scope_now=None):
    ts = {t: {"module": M, "lecture": L, "now": (scope_now or {}).get(t, 0.7), "low": 0.5, "high": 0.85, "retention": 0.9}
          for L, xs in TOPICS.items() for t in xs}
    return {"topics": ts}


def test_term_time_scope_is_what_has_been_taught(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    assert MS.taught(v, M, D) == ["Bits", "Bytes", "Hex", "Gates", "Truth Tables", "De Morgan"]   # L03 not given yet


def test_drivers_relapse_root_confident_howilearn_uncovered(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    scope = MS.taught(v, M, D)
    ms = [{"module": M, "concept": "Hex", "status": "open", "relapse": True, "misconception": "hex-digit-value", "root_concept": "Bits"}]
    rows = [{"module": M, "date": "2027-01-18", "confidence": "sure", "of": 1, "marks": 0, "concepts": ["Gates"]}]
    (v / "Progress" / "learner").mkdir(parents=True)
    (v / "Progress" / "learner" / "observations.json").write_text(json.dumps({"entries": [
        {"id": "o1", "section": "failed", "text": "A dense explanation of truth tables", "refs": ["[[Truth Tables]]"]}]}))
    d = MS.load(v, M)
    d["topics"]["De Morgan"] = {"asked": 2, "right": 2, "last": "2027-01-10"}
    boost, why = MS.drivers(v, M, scope, rows, ms, d, D)
    assert "RELAPSE" in why["Hex"] and boost["Hex"] > boost["Bytes"]
    assert any("root of a mistake" in w for w in why["Bits"])
    assert "confident and wrong" in why["Gates"] and "How I learn" in why["Truth Tables"]
    assert "De Morgan" not in boost                       # already covered, nothing open
    assert all(t in scope for t in boost)                 # never outside what's taught


def test_series_mock_short_in_term_scoped_and_recorded(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    out = MS.build_next(v, M, log=lambda *a: None, today=D, model_fn=model, generator=lambda t, n: {"admitted": 0},
                        importer=lambda pdf: {}, rng=random.Random(1))
    key = json.loads((v / "Papers" / M / ".schemes" / f"{Path(out['paper']).stem} - key.json").read_text())
    topics = {q["topic"] for q in key["questions"].values()}
    assert out["questions"] <= MS.SHORT_Q and "Caches" not in topics           # short, and only taught topics
    d = MS.load(v, M)
    assert sum(t["asked"] for t in d["topics"].values()) == out["questions"]
    assert d["series"][0]["pct"] is None and MS.coverage(v, M, None, d)["covered"] == len(topics)
    assert "B" not in (v / out["paper"]).read_text().split("<!-- answer:Q1 -->")[1].split("<!-- /answer -->")[0]   # no key in the paper


def test_full_length_in_the_last_two_weeks(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    assert MS.length(v, M, D) == MS.SHORT_Q
    assert MS.length(v, M, dt.date(2027, 5, 10)) is None


def test_held_back_paper_never_in_a_series_mock(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    f = v / "Papers" / M / ".bank" / "Question bank.json"
    items = json.loads(f.read_text())
    real = [i["id"] for i in items[:6]]
    for i in items[:6]:
        i.update(origin="lecturer", reserved="mock", source={"path": "Modules/CA/Sources/mock-2025.pdf", "page": 1})
    f.write_text(json.dumps(items))
    out = MS.build_next(v, M, log=lambda *a: None, today=D, model_fn=model, generator=lambda t, n: {"admitted": 0},
                        importer=lambda pdf: {}, rng=random.Random(2))
    key = json.loads((v / "Papers" / M / ".schemes" / f"{Path(out['paper']).stem} - key.json").read_text())
    assert not set(real) & {q["bank_id"] for q in key["questions"].values()}
    assert MS.load(v, M)["held_back"]["pdf"] == "Modules/CA/Sources/mock-2025.pdf"
    r = MS.build_real(v, M, today=dt.date(2027, 5, 12))
    assert r["questions"] == 6 and "How it was built" not in (v / r["paper"]).read_text()


def test_schedule_fixup_and_honest_score(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    out = MS.build_next(v, M, log=lambda *a: None, today=D, model_fn=model, generator=lambda t, n: {"admitted": 0},
                        importer=lambda pdf: {}, rng=random.Random(3))
    assert not MS.due(v, M, D)["due"]                    # sit the one you have first
    paper = v / out["paper"]
    key = json.loads((v / "Papers" / M / ".schemes" / f"{paper.stem} - key.json").read_text())
    qs = list(key["questions"])
    rows = [{"q": q, "status": "wrong" if i < 6 else "correct", "marks": 0 if i < 6 else 1, "of": 1} for i, q in enumerate(qs)]
    (paper.parent / f"{paper.stem} - Marked.md").write_text("# Marked\n", encoding="utf-8")
    text = MS.after_marking(v, paper, {"rows": rows, "pct": round(100 * (len(qs) - 6) / len(qs))}, key,
                            model_fn=lambda: model({"Bits": None}))
    assert "## Honest score" in text and "80% range" in text and "If the exam were today" in text
    assert "## Not yet covered" in (paper.parent / f"{paper.stem} - Marked.md").read_text()
    d = MS.load(v, M)
    assert d["series"][0]["wrong_topics"] and MS.gap_days(d) == 2          # weak mock: next in 2 days
    assert MS.due(v, M, D + dt.timedelta(days=2))["due"] and not MS.due(v, M, D + dt.timedelta(days=1))["due"]
    blocks = MS.today_blocks(v, D, [])
    assert blocks[0]["title"].startswith("Fix-up") and blocks[0]["start"]["practice"]["topics"] == d["series"][0]["wrong_topics"]
    done = [{"module": M, "source": "flow-practice", "date": str(D), "concepts": [t]} for t in d["series"][0]["wrong_topics"]]
    assert not any(b["title"].startswith("Fix-up") for b in MS.today_blocks(v, D, done))


def test_wilson_and_prediction_are_honest():
    lo, hi = MS.wilson(12, 15)
    assert lo < 0.8 < hi and hi - lo > 0.2                 # 15 questions can't pin it down
    p = MS.predicted(model({"Bits": None}), ["Bits", "Bytes"])
    assert p["untested"] == 1 and p["low"] < p["now"] < p["high"]


def test_today_offers_make_mock_when_due_and_nothing_for_finished_units(tmp_path, monkeypatch):
    v = vault(tmp_path, monkeypatch)
    b = MS.today_blocks(v, D, [])
    assert b and b[0]["kind"] == "mock" and b[0]["start"] == {"api": "/api/mockseries/build", "module": M}
    st = practice.load(v)
    st["finished"][M] = "all"
    practice.save(v, st)
    assert MS.today_blocks(v, D, []) == []


def test_live_templates_fill_a_mock_when_the_bank_is_empty(tmp_path, monkeypatch):
    from flow import templates
    from test_flow_practice import fake_template, use_template
    v = vault(tmp_path, monkeypatch, n_per_topic=0)
    m = fake_template("Bits")
    use_template(monkeypatch, m)
    monkeypatch.setattr(templates, "variant", lambda tid, seed: {
        "id": f"t:{tid}:{seed}", "topic": "Bits", "stem": f"What is {seed} + 1?", "answer": "A",
        "options": {"A": str(seed + 1), "B": str(seed + 2), "C": str(seed), "D": str(2 * seed + 7)},
        "misconceptions": {"B": "off-by-one", "C": "forgot-plus-one", "D": "doubled"}, "why_wrong": {}, "explain": "Add one."})
    out = MS.build_next(v, M, log=lambda *a: None, today=D, model_fn=model, generator=lambda t, n: {"admitted": 0},
                        importer=lambda pdf: {}, rng=random.Random(4))
    key = json.loads((v / "Papers" / M / ".schemes" / f"{Path(out['paper']).stem} - key.json").read_text())
    assert key["questions"] and all(q["bank_id"].startswith("t:") for q in key["questions"].values())
