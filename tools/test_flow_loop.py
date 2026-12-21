"""The lecture loop (flow/loop.py): relearn scheduler, close-out to criterion, prime as zero-weight placement,
attended, weekly quiz record, confusable pairs, and relearns kept out of FSRS until handed over."""
import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mistakes  # noqa: E402
import results  # noqa: E402
from flow import cards, loop, practice, review  # noqa: E402
from learner import bank, events  # noqa: E402
from test_flow_practice import M, T1, T2, make_vault, setup_function  # noqa: E402,F401

D = dt.date(2027, 1, 4)


def test_relearn_days_2_3_then_7_then_14_21_then_fsrs():
    st = {"relearn": {}}
    loop.add_relearn(st, {"id": "i1", "topic": "T"}, "M", D)
    loop.add_relearn(st, {"id": "i1", "topic": "T"}, "M", D + dt.timedelta(days=1))   # never restarts
    assert st["relearn"]["i1"]["cleared"] == D.isoformat()
    assert loop.relearn_due(st, D + dt.timedelta(days=1)) == []
    assert loop.relearn_due(st, D + dt.timedelta(days=2))[0]["step"] == 1
    assert loop.relearn_result(st, "i1", False, D + dt.timedelta(days=2)) == "again"     # a miss: back tomorrow
    assert loop.relearn_due(st, D + dt.timedelta(days=2)) == []
    assert loop.relearn_due(st, D + dt.timedelta(days=3))[0]["step"] == 1
    assert loop.relearn_result(st, "i1", True, D + dt.timedelta(days=3)) == "next"
    assert loop.relearn_due(st, D + dt.timedelta(days=6)) == []
    late = loop.relearn_due(st, D + dt.timedelta(days=9))
    assert late[0]["step"] == 2 and late[0]["late"]                                     # overdue still comes
    assert loop.relearn_result(st, "i1", True, D + dt.timedelta(days=9)) == "next"
    assert loop.relearn_due(st, D + dt.timedelta(days=13)) == []
    assert loop.relearn_result(st, "i1", True, D + dt.timedelta(days=15)) == "handed"
    assert loop.in_relearn(st) == set() and loop.relearn_due(st, D + dt.timedelta(days=30)) == []


def test_criterion_three_for_rules_and_definitions_two_otherwise():
    assert loop.criterion({"label": "Definition: a set is a collection", "where": "sentence"}) == 3
    assert loop.criterion({"label": "De Morgan's law swaps AND and OR", "where": "sentence"}) == 3
    assert loop.criterion({"label": "Sets are often drawn as circles", "where": "sentence"}) == 2


def _loop_vault(tmp_path, monkeypatch):
    v = make_vault(tmp_path, n_items=8)
    items = json.loads((v / "Papers" / M / ".bank" / "Question bank.json").read_text())
    ideas_ = [{"id": "ia", "topic": T1, "label": "Definition: two's complement", "need": 3},
              {"id": "ib", "topic": T1, "label": "Sign bit", "need": 2}]
    monkeypatch.setattr(loop, "lecture_ideas", lambda vault, module, lec: ideas_)

    def fresh(vault, module, topic, avoid_stem="", idea_id="", skip=None):
        pool = [i for i in items if topic in i["concepts"] and bank.plain(i["stem"]) != bank.plain(avoid_stem or "-")]
        return cards.mcq_card(random.choice(pool), {"id": idea_id, "topic": topic}) if pool else None
    monkeypatch.setattr(review, "_fresh_check", fresh)
    monkeypatch.setattr(practice, "_typed_checks", lambda vault, module, topic: [])
    monkeypatch.setenv("FLOW_NOW", "2027-01-04T10:00")
    return v, {i["id"]: i["answer"] for i in items}


def _play(v, card, key, right=lambda c: True, conf="sure"):
    n = 0
    while card.get("kind") == "practice-q":
        p = practice.PENDING[card["card_id"]]
        ans = key[p["qid"]] if right(p) else ("A" if key[p["qid"]] != "A" else "B")
        out = practice.answer(v, card["card_id"], ans, 10, conf)
        card = out["next"]
        n += 1
        assert n < 40
    return card, n


def test_closeout_asks_each_idea_to_its_criterion_with_different_questions_then_relearns(tmp_path, monkeypatch):
    v, key = _loop_vault(tmp_path, monkeypatch)
    card = loop.start(v, "closeout", M, "L02 Numbers")
    assert card["practice"]["loop"] == "closeout" and card["notes_first"] is True   # nothing known yet: note first
    stems = {}
    seen_q = []

    def right(p):
        seen_q.append((p["ref"]["idea"], p["public"]["stem"]))
        return True
    done, n = _play(v, card, key, right)
    assert done["kind"] == "practice-done" and n == 5             # 3 for the definition + 2 for the other idea
    for iid in ("ia", "ib"):
        qs = [s for i, s in seen_q if i == iid]
        assert all(a != b for a, b in zip(qs, qs[1:]))           # never the same question twice running
    st = loop.load(v)
    assert set(st["relearn"]) == {"ia", "ib"} and st["closeout"][f"{M}|L02 Numbers"]["done"] is True
    assert {r["source"] for r in results.load(v)} == {"flow-closeout"}
    assert events.kind_of("flow-closeout") == "drill"


def test_closeout_miss_adds_another_question_and_a_mistake(tmp_path, monkeypatch):
    v, key = _loop_vault(tmp_path, monkeypatch)
    card = loop.start(v, "closeout", M, "L02 Numbers")
    first = {"done": False}

    def right(p):
        if not first["done"]:
            first["done"] = True
            return False
        return True
    done, n = _play(v, card, key, right, conf="unsure")
    assert n == 6 and len(mistakes.load(v)) == 1


def test_prime_is_placement_with_no_weight_and_no_mistakes(tmp_path, monkeypatch):
    v, key = _loop_vault(tmp_path, monkeypatch)
    card = loop.start(v, "prime", M, "L02 Numbers")
    assert card["practice"]["loop"] == "prime"
    _play(v, card, key, right=lambda p: False)
    rows = results.load(v)
    assert rows and all(r["source"] == "flow-prime" and r.get("check") == "placement" for r in rows)
    assert mistakes.load(v) == [] and events.kind_of("flow-prime") == "scaffold"
    assert loop.prime_next(v, M)["lecture"] != "L02 Numbers"   # primed once


def test_relearn_block_hands_over_after_the_last_step(tmp_path, monkeypatch):
    v, key = _loop_vault(tmp_path, monkeypatch)
    st = loop.load(v)
    loop.add_relearn(st, {"id": "ia", "topic": T1}, M, D - dt.timedelta(days=20))
    for s in st["relearn"]["ia"]["steps"][:2]:
        s["done"] = "2027-01-01"
    loop.save(v, st)
    card = loop.start(v, "relearn", M)
    _play(v, card, key)
    st = loop.load(v)
    assert st["relearn"]["ia"]["handed"] is True
    assert json.loads((v / "Progress" / "flow" / "idea_state.json").read_text())["ideas"]["ia"]["reps"] == 1


def test_attended_is_separate_from_studied(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOW_NOW", "2027-01-04T10:00")
    v = make_vault(tmp_path)
    note = v / "Modules" / M / "Lectures" / "L02 Numbers.md"
    assert loop.set_attended(v, note) == "2027-01-04"
    txt = note.read_text()
    assert "attended: 2027-01-04" in txt and "studied:" not in txt
    assert loop.closeouts_due(v, M)[0]["lecture"] == "L02 Numbers"
    loop.set_attended(v, note, False)
    assert "attended:" not in note.read_text()


def test_quiz_mixes_weeks_and_is_recorded_for_the_week(tmp_path, monkeypatch):
    v, key = _loop_vault(tmp_path, monkeypatch)
    card = loop.start(v, "quiz", M)
    assert card["practice"]["mode"] == "timed" and card["practice"]["loop"] == "quiz"
    topics = set()
    while card.get("kind") == "practice-q":
        topics.add(card["topic"])
        card = practice.answer(v, card["card_id"], key[practice.PENDING[card["card_id"]]["qid"]], 10, "sure")["next"]
    assert topics == {T1, T2}                     # this week (T2, week 3) and earlier (T1, week 2)
    assert loop.quiz_done_this_week(loop.load(v), M)


def test_confusable_pairs_sit_together():
    q = [{"topic": "foldr"}, {"topic": "Sets"}, {"topic": "Maps"}, {"topic": "foldl"}]
    out = loop.pair_confusables(q, {"foldr": {"foldl"}, "foldl": {"foldr"}})
    assert [x["topic"] for x in out] == ["foldr", "foldl", "Sets", "Maps"]
