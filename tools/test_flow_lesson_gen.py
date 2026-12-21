"""OpenMAIC adoption, Phase 2: the prompt loader, lesson generation grounded in lecture pages, and the one-batch
word-for-word quote check (a failed quote is dropped and its item labelled generated; a scene with no verified course
content is marked generated). No real model calls: the outline and scene replies are fakes."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ask_course  # noqa: E402
from flow import lesson_dsl as L, lesson_gen as G, lesson_prompts as P, spend  # noqa: E402
from test_flow_practice import M, T1, make_vault, setup_function  # noqa: E402,F401

PAGE = ("Two's complement represents a negative number by inverting every bit and then adding one to the result. "
        "The most significant bit therefore acts as a sign bit with negative weight.")


def test_prompt_loader_snippets_conditionals_and_values(tmp_path, monkeypatch):
    d = tmp_path / "p"
    (d / "snippets").mkdir(parents=True)
    (d / "x").mkdir()
    (d / "snippets" / "rule.md").write_text("<!-- header -->\nRULE TEXT", encoding="utf-8")
    (d / "x" / "system.md").write_text("A {{snippet:rule}} {{#if on}}yes{{/if}}{{#if off}}no{{/if}} {{n}} {{missing}}", encoding="utf-8")
    (d / "x" / "user.md").write_text("{{obj}}", encoding="utf-8")
    monkeypatch.setattr(P, "DIR", d)
    s, u = P.build("x", {"on": True, "off": "", "n": 3, "obj": {"a": 1}})
    assert s == "A RULE TEXT yes 3 {{missing}}" and '"a": 1' in u
    with pytest.raises(FileNotFoundError):
        P.fill("{{snippet:nope}}", {})


def test_the_real_prompts_fill_without_leftovers():
    for pid, v in (("outline", {"module": M, "topic": T1, "lecture": "L1", "ideas": "- a: x", "excerpts": "E", "max_scenes": 6}),
                   ("scene", {"module": M, "topic": T1, "outline": "1. a", "title": "t", "kind": "explain", "target": "the board",
                              "key_points": "k", "ideas": "- x", "blocks": "b0: x", "excerpts": "E", "pdf": False, "position": "the first scene"})):
        s, u = P.build(pid, v)
        assert "{{" not in s + u and "<!--" not in s
        if pid == "scene":
            assert "word for word" in s.lower() and "Point first, then speak" in s


def test_verify_quotes_is_word_for_word_after_normalising():
    ok = ask_course.verify_quotes([{"quote": "inverting every bit and then adding one", "text": PAGE},
                                   {"quote": "Inverting  every\nbit — and then adding ONE", "text": PAGE},
                                   {"quote": "flipping every bit and adding one", "text": PAGE},
                                   {"quote": "bit", "text": PAGE}])
    assert ok == [True, True, False, False]   # paraphrase fails; too short to count


def _fakes(calls_log):
    def calls(system, prompt, schema):
        calls_log.append(schema is G.OUTLINE_SCHEMA)
        if schema is G.OUTLINE_SCHEMA:
            ids = [ln[2:].split(":")[0] for ln in prompt.split("## The topic's ideas")[1].split("##")[0].splitlines() if ln.startswith("- ")]
            return {"scenes": [{"title": "Flip and add", "kind": "explain", "target": "note_block", "ideas": ids[:1], "excerpts": ["P1"]},
                               {"title": "An example", "kind": "worked", "target": "board", "ideas": ["not-an-idea"], "excerpts": ["P1"]}]}
        if "Title: Flip and add" in prompt:
            return {"actions": [{"type": "spotlight", "element": "b3"},
                                {"type": "speech", "text": "Invert every bit, then add one.", "source": {"quote": "inverting every bit and then adding one to the result", "excerpt": "P1"}},
                                {"type": "wb_text", "id": "t", "text": "MSB = sign", "source": {"quote": "acts as a sign bit with positive weight", "excerpt": "P1"}},
                                {"type": "speech", "text": "Like a mirror.", "source": {"quote": "whatever", "excerpt": "P9"}}]}
        return {"actions": [{"type": "wb_text", "id": "e", "text": "-3 = 1101"}, {"type": "speech", "text": "Here is my own example."}]}
    return calls


def test_a_generated_lesson_is_grounded_and_failed_quotes_are_relabelled(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault=None: True)
    monkeypatch.setattr(spend, "capped", lambda vault=None: False)
    batches, log = [], []

    def verify(items):
        batches.append(len(items))
        return ask_course.verify_quotes(items)
    les = G.build(v, M, T1, calls=_fakes(log), search=lambda q, k: [{"path": "Modules/x/lec.pdf", "page": 4, "text": PAGE}],
                  text_of=lambda p, n: PAGE, verify=verify)
    assert log == [True, False, False]          # 1 outline + 1 call per scene (the unknown idea's scene became "the rest")
    assert batches == [2]                       # every quote of the lesson, checked in ONE batch (P9 was never given)
    s1, s2 = les["scenes"]
    sp, wb, sp2 = (a for a in s1["actions"] if a["type"] in ("speech", "wb_text"))
    assert sp["source"] == {"quote": "inverting every bit and then adding one to the result", "file": "lec.pdf", "page": 4, "verified": True}
    assert "source" not in wb and wb["tag"] == "generated"      # "positive weight" isn't on the page
    assert "source" not in sp2 and sp2["tag"] == "generated"    # an excerpt that wasn't given
    assert not s1.get("generated") and s2["generated"] is True  # scene 2 has no verified course content
    assert s1["actions"][-1]["type"] == "check" and s2["actions"][-1]["type"] == "check"   # checks stay Flow's own
    assert {x for s in les["scenes"] for x in s["ideas"]} == {i["id"] for i in __import__("flow.ideas", fromlist=["x"]).topic_entry(v, M, T1)["ideas"]}
    assert L.for_topic(v, M, T1)["made_by"] == "ai"            # stored, and played by Watch it
    assert (v / ".hub" / "flow" / "lessons" / "log.jsonl").read_text().count('"dropped": 2') == 1


def test_no_lessons_for_finished_units_or_over_budget(tmp_path, monkeypatch):
    v = make_vault(tmp_path)
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault=None: True)
    with pytest.raises(G.Refused, match="finished unit"):
        G.build(v, "Mathematics A", "Sets Maths", calls=lambda *a: pytest.fail("no call"))
    monkeypatch.setattr(spend, "prefetch_ok", lambda vault=None: False)
    with pytest.raises(G.Refused, match="budget"):
        G.build(v, M, T1, calls=lambda *a: pytest.fail("no call"))
    assert G.build_async(v, M, T1)["status"] == "refused"
