"""OpenMAIC adoption, Phase 3: outline review before expensive builds. The edited outline is checked (only the
module's topics, known purposes, counts 1-6, order kept, a total cap), a mock is built from it slot for slot, a lesson
plan the student edited skips the outline call, and the editor's list operations behave (under node)."""
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mock_design  # noqa: E402
import outline  # noqa: E402

KNOWN = {"Sets", "Relations", "Functions"}


def test_clean_keeps_their_order_and_rejects_unknown_topics():
    rows, errs = outline.clean([{"topic": "Relations", "purpose": "probe", "n": 2},
                                {"topic": "Made Up", "purpose": "fix", "n": 1},
                                {"topic": "Sets", "purpose": "nonsense", "n": 9},
                                {"topic": "Relations", "purpose": "probe", "n": 1},
                                {"topic": "Functions", "purpose": "sharpen", "n": 0},
                                "junk"], KNOWN)
    assert rows == [{"topic": "Relations", "purpose": "probe", "n": 3}, {"topic": "Sets", "purpose": "fix", "n": 6}]
    assert any("Made Up" in e for e in errs) and any("not a row" in e for e in errs)


def test_clean_trims_to_the_total_from_the_end():
    rows, errs = outline.clean([{"topic": "Sets", "purpose": "fix", "n": 3}, {"topic": "Relations", "purpose": "fix", "n": 3}], KNOWN, total_max=4)
    assert [r["n"] for r in rows] == [3, 1] and errs


def test_slots_to_rows_and_prompt():
    rows = outline.from_slots([{"topic": "Sets", "purpose": "fix", "misconception": "m"}, {"topic": "Sets", "purpose": "fix"},
                               {"topic": "Relations", "purpose": "probe"}])
    assert [(r["topic"], r["n"]) for r in rows] == [("Sets", 2), ("Relations", 1)]
    p = outline.as_prompt(rows)
    assert "1. Sets: 2 questions, purpose fix" in p and "2. Relations: 1 question," in p and "Don't add other topics" in p


def _model():
    return {"topics": {"Sets": {"module": "M", "now": 0.2, "lecture": "L1"}, "Relations": {"module": "M", "now": None, "lecture": "L2"},
                       "Functions": {"module": "M", "now": 0.9, "lecture": "L3"}, "Other": {"module": "X", "now": 0.5}}}


def test_a_mock_follows_the_reviewed_outline():
    bp = {"strands": [{"name": "early", "questions": 5, "lectures": "L1"}, {"name": "rest", "questions": 5, "lectures": "L[23]"}], "questions": 10}
    d = mock_design.from_outline(_model(), [{"module": "M", "concept": "Sets", "misconception": "empty-set-is-element", "date": "2026-12-01"}],
                                 "M", bp, [{"topic": "Functions", "purpose": "sharpen", "n": 1}, {"topic": "Sets", "purpose": "fix", "n": 2}])
    s = d["slots"]
    assert [(x["topic"], x["purpose"], x["difficulty"], x["strand"]) for x in s] == [
        ("Functions", "sharpen", 3, "rest"), ("Sets", "fix", 1, "early"), ("Sets", "fix", 2, "early")]
    assert s[1]["misconception"] == "empty-set-is-element" and [x["n"] for x in s] == [1, 2, 3]


def test_propose_costs_nothing_and_offers_every_topic(tmp_path):
    p = outline.propose(tmp_path, "M", "paper_full", model=_model(), mistakes=[], today=dt.date(2026, 12, 21))
    assert [r["topic"] for r in p["rows"]] == ["Sets", "Relations", "Functions"]
    assert [r["purpose"] for r in p["rows"]] == ["fix", "probe", "sharpen"] and p["topics"] == ["Functions", "Relations", "Sets"]
    q = outline.propose(tmp_path, "M", "paper_quick", model=_model(), mistakes=[], today=dt.date(2026, 12, 21))
    assert sum(r["n"] for r in q["rows"]) <= 5 and q["total_max"] == 5
    with pytest.raises(ValueError):
        outline.propose(tmp_path, "M", "nope", model=_model(), mistakes=[])


def test_a_reviewed_lesson_plan_skips_the_outline_call(tmp_path, monkeypatch):
    from flow import lesson_gen as G, spend
    from test_flow_practice import M, T1, make_vault
    from flow import ideas
    v = make_vault(tmp_path)
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault=None: True)
    monkeypatch.setattr(spend, "capped", lambda vault=None: False)
    ids = [i["id"] for i in ideas.topic_entry(v, M, T1)["ideas"]]
    plan = G.clean_plan([{"title": "Only the second", "kind": "worked", "ideas": [ids[1], "bogus"], "page": "P7"}, {"ideas": ["bogus"]}], set(ids), {"P1"})
    assert plan == [{"title": "Only the second", "kind": "worked", "target": "note_block", "ideas": [ids[1]], "excerpts": [], "key_points": []}]
    seen = []

    def calls(system, prompt, schema):
        seen.append(schema is G.OUTLINE_SCHEMA)
        return {"actions": [{"type": "speech", "text": "Hello there."}]}
    les = G.build(v, M, T1, calls=calls, search=lambda q, k: [], text_of=lambda p, n: "", verify=lambda items: [False] * len(items), scenes_plan=plan)
    assert seen == [False]                         # no outline call: the student's plan was used
    assert [s["title"] for s in les["scenes"]] == ["Only the second"] and les["scenes"][0]["ideas"] == [ids[1]]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_editor_list_operations(tmp_path):
    js = Path(__file__).resolve().parent / "hub" / "static" / "outline_editor.js"
    script = tmp_path / "t.cjs"
    script.write_text(f"""const {{ Core }} = require({json.dumps(str(js))});
const r = [{{topic:"a",n:1}},{{topic:"b",n:2}},{{topic:"c",n:3}}];
const out = {{
  up: Core.move(r, 2, -1).map(x=>x.topic).join(""), edge: Core.move(r, 0, -1).map(x=>x.topic).join(""),
  drop: Core.drop(r, 1).map(x=>x.topic).join(""), add: Core.add(r, {{topic:"d",n:1}}).length,
  n: [Core.setN(r, 0, 99)[0].n, Core.setN(r, 0, 0)[0].n, Core.setN(r, 0, "2.6")[0].n], total: Core.total(r),
  over: [Core.over(r, 5), Core.over(r, 6), Core.over(r, null)], same: r[0].n }};
console.log(JSON.stringify(out));""", encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(script)], capture_output=True, text=True, check=True).stdout)
    assert out == {"up": "acb", "edge": "abc", "drop": "ac", "add": 4, "n": [6, 1, 3], "total": 6,
                   "over": [True, False, False], "same": 1}   # operations never mutate the rows they're given


def _hub():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import hub
    return hub


def test_pedagogy_modes_are_grounded_and_logged():
    hub = _hub()
    for m in ("zpd", "poe", "feynman"):
        t = hub.TUTOR_MODES[m]
        assert "ask_course.py" in t and "results.py" in t and "tag sources" in t, m
    assert "--many" in hub.TUTOR_MODES["feynman"]               # every claim of their explanation checked in one call
    assert "sandbox" in hub.TUTOR_MODES["poe"] and "Never invent a result" in hub.TUTOR_MODES["poe"]
    tb = hub.TUTOR_MODES["teachback"]
    assert tb.index("Sam (classmate)") < tb.index("**Tutor feedback**") and "ONE `ask_course.py --many`" in tb


def test_reply_chips_never_reach_the_notes():
    hub = _hub()
    assert "**Reply:**" in hub.TUTOR_PROMPT and "never in a Flow Practice hint" in hub.TUTOR_PROMPT
    t = "Answer [course: a.pdf p.1].\n\n**Check later:** the edge case\n\n**Reply:** Go on | Show an example\n"
    assert hub.strip_reply(t) == "Answer [course: a.pdf p.1].\n\n**Check later:** the edge case\n"
    assert hub.strip_reply("Mid **Reply:** text\nstays") == "Mid **Reply:** text\nstays"
