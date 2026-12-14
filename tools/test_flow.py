"""Run: uvx --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/test_flow.py

Flow (Learn mode): ideas with stable ids, cards that never leak answers, the quote check on generated packs,
server-side records with the right evidence kind, and the teach -> check -> re-ask -> boss round loop."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mistakes  # noqa: E402
import results  # noqa: E402
from flow import cards, grade, ideas, record, session  # noqa: E402
from learner import events  # noqa: E402

M = "Software Tools"

NOTE_A = """---
module: Software Tools
lecture: "[[W03 Regular Expressions]]"
prereqs: []
tags: [concept]
---
# Character Classes and Anchors

## Explanation
Character classes and anchors:
- **Bracket Expressions `[...]`**: Matches exactly one character from the set (e.g., `[a-z0-9]`).
- **Negated Classes `[^...]`**: Matches any single character *not* in the set.
- **Start Anchor `^`**: Anchors the match to the start of a line.

## Common mistakes
Confusing `^` inside brackets (negation, e.g. `[^abc]`) with `^` at the start (line anchor).

## Flashcards
#flashcards
How do you anchor a regex match to the end of a line?::Using the '\\$' metacharacter at the end of the pattern.
"""

NOTE_B = """---
module: Software Tools
lecture: "[[W03 Regular Expressions]]"
prereqs: ["[[Character Classes and Anchors]]"]
tags: [concept]
---
# Capture Groups

## Explanation
- **Groups `( )`**: Parentheses group part of a pattern so a quantifier applies to all of it.
- **Backreferences `\\1`**: Refer back to the text the first group matched.
"""

LECTURE = """---
order: "W03"
---
# W03 Regular Expressions

## Concepts covered
- [[Character Classes and Anchors]]
- [[Capture Groups]]
"""


def bank_item(stem, answer, concepts, options, traps=None, difficulty=2):
    import hashlib
    from learner import bank
    it = {"concepts": concepts, "stem": stem, "options": options, "answer": answer, "explain": "Because.",
          "difficulty": difficulty, "source": {"file": "w03.pdf", "page": 2, "quote": "x"}, "module": M,
          "traps": traps or {}}
    it["id"] = hashlib.sha1(bank.plain(stem).encode()).hexdigest()[:10]
    return it


def make_vault(tmp_path: Path) -> Path:
    c = tmp_path / "Modules" / M / "Concepts"
    c.mkdir(parents=True)
    (c / "Character Classes and Anchors.md").write_text(NOTE_A, encoding="utf-8")
    (c / "Capture Groups.md").write_text(NOTE_B, encoding="utf-8")
    lec = tmp_path / "Modules" / M / "Lectures"
    lec.mkdir()
    (lec / "W03 Regular Expressions.md").write_text(LECTURE, encoding="utf-8")
    b = tmp_path / "Papers" / M / ".bank"
    b.mkdir(parents=True)
    items = [bank_item("What does the bracket expression [a-z] match?", "B", ["Character Classes and Anchors"],
                       {"A": "Any word", "B": "Exactly one lowercase letter", "C": "The literal text a-z", "D": "Nothing"},
                       traps={"A": {"why": "Brackets match ONE character.", "misconception": "bracket-matches-word",
                                    "category": "concept"}}, difficulty=3)]
    (b / "Question bank.json").write_text(json.dumps(items), encoding="utf-8")
    return tmp_path


def fake_grader(score):
    def g(card, answer):
        return {"score": score, "of": 2, "evidence": answer[:20], "missing": "" if score == 2 else "the key point",
                "misconception": "" if score == 2 else "wrong-idea", "feedback": "ok", "abstain": False, "votes": 2}
    return g


def setup_function(_):
    ideas.STAMP_TTL = 0
    session.PENDING.clear()
    session.RESULTS.clear()
    session.GRADER = fake_grader(2)
    session.RNG.seed(1)


# ---------------------------------------------------------------- ideas
def test_ideas_in_teaching_order_with_stable_ids(tmp_path):
    v = make_vault(tmp_path)
    tl = ideas.module_ideas(v, M)
    assert [t["topic"] for t in tl] == ["Character Classes and Anchors", "Capture Groups"]
    a = tl[0]["ideas"]
    labels = [i["label"] for i in a]
    assert any("Bracket Expressions" in x for x in labels) and any("Start Anchor" in x for x in labels)
    # the "e.g." sentence split is joined back into one common-mistake idea
    cm = [i for i in a if i["where"] == "common mistakes"]
    assert len(cm) == 1 and "line anchor" in cm[0]["label"]
    again = ideas.module_ideas(v, M)[0]["ideas"]   # from the cache now
    assert [i["id"] for i in again] == [i["id"] for i in a]
    assert len({i["id"] for i in a}) == len(a)


def test_poor_split_falls_back_to_the_notes_own_paragraphs(tmp_path):
    text = "# T\n\n## In one sentence\nA pipe connects the output of one program to the input of the next.\n"
    out = ideas.split(text, "Modules/X/Concepts/T.md", "T")
    assert out and out[0]["where"] == "summary" and "pipe connects" in out[0]["label"]


# ---------------------------------------------------------------- cards
def test_bank_first_and_answers_never_public(tmp_path):
    v = make_vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    from learner import bank
    items = bank.load(v, M)
    bracket = next(i for i in entry["ideas"] if "Bracket" in i["label"])
    pool = cards.checks_for(v, M, entry, bracket, items)
    assert pool[0]["type"] == "mcq"
    pub = cards.public(pool[0])
    assert "answer" not in json.dumps(pub["public"]) and "qid" not in pub
    written = next(c for c in pool if c["type"] == "written")
    assert "expected" not in cards.public(written)


def test_flashcard_idea_checks_against_the_notes_answer(tmp_path):
    v = make_vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    fc = [i for i in entry["ideas"] if i["where"] == "flashcard"]
    assert fc
    c = cards.note_check(fc[0], NOTE_A)
    assert c["prompt"].startswith("How do you anchor") and "$" in c["expected"]


def test_pack_keeps_checks_only_when_the_quote_is_on_the_page(tmp_path):
    v = make_vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    i1, i2 = entry["ideas"][0]["id"], entry["ideas"][1]["id"]
    hits = [{"path": "Modules/ST/Sources/w03.pdf", "file": "w03.pdf", "page": 4,
             "text": "A bracket expression matches exactly one character from the set listed inside it."}]
    raw = {"ideas": [
        {"id": i1, "teach": ["One char from the set."], "reteach": ["Think of a slot."], "excerpt": 1,
         "quote": "bracket expression matches exactly one character from the set",
         "checks": [{"prompt": "What does [abc] match?", "expected": "One of a, b or c.", "key_points": ["one char"]}]},
        {"id": i2, "teach": ["Made up."], "reteach": [], "excerpt": 1, "quote": "this sentence is not on the page at all",
         "checks": [{"prompt": "Q?", "expected": "A.", "key_points": []}]},
        {"id": "not-an-idea", "teach": ["x"], "reteach": [], "excerpt": 1, "quote": "", "checks": []}]}
    out = cards.verify_pack(raw, hits, entry)
    assert out[i1]["verified"] and out[i1]["checks"] and out[i1]["tag"] == "[course ✓: w03.pdf p.4]"
    assert not out[i2]["verified"] and out[i2]["checks"] == [] and out[i2]["tag"] == "[generated]"
    assert "not-an-idea" not in out


def test_make_pack_writes_a_cache_used_by_teach_cards(tmp_path):
    v = make_vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    page = "Anchors: the caret ^ anchors a match to the start of a line in grep patterns."
    hit = {"path": "Modules/ST/Sources/w03.pdf", "file": "w03.pdf", "page": 7, "text": page}
    start = next(i for i in entry["ideas"] if "Start Anchor" in i["label"])

    def caller(system, prompt, schema, model, timeout):
        assert "Start Anchor" in prompt and "w03.pdf p.7" in prompt
        return {"ideas": [{"id": start["id"], "teach": ["`^` = start of line."], "reteach": ["r"], "excerpt": 1,
                           "quote": "the caret ^ anchors a match to the start of a line", "checks": []}]}

    cards.make_pack(v, M, entry, caller=caller, search=lambda m, q, k: [hit])
    t = cards.teach_card(v, M, entry, start)
    assert t["from"] == "pack" and t["tag"].startswith("[course ✓") and t["lines"] == ["`^` = start of line."]
    other = next(i for i in entry["ideas"] if i["id"] != start["id"])
    assert cards.teach_card(v, M, entry, other)["from"] == "note"


# ---------------------------------------------------------------- grading
def test_blank_answer_scores_zero_without_a_call():
    g = grade.grade_written({"prompt": "q", "expected": "e"}, "idk", caller=lambda *a: 1 / 0)
    assert g["score"] == 0 and g["votes"] == 0


def test_disagreeing_votes_get_a_deciding_vote():
    calls = []

    def caller(system, prompt, schema, model):
        calls.append(model)
        n = len(calls)
        return {"score": 2 if n == 1 else (0 if n == 2 else 1), "abstain": False, "evidence": "", "missing": "",
                "misconception": "", "feedback": ""}
    g = grade.grade_written({"prompt": "q", "expected": "e"}, "my answer", caller=caller)
    assert len(calls) == 3 and calls[-1] == grade.DECIDER and g["score"] == 1


# ---------------------------------------------------------------- records + evidence kinds
def test_evidence_kind_for_flow_sources():
    assert events.kind_of("flow-learn") == "tutor"
    assert events.kind_of("flow-boss") == "drill" and events.kind_of("flow-testout") == "drill"
    assert events.kind_of("flow-boss-ask") == "tutor"
    assert record.how("boss", False) == ("flow-boss", "unprompted", "final")
    assert record.how("boss", True) == ("flow-boss-ask", "prompted", "final")
    assert record.how("learn", False) == ("flow-learn", "prompted", "check")


def test_written_wrong_answer_is_logged_and_becomes_a_mistake(tmp_path):
    v = make_vault(tmp_path)
    card = {"type": "written", "prompt": "What does [^a] match?", "expected": "One char that is not a.",
            "topic": "Character Classes and Anchors"}
    out = record.written(v, M, card, "lines without a", fake_grader(0)(card, "x"), "learn", seconds=12)
    row = results.load(v)[-1]
    assert row["type"] == "explain" and row["marks"] == 0 and row["of"] == 2 and row["source"] == "flow-learn"
    assert row["recall"] == "prompted" and row["check"] == "check"
    m = mistakes.load(v)[-1]
    assert m["id"] == out["mistake"]["id"] and m["misconception"] == "wrong-idea" and m["source"] == "Flow (learn)"


# ---------------------------------------------------------------- the Learn loop
def _walk(v, card, answer_for, limit=60):
    """Answer cards until the topic is cleared; returns the kinds seen."""
    seen = []
    for _ in range(limit):
        seen.append(card["kind"])
        if card["kind"] == "offer-testout":
            card = session.testout(v, M, card["topic"], False)
        elif card["kind"] == "teach":
            card = session.taught(v, M, card["card_id"])
        elif card["kind"] == "check":
            given = answer_for(card)
            out = session.answer(v, M, card["card_id"], given, seconds=5)
            card = out["next"]
        elif card["kind"] in ("cleared", "boss-failed", "wait", "empty"):
            return seen, card
    return seen, card


def right_answer(card):
    return "B" if card["type"] == "mcq" else "a correct answer"


def test_learn_a_topic_end_to_end_everything_logged(tmp_path):
    v = make_vault(tmp_path)
    card = session.next_card(v, M)
    assert card["kind"] == "offer-testout" and card["topic"] == "Character Classes and Anchors"
    seen, end = _walk(v, card, right_answer)
    assert end["kind"] == "cleared" and end["score"] >= 80 and end["next_topic"] == "Capture Groups"
    assert "teach" in seen and "check" in seen
    entry = ideas.module_ideas(v, M)[0]
    assert all(c["state"] == "done" for c in end["coverage"]) and len(end["coverage"]) == len(entry["ideas"])
    rows = results.load(v)
    assert rows and all(r["source"].startswith("flow-") for r in rows)
    assert any(r["source"] == "flow-boss" and r["check"] == "final" for r in rows)
    # next time it carries on with the next topic
    assert session.next_card(v, M)["topic"] == "Capture Groups"


def test_wrong_answer_reteaches_and_comes_back_with_a_different_question(tmp_path):
    v = make_vault(tmp_path)
    card = session.testout(v, M, "Character Classes and Anchors", False)
    card = session.taught(v, M, card["card_id"])          # teach idea 1 -> its check
    assert card["kind"] == "check"
    first_key = card.get("key")
    out = session.answer(v, M, card["card_id"], "A" if card["type"] == "mcq" else "wrong", seconds=5) \
        if card["type"] == "mcq" else None
    if out is None:
        session.GRADER = fake_grader(0)
        out = session.answer(v, M, card["card_id"], "wrong", seconds=5)
        session.GRADER = fake_grader(2)
    fb = out["feedback"]
    assert fb["correct"] is False and fb["reteach"] and fb["mistake"]
    st = session.load(v)["modules"][M]["topics"]["Character Classes and Anchors"]
    assert st["requeue"] and 2 <= st["requeue"][0]["after"] <= 5   # one tick used by serving the next card
    # walk on: the idea comes back as a re-ask with another question, and it's logged as a retest of the mistake
    card, reask = out["next"], None
    for _ in range(30):
        if card["kind"] == "check" and card.get("reask"):
            reask = card
            break
        card = (session.taught(v, M, card["card_id"]) if card["kind"] == "teach"
                else session.answer(v, M, card["card_id"], right_answer(card), seconds=5)["next"])
    assert reask and reask.get("key") != first_key
    session.answer(v, M, reask["card_id"], right_answer(reask), seconds=5)
    assert mistakes.load(v)[-1]["retests"]


def test_testout_all_right_clears_ideas_and_goes_to_boss(tmp_path):
    v = make_vault(tmp_path)
    card = session.testout(v, M, "Character Classes and Anchors", True)
    assert card["kind"] == "check" and card["mode"] == "testout"
    for _ in range(3):
        if card["kind"] != "check" or card["mode"] != "testout":
            break
        card = session.answer(v, M, card["card_id"], right_answer(card), seconds=5)["next"]
    assert card["kind"] == "check" and card.get("boss")
    rows = results.load(v)
    assert any(r["source"] == "flow-testout" and r["check"] == "placement" for r in rows)


def test_failed_boss_round_sends_missed_ideas_back(tmp_path):
    v = make_vault(tmp_path)
    session.GRADER = fake_grader(2)
    card = session.testout(v, M, "Character Classes and Anchors", True)
    while card["kind"] == "check" and card["mode"] == "testout":
        card = session.answer(v, M, card["card_id"], right_answer(card), seconds=5)["next"]
    session.GRADER = fake_grader(0)
    while card["kind"] == "check" and card.get("boss"):
        card = session.answer(v, M, card["card_id"], "D" if card["type"] == "mcq" else "no", seconds=5)["next"]
    assert card["kind"] == "boss-failed" and card["score"] < 80
    assert any(c["state"] != "done" for c in card["coverage"])


def test_expired_card_returns_the_current_one(tmp_path):
    v = make_vault(tmp_path)
    out = session.answer(v, M, "nope", "B")
    assert "error" in out and out["next"]["kind"] in ("offer-testout", "teach", "check")


def test_overview_reports_coverage_and_combo(tmp_path):
    v = make_vault(tmp_path)
    o = session.overview(v, M)
    assert o["topic"] == "Character Classes and Anchors" and o["topics"][0]["ideas"] >= 4
    assert all(c["state"] == "todo" for c in o["coverage"])


def test_one_bank_question_is_not_reused_for_several_ideas(tmp_path):
    v = make_vault(tmp_path)
    from learner import bank
    entry = ideas.module_ideas(v, M)[0]
    ts = {"ideas": {}}
    items = bank.load(v, M)
    keys = []
    for idea in entry["ideas"]:
        s = session._idea(ts, idea["id"])
        c = session._pick_check(v, M, entry, idea, s, items, False, ts)
        if c:
            s["asked"].append(c["key"])
            keys.append(c["key"])
    bank_keys = [k for k in keys if k == items[0]["id"]]
    assert len(bank_keys) <= 1


def test_quick_recall_instead_of_waiting_while_marks_are_out(tmp_path):
    v = make_vault(tmp_path)
    topic = "Character Classes and Anchors"
    entry = ideas.module_ideas(v, M)[0]
    st = session.load(v)
    ts = session._topic(session._mod(st, M), topic)
    ts["testout"] = "skipped"
    first, rest = entry["ideas"][0], entry["ideas"][1:]
    s = session._idea(ts, first["id"])
    s["cleared"] = s["taught"] = True
    for idea in rest:
        session._idea(ts, idea["id"])["taught"] = True
        session.PENDING[f"busy-{idea['id']}"] = {"module": M, "topic": topic, "idea": idea["id"], "grading": True}
    session.save(v, st)
    card = session.next_card(v, M)
    assert card["kind"] == "check" and card.get("recall") and session.PENDING[card["card_id"]]["idea"] == first["id"]
    session.PENDING.pop(card["card_id"])
    nxt = session.next_card(v, M)       # then another question on an idea whose mark is still out
    assert nxt["kind"] == "check" and not nxt.get("recall") and session.PENDING[nxt["card_id"]]["idea"] != first["id"]
    for _ in range(10):                 # until there is truly nothing left to ask: only then a wait
        session.PENDING.pop(nxt["card_id"], None)
        nxt = session.next_card(v, M)
        if nxt["kind"] == "wait":
            break
    assert nxt["kind"] == "wait"


def test_recording_a_mistake_keeps_the_cached_cards(tmp_path):
    v = make_vault(tmp_path)
    entry = ideas.module_ideas(v, M)[0]
    note = v / entry["note"]
    note.write_text(note.read_text(encoding="utf-8").replace("tags: [concept]", "mastery: 40\ntags: [concept]")
                    + "\n## Gaps\n- 2026-12-10: something (tutor)\n", encoding="utf-8")
    assert ideas.module_ideas(v, M)[0]["hash"] == entry["hash"]
    note.write_text(note.read_text(encoding="utf-8").replace("Anchors the match", "Pins the match"), encoding="utf-8")
    assert ideas.module_ideas(v, M)[0]["hash"] != entry["hash"]     # a real content change does count


# ---------------------------------------------------------------- Review mode (phase 3)
def _clear_first_topic(v):
    card = session.next_card(v, M)
    _, end = _walk(v, card, right_answer)
    assert end["kind"] == "cleared"


def test_grade_from_correctness_and_time():
    from flow import idea_srs
    assert idea_srs.grade_for(False, 3, "mcq") == "again"
    assert idea_srs.grade_for(True, 5, "mcq") == "easy"
    assert idea_srs.grade_for(True, 30, "mcq") == "good"
    assert idea_srs.grade_for(True, 200, "written") == "hard"


def test_cleared_ideas_enter_the_schedule_and_come_back_due(tmp_path):
    import datetime as dt
    from flow import idea_srs, review
    v = make_vault(tmp_path)
    _clear_first_topic(v)
    sched = idea_srs.Ideas(v)
    entry = ideas.module_ideas(v, M)[0]
    assert all(sched.has(i["id"]) for i in entry["ideas"])
    assert not sched.due(M)                       # just learnt: not due today
    later = lambda: dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=40)   # noqa: E731
    assert len(idea_srs.Ideas(v, now=later).due(M)) == len(entry["ideas"])
    # the learner model doesn't count the clearing twice (it was already a logged answer)
    assert not events.from_flow_ideas(v)


def _taught(v, topics=("Character Classes and Anchors", "Capture Groups")):
    """Study state saying every idea of these topics was taught and checked (Review only mixes taught, finished topics)."""
    from flow import ideas as _ideas, study as _study
    st = _study.load(v)
    for t in topics:
        for i in _ideas.topic_entry(v, M, t)["ideas"]:
            st["ideas"][i["id"]] = _study._idea_rec(M, t, state="learned", taught="2026-12-10T10:00", checked="2026-12-10T10:05")
    _study.save(v, st)


def test_review_queue_interleaves_and_records_each_kind_once(tmp_path, monkeypatch):
    import datetime as dt
    from flow import idea_srs, review
    v = make_vault(tmp_path)
    _clear_first_topic(v)
    _taught(v)
    # an open mistake due a retest, in another topic
    mistakes.add(v, "Capture Groups", "What does \1 refer to?", "the first char", "the first group's text", "concept",
                 source="test", module=M)
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=40)
    monkeypatch.setattr(review, "CLOCK", lambda: later)
    review.QUEUES.clear()
    s = session.review_start(v, M)
    assert s["kinds"].get("idea") and s["kinds"].get("mistake")
    rows_before = len(results.load(v))
    card, kinds = session.review_next(v, M), []
    for _ in range(40):
        if card["kind"] == "review-done":
            break
        assert "expected" not in card and "srs_card" not in card and "qid" not in card
        kinds.append(session.PENDING[card["card_id"]]["review_kind"])
        card = session.answer(v, M, card["card_id"], right_answer(card), seconds=5)["next"]
    assert card["kind"] == "review-done" and card["summary"]["done"] == len(kinds)
    assert kinds[:2] != ["idea", "idea"] or "mistake" not in kinds[2:]   # interleaved, not in blocks
    rev = idea_srs.reviews(v)
    assert any(r["grade"] == "easy" for r in rev)                       # fast and right
    rows = results.load(v)[rows_before:]
    assert all(r["source"] == "flow-review" and r["check"] == "retest" for r in rows)
    # each written idea review is counted by the idea log only, each MCQ by results.jsonl only
    written_ideas = sum(1 for r in rev if not r["logged"] and not r["review_id"].startswith("cleared-"))
    assert len(events.from_flow_ideas(v)) == written_ideas
    m = next(x for x in mistakes.load(v) if x["concept"] == "Capture Groups")
    assert m["retests"]


def test_due_flashcards_are_reviewed_through_the_deck(tmp_path, monkeypatch):
    import datetime as dt
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import srs
    from flow import review
    v = make_vault(tmp_path)
    _taught(v)
    d = srs.Deck(v)
    c = next(x for x in d.scan() if x["module"] == M)
    d.review(c, "good", "r1")
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=60)
    monkeypatch.setattr(review, "CLOCK", lambda: later)
    review.QUEUES.clear()
    card = session.review_next(v, M)
    assert session.PENDING[card["card_id"]]["review_kind"] == "card" and card["type"] == "written"
    out = session.answer(v, M, card["card_id"], "the dollar sign", seconds=10)
    assert out["feedback"]["fsrs_grade"] == "easy"
    log = [json.loads(x) for x in (v / "Progress" / "flashcards" / "reviews.jsonl").read_text().splitlines()]
    assert len([e for e in log if e["type"] == "review"]) == 2
    assert not results.load(v)                    # flashcards reach the model through their own log


# ---------------------------------------------------------------- Cram mode (phase 3)
def test_cram_bedtime_cuts_the_time():
    import datetime as dt
    from flow import cram_flow
    now = dt.datetime(2026, 12, 15, 22, 0)
    assert cram_flow.minutes_left(120, "23:00", now) == 60
    assert cram_flow.minutes_left(120, "01:00", now) == 120          # after midnight = the same night
    assert cram_flow.minutes_left(30, "", now) == 30


def test_cram_ranks_by_gain_and_runs_timed_blocks(tmp_path):
    from flow import cram_flow
    v = make_vault(tmp_path)
    r = cram_flow.rank(v, M)
    assert r and all(x["gain"] > 0 for x in r) and r == sorted(r, key=lambda x: -x["gain"])
    # "Character Classes" unlocks "Capture Groups": an untested prerequisite is boosted above it
    assert r[0]["topic"] == "Character Classes and Anchors"
    plan = session.cram_start(v, M, 60)
    assert plan["steps"] and plan["budget"] == 60
    card, seen = session.cram_next(v, M), []
    for _ in range(30):
        seen.append(card["kind"])
        if card["kind"] == "cram-done":
            break
        if card["kind"] == "check":
            assert "qid" not in card and card["cram"]["pace"] > 0
            if card["type"] == "written":
                session.GRADER = fake_grader(0)
            card = session.answer(v, M, card["card_id"], "A", seconds=200)["next"]   # wrong (answer is B), slow
            continue
        card = session.cram_next(v, M)
    assert "check" in seen and "cram-reteach" in seen and seen[-1] == "cram-done"
    # Capture Groups has no bank questions: it still gets written checks from the note, not just a read
    assert any(r["type"] == "explain" for r in results.load(v)) or "Capture Groups" not in [x["topic"] for x in session.cram_flow.rank(v, M)]
    rows = results.load(v)
    assert rows and all(r["source"] == "flow-cram" for r in rows)
    assert any(m["source"].startswith("Flow (cram)") for m in mistakes.load(v))


def test_cram_route_setup(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "hub"))
    import hub
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    make_vault(tmp_path)
    c = hub.app.test_client()
    s = c.get("/api/flow/cram/setup", query_string={"module": M}).get_json()
    assert s["bedtime"] and s["top"] and s["pace"] > 0
    assert c.post("/api/flow/cram/next", json={"module": "nope"}).get_json()["kind"] == "cram-setup"
