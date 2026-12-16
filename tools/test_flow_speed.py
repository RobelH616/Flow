"""Enter is instant: the lecture plan is built once (not per card), the day plan never blocks a card, timings are logged."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import planner, timing, triage

V = Path(__file__).resolve().parent.parent
M = "Mathematics A"
pytestmark = pytest.mark.skipif(not (V / "Modules" / M).exists(), reason="needs the vault")


def test_an_answer_does_not_rebuild_the_lecture_plan_but_the_topics_drawer_does(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(triage, "_entries", lambda v, m: calls.append(m) or [{"topic": "x", "ideas": [], "deferred_ideas": []}])
    monkeypatch.setattr(triage, "_plan_file", lambda v, m: tmp_path / f"{m}.json")
    state = {"ideas": {"a": {"state": "new"}}, "topics": {}}
    monkeypatch.setattr(triage, "_study", lambda v: state)
    triage._memo.clear()
    triage.entries(V, M)
    state["ideas"]["a"] = {"state": "taught"}                  # an answer: idea states change
    triage.entries(V, M)
    assert calls == [M]                                        # read, not rebuilt
    triage._memo.clear()
    triage.entries(V, M)                                       # a restart: read from disk
    assert calls == [M]
    state["topics"] = {f"{M}|x": {"undefer": ["b"]}}           # the Topics drawer brought an idea back: rebuilt
    triage.entries(V, M)
    assert calls == [M, M]
    triage._memo.clear()


def test_the_day_plan_never_blocks_a_card_in_the_hub(monkeypatch):
    slow = []
    def fake(vault, t):
        slow.append(1)
        time.sleep(0.5)
        return {"n": len(slow)}
    monkeypatch.setattr(planner, "_today", fake)
    monkeypatch.setattr(planner, "STALE_S", 600)
    planner._last.clear()
    planner._memo.clear()
    t0 = planner.now()
    first = planner.today(V, t0)                              # nothing yet: built once
    monkeypatch.setattr(planner, "_files_stamp", lambda v: ("changed",))
    t = time.perf_counter()
    again = planner.today(V, t0)                              # state changed: the last plan at once, rebuilt behind
    assert time.perf_counter() - t < 0.1 and again == first
    for _ in range(40):
        if planner._last[str(V)][1] != first:
            break
        time.sleep(0.05)
    assert planner._last[str(V)][1] == {"n": 2}
    planner._last.clear()
    planner._memo.clear()


def test_timings_are_logged_per_step(tmp_path):
    import types
    mod = types.ModuleType("flow.fake")
    mod.step = lambda: time.sleep(0.01)
    timing.wrap(mod, "step", "fake.step")
    timing.begin()
    mod.step()
    timing.end(tmp_path, "/api/flow/study/next")
    row = json.loads((tmp_path / ".hub" / "flow" / "timing.log").read_text(encoding="utf-8").splitlines()[-1])
    assert row["endpoint"] == "/api/flow/study/next" and row["steps"]["fake.step"] >= 9 and row["ms"] >= 9
