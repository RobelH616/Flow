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


def test_lectures_1_to_10_are_untouched():
    raw = [e for e in ideas.module_ideas(V, M) if e["lecture"] == L10]
    ents = _ents(L10)
    assert not lecture.scoped(V, M, L10) and len(ents) == len(raw)
    assert all(not e.get("cluster") and not e.get("skim_ids") for e in ents)


def test_lecture_11_is_one_unit_and_every_idea_is_taught_or_skimmed():
    raw = [e for e in ideas.module_ideas(V, M) if e["lecture"] == L11]
    ents = _ents(L11)
    assert lecture.scoped(V, M, L11)
    full = {i["id"] for e in ents for i in e["ideas"]}
    skim = {i for e in ents for i in (e.get("skim_ids") or [])}
    assert full and not (full & skim)
    deferred = {i["id"] for e in ents for i in e["deferred_ideas"]}
    assert skim <= deferred
    total = sum(len(e["ideas"]) + len(e["deferred_ideas"]) for e in ents)
    assert total <= sum(len(e["ideas"]) for e in raw)          # merging never adds
    cfg = lecture.budget(V, M, L11)
    real = {i["id"] for e in ents for i in e["ideas"] + e.get("deferred_ideas", []) if not lecture.junk(i)}
    assert real <= full | skim                        # nothing dropped: every real idea is a full card or a skim
    real = {i["id"] for e in ents for i in e["ideas"] + e["deferred_ideas"] if not lecture.junk(i)}
    assert real <= full | skim   # every real idea is shown


def test_merge_keeps_one_of_each_duplicate_and_prefers_progress():
    base = [{"topic": "Reflexive relations", "lecture": L11, "hash": "1", "ideas": [{"id": "a1", "label": "A relation is reflexive when every element relates to itself", "topic": "Reflexive relations"}]},
            {"topic": "Reflexive relations notes", "lecture": L11, "hash": "2", "ideas": [{"id": "b1", "label": "A relation is reflexive when each element relates to itself", "topic": "Reflexive relations notes"},
                                                                          {"id": "b2", "label": "Something else entirely about orders", "topic": "Reflexive relations notes"}]}]
    both = lecture.merge(V, M, base, {})
    assert sum(len(e["ideas"]) for e in both) == 2
    kept = lecture.merge(V, M, base, {"b1": {"state": "taught", "taught": "2026-12-14"}})
    assert [i["id"] for e in kept for i in e["ideas"] if i["id"] in ("a1", "b1")] == ["b1"]


def test_quiz_covers_each_idea_once_up_to_its_minutes():
    ents = _ents(L11)
    sti = {i: {"state": "taught", "taught_depth": "skim"} for e in ents for i in (e.get("skim_ids") or [])}
    cap = lecture.quiz_cap(V, M, L11)
    ids = lecture.quiz_ids(ents, sti, random.Random(1), cap)
    full = {i["id"] for e in ents for i in e["ideas"]}
    got = [i for _, i in ids]
    assert cap == 15 and len(got) == len(set(got)) == min(cap, len(full)) and set(got) <= full   # full ideas only, once each


def test_a_started_lecture_keeps_its_plan_and_learned_ideas_are_still_quizzed():
    ents = _ents(L11)
    sti = {i["id"]: {"state": "learned", "taught": "x", "checked": True} for e in ents for i in e["ideas"]}
    ids = lecture.quiz_ids(ents, sti, random.Random(2), 12)
    assert ids and all(i in sti for _, i in ids)


def test_the_lecture_quiz_runs_once_after_the_whole_lecture_is_taught(monkeypatch):
    ents = _ents(L11)
    t = dt.datetime(2026, 12, 15, 10, 0)
    st = {"ideas": {}, "topics": {}, "session": {}, "modules": {}}
    for e in ents:
        for i in e["ideas"]:
            st["ideas"][i["id"]] = {"module": M, "topic": e["topic"], "state": "taught", "taught": "2026-12-15", "ok": 0, "seen": []}
    for e in ents:
        for i in e.get("skim_ids") or []:
            st["ideas"][i] = {"module": M, "topic": e["topic"], "state": "taught", "taught": "2026-12-15", "taught_depth": "skim", "ok": 0, "seen": []}
    s = {"last_topic": ents[-1]["topic"], "requeue": []}
    asked, last = [], None
    for _ in range(120):
        c = study._lecturequiz(V, st, s, t, M, "auto", [])
        if not c or c.get("kind") == "endquiz-done":
            last = c
            break
        assert c["role"] == "lquiz"
        asked.append(c["iid"])
    kept = {i["id"] for e in ents for i in e["ideas"]} | {i for e in ents for i in (e.get("skim_ids") or [])}
    assert len(asked) == len(set(asked)) and set(asked) <= kept
    assert last is None or (last["lecture"] and "review" in last)
    assert asked, "the quiz asked nothing"
    assert st["lectures"][f"{M}|{L11}"].get("quiz_done")
    assert study._lecturequiz(V, st, s, t, M, "auto", []) is None   # once per lecture


def test_topics_drawer_groups_by_lecture_with_worksheet_progress():
    v = study.topics_view(V, M)
    lecs = {L["lecture"]: L for L in v["modules"][0]["lectures"]}
    u = lecs[L11]["unit"]
    assert "spoon_min" in u and u["ws"]["total"] == 3 and u["ws"]["done"] == 0
    assert "unit" not in lecs[L10] or not lecs[L10].get("unit")


def test_w11_picks_appear_with_images_and_solutions_are_held_back():
    from flow import wsblock
    sh = [s for s in study._ws_sheets(V, M) if s.get("lecture") == L11 and s.get("picks")][0]
    its = wsblock.items(V, M, sh)
    assert [i["n"] for i in its] == [1, 3, 5, 6, 7] or [str(i["n"]) for i in its] == ["1", "3", "5", "6", "7"]
    assert all(i["qspec"] is not None for i in its)
    # the card payload never carries the solution; the images route refuses it before Show answer
    card = study._worksheet(V, {"ideas": {}, "topics": {}, "session": {"ws": sh["id"]}, "worksheets": {}},
                            {"ws": sh["id"]}, dt.datetime(2026, 12, 15, 10, 0), M, sh)
    blob = str(card)
    assert it_sol_free(blob, its)
    assert study.worksheet_image(V, card["card_id"], "s", 0) is None


def it_sol_free(blob, its):
    return not any(i["solution"] and i["solution"][:40] in blob for i in its if i["solution"])


def test_ifp_lecture_ids_and_pairs():
    ifp = "Imperative and Functional Programming"
    base = [{"topic": "x", "lecture": "C08 Searching", "ideas": []}, {"topic": "y", "lecture": "C09 Searching 2", "ideas": []}]
    out = lecture.remap(V, ifp, base)
    assert {e["lecture"] for e in out} == {"C08 Searching"}
    assert lecture.lecture_code(ifp, "F05 Higher-Order") == "F05"
    assert lecture.budget(V, ifp, "C03 Decisions & Recursion in C")["ws"] == 0
    assert lecture.budget(V, ifp, "F05 Higher-Order Functions")["ws"] == 3
    assert lecture.budget(V, ifp, "C11 Pointers in C")["ws"] == 3


def test_modules_fit_their_hours_with_every_idea_shown():
    P = lecture.PACE
    hours = {}
    for m in (M, "Imperative and Functional Programming"):
        es = triage.entries(V, m)
        for lec in dict.fromkeys(e["lecture"] for e in es):
            if not lecture.scoped(V, m, lec):
                continue
            le = lecture.lecture_entries(es, lec)
            f = sum(len(e["ideas"]) for e in le)
            sk = sum((len(e.get("skim_ids") or []) + 1) // 2 for e in le)
            assert f + sum(len(e.get("skim_ids") or []) for e in le) == sum(len(e["ideas"]) + len(e.get("deferred_ideas", [])) for e in le)
            k = "Maths" if m == M else lecture._strand(m, lec)
            hours[k] = hours.get(k, 0) + (f * P["full"] + sk * P["skim"] + min(f, lecture.quiz_cap(V, m, lec)) * P["quiz"]) / 3600 \
                + (lecture.budget(V, m, lec)["ws"] or 0) * lecture.WS_MIN[m] / 60
    assert hours["Maths"] <= 7.5 and hours["F"] <= 16 and hours["C"] <= 11, hours


def test_l11_keeps_every_idea_in_note_order_t1_to_t4_full():
    es = lecture.lecture_entries(triage.entries(V, M), L11)
    raw = [e for e in __import__("flow.ideas", fromlist=["x"]).module_ideas(V, M) if e["lecture"] == L11]
    shown = {i["id"] for e in es for i in e["ideas"]} | {x for e in es for x in (e.get("skim_ids") or [])}
    gone = [i for e in raw for i in e["ideas"] if i["id"] not in shown]
    assert len(es) == 8 and len(gone) <= 1 and all(lecture.junk(i) for i in gone)   # only a duplicate mistake line merges
    rds = next(e for e in es if e["topic"] == "Recursively Defined Structures")
    labels = [i["label"] for i in rds["ideas"]]
    for t in ("T1:", "T2:", "T3:", "T4:"):
        assert any(l.startswith(t) for l in labels), t
    lines = [int(i["line"]) for i in rds["ideas"]]
    assert lines == sorted(lines)
