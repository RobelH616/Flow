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
         "hours": hours, "study": {"bedtime": "23:30", "teach_pace": "full", "triage": False} | (study_s or {})}
    (v / "Progress").mkdir(exist_ok=True)
    (v / "Progress" / "cram.json").write_text(json.dumps(s), encoding="utf-8")
    return v


class _FrozenDate(dt.date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 11)


def freeze_mistake_dates(monkeypatch):
    """Mistakes are dated by the real day; a test that compares them with the test clock (2026-12-11) freezes it."""
    import types
    import mistakes as _m
    monkeypatch.setattr(_m, "dt", types.SimpleNamespace(**(vars(dt) | {"date": _FrozenDate})))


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


def test_break_only_when_asked(tmp_path):
    v = vault(tmp_path)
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
    st["ideas"][iid] = study._idea_rec(M, A, state="learned", learned_on="2026-12-10", depth="recognition", taught="2026-12-10T10:00")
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


def test_short_of_time_still_teaches_one_idea_at_a_time(tmp_path):
    v = vault(tmp_path, hours=0.2, stop_new="2026-12-11T15:00")
    p = planner.today(v)
    assert p["modules"][M]["group"] == 1 and p["modules"][M]["depth"] == "recognition"   # short of time: the quick pass...
    c = _first_explain(v)
    assert c["kind"] == "explain" and not c.get("group")   # ...but Study never squashes ideas onto one card
    assert "members" not in study.load(v)["session"]["current"]


# ---------------------------------------------------------------- Phase B: AI explanations (v4)
from flow import explain  # noqa: E402

PAGE = {"path": "Modules/x/Sources/w03.pdf", "file": "w03.pdf", "page": 4,
        "text": "A bracket expression matches exactly one character from the set listed between the brackets."}


def fake_stream(bad_first=False):
    def run(system, prompt):
        import re as _re
        ids = _re.findall(r"- id (\w+):", prompt)
        if "topic line" in prompt and "Skip" not in prompt:
            yield json.dumps({"kind": "topic", "pretrain": [{"term": "bracket expression", "means": "a set of characters in [ ]",
                              "excerpt": 1, "quote": "matches exactly one character from the set"}],
                              "prequestion": {"question": "What does [^a] match?", "answer": "any one character but a"}}) + "\n"
        for k, i in enumerate(ids):
            claim = ("Zebras quantum flux nebula orbit" if bad_first and k == 0 else
                     "A bracket expression matches exactly one character from the set.")
            line = json.dumps({"kind": "idea", "id": i, "chunks": [
                {"k": "claim", "text": claim, "excerpt": 1 if not (bad_first and k == 0) else 0,
                 "quote": "matches exactly one character from the set" if not (bad_first and k == 0) else ""},
                {"k": "example", "text": "`[abc]` matches `b` in `cab`.", "excerpt": 0, "quote": ""},
                {"k": "trap", "text": "Inside brackets ^ negates.", "excerpt": -1, "quote": "Confusing `^` inside brackets (negation"}],
                "reteach": [{"text": "Think of [ ] as a menu: pick exactly one.", "excerpt": 0, "quote": ""}]})
            for piece in (line[:20], line[20:] + "\n"):   # split mid-line, as a stream does
                yield piece
        yield {"type": "result", "total_cost_usd": 0.01, "usage": {"cache_read_input_tokens": 1200, "input_tokens": 50, "output_tokens": 400}}
    return run


def test_v4_stream_is_grounded_and_written_per_idea(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    ids = [i["id"] for i in e["ideas"]]
    st = explain.generate(v, M, e, ids, True, runner=fake_stream(bad_first=True), search=lambda m, q, n: [PAGE])
    assert st["ideas"] == len(ids) and st["dropped"] == 1 and st["cache_read"] == 1200 and st["first_s"] is not None
    assert explain.load_idea(v, M, e, ids[0]) is None   # an ungrounded first chunk: dropped, the note is used
    d = explain.load_idea(v, M, e, ids[1])
    tags = [c["tag"] for c in d["chunks"]]
    assert tags[0].startswith("[course ✓: w03.pdf p.4") and tags[1] == "[generated example, not run]"
    assert tags[2].startswith("[from your note")
    tp = explain.load_topic(v, M, e)
    assert tp["prequestion"]["question"] and tp["pretrain"][0]["verified"]


def test_study_uses_v4_with_pretrain_and_reteach(tmp_path, monkeypatch):
    v = vault(tmp_path)
    monkeypatch.setattr(explain, "RUNNER", fake_stream())
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    monkeypatch.setattr(explain, "CLOCK_FREE", True)
    c = study.next_card(v)
    assert c["kind"] == "topic-start"
    assert explain.wait_idle()
    c = study.advance(v, "", 10)
    assert c["kind"] == "pretrain" and c["terms"][0]["term"] == "bracket expression" and "[^a]" in c["prequestion"]
    c = study.advance(v, "", 10)
    while c["kind"] == "check" and c.get("role") == "pretest":
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=60)["next"]
    assert c["kind"] == "explain" and c["text"].startswith("A bracket expression") and c["tag"].startswith("[course ✓")
    log = (v / ".hub" / "flow" / "explain.log").read_text(encoding="utf-8")
    assert "first idea" in log and "cache read 1200" in log


def test_queue_priority_and_budget(tmp_path, monkeypatch):
    v = vault(tmp_path)
    monkeypatch.setattr(explain, "LIMITS", {"gen_per_hour": 2, "gen_per_day": 3})
    explain._calls[:] = [__import__("time").time()] * 2
    assert explain._budget_ok(v, 0) and not explain._budget_ok(v, 1) and not explain._budget_ok(v, 2)
    explain._calls[:] = [__import__("time").time()] * 3
    assert not explain._budget_ok(v, 0)   # the daily cap holds even for the idea you're on
    explain._calls[:] = []


# ---------------------------------------------------------------- Phase C: variants, resume
def fake_variant(system, prompt):
    assert "VARIANT:" in prompt and "IDEA:" in prompt
    yield json.dumps({"k": "variant", "text": "Think of [ ] as a menu: you pick exactly one.", "excerpt": 1,
                      "quote": "matches exactly one character from the set"}) + "\n"
    yield {"type": "result", "total_cost_usd": 0.001}


def test_variant_is_made_once_then_cached(tmp_path, monkeypatch):
    v = vault(tmp_path)
    monkeypatch.setattr(explain, "RUNNER", fake_variant)
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    c = study.next_card(v)
    c = study.advance(v, "", 10)
    while c["kind"] != "explain":
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=60)["next"] if c["kind"] == "check" else study.advance(v, c.get("card_id", ""), 5)
    r = study.variant(v, c["card_id"], "simpler")
    assert r["status"] == "making"
    for _ in range(200):
        j = explain.variant_job(r["job"])
        if j["status"] != "making":
            break
        __import__("time").sleep(0.02)
    assert j["status"] == "ready" and j["chunks"][0]["tag"].startswith("[course ✓")
    again = study.variant(v, c["card_id"], "simpler")
    assert again["status"] == "ready"   # cached per idea + kind
    assert study.variant(v, "nope", "simpler")["status"] == "error"


def test_resume_after_a_gap_then_one_recap_question(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    iid = ideas.topic_entry(v, M, A)["ideas"][0]["id"]
    st["ideas"][iid] = study._idea_rec(M, A, state="learned", learned_on="2026-12-11")
    study.save(v, st)
    study.next_card(v)   # sets last_at 14:00
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 15, 0))
    c = study.next_card(v, "auto", resume=True)
    assert c["kind"] == "resume" and c["recap"] and c["learned_today"] == 1
    c = study.next_card(v)
    assert c["kind"] == "check" and c["role"] == "recap" and c["iid"] == iid
    session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=5)
    assert study.load(v)["ideas"][iid]["state"] == "learned" and study.load(v)["ideas"][iid]["relearn"] == []
    assert study.next_card(v, "auto", resume=True)["kind"] != "resume"   # no gap: straight on


# ---------------------------------------------------------------- 8b + 8h.1: stay on the card, refresh-safe
def test_a_refresh_returns_the_same_card(tmp_path):
    v = vault(tmp_path)
    c = study.next_card(v)
    c = study.advance(v, "", 10)
    again = study.next_card(v, "")
    assert again["card_id"] == c["card_id"] and again["kind"] == c["kind"]
    n = study.load(v)["session"]["n"]
    study.next_card(v, "")
    assert study.load(v)["session"]["n"] == n   # nothing burned or counted twice


def test_written_answer_stays_on_the_card_until_marked(tmp_path, monkeypatch):
    v = vault(tmp_path)
    import time as _t
    session.GRADER = None
    monkeypatch.setattr(study, "MARK_WAIT_S", 0.05)
    monkeypatch.setattr(session, "_instant", lambda p, g: None)

    def slow(p, given, fast=False):
        _t.sleep(0.3)
        return {"score": 2, "of": 2, "feedback": "ok", "missing": "", "evidence": "", "misconception": ""}
    monkeypatch.setattr(session, "_mark", slow)
    c = study.next_card(v)
    for _ in range(30):
        if c["kind"] == "check" and c["type"] != "mcq":
            break
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=50)["next"] if c["kind"] == "check" else study.advance(v, c.get("card_id", ""), 5)
    assert c["kind"] == "check" and c["type"] != "mcq"
    out = session.answer(v, M, c["card_id"], "an answer", seconds=20)
    assert out["feedback"]["status"] == "marking" and "next" not in out   # no next card before Continue
    for _ in range(100):
        r = session.result(c["card_id"])
        if r.get("status") == "done":
            break
        _t.sleep(0.02)
    assert r["status"] == "done" and r["correct"]
    out2 = session.answer(v, M, c["card_id"], "again", seconds=1)
    assert out2.get("error")   # answered once only


def test_nowait_brings_back_the_old_behaviour(tmp_path, monkeypatch):
    v = vault(tmp_path)
    session.GRADER = None
    monkeypatch.setattr(session, "_instant", lambda p, g: None)
    monkeypatch.setattr(session, "_mark", lambda p, g, fast=False: {"score": 2, "of": 2, "feedback": "", "missing": "", "evidence": "", "misconception": ""})
    c = study.next_card(v)
    for _ in range(30):
        if c["kind"] == "check" and c["type"] != "mcq":
            break
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=50)["next"] if c["kind"] == "check" else study.advance(v, c.get("card_id", ""), 5)
    out = session.answer(v, M, c["card_id"], "an answer", seconds=20, wait=False)
    assert out["feedback"]["status"] == "marking" and out["next"]


def test_fast_grader_second_vote_only_when_borderline():
    from flow import grade
    calls = []

    def fake(score):
        def call(system, prompt, schema, model):
            calls.append(model)
            return {"score": score if model == grade.QUICK else 0, "abstain": False, "evidence": "", "missing": "", "misconception": "", "feedback": ""}
        return call
    card = {"prompt": "q", "expected": "e"}
    assert grade.grade_fast(card, "x", fake(2))["votes"] == 1 and calls == [grade.QUICK]
    calls.clear()
    g = grade.grade_fast(card, "x", fake(1))
    assert g["votes"] == 2 and g["score"] == 0 and calls == [grade.QUICK, grade.DECIDER]   # stricter kept


# ---------------------------------------------------------------- A2: never skip a topic
from flow import guard  # noqa: E402


def test_k_skip_never_marks_taught(tmp_path):
    v = vault(tmp_path)
    c = study.next_card(v)
    c = study.advance(v, "", 10)
    while c["kind"] == "check" and c.get("role") == "pretest":
        c = session.answer(v, M, c["card_id"], "A", seconds=60)["next"]
    assert c["kind"] == "explain"
    iid = c["iid"]
    c = study.skip(v, c["card_id"])
    assert c["kind"] == "check" and study.load(v)["ideas"][iid]["state"] not in ("taught", "learned")


def test_guard_flags_unchecked_and_uncovered_and_zero_ideas(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    iid = ideas.topic_entry(v, M, A)["ideas"][0]["id"]
    st["ideas"][iid] = study._idea_rec(M, A, state="learned")   # forced: never checked
    study.save(v, st)
    codes = {x["code"] for x in guard.invariants(v)}
    assert "DONE_UNCHECKED" in codes and (v / "Progress" / "flow" / "violations.json").exists()
    planner.CLOCK = Clock(dt.datetime(2026, 12, 15, 22, 0))
    assert any(x["code"] == "UNCOVERED_AT_STOP" and x["topic"] == B for x in guard.invariants(v, write=False))


def test_skip_unskip_and_study_a_pinned_topic(tmp_path):
    v = vault(tmp_path)
    study.topic_skip(v, M, A)
    assert {r["topic"] for r in planner.module_plan(v, M, planner.now())["rows"]} == {B}
    view = study.topics_view(v)
    rows = [t for L in view["modules"][0]["lectures"] for t in L["topics"]]
    assert [t["topic"] for t in rows] == [A, B] and rows[0]["status"] == "skipped"
    study.topic_skip(v, M, A, undo=True)
    planner._memo.clear()
    c = study.next_card(v, M, topic=B)   # Study B now, past the frontier
    assert c["topic"] == B


def test_natural_lecture_order():
    from learner import path
    assert sorted(["10", "2", "1"], key=path.natural) == ["1", "2", "10"]
    assert path.natural("W02") < path.natural("W10")


# ---------------------------------------------------------------- 8f: tailored to my answers
from flow import adapt  # noqa: E402


def _miss(v, topic, mine, slug=""):
    mistakes.add(v, topic, "What does [^a] match?", mine, "any one character except a", "concept",
                 why="negation inside brackets", source="Flow (learn)", misconception=slug) if slug else \
        mistakes.add(v, topic, "What does [^a] match?", mine, "any one character except a", "recall", source="Flow (learn)")


def test_context_quotes_my_answer_and_fingerprint_is_stable(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    idea = e["ideas"][1]
    ctx0 = adapt.learner_context(v, M, A, idea)
    assert not adapt.material(ctx0)
    _miss(v, A, "the start of the line", "caret-inside-means-anchor")
    ctx = adapt.learner_context(v, M, A, idea)
    assert ctx["known"]["recent"][0]["mine"] == "the start of the line"   # verbatim
    assert ctx["misconceptions"][0]["slug"] == "caret-inside-means-anchor" and len(json.dumps(ctx)) / 4 <= adapt.TOKENS
    assert adapt.learner_context(v, M, A, idea)["fp"] == ctx["fp"]   # nothing new: same fingerprint
    _miss(v, A, "a literal caret", "caret-is-literal")
    assert adapt.learner_context(v, M, A, idea)["fp"] != ctx["fp"]   # a new misconception changes it
    assert any("caret" in r or "negation" in r for r in adapt.reasons(ctx))


def test_no_last_time_card_and_pill_reason_is_a_clean_label(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    idea = e["ideas"][1]
    _miss(v, A, "the start of the line", "caret-inside-means-anchor")
    base = [{"k": "claim", "text": "c", "tag": ""}, {"k": "trap", "text": "t", "tag": ""}]
    shown, info = adapt.tailor(v, M, e, idea, base)   # generation is off in tests: no delta, and no "last time" chunk
    assert shown == base and not hasattr(adapt, "last_time")
    assert not info or all("last time" not in r and "does not say" not in r for r in info["reasons"])
    assert adapt.clean_label({"why": "because you thought does not say a proposition must be"}) == ""
    assert adapt.clean_label({"why": "thought commands have a truth value"}) == "you thought commands have a truth value"


def test_previous_mistakes_are_general_only_recent_flow_ones_quoted(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    idea = e["ideas"][1]
    mistakes.add(v, A, "", "C: 3", "A: 8", "concept", misconception="one-row-per-variable", source="past paper",
                 today=dt.date(2026, 11, 1))
    ctx = adapt.learner_context(v, M, A, idea)
    assert not ctx["known"]["recent"] and ctx["misconceptions"][0]["previous"] and ctx["misconceptions"][0]["said"] == ""
    assert "C: 3" not in json.dumps(ctx)
    _miss(v, A, "the start of the line", "caret-inside-means-anchor")
    ctx = adapt.learner_context(v, M, A, idea)
    r = ctx["known"]["recent"][0]
    assert r["mine"] == "the start of the line" and r["q"] == "What does [^a] match?"


def test_no_served_card_says_last_time(tmp_path):
    v = vault(tmp_path)
    _miss(v, A, "the start of the line")
    c = study.next_card(v)
    for _ in range(25):
        assert "last time you answered" not in json.dumps(c).lower()
        if c["kind"] in ("topic-start", "explain", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
        elif c["kind"] == "check":
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v)
        else:
            break


def test_keymap_has_no_key_with_two_meanings_in_a_scope():
    import re as _re
    src = (Path(__file__).parent / "hub" / "static" / "flow" / "keys.js").read_text(encoding="utf-8")
    src = src[src.index("export const KEYMAP"):]
    src = src[:src.index("];")]
    rows = _re.findall(r'\["([^"]+)",\s*"[^"]*",\s*"([^"]+)"\]', src)
    seen = {}
    for keys, scope in rows:
        for k in [x.strip() for x in _re.split(r" / |, ", keys) if x.strip()]:
            for sc in scope.split("|"):
                assert (k, sc) not in seen, (k, sc)
                seen[(k, sc)] = 1
    anys = {k for k, sc in seen if sc == "any"}
    assert not [k for k, sc in seen if sc != "any" and k in anys]
    assert ("N", "gotit") not in seen and ("S", "gotit") in seen


def test_delta_grounding_drops_ungrounded_facts_and_tags_learner_words(tmp_path, monkeypatch):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    idea = e["ideas"][1]
    _miss(v, A, "the start of the line", "caret-inside-means-anchor")
    ctx = adapt.learner_context(v, M, A, idea)

    def run(system, prompt):
        assert "the start of the line" in prompt and "caret-inside-means-anchor" in prompt
        yield json.dumps({"kind": "delta", "slot": "before_trap", "type": "learner", "k": "trap", "text": "You wrote: the start of the line."}) + "\n"
        yield json.dumps({"kind": "delta", "slot": "before_trap", "type": "course_fact", "k": "trap", "text": "Zebras orbit quantum nebulae daily.", "excerpt": 0, "quote": ""}) + "\n"
        yield {"type": "result", "total_cost_usd": 0.001}
    d = adapt.make_delta(v, M, e, idea, ctx, runner=run, search=lambda m, q, n: [PAGE])
    assert len(d["chunks"]) == 1 and d["chunks"][0]["tag"] == "[from your answers]"   # the made-up fact is dropped
    shown, info = adapt.tailor(v, M, e, idea, [{"k": "claim", "text": "c", "tag": ""}, {"k": "trap", "text": "t", "tag": ""}])
    assert [c["text"] for c in shown][1] == "You wrote: the start of the line." and info["delta"] == "ready"


def test_pretest_right_fast_skips_basics_but_still_checks(tmp_path):
    v = vault(tmp_path)
    ctx = {"known": {"pretest": "right_fast", "recent": []}, "misconceptions": [], "struggling": False}
    plan = adapt.adapt_plan([{"k": "claim"}, {"k": "example"}, {"k": "trap"}], ctx)
    assert plan["skip"] == [0, 1]


# ---------------------------------------------------------------- 8d: mistakes drive the queue
def test_a_due_mistake_comes_first_and_its_retest_counts(tmp_path, monkeypatch):
    freeze_mistake_dates(monkeypatch)
    v = vault(tmp_path)
    x = mistakes.add(v, A, "What does [^a] match?", "the start of the line", "any one character except a", "concept",
                     why="negation inside brackets", source="Flow (learn)", module=M, today=dt.date(2026, 12, 10))
    st = study.load(v)   # the topic has been taught (a mistake on an untaught topic is held)
    i0 = ideas.topic_entry(v, M, A)["ideas"][0]["id"]
    st["ideas"][i0] = study._idea_rec(M, A, state="learned") | {"taught": "2026-12-10T10:00", "checked": "2026-12-10T10:00", "learned_on": "2026-12-11"}
    study.save(v, st)
    c = study.next_card(v)
    assert c["kind"] == "check" and c["role"] == "mistake" and "mistake" in c["label"].lower()
    r = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8, confidence="sure")
    got = next(i for i in mistakes.load(v) if i["id"] == x["id"])
    assert got["retests"][-1]["correct"] and not got["retests"][-1]["session"] and got["step"] == 1
    assert got["due"] == "2026-12-12" and got["status"] == "improving"
    assert r["next"].get("role") != "mistake"                        # done for today


def test_miss_is_classified_and_a_guess_that_is_right_is_fragile(tmp_path):
    v = vault(tmp_path)
    c = study.next_card(v)
    state = {}

    def ans(card):
        if card.get("role") == "check" and not state:
            state["iid"] = card["iid"]
            return "A" if card["type"] == "mcq" else ""
        return tf.right_answer(card)
    session.GRADER = lambda card, a: tf.fake_grader(0 if not a else 2)(card, a)
    walk(v, c, answer=ans, limit=40, stop=lambda card: card.get("kind") == "explain" and card.get("reteach"))
    ms = [m for m in mistakes.load(v) if m.get("schema") == 2]
    assert ms and ms[0]["class"] in mistakes_classes() and ms[0].get("idea") == state["iid"]
    # right, but a guess (a fresh vault: this one has no unasked question left, and none is ever repeated)
    v2 = vault(tmp_path / "b")
    c = study.next_card(v2)
    for _ in range(20):
        if c["kind"] == "check" and c.get("role") == "check":
            break
        c = study.advance(v2, c.get("card_id", "")) if c["kind"] != "check" else \
            session.answer(v2, M, c["card_id"], tf.right_answer(c), seconds=8)["next"]
    assert c["kind"] == "check" and c.get("role") == "check"
    r = session.answer(v2, M, c["card_id"], tf.right_answer(c), seconds=8, confidence="guess")
    assert r["feedback"].get("fragile") and any(m["class"] == "fragile" for m in mistakes.load(v2))


def mistakes_classes():
    from learner import classify
    return classify.CLASSES


# ---------------------------------------------------------------- 8h.2: U undo, I "I was right"
def test_undo_puts_everything_back_and_override_counts_it_right(tmp_path):
    from flow import undo
    v = vault(tmp_path)
    c = study.next_card(v)
    while c["kind"] != "check":
        c = study.advance(v, c.get("card_id", ""), 20)
    rows = lambda: (v / "Progress" / "results.jsonl").read_text(encoding="utf-8").count("\n") if (v / "Progress" / "results.jsonl").exists() else 0
    before_rows, before_m, before_st = rows(), len(mistakes.load(v)), study.load(v)["ideas"].get(c["iid"], {}).get("ok")
    wrong = "A" if c["type"] == "mcq" else ""
    session.GRADER = lambda card, a: tf.fake_grader(0 if not a else 2)(card, a)
    r = session.answer(v, M, c["card_id"], wrong, seconds=8)
    assert not r["feedback"]["correct"] and rows() == before_rows + 1
    assert undo.undo(v, c["card_id"])["ok"]
    assert rows() == before_rows and len(mistakes.load(v)) == before_m
    assert study.load(v)["ideas"].get(c["iid"], {}).get("ok") == before_st
    # answer it again (it's answerable), then "I was right"
    r = session.answer(v, M, c["card_id"], wrong, seconds=8)
    o = undo.override(v, c["card_id"])
    assert o["feedback"]["correct"] and o["feedback"]["overridden"] and len(mistakes.load(v)) == before_m
    assert rows() == before_rows + 1 and '"marks": 1' in (v / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()[-1]
    s = study.load(v)["session"]
    assert not any(q["iid"] == c["iid"] for q in s.get("requeue", []))
    assert (v / "Progress" / "flow" / "overrides.jsonl").exists()
    assert undo.undo(v, c["card_id"]).get("error")                    # used up


# ---------------------------------------------------------------- 8h.3: final pass, mixed quiz
def test_final_pass_brings_back_risky_fixed_mistakes_in_the_last_48_hours(tmp_path):
    v = vault(tmp_path)
    x = mistakes.add(v, A, "What does [^a] match?", "the start of the line", "any one character except a", "concept",
                     why="negation", module=M, confidence="sure", today=dt.date(2026, 12, 1))
    items = mistakes.load(v)
    items[0] |= {"status": "fixed", "pre_exam": True, "due": "", "closed_by": "evidence"}
    mistakes.save(v, items)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 13, 14, 0))
    planner._memo.clear()
    c = study.next_card(v)
    assert not (c.get("role") == "mistake")                           # 4 days out: fixed means fixed
    planner.CLOCK = Clock(dt.datetime(2026, 12, 16, 10, 0))
    planner._memo.clear()
    c = study.next_card(v)
    if c["kind"] == "mock":
        c = study.next_card(v)
    assert c.get("role") == "mistake" and c["label"] == "Final pass"


def test_a_right_answer_in_a_mixed_quiz_sets_the_mixed_stage(tmp_path):
    v = vault(tmp_path)
    e = ideas.topic_entry(v, M, A)
    idea = e["ideas"][0]
    st = study.load(v)
    rec = st["ideas"].setdefault(idea["id"], study._idea_rec(M, A, state="learned"))
    rec["taught"] = rec["checked"] = "2026-12-10T10:00"
    text = " ".join(idea.get("terms") or []) + " " + idea["label"]
    study._mark_mixed(v, st, M, {"topic": A, "public": {"stem": text, "options": {}}}, dt.datetime(2026, 12, 11, 14))
    assert rec.get("mixed")


def test_a_missed_idea_with_one_question_is_asked_again_not_counted_learned(tmp_path, monkeypatch):
    v = vault(tmp_path)
    real = study._check_card
    only = {}

    def one_question(vault_, m, entry, idea, items, seen, asked=None):   # every idea has exactly one question
        c = real(vault_, m, entry, idea, items, [])
        if c:
            only.setdefault(idea["id"], c["key"])
            c = c if c["key"] == only[idea["id"]] else None
        return None if (c and c["key"] in seen) else c
    monkeypatch.setattr(study, "_check_card", one_question)
    c = study.next_card(v)
    state = {}

    def ans(card):
        if card.get("role") == "check" and not state:
            state["iid"] = card["iid"]
            return "A" if card["type"] == "mcq" else ""
        return tf.right_answer(card)
    session.GRADER = lambda card, a: tf.fake_grader(0 if not a else 2)(card, a)
    walk(v, c, answer=ans, limit=60)
    rec = study.load(v)["ideas"][state["iid"]]
    assert rec.get("checked") or rec["state"] not in planner.LEARNED   # never learned on a miss alone
    from flow import guard
    assert not [x for x in guard.invariants(v, write=False) if x["code"] == "DONE_UNCHECKED"]


# ---------------------------------------------------------------- urgent fixes: scope, held mistakes, rationing, no night rules
def _mk_miss(v, topic, n=1, **kw):
    for k in range(n):
        mistakes.add(v, topic, f"Q{k} about {topic}?", "wrong", "right", "concept", module=M, today=dt.date(2026, 12, 10), **kw)


def test_switching_scope_parks_and_resumes_current_and_requeue_frozen():
    t = dt.datetime(2026, 12, 11, 14, 0)
    s = {"pick": "Other module", "current": {"iid": "i1", "module": M, "topic": A, "phase": "check"},
         "requeue": [{"iid": "i2", "module": M, "topic": A, "after": 2}]}
    study._park(s, study._scope(s), t)
    assert s["current"] is None and s["requeue"] == [] and s["parked"][M]["current"]["iid"] == "i1"
    study._tick(s, "x"); study._tick(s, "x")
    s["pick"] = M
    study._park(s, study._scope(s), t)
    assert s["current"]["iid"] == "i1" and s["requeue"][0]["after"] == 2 and not s["parked"]


def test_pinned_topic_beats_picked_module_and_serves_only_that_topic(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    for i in ideas.topic_entry(v, M, A)["ideas"]:
        st["ideas"][i["id"]] = study._idea_rec(M, A, state="learned") | {"taught": "2026-12-10T10:00", "checked": "2026-12-10T10:00"}
    study.save(v, st)
    _mk_miss(v, A, 3)
    c = study.next_card(v, M, topic=B)
    seen, _ = walk(v, c, limit=6)
    assert all(x.split(":")[0] in ("topic-start", "pretrain", "explain", "check", "topic-done") for x in seen)
    c2 = study.next_card(v, "auto")   # a plain next (the page's pick is Auto) keeps the pin (until the topic is done)
    if study.load(v)["session"].get("pin"):
        assert c2.get("topic") in (B, None) and c2.get("role") != "mistake"
    assert not any(x.endswith(":mistake") for x in seen)


def test_pinned_topic_done_gives_topic_done_card(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    for i in ideas.topic_entry(v, M, A)["ideas"]:
        st["ideas"][i["id"]] = study._idea_rec(M, A, state="learned") | {"taught": "2026-12-10T10:00", "checked": "2026-12-10T10:00", "learned_on": "2026-12-11"}
    study.save(v, st)
    c = study.next_card(v, M, topic=A)
    for _ in range(15):   # the end-of-topic quiz runs first (once a day), then "Topic done"
        if c["kind"] != "check":
            break
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v, M)
        if c["kind"] == "endquiz-done":
            c = study.next_card(v, M)
    assert c["kind"] == "topic-done" and c["topic"] == A


def test_retests_are_rationed_one_in_four_never_adjacent(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    for i in ideas.topic_entry(v, M, A)["ideas"]:
        st["ideas"][i["id"]] = study._idea_rec(M, A, state="learned") | {"taught": "2026-12-10T10:00", "checked": "2026-12-10T10:00", "learned_on": "2026-12-11"}
    study.save(v, st)
    _mk_miss(v, A, 15)
    roles, c = [], study.next_card(v)
    for _ in range(40):
        if c["kind"] in ("topic-start", "explain", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 10); continue
        if c["kind"] != "check":
            break
        roles.append(c.get("role"))
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v)
    r = [x == "mistake" for x in roles]
    assert sum(r) <= max(1, len(r) // 4 + 1) and not any(a and b for a, b in zip(r, r[1:]))


def test_mistake_on_untaught_topic_is_held_and_tailors(tmp_path):
    v = vault(tmp_path)
    _mk_miss(v, B, 1, misconception="anchors-match-chars")
    c = study.next_card(v)
    seen, _ = walk(v, c, limit=4)
    assert not any(x.endswith(":mistake") for x in seen)
    m = mistakes.load(v)[0]
    assert m.get("held") and not mistakes.retest_due(m, dt.date(2026, 12, 11))
    from flow import adapt
    e = ideas.topic_entry(v, M, B)
    ctx = adapt.learner_context(v, M, B, e["ideas"][0])
    assert "anchors-match-chars" in json.dumps(ctx)


def test_no_bedtime_and_stop_new_moves_or_turns_off(tmp_path):
    v = vault(tmp_path)
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 23, 50))
    c = study.next_card(v)
    assert c["kind"] not in ("bedtime", "break")
    v2 = vault(tmp_path / "b", stop_new="off")
    planner.CLOCK = Clock(dt.datetime(2026, 12, 16, 22, 0))
    planner._memo.clear()
    assert planner.stop_new(v2, M) is None
    c = study.next_card(v2)
    c = study.next_card(v2) if c["kind"] == "mock" else c
    assert c["kind"] in ("topic-start", "pretrain", "explain", "check")
    assert planner.MODULE_DEFAULTS["Mathematics A"]["stop_new"] == "2026-12-16T21:00"
    assert planner.MODULE_DEFAULTS["Imperative and Functional Programming"]["stop_new"] == "2026-12-17T21:00"


# ---------------------------------------------------------------- section dots
def _start(v, topic=A):
    c = study.next_card(v, M, topic=topic)
    for _ in range(6):
        if c["kind"] in ("topic-start", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
    return c


def test_dots_one_per_idea_in_note_order_with_current(tmp_path):
    v = vault(tmp_path)
    c = _start(v)
    e = ideas.topic_entry(v, M, A)
    d = c["dots"]
    assert [x["id"] for x in d] == [i["id"] for i in e["ideas"]] and sum(x["current"] for x in d) <= 1
    assert {x["state"] for x in d} <= {"todo", "taught", "checked", "gap"}


def test_dot_jump_serves_that_section_and_skipped_are_not_taught(tmp_path):
    v = vault(tmp_path)
    c = _start(v)
    e = ideas.topic_entry(v, M, A)
    k = min(3, len(e["ideas"]) - 1)
    target = e["ideas"][k]["id"]
    c = study.next_card(v, M, topic=A, idea=target)
    for _ in range(4):
        if c["kind"] in ("topic-start", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
    assert (c.get("iid") or c.get("idea")) == target
    st = study.load(v)
    for i in e["ideas"][1:k]:
        r = st["ideas"].get(i["id"]) or {}
        assert not r.get("taught") and not r.get("checked")


def test_dot_jump_parks_half_done_section_and_it_resumes(tmp_path):
    v = vault(tmp_path)
    c = _start(v)
    first = study.load(v)["session"]["current"]
    e = ideas.topic_entry(v, M, A)
    other = next(i["id"] for i in e["ideas"] if i["id"] != first["iid"])
    study.next_card(v, M, topic=A, idea=other)
    s = study.load(v)["session"]
    assert first["iid"] in s["parked_ideas"]
    c = study.next_card(v, M, topic=A, idea=first["iid"])
    s = study.load(v)["session"]
    assert s["current"]["iid"] == first["iid"] and s["current"]["phase"] == first["phase"]


def test_dots_group_by_heading_past_25_ideas():
    entry = {"ideas": [{"id": f"i{k}", "label": f"L{k}", "section": f"H{k // 10}"} for k in range(30)]}
    d = study.dots(entry, {"ideas": {}, "session": {}})
    assert len(d) == 3 and d[0]["ids"] == [f"i{k}" for k in range(10)]


def test_long_expected_answer_is_complete(tmp_path):
    from flow import cards
    long = ("A proposition is a statement whose meaning adheres to the rules of logic, so that once its free variables "
            "are fixed it can be evaluated to produce a truth value, in other words true or false; " * 4).strip()
    assert len(long) > 600
    note = f"## Explanation\n\n- {long}\n\n- Another idea here that is long enough to count.\n"
    label = long[:160]
    c = cards.note_check({"id": "x", "topic": "T", "label": label, "where": "explanation", "terms": []}, note)
    assert c["expected"].startswith(label) and len(c["expected"]) > 160 and not c["expected"].endswith(" i")
    assert c["expected"].endswith(".") or c["expected"].endswith(";") or c["expected"] in long
    assert cards.full_text(label, "nothing matches") .endswith("…")


def test_pinned_topic_is_taught_even_when_struggling(tmp_path):
    v = vault(tmp_path)
    st = study.load(v)
    s = study._sess(st, planner.now())
    s["recent"] = [0] * 10   # accuracy far below the band: normally reviews / a timed block only
    study.save(v, st)
    c = study.next_card(v, M, topic=B)
    assert c.get("topic") == B and c.get("role") != "timed"


# ---------------------------------------------------------------- no repeated questions; end-of-topic quiz
def _stem_of(c):
    return study._stem({"prompt": c.get("prompt"), "text": c.get("text"), "public": c.get("public") or {}, "key": c.get("card_id")})


def _run_topic(v, answer=tf.right_answer, limit=120):
    c = study.next_card(v, M, topic=A)
    log = []
    for _ in range(limit):
        k = c.get("kind")
        if k in ("topic-start", "explain", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5); continue
        if k == "check":
            log.append((c.get("role"), c.get("iid"), _stem_of(c)))
            c = session.answer(v, M, c["card_id"], answer(c), seconds=8)["next"] or study.next_card(v, M)
            continue
        if k == "endquiz-done":
            log.append(("done", "", c["text"]))
            break
        c = study.next_card(v, M)
        if c.get("kind") not in ("topic-start", "explain", "pretrain", "check", "endquiz-done"):
            break
    return log


def test_no_stem_repeats_in_a_topic_and_end_quiz_uses_new_questions(tmp_path):
    v = vault(tmp_path)
    log = _run_topic(v)
    stems = [x[2] for x in log if x[0] not in ("done",) and x[1] and study.load(v)["ideas"].get(x[1], {}).get("topic") == A]
    assert len(stems) == len(set(stems)), stems
    per = {x[2] for x in log if x[0] in ("check", "pretest")}
    endq = [x for x in log if x[0] == "endquiz"]
    assert not per & {x[2] for x in endq}
    st = study.load(v)
    e = ideas.topic_entry(v, M, A)
    for i in e["ideas"]:   # every idea checked, or listed as having no question at all
        r = st["ideas"].get(i["id"]) or {}
        assert r.get("checked") or r.get("nocheck"), i["label"]


def test_missing_check_is_skipped_never_repeated(tmp_path, monkeypatch):
    v = vault(tmp_path)
    one = {"type": "written", "prompt": "The only question there is?", "expected": "yes", "key_points": ["yes"], "from": "note"}
    monkeypatch.setattr(study.cards, "checks_for", lambda vault, m, entry, idea, items: [one | {"idea": idea["id"], "topic": idea["topic"], "key": "k1"}])
    log = _run_topic(v, limit=60)
    st0 = study.load(v)
    asked = [x for x in log if x[0] != "done" and (st0["ideas"].get(x[1]) or {}).get("topic") == A]
    assert len(asked) <= 1   # within a topic the one question is never asked twice
    st = study.load(v)
    assert any(r.get("await_check") or r.get("nocheck") for r in st["ideas"].values())


def test_wrong_end_quiz_answer_requeues_a_different_question(tmp_path):
    v = vault(tmp_path)
    state = {}

    def ans(card):
        if card.get("role") == "endquiz" and not state:
            state["iid"], state["stem"] = card["iid"], _stem_of(card)
            return "A" if card["type"] == "mcq" else ""
        return tf.right_answer(card)
    session.GRADER = lambda card, a: tf.fake_grader(0 if not a else 2)(card, a)
    log = _run_topic(v, answer=ans, limit=160)
    if state:
        later = [x for x in log if x[1] == state["iid"]]
        assert state["iid"] in [r["iid"] for r in study.load(v)["session"].get("requeue", [])] or len(later) >= 2
        assert all(x[2] != state["stem"] for x in later[later.index(next(y for y in later if y[2] == state["stem"])) + 1:])


def test_generated_per_chunk_gap_fills_are_kept_only_when_on_the_page():
    from flow import explain
    note = "## Explanation\n\nA proposition is a statement that is either true or false.\n"
    raw = {"chunks": [{"k": "claim", "text": "A proposition is true or false.", "excerpt": -1, "quote": "A proposition is a statement that is either true or false"}],
           "checks": [{"chunk": 0, "text": "A proposition is a statement that is either {{1}} or false.", "blanks": [["true"]], "excerpt": -1},
                      {"chunk": 0, "text": "Made up {{1}} sentence.", "blanks": [["x"]], "excerpt": -1}]}
    r = explain.check_idea(raw, [], note, "Propositions", set(note.lower().split()))
    assert len(r["checks"]) == 1 and r["checks"][0]["type"] == "cloze"


def test_grader_accepts_paraphrase_rubric_and_live_case():
    import os
    import pytest
    from flow import grade
    assert "MEANING, not the wording" in grade.SYSTEM and "never require the lecture's exact words" in grade.SYSTEM
    if os.environ.get("FLOW_LIVE_GRADER") != "1":
        pytest.skip("live grader call (set FLOW_LIVE_GRADER=1)")
    card = {"prompt": "What does it mean for a proposition to be well defined?",
            "expected": "It must be well defined: definitely true or false, with no grey areas.", "key_points": ["definitely true or false"]}
    g = grade.grade_written(card, "a proposition must be unambiguous, meaning the answer doesn't change depending on the context or who asked it")
    assert g["score"] >= 1   # right or partial, never wrong


def _first_explain(v, limit=12):
    c = study.next_card(v)
    for _ in range(limit):
        if c["kind"] == "explain":
            return c
        if c["kind"] in ("topic-start", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
        elif c["kind"] == "check":
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v)
        else:
            break
    return c


def test_fallback_chunk_is_never_final_and_is_swapped_after_recovery(tmp_path, monkeypatch):
    v = vault(tmp_path)
    c = _first_explain(v)   # generation is off: the note fallback, marked as such
    assert c["kind"] == "explain" and c["fallback"]
    e = ideas.topic_entry(v, M, c["topic"])
    assert explain.load_idea(v, M, e, c["iid"]) is None   # nothing cached as if it were the explanation
    monkeypatch.setattr(explain, "RUNNER", fake_stream())
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    explain.generate(v, M, e, [i["id"] for i in e["ideas"]], True, runner=fake_stream(), search=lambda m, q, n: [PAGE])
    r = study.explain_now(v)   # E: ready now, so the idea starts again on the real chunks
    assert r["status"] == "ready" and r["card"]["kind"] == "explain" and not r["card"]["fallback"]
    assert r["card"]["chunk"] == 1 and r["card"]["iid"] == c["iid"]


def test_budget_guard_pauses_while_rejected_and_the_sweep_resumes(tmp_path, monkeypatch):
    import time as _t
    v = vault(tmp_path)
    monkeypatch.setattr(explain, "RUNNER", fake_stream())
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    monkeypatch.setattr(explain, "RATE", {"five_hour": {"status": "rejected", "utilization": 1.0, "resetsAt": None, "at": _t.time()}})
    monkeypatch.setattr(explain, "_calls", [])   # earlier tests' calls don't count against today's budget
    assert explain.rejected() and not explain._budget_ok(v, 0) and explain.sweep(v) == 0
    explain.RATE["five_hour"]["status"] = "allowed"
    monkeypatch.setattr(study.planner, "exam_modules", lambda vv, t: [M], raising=False)
    assert explain.sweep(v) >= 1 and explain.wait_idle(20)
    e = ideas.topic_entry(v, M, A)
    assert not explain.missing(v, M, e)   # every idea of the topic written once usage is back


def test_exam_tip_spans_attach_to_an_idea_and_never_form_one():
    from flow import coverage
    text = ("## Explanation\n- A proposition is a statement that is either true or false.\n"
            "- Commands and questions are not propositions.\n\n## How it's examined\n"
            "- Definition questions: say whether a statement is a proposition and why.\n")
    ids = ideas.split(text, "Modules/x/Concepts/P.md", "P")
    out, _ = coverage.map_ideas(text, ids, "Modules/x/Concepts/P.md", "P")
    assert not [i for i in out if "examined" in (i.get("section") or "").lower() and i.get("origin") == "span"]
    assert not [i for i in out if i["label"].lower().startswith(("how it", "definition questions"))]
    assert any(i.get("exam_tips") for i in out)


def test_every_served_check_has_an_answer_control(tmp_path):
    from flow import cards
    assert not cards.answerable({"type": "cloze", "text": "A proposition is true or false.", "blanks": [["true"]]})
    assert not cards.answerable({"type": "cloze", "text": "{{1}} and {{3}}", "blanks": [["a"], ["b"]]})
    assert cards.answerable({"type": "cloze", "text": "it is {{1}} or false", "blanks": [["true"]]})
    assert not cards.answerable({"type": "mcq", "public": {"stem": "q", "options": ["a"]}})
    assert not cards.answerable({"type": "essay", "prompt": "q"}) and not cards.answerable({"type": "written", "prompt": " "})
    widgets = (Path(__file__).parent / "hub" / "static" / "flow" / "widgets" / "index.js").read_text(encoding="utf-8")
    assert all(f"{w}:" in widgets for w in cards.WIDGETS)   # a widget for every type the server may serve
    v = vault(tmp_path)
    c = study.next_card(v)
    for _ in range(40):
        if c["kind"] == "check":
            assert cards.answerable(c | {"public": c.get("public") or {}, "prompt": c.get("prompt") or (c.get("public") or {}).get("stem", "")}), c
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v)
        elif c["kind"] in ("topic-start", "explain", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
        else:
            break


def test_plan_strip_has_no_topic_dots_and_study_never_groups_ideas(tmp_path):
    js = (Path(__file__).parent / "hub" / "static" / "flow" / "flow.js").read_text(encoding="utf-8")
    assert "fl-dots" not in js and "data-dot=" not in js   # nothing in the strip can serve a card
    v = vault(tmp_path, hours=0.2)   # far too little time: the planner would group ideas
    c = _first_explain(v)
    assert c["kind"] == "explain" and not c.get("group")
    st = json.loads((v / "Progress" / "flow" / "study.json").read_text(encoding="utf-8"))
    assert st["session"]["current"].get("group", 1) == 1 and "members" not in st["session"]["current"]


def test_reset_from_an_idea_keeps_earlier_progress_voids_bad_marks_and_resumes_there(tmp_path, monkeypatch):
    import results as results_mod
    v = vault(tmp_path)
    seen, c = walk(v, study.next_card(v), limit=60, stop=lambda card: card.get("topic") == B)
    e = ideas.topic_entry(v, M, A)
    ids = [i["id"] for i in e["ideas"]]
    at = ids[len(ids) // 2]
    before = {x: dict(study.load(v)["ideas"].get(x) or {}) for x in ids[:ids.index(at)]}
    results_mod.add(v, "Flow: What does [^a] match?", [A], "explain", 0, 2)
    mistakes.add(v, A, "What does [^a] match?", "x", "any one character except a", "recall", source="Flow (learn)")
    day = results_mod.load(v)[-1]["date"][:10]
    r = study.reset_from(v, M, A, at, day, void_q=["What does [^a] match?"])
    assert r["voided_results"] >= 1 and r["voided_mistakes"] >= 1
    assert not [x for x in results_mod.load(v) if "[^a]" in x.get("q", "")]   # never counted
    assert not [m for m in mistakes.load(v) if m.get("question") == "What does [^a] match?" and m.get("my_status") != "ignore"]
    assert not [m for m in mistakes.load(v) if m.get("amended") and mistakes.retest_due(m)]
    st = study.load(v)
    for x in ids[ids.index(at):]:
        assert (st["ideas"].get(x) or {}).get("taught") is None
    for x, rec in before.items():
        assert {k: st["ideas"].get(x, {}).get(k) for k in ("state", "taught", "checked")} == {k: rec.get(k) for k in ("state", "taught", "checked")}
    monkeypatch.setattr(explain, "RUNNER", fake_stream())
    monkeypatch.setattr(explain, "SEARCH", lambda m, q, n: [PAGE])
    explain.generate(v, M, e, ids, True, runner=fake_stream(), search=lambda m, q, n: [PAGE])
    c = study.next_card(v)
    assert c["kind"] == "explain" and c["iid"] == at and c["chunk"] == 1 and not c.get("fallback")


def test_reset_idea_without_seen_key_never_crashes_next_card(tmp_path):
    """Regression (live 500, 2026-12-11 22:30): reset_from dropped `seen`, and the check phase read rec["seen"]."""
    v = vault(tmp_path)
    c = _first_explain(v)
    e = ideas.topic_entry(v, M, c["topic"])
    study.reset_from(v, M, c["topic"], c["iid"], "2026-12-11")
    st = study.load(v)
    assert all("seen" in (st["ideas"].get(x) or {"seen": []}) for x in [i["id"] for i in e["ideas"]])
    for rec in st["ideas"].values():   # a state saved by the faulty reset: records with no `seen` at all
        rec.pop("seen", None)
    st["session"]["current"]["phase"] = "check"
    study.save(v, st)
    c = study.next_card(v)   # used to raise KeyError: 'seen' -> 500
    assert c["kind"] in ("check", "explain", "topic-start", "topic-done", "study-done", "endquiz-done")
