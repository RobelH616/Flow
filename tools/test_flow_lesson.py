"""OpenMAIC adoption, Phase 1: the lesson DSL validator, the note walkthrough, the store (only while the note's hash
matches), and the player's state machine (static/flow/lesson_engine.js, run under node with a fake clock)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import lesson_dsl as L  # noqa: E402
from test_flow_practice import M, T1, make_vault, setup_function  # noqa: E402,F401

ENGINE = Path(__file__).resolve().parent / "hub" / "static" / "flow" / "lesson_engine.js"


def good():
    return {"module": M, "topic": T1, "scenes": [
        {"id": "a", "kind": "explain", "target": "board", "actions": [
            {"type": "wb_text", "id": "t1", "text": "Two's complement"},
            {"type": "spotlight", "element": "w:t1"},
            {"type": "speech", "text": "Flip the bits and add one.", "source": {"quote": "invert", "file": "x.pdf", "page": 3}},
            {"type": "wb_table", "rows": [["n", "bits"], ["-1", "1111"]]},
            {"type": "wb_code", "code": "x = ~x + 1;\nreturn x;", "lang": "C", "highlight": [1, 9]},
            {"type": "check", "idea": "abc"}]}]}


# ---------------------------------------------------------------- validator
def test_a_good_lesson_validates_unchanged_in_substance():
    lesson, errs = L.validate(good())
    assert errs == []
    acts = lesson["scenes"][0]["actions"]
    assert [a["type"] for a in acts] == ["wb_text", "spotlight", "speech", "wb_table", "wb_code", "check"]
    assert acts[2]["source"] == {"quote": "invert", "file": "x.pdf", "page": 3}
    assert acts[4]["lang"] == "c" and acts[4]["highlight"] == [1]   # line 9 doesn't exist


def test_bad_actions_are_dropped_with_a_reason():
    les = good()
    les["scenes"][0]["actions"] += [
        {"type": "explode"},
        {"type": "speech", "text": "<script>alert(1)</script>"},
        {"type": "wb_text", "text": "click <a onclick=x>"},
        {"type": "spotlight", "element": "w:never"},            # a board item that isn't drawn
        {"type": "spotlight", "element": "r:0.1,0.1,0.2,0.2"},  # a page region on a board scene
        {"type": "laser", "element": "nonsense"},
        {"type": "wb_chart", "labels": ["a"], "values": [1, 2]},
    ]
    lesson, errs = L.validate(les)
    assert len(lesson["scenes"][0]["actions"]) == 6
    assert len(errs) == 7 and any("unknown action" in e for e in errs) and any("markup" in e for e in errs)


def test_scene_rules():
    with pytest.raises(L.LessonError):
        L.validate({"module": M, "topic": T1, "scenes": [{"actions": [{"type": "pause", "ms": 500}]}]})
    lesson, errs = L.validate({"module": M, "topic": T1, "scenes": [
        {"id": "x", "target": "pdf_page", "actions": [{"type": "speech", "text": "hi"}]},
        {"id": "x", "target": "pdf_page", "page": {"file": "a.pdf", "page": 2},
         "actions": [{"type": "spotlight", "element": "r:0.5,0.5,0.9,0.9"}, {"type": "laser", "x": 2, "y": -1}]}]})
    assert lesson["scenes"][0]["target"] == "board" and "needs page" in errs[0]   # no page: shown on the board
    assert lesson["scenes"][1]["id"] == "xx"                                          # ids made unique
    assert lesson["scenes"][1]["actions"][0]["element"] == "r:0.500,0.500,0.500,0.500"  # region clamped to the page
    assert lesson["scenes"][1]["actions"][1] == {"type": "laser", "x": 1.0, "y": 0.0}


def test_speech_time_matches_the_reading_estimate():
    assert L.speech_ms("one two") == 2000                  # never under 2 s
    assert L.speech_ms(" ".join(["w"] * 20)) == 4800       # 240 ms a word
    assert L.speech_ms(" ".join(["w"] * 20), 2) == 2400


# ---------------------------------------------------------------- walkthrough + store
def test_walkthrough_is_the_notes_own_words_with_spotlights(tmp_path):
    v = make_vault(tmp_path)
    les = L.for_topic(v, M, T1)
    assert les["made_by"] == "note" and len(les["scenes"]) == 2
    blocks = {b["id"]: b["md"] for b in les["blocks"]}
    for sc in les["scenes"]:
        spot, say, chk = sc["actions"]
        assert spot["type"] == "spotlight" and sc["idea"] in (chk["idea"],)
        assert say["text"].split(":")[0].replace("*", "") in blocks[spot["element"]].replace("*", "")
    assert not any("## " in b and "Related" in b for b in blocks.values())


def test_a_stored_lesson_plays_only_while_the_note_is_unchanged(tmp_path, monkeypatch):
    from flow import ideas
    monkeypatch.setattr(ideas, "STAMP_TTL", 0)
    v = make_vault(tmp_path)
    entry = __import__("flow.ideas", fromlist=["x"]).topic_entry(v, M, T1)
    ai = good() | {"made_by": "ai", "note_hash": entry["hash"]}
    L.save(v, ai)
    assert L.for_topic(v, M, T1)["made_by"] == "ai"
    note = v / "Modules" / M / "Concepts" / f"{T1}.md"
    note.write_text(note.read_text() + "- **A third idea**: added later.\n")
    assert L.for_topic(v, M, T1)["made_by"] == "note"   # stale AI lesson ignored, walkthrough instead


def test_cited_slide_files_resolve_to_vault_paths(tmp_path):
    v = make_vault(tmp_path)
    src = v / "Modules" / M / "Sources" / "Slides"
    src.mkdir(parents=True)
    (src / "lec-01_n.pdf").write_bytes(b"%PDF-1.4\n")
    note = v / "Modules" / M / "Concepts" / f"{T1}.md"
    note.write_text(note.read_text().replace("that matters.", "that matters [lec-01_n.pdf p.4]."))
    les = L.for_topic(v, M, T1)
    pg = les["scenes"][0]["page"]
    assert pg == {"file": "lec-01_n.pdf", "page": 4, "path": f"Modules/{M}/Sources/Slides/lec-01_n.pdf"}
    assert "lec-01" not in les["scenes"][0]["actions"][1]["text"]   # citations aren't read aloud


# ---------------------------------------------------------------- engine (node)
NODE_TEST = r"""
import { createEngine, speechMs } from %s;
let t = 0, q = [];
const clock = { now: () => t, schedule: (fn, ms) => { const h = { at: t + ms, fn }; q.push(h); return h; }, cancel: (h) => { q = q.filter((x) => x !== h); } };
const tick = (ms) => { const end = t + ms; for (;;) { q.sort((a, b) => a.at - b.at); const h = q[0]; if (!h || h.at > end) break; q.shift(); t = h.at; h.fn(); } t = end; };
const log = [];
const lesson = { scenes: [
  { actions: [{ type: "speech", text: "a b c" }, { type: "spotlight", element: "b1" }, { type: "check", idea: "x" }, { type: "speech", text: "after check" }] },
  { actions: [{ type: "speech", text: "scene two" }, { type: "pause", ms: 1000 }] },
  { actions: [{ type: "speech", text: "held by a voice" }] } ] };
let hold = false;
const e = createEngine(lesson, {
  onAction: (a, at) => { log.push(`${at.scene}.${at.index}:${a.type}`); return hold && a.type === "speech" ? "hold" : undefined; },
  onScene: (s) => log.push(`scene ${s}`), onMode: (m, w) => log.push(`mode ${m}${w ? "/" + w : ""}`),
  onCheck: (a) => log.push(`check ${a.idea}`), onEnd: () => log.push("end") }, clock);
const out = {};
e.play(); tick(1000); out.p1 = e.progress();
e.pause(); tick(50000); out.pausedAt = [e.mode, e.index, e.progress()];
e.resume(); tick(999); out.stillFirst = e.index; tick(1); out.second = e.index;
tick(700); out.afterCheck = [e.mode, e.why, e.index];
tick(10000); out.waited = e.index;
e.resume(); tick(2000); out.scene2 = [e.scene, e.index];
e.interrupt("ask"); out.int = [e.mode, e.why]; tick(9999); e.resume(); tick(1000); out.afterInt = [e.scene, e.index, e.mode];
e.seek(0, { autoplay: false }); out.seek = [e.scene, e.index, e.mode];
e.next(); out.next = [e.scene, e.mode];
hold = true; e.seek(2, { autoplay: true }); tick(60000); out.held = [e.mode, e.index]; e.release(); out.released = [e.mode, e.why];
hold = false; e.seek(1, { autoplay: true, only: true }); e.setSpeed(2); tick(1000); out.fast = e.index; tick(500); out.onlyEnd = [e.mode, e.why];
out.ms = [speechMs("x"), speechMs(Array(20).fill("w").join(" "), 2)];
out.log = log;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node isn't installed")
def test_engine_state_machine_pause_interrupt_seek_and_hold(tmp_path):
    eng = tmp_path / "lesson_engine.mjs"   # node reads a bare .js as CommonJS
    shutil.copyfile(ENGINE, eng)
    js = tmp_path / "t.mjs"
    js.write_text(NODE_TEST % json.dumps("./lesson_engine.mjs"), encoding="utf-8")
    r = subprocess.run(["node", str(js)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert 0.49 < o["p1"] < 0.51                                   # 1 s into a 2 s speech
    assert o["pausedAt"] == ["paused", 0, 0.5]                     # paused: the clock stopped
    assert o["stillFirst"] == 0 and o["second"] == 1               # resume finishes the same speech, then moves on
    assert o["afterCheck"] == ["interrupted", "check", 3]          # the check hands over and waits
    assert o["waited"] == 3                                        # ... however long the check takes
    assert o["scene2"] == [1, 0]                                   # resume: the last speech, then scene 2
    assert o["int"] == ["interrupted", "ask"] and o["afterInt"] == [1, 0, "playing"]
    assert o["seek"] == [0, 0, "paused"] and o["next"] == [1, "paused"]
    assert o["held"] == ["playing", 0]                             # a voice holds the speech past its reading time
    assert o["released"] == ["idle", "ended"]                      # released at the last action: the end
    assert o["fast"] == 1 and o["onlyEnd"] == ["idle", "ended"]    # 2x speed; one scene only stops after it
    assert o["ms"] == [2000, 2400]
    assert "check x" in o["log"] and o["log"].count("end") == 2


def test_a_lessons_check_is_a_short_ordinary_practice_block(tmp_path):
    from flow import practice
    v = make_vault(tmp_path)
    c = practice.start_check(v, M, T1, n=3)
    st = practice.load(v)
    assert c["kind"] != "practice-empty" and st["block"]["scope"] == "lesson" and st["block"]["n"] == 3
    assert set(st["block"]["topics"]) == {T1} and "kind" not in st["block"]   # recorded as plain Practice, no loop rules
    assert practice.summary_of(st["block"])["scope"] == "lesson"              # the done screen offers Back to the lesson
