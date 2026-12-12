"""Cram-Learn: the exam plan (cram_learn.py) and Learn's loop driven by it (session.cramlearn_*)."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import results  # noqa: E402
import test_flow as tf  # noqa: E402
from flow import cram_learn, ideas, session  # noqa: E402

M = tf.M
NOW = dt.datetime(2026, 12, 11, 9, 0)


def vault(tmp_path, hours=4, exam="2026-12-20", extra=None):
    v = tf.make_vault(tmp_path)
    s = {"modules": {M: {"exam": exam}, "Mathematics A": {"enabled": False},
                     "Imperative and Functional Programming": {"enabled": False}}, "hours": hours}
    s.update(extra or {})
    (v / "Progress").mkdir(exist_ok=True)
    (v / "Progress" / "cram.json").write_text(json.dumps(s), encoding="utf-8")
    return v


def setup_function(_):
    tf.setup_function(None)
    session.CL.clear()


# ---------------------------------------------------------------- the plan
def test_capacity_is_75_percent_less_warmup_and_a_buffer(tmp_path):
    v = vault(tmp_path, hours=4)
    mods = cram_learn.exam_modules(v, NOW.date())
    assert [m["module"] for m in mods] == [M] and mods[0]["switch"] == dt.date(2026, 12, 19)
    cap = dict(cram_learn.capacity(v, mods, NOW)[M])
    assert cap[dt.date(2026, 12, 12)] == 240 * 0.75 - 10 - 25
    assert dt.date(2026, 12, 20) not in cap   # nothing new after the switch point


def test_two_exams_share_a_day_two_thirds_to_the_nearer(tmp_path):
    v = vault(tmp_path)
    mods = [{"module": "A", "exam": dt.date(2026, 12, 17), "switch": dt.date(2026, 12, 15)},
            {"module": "B", "exam": dt.date(2026, 12, 18), "switch": dt.date(2026, 12, 16)}]
    cap = cram_learn.capacity(v, mods, NOW)
    a, b = dict(cap["A"]), dict(cap["B"])
    d = dt.date(2026, 12, 13)
    assert round(a[d] / (a[d] + b[d]), 2) == 0.67
    assert dt.date(2026, 12, 16) not in a and b[dt.date(2026, 12, 16)] == 145   # after A's switch, the day is B's


def test_weights_lean_towards_topics_the_lecturers_ask_about(tmp_path):
    v = vault(tmp_path)
    entries = [{"topic": "X", "lecture": "F01"}, {"topic": "Y", "lecture": "F02"}, {"topic": "Z", "lecture": "C01"}]
    items = [{"origin": "lecturer", "concepts": ["X"], "paper": "p1"}, {"origin": "lecturer", "concepts": ["X"], "paper": "p2"}]
    w = cram_learn.weights(v, M, entries, items)
    assert abs(sum(w.values()) - 1) < 1e-9 and w["X"] > w["Y"] and w["Y"] == w["Z"]
    # strands keep their share: 16 Haskell / 9 C stays 16/25 however the questions fall
    (v / "Modules" / M / "Exam blueprint.md").write_text(
        "---\nstrands:\n  - {name: H, lectures: '^F', questions: 16}\n  - {name: C, lectures: '^C', questions: 9}\n---\n",
        encoding="utf-8")
    w = cram_learn.weights(v, M, entries, items)
    assert round(w["X"] + w["Y"], 2) == 0.64 and round(w["Z"], 2) == 0.36 and w["X"] > w["Y"]


def test_triage_goes_shallow_first_then_skips_small_topics():
    def row(t, score, w, mins, n=4):
        e = {"topic": t, "ideas": [{"id": f"{t}{k}", "label": f"idea {k}", "topic": t} for k in range(n)]}
        return {"topic": t, "score": score, "weight": w, "minutes": mins, "full_minutes": mins, "depth": "full",
                "started": False, "_entry": e, "_items": []}
    rows = [row("big", 9, 0.3, 40), row("mid", 5, 0.2, 40), row("small", 1, 0.01, 40), row("tiny", 0.5, 0.01, 40)]
    keep, skip = cram_learn.triage(rows, 100)
    assert sum(r["minutes"] for r in keep) <= 100
    assert {r["topic"] for r in skip} <= {"small", "tiny"}
    assert any(r["depth"] == "shallow" for r in keep)
    assert all(r["topic"] in {k["topic"] for k in keep} for r in rows if r["weight"] >= cram_learn.MUST_WEIGHT)


def test_plan_puts_prerequisites_first_and_reports_exam_ready(tmp_path):
    v = vault(tmp_path)
    p = cram_learn.build(v, NOW)
    topics = [r["topic"] for r in p["queue"]]
    assert topics.index("Character Classes and Anchors") < topics.index("Capture Groups")   # the prerequisite first
    e = p["exams"][0]
    assert e["learning"] and e["ready"] == 0 and e["projected"] > 0 and not e["skipped"]
    assert p["today"] and p["summary"][0].startswith("On track to secure")
    assert json.loads((v / cram_learn.STATE).read_text(encoding="utf-8"))["plan"]["day"] == "2026-12-11"
    # new learning stops at the switch point
    late = cram_learn.build(v, dt.datetime(2026, 12, 20, 9, 0))
    assert not late["queue"] and "stopped" in late["summary"][0]


def test_pace_ratio_is_an_ewma(tmp_path):
    v = vault(tmp_path)
    cram_learn.record_pace(v, M, "T", 10, 20)
    assert cram_learn.load(v)["ratio"][M] == 1.3   # 0.7 x 1 + 0.3 x 2
    cram_learn.record_pace(v, M, "T2", 10, 10)
    assert cram_learn.load(v)["ratio"][M] == round(0.7 * 1.3 + 0.3, 3)


def test_prefetch_list_is_today_then_tomorrows_first_three():
    q = [{"module": "m", "topic": f"t{k}", "day": "2026-12-11" if k < 2 else "2026-12-12"} for k in range(7)]
    assert cram_learn.prefetch_list({"queue": q}, NOW) == [("m", f"t{k}") for k in range(5)]


# ---------------------------------------------------------------- Learn's loop on the plan
def _walk_cl(v, card, answer_for, limit=80):
    seen = []
    for _ in range(limit):
        seen.append(card["kind"] + (":stitch" if card.get("stitch") else ""))
        if card["kind"] == "anchor":
            card = session.anchor_guess(v, M, card["topic"], "no idea")
        elif card["kind"] == "offer-testout":
            card = session.testout(v, M, card["topic"], False)
        elif card["kind"] == "teach":
            card = session.taught(v, M, card["card_id"])
        elif card["kind"] == "check":
            card = session.answer(v, M, card["card_id"], answer_for(card), seconds=5)["next"]
        else:
            return seen, card
    return seen, card


def test_cram_learn_teaches_the_plans_topic_with_anchor_and_stitch(tmp_path):
    v = vault(tmp_path)
    card = session.cramlearn_start(v, [M], 120)
    assert card["cl"] and card["module"] == M and card["topic"] == "Character Classes and Anchors"
    assert card["kind"] == "anchor" and card["anchor"]["options"] and "answer" not in card["anchor"]
    seen, end = _walk_cl(v, card, tf.right_answer)
    assert "check:stitch" in seen and seen.index("check:stitch") < len(seen) - 1
    assert end["kind"] == "cleared" and end["cl_next"] and end["marks_gained"] > 0 and end["exam_ready"] >= 0
    assert end["anchor"]["guess"] == "no idea" and end["anchor"]["answer"].startswith("B")
    rows = results.load(v)
    assert {r["source"] for r in rows} <= {"flow-learn", "flow-boss", "flow-testout"} and rows
    assert any("as a whole" in r["q"] for r in rows)   # the stitch answer is logged like any written check
    assert cram_learn.load(v)["ratio"][M] > 0          # my pace fed the estimates
    nxt = session.cramlearn_next(v)
    assert nxt["topic"] == "Capture Groups" and nxt["cl"]


def test_shallow_topic_teaches_only_chosen_ideas_and_shows_skipped(tmp_path):
    v = vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    keep = [entry["ideas"][0]["id"], entry["ideas"][1]["id"]]
    session._cl_open(v, {"module": M, "topic": entry["topic"], "depth": "shallow", "only": keep})
    card = session.next_card(v, M, entry["topic"])
    assert card["depth"] == "shallow"
    states = {c["id"]: c["state"] for c in card["coverage"]}
    assert all(states[i] == "todo" for i in keep) and list(states.values()).count("skipped") == len(entry["ideas"]) - 2
    seen, end = _walk_cl(v, card, tf.right_answer)
    assert end["kind"] == "cleared"
    taught = [c for c in end["coverage"] if c["state"] == "done"]
    assert {c["id"] for c in taught} == set(keep)


def test_out_of_time_and_past_bedtime(tmp_path):
    v = vault(tmp_path)
    session.cramlearn_start(v, [M], 120)
    session.CL["t0"] -= 121 * 60
    assert session.cramlearn_next(v)["kind"] == "cl-done"
    session.CL["budget"] = 0
    assert session.cramlearn_next(v)["why"] == "bed"


def test_cram_learn_routes(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import hub
    v = vault(tmp_path)
    monkeypatch.setattr(hub, "VAULT", v)
    c = hub.app.test_client()
    s = c.get("/api/flow/cramlearn/status", query_string={"modules": M}).get_json()
    assert s["learning"] and s["next"]["topic"] == "Character Classes and Anchors" and s["lessons"]["of"] >= 1
    assert c.get("/api/flow/cramlearn/plan").get_json()["days"]
    card = c.post("/api/flow/cramlearn/start", json={"modules": "both", "minutes": 60}).get_json()
    assert card["kind"] == "anchor"
    card = c.post("/api/flow/cramlearn/anchor", json={"module": M, "topic": card["topic"], "guess": "?"}).get_json()
    assert card["kind"] in ("offer-testout", "teach")


def test_a_topic_started_before_cram_learn_still_opens(tmp_path):
    """Regression (2026-12-11): a topic touched in Learn first had no anchor key, and every card crashed."""
    v = vault(tmp_path)
    card = session.next_card(v, M)                       # plain Learn: offer, then teach one idea
    card = session.testout(v, M, card["topic"], False)
    assert card["kind"] == "teach"
    session.taught(v, M, card["card_id"])
    session._cl_open(v, {"module": M, "topic": card["topic"], "depth": "full"})
    nxt = session.next_card(v, M)
    assert nxt["kind"] in ("check", "teach") and nxt["cl"]
    assert session.cramlearn_start(v, [M], 60)["kind"] in ("check", "teach")
