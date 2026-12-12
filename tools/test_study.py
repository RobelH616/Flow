"""Study mode: the planner (flow/planner.py) and the next-card engine (flow/study.py)."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mistakes  # noqa: E402
import results  # noqa: E402
import test_flow as tf  # noqa: E402
from flow import ideas, planner, session, study  # noqa: E402

M = tf.M
A, B = "Character Classes and Anchors", "Capture Groups"


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def vault(tmp_path, exam_at="2026-12-17T09:00", stop_new="2026-12-15T21:00", hours=8, extra_mod=None, study_s=None):
    v = tf.make_vault(tmp_path)
    mod = {"exam": exam_at[:10], "exam_at": exam_at, "stop_new": stop_new} | (extra_mod or {})
    s = {"modules": {M: mod, "Mathematics A": {"enabled": False}, "Imperative and Functional Programming": {"enabled": False}},
         "hours": hours, "study": {"bedtime": "23:30"} | (study_s or {})}
    (v / "Progress").mkdir(exist_ok=True)
    (v / "Progress" / "cram.json").write_text(json.dumps(s), encoding="utf-8")
    return v


def setup_function(_):
    tf.setup_function(None)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 14, 0))
    planner._memo.clear()
    study.RNG.seed(3)


def teardown_function(_):
    planner.CLOCK = None


def walk(v, card, answer=tf.right_answer, limit=40, stop=lambda c: False):
    seen = []
    for _ in range(limit):
        seen.append(card["kind"] + (f":{card['role']}" if card.get("role") else ""))
        if stop(card):
            return seen, card
        k = card["kind"]
        if k in ("topic-start", "explain"):
            card = study.advance(v, card.get("card_id", ""), 20)
        elif k == "check":
            card = session.answer(v, M, card["card_id"], answer(card), seconds=8)["next"]
        else:
            return seen, card
    return seen, card


# ---------------------------------------------------------------- planner
def test_frontier_blocks_capture_groups_until_character_classes_is_learned(tmp_path):
    v = vault(tmp_path)
    r = planner.rank_ideas(v, M)
    assert r and all(x["topic"] == A for x in r)
    st = study.load(v)
    for i in ideas.topic_entry(v, M, A)["ideas"]:
        st["ideas"][i["id"]] = study._idea_rec(M, A, state="learned")
    study.save(v, st)
    assert {x["topic"] for x in planner.rank_ideas(v, M)} == {B}


def test_depth_full_early_recognition_late(tmp_path):
    v = vault(tmp_path)
    assert planner.depth(v, M, dt.date(2026, 12, 11)) == "full"
    assert planner.depth(v, M, dt.date(2026, 12, 15)) == "recognition"


def test_strands_stay_16_9_and_lecturer_questions_blend_in(tmp_path):
    v = vault(tmp_path)
    (v / "Modules" / M / "Exam blueprint.md").write_text(
        "---\nstrands:\n  - {name: H, lectures: '^F', questions: 16}\n  - {name: C, lectures: '^C', questions: 9}\n---\n",
        encoding="utf-8")
    entries = [{"topic": "x", "lecture": "F1"}, {"topic": "y", "lecture": "F2"}, {"topic": "z", "lecture": "C1"}]
    q = planner.q_exp(v, M, entries, [])
    assert round(q["x"] + q["y"], 6) == 16 and round(q["z"], 6) == 9
    q = planner.q_exp(v, M, entries, [{"origin": "lecturer", "concepts": ["x"]}])
    assert round(q["x"] + q["y"], 6) == 16 and q["x"] > q["y"] and round(q["x"], 6) == round(0.7 * 8 + 0.3 * 16, 6)


def test_sequence_strict_opens_c_only_after_haskell_and_warns(tmp_path):
    v = vault(tmp_path, extra_mod={"sequence": ["^W03", "^W99"]})
    mp = planner.module_plan(v, M, planner.now())
    assert all(r["eligible"] == (r["topic"] == A) for r in mp["rows"])
    p = planner.today(v)
    assert "budget" in p and p["modules"][M]["depth"] == "full"
    assert any("Confirm" in w for w in p["warnings"]) is False   # exam_at given in cram.json = confirmed


def test_gain_prefers_unknown_ideas_and_unlocks(tmp_path):
    v = vault(tmp_path)
    mp = planner.module_plan(v, M, planner.now())
    a = [r for r in mp["rows"] if r["topic"] == A]
    assert all(r["p"] == planner.GUESS for r in a) and a[0]["gain"] > 0


# ---------------------------------------------------------------- the engine
def test_topic_start_pretest_teach_check_check_learned(tmp_path):
    v = vault(tmp_path)
    c = study.next_card(v)
    assert c["kind"] == "topic-start" and c["topic"] == A and c["minutes"] > 0
    seen, end = walk(v, c, answer=lambda card: "A" if card.get("role") == "pretest" else tf.right_answer(card),
                     stop=lambda card: card.get("role") == "check" and card.get("iid") != c.get("iid") and False, limit=12)
    assert seen[1] == "check:pretest" and "explain" in seen and "check:check" in seen
    rows = results.load(v)
    pre = [r for r in rows if r["source"] == "flow-testout"]
    assert pre and pre[0]["marks"] == 0 and not mistakes.load(v)   # a cold pretest miss: evidence, no mistake row
    st = study.load(v)
    learned = [k for k, r in st["ideas"].items() if r["state"] == "learned"]
    assert learned and all(r["source"] in ("flow-learn", "flow-testout") for r in rows)


def test_a_miss_comes_back_in_3_to_5_cards_with_the_full_explanation(tmp_path):
    v = vault(tmp_path)
    c = study.next_card(v)
    first_check = {}

    def ans(card):
        if card.get("role") == "check" and not first_check:
            first_check["iid"] = card["iid"]
            return "A" if card["type"] == "mcq" else "no idea"
        return tf.right_answer(card)
    session.GRADER = lambda card, a: tf.fake_grader(0 if a == "no idea" else 2)(card, a)
    seen, end = walk(v, c, answer=ans, limit=40, stop=lambda card: card.get("kind") == "explain" and card.get("reteach"))
    assert end.get("reteach") and end["iid"] == first_check["iid"]
    assert any(m for m in mistakes.load(v))   # a miss after teaching IS a mistake


def test_bedtime_card_and_break(tmp_path):
    v = vault(tmp_path)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 23, 25))
    assert study.next_card(v)["kind"] == "bedtime"
    assert study.take_break(v, "late")["kind"] != "bedtime"   # asked for 30 more minutes
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 15, 0))
    c = study.take_break(v, "start")
    assert c["kind"] == "break"
    assert study.take_break(v, "end")["kind"] != "break"


def test_after_stop_new_no_new_ideas(tmp_path):
    v = vault(tmp_path)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 15, 21, 30))
    c = study.next_card(v)
    if c["kind"] == "mock":   # 35.5 h before the exam: the mock comes first, once
        c = study.next_card(v)
    assert c["kind"] in ("study-done", "check", "break") and c.get("role") not in ("pretest", "check")
    assert c["kind"] != "topic-start"


def test_mock_card_in_the_last_36_hours(tmp_path):
    v = vault(tmp_path)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 16, 10, 0))
    assert study.next_card(v)["kind"] == "mock"
    assert study.next_card(v)["kind"] != "mock"   # once


def test_relearn_on_a_later_day_retires_the_idea(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    iid = ideas.topic_entry(v, M, A)["ideas"][0]["id"]
    st["ideas"][iid] = study._idea_rec(M, A, state="learned", learned_on="2026-12-10", depth="recognition")
    study.save(v, st)
    c = study.next_card(v)
    assert c["kind"] == "check" and c["role"] == "relearn" and c["iid"] == iid   # warm-up: yesterday's idea first
    out = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=6)
    assert study.load(v)["ideas"][iid]["state"] == "retired"
    assert results.load(v)[-1]["source"] == "flow-review"


def test_migration_from_learn_json(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    i0, i1 = e["ideas"][0]["id"], e["ideas"][1]["id"]
    old = {"version": 1, "modules": {M: {"topics": {A: {"ideas": {i0: {"cleared": True, "taught": True},
                                                                  i1: {"taught": True, "streak": 1}},
                                                        "requeue": [{"idea": i1, "after": 2}]}}}}}
    session.save(v, old)
    st = study.load(v)
    assert st["ideas"][i0]["state"] == "learned" and st["ideas"][i1]["state"] == "taught" and st["ideas"][i1]["ok"] == 1
    assert st["session"]["requeue"][0]["iid"] == i1
    assert session.load(v) == old   # learn.json kept as the backup


def test_study_routes(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import hub
    v = vault(tmp_path)
    monkeypatch.setattr(hub, "VAULT", v)
    c = hub.app.test_client()
    card = c.post("/api/flow/study/next", json={"module": "auto"}).get_json()
    assert card["kind"] == "topic-start"
    card = c.post("/api/flow/study/advance", json={"card_id": ""}).get_json()
    assert card["kind"] in ("check", "explain")
    assert c.get("/api/flow/study/plan").get_json()["modules"][M]["depth"] == "full"
    assert c.get("/api/flow/study/overview").get_json()["learned"] == 0
