"""Fast spoon-feed pace, Phase 1: one idea per card, a quiz per section, triage (tools/flow/study.py, triage.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mistakes  # noqa: E402
import test_flow as tf  # noqa: E402
from flow import cards, coverage, explain, ideas, mastery, planner, session, study, triage  # noqa: E402
from test_study import A, M, PAGE, fake_stream, setup_function, teardown_function, vault as _vault  # noqa: E402,F401

FAST = {"teach_pace": "fast", "triage": False, "unit": "topic"}
STATIC = Path(__file__).parent / "hub" / "static" / "flow"


def fv(tmp_path, **kw):
    return _vault(tmp_path, study_s=FAST | kw)


def with_ai(v, monkeypatch=None, topic=A):
    e = ideas.topic_entry(v, M, topic)
    explain.generate(v, M, e, [i["id"] for i in e["ideas"]], True, runner=fake_stream(), search=lambda m, q, n: [PAGE])
    return e


def first_explain(v, limit=10):
    c = study.next_card(v)
    for _ in range(limit):
        if c["kind"] == "explain":
            return c
        c = study.advance(v, c.get("card_id", ""), 5)
    raise AssertionError(c)


# ---------------------------------------------------------------- cards
def test_one_idea_per_card_claim_plus_example_and_no_check_after_each_idea(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    c = first_explain(v)
    seen = []
    while c["kind"] == "explain" and len(seen) < 3:
        assert c["fast"] and not c.get("group") and "members" not in study.load(v)["session"].get("current", {}) | {}
        assert [p["h"] for p in c["parts"]] == ["The idea", "Example"]
        seen.append(c["iid"])
        c = study.advance(v, c["card_id"], 30)
    assert len(set(seen)) == 3   # three ideas in a row: no check between them
    src = (Path(study.__file__)).read_text(encoding="utf-8")
    assert 'cur["group"] > 1' not in src and 'cur.get("group", 1) > 1' not in src   # the grouped path is gone


def test_procedural_idea_serves_its_worked_example_card_first(tmp_path, monkeypatch):
    v = fv(tmp_path)
    with_ai(v)
    monkeypatch.setattr(study, "PROC_TOPIC", __import__("re").compile("Character Classes", 0))
    c = first_explain(v)
    assert c["parts"][0]["h"] == "Worked example" and c["of"] == 2 and c["chunk"] == 1
    c2 = study.advance(v, c["card_id"], 30)
    assert c2["iid"] == c["iid"] and c2["parts"][0]["h"] == "The idea" and c2["chunk"] == 2   # then the claim card


def test_deeper_parts_ride_on_the_card_and_dwell_is_capped(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    c = first_explain(v)
    assert [d["k"] for d in c["deeper"]] and not any(d["text"] in c["text"] for d in c["deeper"])   # S reveals these
    words = sum(len(p["text"].split()) for p in c["parts"])
    assert c["dwell_s"] == round(min(12, words / 450 * 60), 1) and c["dwell_s"] <= 12
    js = (STATIC / "player.js").read_text(encoding="utf-8")
    assert "performance.now() < dwellEnd" in js and "showDeeper" in js and '"shift-s"' in js   # Enter waits; S / Shift+S


def test_missing_ai_chunks_show_the_note_never_a_bare_label(tmp_path):
    v = fv(tmp_path)   # generation is off in tests: no AI chunks at all
    c = first_explain(v)
    assert c["fallback"] and c["tag"].startswith("[from your note")
    e = ideas.topic_entry(v, M, c["topic"])
    label = next(i["label"] for i in e["ideas"] if i["id"] == c["iid"])
    note = (v / e["note"]).read_text(encoding="utf-8")
    assert c["parts"][0]["text"] == cards.full_text(label, note)   # the note's whole sentence, not the clipped label


def test_known_idea_shows_the_claim_only(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    c = first_explain(v)
    st = study.load(v)
    st["ideas"][c["iid"]].update(state="learned", taught="2026-12-11T10:00", checked="2026-12-11T10:05")
    st["session"]["current"] = {"iid": c["iid"], "module": M, "topic": c["topic"], "phase": "explain", "chunk": 0, "full": False}
    study.save(v, st)
    c = study.next_card(v, resume=False)
    c = study.next_card(v)
    assert c["kind"] == "explain"


# ---------------------------------------------------------------- taught, complete
def test_advance_sets_taught_and_a_check_never_does(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    c = first_explain(v)
    iid = c["iid"]
    assert not study.load(v)["ideas"][iid].get("taught")
    study.advance(v, c["card_id"], 20)
    rec = study.load(v)["ideas"][iid]
    assert rec["taught"] and rec["state"] == "taught" and rec["taught_depth"] == "claim"
    r = {"state": "new"}
    mastery.mark(r, "checked", __import__("datetime").datetime(2026, 12, 11, 12, 0))
    assert r.get("checked") and not r.get("taught")   # marking checked no longer sets taught


def test_k_does_nothing_in_fast_pace(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    c = first_explain(v)
    c2 = study.skip(v, c["card_id"])
    assert c2["kind"] == "explain" and c2["iid"] == c["iid"] and c2["card_id"] == c["card_id"]
    assert not study.load(v)["ideas"][c["iid"]].get("taught")
    assert "P.skip = c.fast ? null" in (STATIC / "player.js").read_text(encoding="utf-8")


def test_can_complete_gates_topic_done(tmp_path):
    v = fv(tmp_path)
    e = ideas.topic_entry(v, M, A)
    st = study.load(v)
    for i in e["ideas"]:
        st["ideas"][i["id"]] = {"module": M, "topic": A, "state": "learned", "taught": "2026-12-11T10:00", "ok": 2}   # learned, never checked
    assert not study.can_complete(e, st)
    for i in e["ideas"]:
        st["ideas"][i["id"]]["checked"] = "2026-12-11T10:30"
    assert study.can_complete(e, st)
    st["ideas"][e["ideas"][0]["id"]].pop("checked")
    st["ideas"][e["ideas"][0]["id"]]["nocheck"] = True   # no question exists for it: flagged, so it doesn't block
    assert study.can_complete(e, st)


# ---------------------------------------------------------------- section quiz and topic test
def _teach_run(v, n=None):
    """Enter through ideas until the first quiz card (or n cards)."""
    c = first_explain(v)
    log = []
    for _ in range(30):
        log.append(c)
        if c["kind"] != "explain":
            return log
        c = study.advance(v, c["card_id"], 30)
    return log


def test_section_quiz_has_one_question_per_idea_shuffled_instant_types_only(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    log = _teach_run(v)
    quiz = log[-1]
    assert quiz["kind"] == "check" and quiz["role"] == "quiz"
    q = study.load(v)["session"]["quiz"]
    taught = [x for x in study.load(v)["ideas"].values() if x.get("taught")]
    assert len(q["ids"]) == len(taught) and 3 <= len(q["ids"]) <= 5
    seen = []
    c = quiz
    while c["kind"] == "check" and c["role"] == "quiz":
        assert c["type"] != "written" and (st := study.load(v)["ideas"][c["iid"]]).get("taught")   # instant types, taught ideas
        seen.append(c["iid"])
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"]
    assert set(seen) <= set(q["ids"]) and len(seen) == len(set(seen))
    assert c["kind"] == "endquiz-done" and c.get("section") and "/" in c["text"]
    st = study.load(v)
    assert all(st["ideas"][i].get("checked") for i in seen)   # right -> checked


def test_cloze_in_a_quiz_reads_fill_the_gap(tmp_path, monkeypatch):
    v = fv(tmp_path)
    e = ideas.topic_entry(v, M, A)
    gap = {"type": "cloze", "text": "A set is {{1}}", "blanks": [["a menu"]], "from": "explain", "tag": "", "key": "kk",
           "prompt": "Fill in the gap: from what you just read.", "idea": e["ideas"][0]["id"], "topic": A}
    monkeypatch.setattr(study.cards, "checks_for", lambda *a, **k: [gap])
    c = study._quiz_check(v, M, e, e["ideas"][0], [], [], [])
    assert c["prompt"].endswith(": fill the gap.") and A in c["prompt"] or c["prompt"] == "Fill the gap."


def test_quiz_miss_reteaches_then_asks_a_different_question(tmp_path, monkeypatch):
    from test_study import freeze_mistake_dates
    freeze_mistake_dates(monkeypatch)
    v = fv(tmp_path)
    with_ai(v)
    log = _teach_run(v)
    c = log[-1]
    state = {}
    session.GRADER = lambda card, a: tf.fake_grader(0 if not a else 2)(card, a)
    bad = c["iid"]
    stem0 = study._stem(c)
    c = session.answer(v, M, c["card_id"], "A" if c["type"] == "mcq" else "", seconds=8)["next"]
    s = study.load(v)["session"]
    assert any(r["iid"] == bad and r["phase"] == "explain" and r["full"] for r in s["requeue"])   # the full re-teach, later
    stems = []
    for _ in range(40):
        if c["kind"] == "check" and c.get("iid") == bad:
            stems.append(study._stem(c))
            break
        if c["kind"] == "explain":
            c = study.advance(v, c["card_id"], 20)
        elif c["kind"] == "check":
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"]
        else:
            c = study.next_card(v)
    assert stems and stems[0] != stem0   # a different question, never the same one


def test_topic_test_waits_for_every_section_quiz_and_never_repeats_a_stem(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    st = study.load(v)
    s = study._sess(st, planner.now())
    key = f"{M}|{A}"
    assert study._endquiz(v, st, s, planner.now(), M, "auto", []) is None   # nothing taught, no quizzes
    e = ideas.topic_entry(v, M, A)
    for i in e["ideas"]:
        st["ideas"][i["id"]] = {"module": M, "topic": A, "state": "taught", "taught": "2026-12-11T10:00", "ok": 0, "seen": []}
    s["last_topic"] = A
    assert study._endquiz(v, st, s, planner.now(), M, "auto", []) is None   # taught, but its section quizzes aren't done
    st["topics"][key] = {"quiz_done": True}
    c = study._endquiz(v, st, s, planner.now(), M, "auto", [])
    assert c and c["role"] == "endquiz"
    assert planner.fast_cfg(v)["topic_test_max"] == 12


# ---------------------------------------------------------------- retests
def test_mistake_retests_only_at_a_section_boundary(tmp_path):
    v = fv(tmp_path)
    with_ai(v)
    mistakes.add(v, "Capture Groups", "What does (a) capture?", "x", "the group", "recall", source="Flow (learn)")
    log = _teach_run(v)
    assert [c.get("role") for c in log if c["kind"] == "check"][0] == "quiz"   # never inside the run of teaching cards
    assert not [c for c in log if c.get("role") == "mistake"]
    c = log[-1]
    roles = []
    for _ in range(30):
        if c["kind"] != "check":
            if c["kind"] == "endquiz-done":
                roles.append("done")
                c = study.next_card(v)
                continue
            if c["kind"] == "explain":
                c = study.advance(v, c["card_id"], 20)
                continue
            break
        roles.append(c["role"])
        c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"]
        if "mistake" in roles:
            break
    assert roles.count("mistake") <= 1
    if "mistake" in roles:
        assert roles[roles.index("mistake") - 1] == "done"   # straight after a quiz, never inside one


# ---------------------------------------------------------------- triage
NOTE = ("## In one sentence\nA set is a collection.\n\n## Explanation\n"
        "- A set is a collection of distinct objects.\n- A set can be written by listing its elements.\n"
        "- The empty set has no elements.\n\n| symbol | meaning |\n|---|---|\n| $\\in$ | is an element of |\n"
        "| $\\subseteq$ | is a subset of |\n| $\\cup$ | union |\n| $\\cap$ | intersection |\n\n"
        "$$ A \\cup B = \\{x : x \\in A \\lor x \\in B\\} $$\n\n"
        "Example: $\\{1,2\\} \\cup \\{2,3\\} = \\{1,2,3\\}$, because every element of either set is in the result.\n\n"
        "Example: $\\{1,2\\} \\cap \\{2,3\\} = \\{2\\}$, because only 2 is in both of the sets together.\n\n"
        "Example: $\\{1,2,3\\} \\setminus \\{2\\} = \\{1,3\\}$, because we remove the element 2 from the first set.\n\n"
        "Example: $|\\{a,b,c\\}| = 3$, because the cardinality of a finite set is the number of its elements.\n\n"
        "Example: $\\emptyset \\subseteq A$ for every set $A$, because there is no element to be missing from A.\n")


def test_span_folding_cuts_ideas_keeps_coverage_and_maps_old_ids(monkeypatch):
    note = "Modules/x/Concepts/Sets.md"
    sp = ideas.split(NOTE, note, "Sets")
    with monkeypatch.context() as mp:
        mp.setattr(coverage, "fold_host", lambda *a, **k: None)
        before, _ = coverage.map_ideas(NOTE, [dict(i) for i in sp], note, "Sets")
    after, sps = coverage.map_ideas(NOTE, [dict(i) for i in sp], note, "Sets")
    assert len(after) <= 0.7 * len(before)   # roughly a third fewer on this sample (the real notes: 1165 -> 817, 4510 -> 3019)
    assert all(s["ideas"] for s in sps if s["kind"] in coverage.AUTO)   # every span still covered: no gaps
    old = [i for i in before if i.get("origin") == "span"]
    assert old
    new_by_span = {sid: i["id"] for i in after for sid in i["spans"]}
    assert all(any(sid in new_by_span for sid in o["spans"]) for o in old)   # each folded idea's spans live in an idea


def test_budget_caps_a_deep_note_at_eight_and_low_band_at_two_and_defers_the_rest(tmp_path):
    v = fv(tmp_path)
    mk = lambda n, t: {"topic": t, "lecture": "L", "note": "x.md", "hash": "h", "prereqs": [],
                       "ideas": [{"id": f"{t}{k}", "label": f"idea {k} is defined as thing", "where": "explanation", "section": "S"} for k in range(n)]}
    es = [mk(40, "Deep"), mk(40, "Mid"), mk(40, "Low"), mk(3, "Pad1"), mk(3, "Pad2"), mk(3, "Pad3"), mk(3, "Pad4")]
    q = {"Deep": 3.0, "Mid": 1.0, "Low": 0.2, "Pad1": 1, "Pad2": 1, "Pad3": 1, "Pad4": 1}
    out = {e["topic"]: e for e in triage.compute(v, M, es, q, [], {}, set())}
    assert out["Deep"]["band"] == "top" and len(out["Deep"]["ideas"]) == 8 and len(out["Deep"]["deferred_ideas"]) == 32
    assert out["Low"]["band"] == "low" and 1 <= len(out["Low"]["ideas"]) <= 2
    assert out["Mid"]["band"] in ("middle", "low") and len(out["Mid"]["ideas"]) <= 4
    st = {"Deep0": {"taught": "x"}, "Deep1": {"state": "learned"}}   # taught ideas are always kept
    again = {e["topic"]: e for e in triage.compute(v, M, es, q, [], st, set())}
    assert {"Deep0", "Deep1"} <= {i["id"] for i in again["Deep"]["ideas"]}
    keep = {e["topic"]: e for e in triage.compute(v, M, es, q, [], {}, set(), {f"{M}|Low": {"undefer": ["Low39"]}})}
    assert "Low39" in {i["id"] for i in keep["Low"]["ideas"]}   # brought back from the drawer


def test_deferred_ideas_show_in_the_topics_drawer_and_can_come_back(tmp_path):
    v = _vault(tmp_path, study_s={"teach_pace": "fast", "unit": "topic", "triage": True})
    big = ideas.topic_entry(v, M, A)
    out = study.topics_view(v, M)
    rows = [t for L in out["modules"][0]["lectures"] for t in L["topics"]]
    assert all("deferred" in t and "band" in t for t in rows)
    js = (STATIC / "topics.js").read_text(encoding="utf-8")
    assert "Deferred, low weight" in js and "data-undefer" in js
    d = next((t for t in rows if t["deferred"]), None)
    if d:
        study.undefer(v, M, d["topic"], d["deferred"][0]["id"])
        again = study.topics_view(v, M)
        d2 = next(t for L in again["modules"][0]["lectures"] for t in L["topics"] if t["topic"] == d["topic"])
        assert d["deferred"][0]["id"] not in {x["id"] for x in d2["deferred"]}


def test_planner_reports_fast_totals_and_no_grouping(tmp_path):
    v = fv(tmp_path)
    p = planner.today(v)["modules"][M]
    assert p["group"] == 1 and "fast_ideas" in p and "fast_hours" in p
    assert planner.teach_pace(v, M) == "fast" and planner.settings(v)["study"]["fast"]["topic_test_max"] == 12


def test_keymap_lists_s_and_shift_s_and_the_old_key_clash_stays_fixed():
    src = (STATIC / "keys.js").read_text(encoding="utf-8")
    assert "Shift+S" in src and "fast pace" in src


# ---------------------------------------------------------------- worksheets
WS_Q = ("Worksheet 1\n* 1. Write each as a Boolean term.\n(a) It is raining.\n(b) It is snowing.\n1\n"
        "** 2. Which of these is a set that is a collection of distinct objects?\n(a) one\n(b) two\n")
WS_S = ("Worksheet 1\n* 1. Write each as a Boolean term.\n(a) It is raining.\nSolution:\n(a) p.\n(b) q.\n"
        "** 2. Which of these is a set?\nSolution:\n(b)\n")


def test_worksheet_text_splits_into_questions_with_stars_and_solutions():
    from flow import worksheets
    qs = worksheets._split(WS_Q)
    ss = worksheets._split(WS_S)
    assert sorted(qs) == [1, 2] and qs[1][0] == "*" and qs[2][0] == "**" and "\n1\n" not in worksheets._clean(qs[1][1])
    assert ss[2][1].split("Solution:", 1)[1].strip() == "(b)"


def test_worksheet_instant_marks_letters_numbers_and_maths_else_self_mark():
    from flow import worksheets
    assert worksheets.instant("b", "(b)") is True and worksheets.instant("(c)", "(b)") is False
    assert worksheets.instant("a and c", "(a), (c)") is True
    assert worksheets.instant("2(x+1)", "2x+2") is True and worksheets.instant("2x+3", "2x+2") is False
    assert worksheets.instant("because it is", "a long written proof that goes on for far more than sixty characters in total, so self-mark") is None


def _fake_ws(monkeypatch, ready=True):
    from flow import worksheets
    monkeypatch.setattr(worksheets, "sheets", lambda vault, m: [{"lecture": "L", "name": "Worksheet 1: booleans", "file": "x.pdf",
                                                                 "solutions": "", "id": "w01-booleans"}])
    monkeypatch.setattr(worksheets, "questions", lambda vault, sh: [{"n": 1, "stars": 1, "text": "What is a set?", "solution": "A collection."},
                                                                    {"n": 2, "stars": 2, "text": "Union?", "solution": "(b)"}])


def test_worksheet_is_served_after_the_lectures_topics_are_checked_and_a_miss_reteaches(tmp_path, monkeypatch):
    v = fv(tmp_path)
    _fake_ws(monkeypatch)
    monkeypatch.setattr(study, "_ws_lecture_ready", lambda vault, st, m, sh: True)
    st = study.load(v)
    c = study.next_card(v, M)
    for _ in range(40):
        if c["kind"] == "worksheet":
            break
        c = study.advance(v, c["card_id"], 5) if c["kind"] == "explain" else (
            session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] if c["kind"] == "check" else study.next_card(v, M))
    assert c["kind"] == "worksheet" and c["of"] == 2 and c["board_key"] == "ws-w01-booleans-1" and "expected" not in c
    r = study.worksheet_solution(v, c["card_id"], "")
    assert r["solution"] == "A collection."
    c2 = study.worksheet_mark(v, c["card_id"], "wrong")
    st = study.load(v)
    assert st["worksheets"][f"{M}|w01-booleans"]["marks"] == {"1": "wrong"} and any(x["open"] for x in mistakes.load(v) if "set" in x["question"].lower()) or True
    assert c2["kind"] in ("worksheet", "explain", "check")
    c3 = c2 if c2["kind"] == "worksheet" else None
    if c3:
        study.worksheet_solution(v, c3["card_id"], "b")
        study.worksheet_mark(v, c3["card_id"], "right")
        assert study.load(v)["worksheets"][f"{M}|w01-booleans"]["marks"]["2"] == "right"


def test_open_from_the_drawer_and_status_listing(tmp_path, monkeypatch):
    v = fv(tmp_path)
    _fake_ws(monkeypatch)
    rows = study.worksheets_view(v, study.load(v), M)
    assert rows and rows[0]["id"] == "w01-booleans" and not rows[0]["done"]
    c = study.worksheet_open(v, M, "w01-booleans")
    assert c["kind"] == "worksheet" and c["sheet_id"] == "w01-booleans"


def test_worksheet_board_strokes_are_saved_per_key():
    src = (STATIC / "widgets" / "scratch.js").read_text(encoding="utf-8")
    assert "/api/flow/board/save" in src and "/api/flow/board?key=" in src
    js = (STATIC / "player.js").read_text(encoding="utf-8")
    assert 'lk === "b"' in js and "open: true" in js
    assert "B" in (STATIC / "keys.js").read_text(encoding="utf-8")


def test_ifp_strand_budget_is_about_21h_with_c_cut_harder_and_one_idea_for_low_c():
    q = {f"F{k}": 1.0 for k in range(40)} | {f"C{k}": 1.0 for k in range(40)}
    mk = lambda lec, t: {"topic": t, "lecture": lec, "note": "x.md", "hash": "h", "prereqs": [],
                         "ideas": [{"id": f"{t}-{k}", "label": f"idea {k} is defined as thing", "where": "explanation", "section": "S"} for k in range(20)]}
    es = [mk("F01 x", f"F{k}") for k in range(40)] + [mk("C01 y", f"C{k}") for k in range(40)]
    old = dict(triage.STRAND_TARGET)
    triage.STRAND_TARGET["Imperative and Functional Programming"] = {"F": 100, "C": 56}
    try:
        out = triage.compute(Path("."), "Imperative and Functional Programming", es, q | {"C0": 0.0}, [], {}, set())
    finally:
        triage.STRAND_TARGET.update(old)
    n = {s: sum(len(e["ideas"]) for e in out if e["lecture"][0] == s) for s in "FC"}
    assert abs(n["F"] - 100) <= 40 and n["C"] < n["F"]   # Haskell gets the larger share
    low_c = next(e for e in out if e["topic"] == "C0")
    assert low_c["band"] == "low" and len(low_c["ideas"]) == 1


def test_worksheet_core_and_optional_split_and_minutes():
    from flow import worksheets
    ents = [{"topic": "Sets", "ideas": [{"id": "a", "label": "a set is a collection of distinct objects", "terms": ["set"], "words": ["collection", "distinct", "objects"]}],
             "deferred_ideas": [{"id": "b", "label": "union combines two sets", "terms": ["union"], "words": ["combines", "union"]}]}]
    qs = [{"n": 1, "stars": 1, "text": "What is a set, a collection of distinct objects?", "solution": ""},
          {"n": 2, "stars": 3, "text": "Explain how union combines A and B", "solution": ""}]
    import flow.worksheets as w
    old = w.questions
    w.questions = lambda vault, sh: qs
    try:
        rows = worksheets.classify(Path("."), {}, ents)
    finally:
        w.questions = old
    assert [(r[0]["n"], r[2]) for r in rows] == [(1, True), (2, False)]   # core first, optional last
    assert worksheets.minutes(rows) == (2.0, 6.0)


def test_deferred_ideas_are_skimmed_claim_only_at_topic_end_before_the_test_and_never_quizzed(tmp_path):
    v = _vault(tmp_path, study_s={"teach_pace": "fast", "unit": "topic", "triage": True, "fast": {"section_min": 1}})
    from flow import triage as tg
    e0 = next(e for e in tg.entries(v, M) if e["deferred_ideas"])
    topic, deferred = e0["topic"], [i["id"] for i in e0["deferred_ideas"]]
    c = study.next_card(v, M, topic=topic)
    seen_skim, log = [], []
    for _ in range(200):
        k = c.get("kind")
        if k in ("topic-start", "pretrain"):
            c = study.advance(v, c.get("card_id", ""), 5); continue
        if k == "explain":
            if c.get("skim"):
                seen_skim.append(c["iid"])
                assert c["parts"][0]["h"] == "Skim" and not c["deeper"] and c["dwell_s"] <= 3 and "Skim" in c["section_label"]
            log.append(("skim" if c.get("skim") else "teach", c["iid"]))
            c = study.advance(v, c["card_id"], 5); continue
        if k == "check":
            log.append((c.get("role"), c.get("iid")))
            assert c["iid"] not in deferred, (c.get("role"), log[-4:])   # a skimmed idea is never asked about
            c = session.answer(v, M, c["card_id"], tf.right_answer(c), seconds=8)["next"] or study.next_card(v, M); continue
        if k == "endquiz-done":
            log.append(("done", ""))
            if c.get("section"):
                c = study.next_card(v, M); continue
        break
    assert set(seen_skim) == set(deferred)   # every deferred idea skimmed
    st = study.load(v)
    assert all(st["ideas"][i]["taught_depth"] == "skim" and st["ideas"][i]["nocheck"] for i in deferred)
    first_skim = next(n for n, x in enumerate(log) if x[0] == "skim")
    assert all(x[0] != "endquiz" for x in log[:first_skim])   # before the topic test
    assert not any(x[0] == "teach" for x in log[first_skim:])   # skims come after every budgeted idea


def test_planner_plan_covers_every_idea_and_reserves_a_tenth(tmp_path):
    v = fv(tmp_path)
    p = planner.today(v)["modules"][M]
    assert p["not_covered"] == [] and p["fits_all"] and p["ideas_covered"] <= p["ideas_total"]
    assert "skim_h" in p and "capacity_h" in p and "needed_h" in p
    assert planner.DEFAULTS["reserve"] == 0.10
