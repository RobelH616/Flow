"""Run: uvx pytest -q tools/test_path.py"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from learner import model, path  # noqa: E402
from learner.events import Evidence  # noqa: E402

TODAY = dt.date(2026, 11, 10)


def ev(topic, days_ago, score, kind="drill", hour=10):
    return Evidence(topic, dt.datetime.combine(TODAY - dt.timedelta(days=days_ago), dt.time(hour)), score, 0.8, kind, "t")


def vault(tmp_path):
    c = tmp_path / "Modules" / "M" / "Concepts"
    lec = tmp_path / "Modules" / "M" / "Lectures"
    c.mkdir(parents=True)
    lec.mkdir()
    for name, lecture, pre in (("Relations", "02 Later", ["Sets"]), ("Sets", "01 First", []), ("Subsets", "01 First", ["Sets"]),
                               ("Functions", "02 Later", ["Relations"])):
        links = "".join(f'\n  - "[[{p}]]"' for p in pre)
        (c / f"{name}.md").write_text(f'---\nmodule: M\nlecture: "[[{lecture}]]"\nprereqs:{links}\n---\n# {name}\n', encoding="utf-8")
    (lec / "01 First.md").write_text('---\norder: "01-first"\n---\n## Concepts covered\n- [[Sets]]\n- [[Subsets]]\n\n## Other\n', encoding="utf-8")
    (lec / "02 Later.md").write_text('---\norder: "02-later"\n---\n## Concepts covered\n- [[Functions]]\n- [[Relations]]\n', encoding="utf-8")
    return tmp_path


def the_path(tmp_path, evidence, counts=None):
    v = vault(tmp_path)
    m = model.build(v, evidence, TODAY)
    return path.build(v, "M", m, evidence, counts if counts is not None else {"Sets": 5, "Subsets": 5, "Relations": 5, "Functions": 5}, TODAY)


def names(p):
    return [r["name"] for r in p["topics"]]


def test_teaching_order_with_prerequisites_first(tmp_path):
    p = the_path(tmp_path, [])
    assert names(p) == ["Sets", "Subsets", "Relations", "Functions"]      # the lecture lists Functions first, but it needs Relations
    assert p["next"] == "Sets" and p["cleared"] == 0 and p["total"] == 4


def test_gate_needs_enough_independent_answers(tmp_path):
    two = the_path(tmp_path, [ev("Sets", 0, 1.0, hour=h) for h in (9, 10)])
    assert two["topics"][0]["state"] == "started" and "1 more question" in two["topics"][0]["need"] and two["next"] == "Sets"
    three = the_path(tmp_path / "b", [ev("Sets", 0, 1.0, hour=h) for h in (9, 10, 11)])
    assert three["topics"][0]["state"] == "cleared" and three["next"] == "Subsets" and three["cleared"] == 1


def test_tutor_chat_answers_never_open_a_gate(tmp_path):
    p = the_path(tmp_path, [ev("Sets", 0, 1.0, kind="tutor", hour=h) for h in range(8, 20)])
    # shown as in progress, but the gate stays shut: none of it was independent
    assert p["topics"][0]["state"] == "started" and p["topics"][0]["answered"] == 0 and p["next"] == "Sets"


def test_wrong_answers_keep_the_gate_shut_until_the_level_holds(tmp_path):
    p = the_path(tmp_path, [ev("Sets", 0, s, hour=h) for h, s in ((9, 0.0), (10, 1.0), (11, 1.0))])
    r = p["topics"][0]
    assert r["state"] == "started" and "80% needed" in r["need"]


def test_secured_needs_two_days_and_slipping_shows_forgetting(tmp_path):
    spaced = [ev("Sets", d, 1.0, hour=h) for d in (6, 2) for h in (9, 10)]
    assert the_path(tmp_path, spaced)["topics"][0]["state"] == "secured"
    old = [ev("Sets", 40, 1.0, hour=h) for h in (9, 10, 11, 12)]
    p = the_path(tmp_path / "b", old)
    assert p["topics"][0]["state"] == "slipping" and p["reviews"] == ["Sets"] and p["cleared"] == 1
    assert p["next"] == "Subsets"                                         # a slipping topic is a review, not a block


def test_uncleared_prerequisite_blocks_unless_it_has_no_questions(tmp_path):
    evidence = [ev("Sets", 0, 1.0, hour=h) for h in (9, 10, 11)] + [ev("Subsets", 0, 1.0, hour=h) for h in (9, 10, 11)]
    p = the_path(tmp_path, evidence)
    assert p["next"] == "Relations" and p["topics"][3]["blocked_by"] == ["Relations"]
    p = the_path(tmp_path / "b", evidence + [ev("Relations", 0, 0.0)], {"Sets": 5, "Subsets": 5, "Functions": 5})
    assert p["topics"][3]["blocked_by"] == [] and p["no_questions"] == ["Relations"]


def test_gate_questions_prefer_unseen_then_wrong_and_skip_todays():
    items = [{"id": x, "concepts": ["Sets"], "difficulty": 2} for x in "abcd"] + [{"id": "z", "concepts": ["Other"]}]
    hist = {"a": [{"date": f"{TODAY} 09:00", "marks": 0, "of": 1}],
            "b": [{"date": "2026-11-01 09:00", "marks": 1, "of": 1}],
            "c": [{"date": "2026-11-03 09:00", "marks": 0, "of": 1}]}
    assert [i["id"] for i in path.gate_questions(items, "Sets", hist, 3, TODAY)] == ["d", "c", "b"]


def test_a_topic_taught_here_but_filed_under_another_module_is_on_the_path(tmp_path):
    v = vault(tmp_path)
    other = v / "Modules" / "Other" / "Concepts"
    other.mkdir(parents=True)
    (other / "Truth Tables.md").write_text('---\nmodule: Other\nlecture: "[[X]]"\nprereqs:\n---\n# Truth Tables\n', encoding="utf-8")
    (other / "Unrelated.md").write_text('---\nmodule: Other\nlecture: "[[X]]"\nprereqs:\n---\n# Unrelated\n', encoding="utf-8")
    lec = v / "Modules" / "M" / "Lectures" / "01 First.md"
    lec.write_text(lec.read_text(encoding="utf-8").replace("- [[Sets]]", "- [[Truth Tables]]\n- [[Sets]]"), encoding="utf-8")
    m = model.build(v, [], TODAY)
    p = path.build(v, "M", m, [], {"Truth Tables": 2}, TODAY)
    assert names(p) == ["Truth Tables", "Sets", "Subsets", "Relations", "Functions"]
    assert p["topics"][0]["lecture"] == "01 First" and p["next"] == "Truth Tables"
