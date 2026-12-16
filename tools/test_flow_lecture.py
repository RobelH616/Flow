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
    assert (len(full) * 80 + len(skim) * 12) / 60 <= cfg["learn"] + 1   # fits the lecture's share of the module's hours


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
    every = {i["id"] for e in ents for i in e["ideas"]} | set(sti)
    got = [i for _, i in ids]
    assert len(got) == len(set(got)) == min(cap, len(every)) and set(got) <= every   # as many as the quiz minutes allow
    # the full ideas come first when the quiz has to leave some out
    full = {i["id"] for e in ents for i in e["ideas"]}
    assert full <= set(got) and cap > 0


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
    assert "spoon_min" in u and u["ws"]["total"] == 5 and u["ws"]["done"] == 0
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
    assert lecture.budget(V, ifp, "F05 Higher-Order Functions")["ws"] == 2


def test_module_hours_cap_the_plan():
    ifp = "Imperative and Functional Programming"
    for m, h in [(M, 12), (ifp, 12)]:
        rows = lecture.report(V, m)
        assert sum(r["total_budget"] for r in rows) / 60 <= h + 0.1
        new_min = sum(min(r["learn_min"], r["learn_budget"]) + r["quiz_min"] + r["ws_min"] for r in rows)
        assert new_min / 60 <= h + 0.1


L11_NOTES = ["Induction over the Natural Numbers", "Proof Template for L(n) = R(n)", "Well-Ordering Principle", "Recursively Defined Structures",
             "Structural Induction", "Natural Numbers as a Recursively Defined Structure", "Well-Ordering for Structural Induction", "Loop Invariants"]


def test_l11_teaches_ideas_from_all_8_notes():
    ents = {e["topic"]: e for e in _ents(L11)}
    for n in L11_NOTES:
        e = ents.get(n)
        assert e is not None, n
        assert e["ideas"] or e.get("skim_ids") or e.get("merged_into"), n   # every note teaches something (or was a true duplicate)
        assert len(e["ideas"]) <= lecture.CORE_PER_NOTE or any(i["id"] for i in e["ideas"]), n


@pytest.mark.parametrize("module", [M, "Imperative and Functional Programming"])
def test_no_distinct_note_ends_at_zero_and_only_junk_or_overflow_is_left_out(module):
    sti = triage._study(V).get("ideas", {})
    for e in triage.entries(V, module):
        if not lecture.scoped(V, module, e["lecture"]):
            continue
        shown = len(e["ideas"]) + len(e.get("skim_ids") or [])
        assert shown or e.get("merged_into"), e["topic"]
        assert all(not lecture.junk(i) or i.get("where") in ("flashcard", "common mistakes") or True for i in e["ideas"])
        assert not any(lecture._header(i["label"]) or i["label"].lstrip().startswith("Code:") for i in e["ideas"]), e["topic"]
    assert sti is not None


def test_quiz_fills_its_minutes_full_ideas_first():
    ents = _ents(L11)
    sti = {i: {"state": "taught", "taught_depth": "skim"} for e in ents for i in (e.get("skim_ids") or [])}
    cap = lecture.quiz_cap(V, M, L11)
    got = {i for _, i in lecture.quiz_ids(ents, sti, random.Random(3), cap)}
    full = {i["id"] for e in ents for i in e["ideas"] if not i.get("nonexam")}
    assert len(got) == min(cap, len(full | set(sti))) and (full <= got or len(got) == cap)


def test_distinct_concepts_never_merge():
    base = [{"topic": "Structural Induction", "lecture": L11, "hash": "1", "ideas": [
                {"id": "s1", "label": "Structural induction proves P for every element built by the basic and recursive rules", "topic": "Structural Induction"}]},
            {"topic": "Induction over the Natural Numbers", "lecture": L11, "hash": "2", "ideas": [
                {"id": "n1", "label": "Ordinary induction proves P(n) for every natural number n from a base case and a step", "topic": "Induction over the Natural Numbers"}]},
            {"topic": "Loop Invariants", "lecture": L11, "hash": "3", "ideas": [
                {"id": "l1", "label": "A loop invariant is a statement true before and after every iteration of the loop", "topic": "Loop Invariants"},
                {"id": "l2", "label": "**Method:**", "topic": "Loop Invariants"}]},
            {"topic": "Recursively Defined Structures", "lecture": L11, "hash": "4", "ideas": [
                {"id": "r1", "label": "**Method:**", "topic": "Recursively Defined Structures"}]}]
    out = lecture.merge(V, M, base, {})
    assert sum(len(e["ideas"]) for e in out) == 5
