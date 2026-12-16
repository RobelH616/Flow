"""Every question source asks only about ideas whose `taught` is set; mixing only from finished topics, never mid-topic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mistakes  # noqa: E402
import test_flow as tf  # noqa: E402
from flow import ideas, planner, review, session, study, taught  # noqa: E402
from test_study import A, B, M, fake_stream, setup_function, teardown_function, vault as _vault  # noqa: E402,F401

FAST = {"teach_pace": "fast", "triage": False, "unit": "topic"}


def fv(tmp_path):
    return _vault(tmp_path, study_s=FAST)


def finish(v, topic, stop_on_quiz=False, limit=300):
    """Teach and check every idea of `topic` (and nothing else); returns the cards served."""
    log, c = [], study.next_card(v, M, topic=topic)
    for _ in range(limit):
        k = c.get("kind")
        log.append(c)
        if k in ("topic-start", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5)
        elif k == "explain":
            c = study.advance(v, c["card_id"], 30)
        elif k == "check":
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v, M)
        elif k == "endquiz-done":
            c = study.next_card(v, M)
        else:
            break
    return log


def ids_of(v, topic):
    return {i["id"] for i in ideas.topic_entry(v, M, topic)["ideas"]}


def test_every_card_while_learning_a_topic_targets_that_topics_taught_ideas(tmp_path):
    v = fv(tmp_path)
    log = finish(v, A)
    st = study.load(v)
    mine, other = ids_of(v, A), ids_of(v, B)
    asked = [c for c in log if c.get("kind") == "check" or c.get("role") in ("quiz", "endquiz")]
    assert asked and all(c["iid"] in mine and c["iid"] not in other for c in asked)   # section quiz + topic test: this topic only
    assert all(taught.is_taught(st["ideas"].get(c["iid"])) for c in asked if c.get("role") in ("quiz", "endquiz"))
    assert not any((st["ideas"].get(i) or {}).get("taught") for i in other)


def test_timed_mixed_quiz_50_draws_never_leave_the_taught_finished_topic(tmp_path):
    v = fv(tmp_path)
    finish(v, A)
    st = study.load(v)
    fin = taught.finished_topics(v, st, M)
    assert fin == {A}
    from learner import bank
    items = bank.load(v, M)
    pool = {i["id"] for i in taught.bank_items(v, st, M, items, fin)}
    allowed_concepts = {A}
    for k in range(50):
        study.RNG.seed(k)
        s = {"since_timed_min": 99, "timed": None}
        st2 = study.load(v)
        st2["session"] = st2.get("session", {}) | s
        c = study._timed_start(v, st2, st2["session"], planner.now(), M, items)
        tb = st2["session"].get("timed")
        if tb:
            assert set(tb["qids"]) <= pool
            assert all(set(next(i for i in items if i["id"] == q)["concepts"]) <= allowed_concepts for q in tb["qids"])
        if c:
            assert c.get("topic") == A


def test_nothing_is_mixed_mid_topic_and_nothing_from_an_unfinished_topic(tmp_path):
    v = fv(tmp_path)
    c = study.next_card(v, M, topic=A)
    c = study.advance(v, c.get("card_id", ""), 5) if c["kind"] in ("topic-start", "pretrain") else c
    st = study.load(v)
    st["session"]["current"] = st["session"].get("current") or {"iid": next(iter(ids_of(v, A))), "module": M, "topic": A}
    from learner import bank
    assert study._timed_start(v, st, st["session"], planner.now(), M, bank.load(v, M)) is None   # mid-topic: no mixed quiz
    assert taught.finished_topics(v, st, M) == set()   # nothing is finished yet


def test_untaught_ideas_are_never_due_for_retests_or_reviews(tmp_path):
    v = fv(tmp_path)
    finish(v, A)
    other = sorted(ids_of(v, B))[0]
    st = study.load(v)
    st["ideas"][other] = study._idea_rec(M, B, state="learned")   # learned on paper but never taught
    study.save(v, st)
    x = mistakes.add(v, B, "A question on the untaught idea?", "wrong", "right", "concept", source="Flow (learn)", module=M)
    mistakes.annotate(v, x["id"], idea=other) if hasattr(mistakes, "annotate") else None
    st = study.load(v)
    due = study._due(v, st, st["session"] if "session" in st else {}, planner.now(), planner.today(v))
    assert all(d.get("iid") != other for d in due)
    q = review.build(v, M)
    assert not [it for it in q if it["kind"] == "idea" and it["idea"]["idea"] == other]
    assert not [it for it in q if it["kind"] == "retest" and it["topic"] == B]   # B isn't finished


def test_review_mixing_only_uses_finished_topics(tmp_path):
    v = fv(tmp_path)
    finish(v, A)
    st = study.load(v)
    fin = taught.finished_topics(v, st, M)
    q = review.build(v, M)
    for it in q:
        topic = it.get("topic") or (it.get("idea") or {}).get("topic") or (it.get("mistake") or {}).get("concept") or ""
        if it["kind"] in ("retest",):
            assert topic in fin


def test_a_quiz_that_cannot_fill_its_quota_is_shorter_never_padded_with_untaught_ideas(tmp_path):
    v = fv(tmp_path)
    log = finish(v, A)
    quiz = [c for c in log if c.get("role") == "quiz"]
    assert quiz
    assert all(c["iid"] in ids_of(v, A) for c in quiz)
    st = study.load(v)
    q = st["session"].get("quiz")
    assert q is None or all(taught.is_taught(st["ideas"].get(i)) for i in q["ids"][:q["i"]])
