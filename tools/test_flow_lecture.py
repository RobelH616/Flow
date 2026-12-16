"""Lecture mode: one spoon-feed (~20 min) and one quiz per lecture; duplicate notes and ideas merged."""
import datetime as dt
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from flow import ideas, lecture, study, triage

V = Path(__file__).resolve().parent.parent
M = "Mathematics A"
L10, L11 = "10-relations Relations", "11-induction Induction"
pytestmark = pytest.mark.skipif(not (V / "Modules" / M).exists(), reason="needs the vault")


def _ents(lec):
    return [e for e in triage.entries(V, M) if e["lecture"] == lec]


def test_lecture_10_duplicate_notes_collapse():
    raw = [e for e in ideas.module_ideas(V, M) if e["lecture"] == L10]
    ents = _ents(L10)
    assert len(raw) == 8
    leads = [e for e in ents if not e.get("cluster")]
    assert len(leads) == 5                       # 8 notes -> 5 (three pairs merged)
    names = {e["topic"]: e.get("merged_n") for e in leads}
    assert names["Equivalence Relations and Equivalence Classes"] == 2
    assert sum(len(e["ideas"]) + len(e["deferred_ideas"]) for e in ents) < sum(len(e["ideas"]) for e in raw)


def test_merge_keeps_one_of_each_duplicate_and_prefers_progress():
    base = [{"topic": "Reflexive relations", "lecture": "L", "hash": "1", "ideas": [{"id": "a1", "label": "A relation is reflexive when every element relates to itself", "topic": "Reflexive relations"}]},
            {"topic": "Reflexive relations notes", "lecture": "L", "hash": "2", "ideas": [{"id": "b1", "label": "A relation is reflexive when each element relates to itself", "topic": "Reflexive relations notes"},
                                                                          {"id": "b2", "label": "Something else entirely about orders", "topic": "Reflexive relations notes"}]}]
    both = lecture.merge(V, M, base, {})
    assert sum(len(e["ideas"]) for e in both) == 2
    kept = lecture.merge(V, M, base, {"b1": {"state": "taught", "taught": "2026-12-14"}})
    assert [i["id"] for e in kept for i in e["ideas"] if i["id"] in ("a1", "b1")] == ["b1"]


def test_spoon_feed_fits_about_20_minutes_and_the_quiz_asks_each_idea_once():
    ents = _ents(L11)
    cfg = lecture.cfg(V)
    kept = [i for e in ents for i in e["ideas"]]
    skim = sum(len(e.get("skim_ids") or []) for e in ents)
    assert 0 < len(kept) <= cfg["quiz_max"]
    assert (len(kept) * 80 + skim * 12) / 60 <= cfg["spoon_min"] + 1
    ids = lecture.quiz_ids(ents, {}, random.Random(1), cfg["quiz_max"])
    assert sorted(i for _, i in ids) == sorted(i["id"] for i in kept) and len({i for _, i in ids}) == len(ids)


def test_a_started_lecture_keeps_its_plan_and_learned_ideas_are_still_quizzed():
    ents = _ents(L10)
    sti = {i["id"]: {"state": "learned", "taught": "x", "checked": True} for e in ents for i in e["ideas"]}
    ids = lecture.quiz_ids(ents, sti, random.Random(2), 12)
    assert len(ids) <= 12 and all(i in sti for _, i in ids)


def test_the_lecture_quiz_runs_once_after_the_whole_lecture_is_taught(monkeypatch):
    ents = _ents(L11)
    t = dt.datetime(2026, 12, 15, 10, 0)
    st = {"ideas": {}, "topics": {}, "session": {}, "modules": {}}
    for e in ents:
        for i in e["ideas"]:
            st["ideas"][i["id"]] = {"module": M, "topic": e["topic"], "state": "taught", "taught": "2026-12-15", "ok": 0, "seen": []}
    s = {"last_topic": ents[-1]["topic"], "requeue": []}
    asked, last = [], None
    for _ in range(40):
        c = study._lecturequiz(V, st, s, t, M, "auto", [])
        if not c or c.get("kind") == "endquiz-done":
            last = c
            break
        assert c["role"] == "lquiz"
        asked.append(c["iid"])
    kept = {i["id"] for e in ents for i in e["ideas"]}
    assert len(asked) == len(set(asked)) and set(asked) <= kept
    assert last is None or (last["lecture"] and "review" in last)
    assert st["lectures"][f"{M}|{L11}"]["quiz_done"] or not asked
    assert study._lecturequiz(V, st, s, t, M, "auto", []) is None   # once per lecture


def test_topics_drawer_groups_by_lecture_with_merged_names():
    v = study.topics_view(V, M)
    lecs = {L["lecture"]: L for L in v["modules"][0]["lectures"]}
    names = [t["display"] for t in lecs[L10]["topics"]]
    assert "Equivalence Relations and Equivalence Classes (2 notes merged)" in names
    assert lecs[L10]["unit"]["merged"] == 3
    assert "spoon_min" in lecs[L11]["unit"]
