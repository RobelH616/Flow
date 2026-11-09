"""Run: uvx pytest -q tools/test_learner.py"""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from learner import events, model  # noqa: E402
from learner.events import Evidence  # noqa: E402

TODAY = dt.date(2026, 11, 10)


def ev(topic, days_ago, score, kind="exam", weight=None, hour=10):
    when = dt.datetime.combine(TODAY - dt.timedelta(days=days_ago), dt.time(hour))
    return Evidence(topic, when, score, events.WEIGHTS[kind] if weight is None else weight, kind, "test")


def note(vault, module, name, prereqs=()):
    d = vault / "Modules" / module / "Concepts"
    d.mkdir(parents=True, exist_ok=True)
    pre = "".join(f'\n  - "[[{p}]]"' for p in prereqs)
    (d / f"{name}.md").write_text(f'---\nmodule: {module}\nlecture: "[[L1]]"\nprereqs:{pre}\nmastery:\n---\n# {name}\n', encoding="utf-8")


# ---------------------------------------------------------------- one topic
def test_no_evidence_is_untested_not_zero():
    e = model.estimate([], TODAY)
    assert e["band"] == "untested" and e["now"] is None


def test_one_flashcard_is_not_enough_to_estimate_a_topic():
    e = model.estimate([ev("T", 0, 0.0, kind="card")], TODAY)
    assert e["band"] == "untested" and e["now"] is None and e["items"] == 1


def test_one_right_answer_is_not_mastery():
    e = model.estimate([ev("T", 0, 1.0)], TODAY)
    assert 0.6 < e["known"] < 0.7 and e["band"] == "shaky"


def test_more_evidence_narrows_the_range():
    few = model.estimate([ev("T", d, 1.0) for d in (4, 2)], TODAY)
    many = model.estimate([ev("T", d, 1.0) for d in (12, 10, 8, 6, 4, 2)], TODAY)
    assert many["high"] - many["low"] < few["high"] - few["low"] and many["known"] > few["known"]


def test_cramming_in_one_day_counts_less_than_spaced_days():
    crammed = model.estimate([ev("T", 3, 1.0, hour=h) for h in range(9, 17)], TODAY)
    spaced = model.estimate([ev("T", d, 1.0) for d in (24, 21, 17, 13, 10, 7, 5, 3)], TODAY)
    assert crammed["stability"] == model.S_FIRST and spaced["stability"] > 3 * crammed["stability"]
    assert crammed["evidence"] < 0.4 * 8 and spaced["now"] > crammed["now"]


def test_forgetting_lowers_now_but_not_known():
    fresh = model.estimate([ev("T", 0, 1.0), ev("T", 0, 1.0, hour=11)], TODAY)
    old = model.estimate([ev("T", 30, 1.0), ev("T", 30, 1.0, hour=11)], TODAY)
    assert old["retention"] < 0.6 < fresh["retention"] and old["now"] < fresh["now"]
    assert old["due"] < TODAY.isoformat() < fresh["due"]


def test_fading_flags_a_topic_that_slipped_a_band_through_time_alone():
    evidence = [ev("T", d, 1.0) for d in (60, 59, 58, 57, 56, 55)]
    assert model.estimate(evidence, TODAY - dt.timedelta(days=55))["fading"] is False
    assert model.estimate(evidence, TODAY)["fading"] is True


def test_a_lapse_cuts_stability():
    good = [ev("T", d, 1.0) for d in (20, 15, 8)]
    assert model.estimate(good + [ev("T", 1, 0.0)], TODAY)["stability"] < model.estimate(good, TODAY)["stability"]


def test_a_single_flashcard_does_not_move_stability():
    e = model.estimate([ev("T", 5, 1.0), ev("T", 1, 1.0, kind="card")], TODAY)
    assert e["stability"] == model.S_FIRST and e["last"] == (TODAY - dt.timedelta(days=1)).isoformat()


def test_retention_curve_is_90_percent_at_stability():
    assert abs(model.retention(10, 10) - 0.9) < 1e-9
    assert abs(model.retention(10, model.days_until(10, 0.85)) - 0.85) < 1e-9


# ---------------------------------------------------------------- the graph
def test_graph_keeps_only_links_that_resolve(tmp_path):
    note(tmp_path, "M", "Sets")
    note(tmp_path, "M", "Relations", ["Sets", "No Such Note"])
    g = model.graph(tmp_path)
    assert g["Relations"]["prereqs"] == ["Sets"] and g["Sets"]["unlocks"] == ["Relations"]


def test_fix_first_is_the_deepest_tested_weak_prerequisite(tmp_path):
    note(tmp_path, "M", "A")
    note(tmp_path, "M", "B", ["A"])
    note(tmp_path, "M", "C", ["B"])
    note(tmp_path, "M", "D", ["C", "D"])            # a self-link must not loop
    m = model.build(tmp_path, [ev("D", 1, 0.0), ev("C", 1, 0.0), ev("A", 1, 0.0), ev("B", 1, 1.0), ev("B", 1, 1.0, hour=11)], TODAY)
    assert m["topics"]["D"]["fix_first"] == ["A"]   # C is weak, but the weak topic beneath it is A (B is fine)
    assert m["topics"]["D"]["blocked_by"] == ["C"]
    assert m["topics"]["C"]["fix_first"] == ["A"]
    assert m["topics"]["B"]["fix_first"] == []


def test_untested_prerequisites_are_offered_when_nothing_weak_was_tested(tmp_path):
    note(tmp_path, "M", "A")
    note(tmp_path, "M", "B", ["A"])
    m = model.build(tmp_path, [ev("B", 1, 0.0)], TODAY)
    assert m["topics"]["B"]["fix_first"] == ["A"] and m["topics"]["B"]["untested_prereqs"] == ["A"]


def test_module_summary_and_unmatched_evidence(tmp_path):
    note(tmp_path, "M", "A")
    note(tmp_path, "M", "B")
    m = model.build(tmp_path, [ev("A", 1, 1.0), ev("Typo Name", 1, 1.0)], TODAY)
    assert m["modules"]["M"] == {"topics": 2, "tested": 1, "bands": {"untested": 1, "weak": 0, "shaky": 1, "strong": 0}, "fading": 0, "due": 0}
    assert m["unmatched"] == ["Typo Name"]


# ---------------------------------------------------------------- reading the vault's records
def test_events_from_the_vault_files(tmp_path):
    p = tmp_path / "Progress"
    (p / "flashcards").mkdir(parents=True)
    rows = [
        {"date": "2026-11-01 10:00", "source": "mock", "paper": "Papers/M/Mock 1.md", "module": "M", "q": "Q1", "concepts": ["A"], "marks": 1, "of": 1, "attempt": 1},
        {"date": "2026-11-01 10:05", "source": "mock", "paper": "Papers/M/Mock 1.md", "module": "M", "q": "Q1", "concepts": ["A"], "marks": 1, "of": 1, "attempt": 2},
        {"date": "2026-11-02 09:00", "source": "tutor chat 2026-11-02", "paper": "", "module": "M", "q": "x", "concepts": ["A", "B"], "marks": 2, "of": 4, "attempt": 1},
        {"date": "2026-11-02 09:00", "source": "[[Some note]]", "paper": "", "module": "M", "q": "y", "concepts": [], "marks": 1, "of": 1, "attempt": 1},
    ]
    (p / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + "{half a line", encoding="utf-8")
    cards = [{"type": "review", "review_id": "1", "grade": "again", "ts": "2026-11-03T08:00:00+00:00", "after": {"path": "Modules/M/Concepts/A.md"}},
             {"type": "review", "review_id": "2", "grade": "good", "ts": "2026-11-03T08:01:00+00:00", "after": {"path": "Modules/M/Concepts/A.md"}},
             {"type": "undo", "review_id": "2", "ts": "2026-11-03T08:02:00+00:00"}]
    (p / "flashcards" / "reviews.jsonl").write_text("".join(json.dumps(r) + "\n" for r in cards), encoding="utf-8")
    (p / "mistakes.json").write_text(json.dumps([{"date": "2026-11-04", "concept": "B", "root_concept": "A"},
                                                 {"date": "2026-11-04", "concept": "B", "root_concept": ""}]), encoding="utf-8")
    got = [(e.topic, e.kind, e.score, round(e.weight, 2)) for e in events.load(tmp_path)]
    assert got == [("A", "exam", 1.0, 1.0), ("A", "retry", 1.0, 0.3), ("A", "tutor", 0.5, 0.71), ("B", "tutor", 0.5, 0.71),
                   ("A", "card", 0.0, 0.2), ("A", "root", 0.0, 0.5)]


def test_source_labels_map_to_kinds():
    k = events.kind_of
    assert (k("mock"), k("paper"), k("Tutor chat"), k("[[note]]"), k("drill"), k("diagnostic"), k("mock", 2)) == \
           ("exam", "exam", "tutor", "tutor", "drill", "drill", "retry")


def test_explain_lists_the_evidence():
    text = model.explain("T", [ev("T", 2, 1.0), ev("T", 1, 0.0, kind="tutor")], TODAY)
    assert "separate days of evidence" in text and "tutor" in text and "exam" in text
    assert "nothing marked yet" in model.explain("T", [], TODAY)
