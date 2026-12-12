"""Run: uvx --with python-frontmatter --with fsrs==6.3.2 --with sympy pytest -q tools/test_flow_answers.py

Flow's typed answers: each is marked by computer (no AI), its key is computed or found on the lecture page before a
generated one is kept, and the key never reaches the page before answering."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flow import answers, cards  # noqa: E402

PAGE = ("Use git add to stage the file. Then run git commit -m \"message\" to record it.\n"
        "git add notes.txt\ngit commit -m \"first\"\ngit push origin main\n"
        "A primary key uniquely identifies each row of a table.")


def test_cloze_all_some_none():
    c = {"type": "cloze", "text": "A {{1}} key uniquely identifies each {{2}} of a table.", "blanks": [["primary"], ["row", "record"]]}
    assert answers.grade(c, ["Primary", "record"])["score"] == 2
    assert answers.grade(c, ["primary", "column"])["score"] == 1
    assert answers.grade(c, ["foreign", "column"])["score"] == 0
    assert answers.verify(c, PAGE)
    assert not answers.verify(c | {"blanks": [["secondary"], ["row"]]}, PAGE)   # filled-in text isn't on the page


def test_parsons_key_from_the_page_and_shown_shuffled():
    c = {"type": "parsons", "prompt": "Stage, commit, push.", "order": ["git add notes.txt", "git commit -m \"first\"", "git push origin main"]}
    assert answers.verify(c, PAGE)
    assert not answers.verify(c | {"order": c["order"] + ["git pull --rebase"]}, PAGE)
    card = cards.typed_card(c, {"id": "i1", "topic": "Git"}, "[course ✓: x p.1]")
    assert card["lines"] != c["order"] and sorted(card["lines"]) == sorted(c["order"])
    pub = cards.public(card)
    assert "order" not in pub and "expected" not in pub
    assert answers.grade(card, c["order"])["score"] == 2
    assert answers.grade(card, [c["order"][0], c["order"][2], c["order"][1]])["score"] == 0


def test_sql_runs_both_queries_read_only():
    schema = "CREATE TABLE t(name TEXT, age INT); INSERT INTO t VALUES ('a', 20), ('b', 30), ('c', 40);"
    c = {"type": "sql", "schema": schema, "expected_query": "SELECT name FROM t WHERE age > 25"}
    assert answers.verify(c, "")
    assert answers.grade(c, "select name from t where age >= 30")["score"] == 2
    assert answers.grade(c, "SELECT name FROM t")["score"] == 0
    assert answers.grade(c, "DELETE FROM t")["score"] == 0                 # not allowed: read only
    assert answers.grade(c, "ATTACH DATABASE 'x.db' AS x")["score"] == 0
    o = c | {"expected_query": "SELECT name FROM t ORDER BY age DESC"}
    assert answers.grade(o, "SELECT name FROM t ORDER BY age")["score"] == 1
    assert "public" not in cards.public(c) and "expected_query" not in cards.public(c)


def test_maths_by_equivalence_and_unreadable_goes_to_the_ai():
    c = {"type": "maths", "prompt": "Simplify 2/4", "expected": "1/2"}
    assert answers.grade(c, "0.5")["score"] >= 1
    assert answers.grade(c, "2/4")["score"] >= 1
    assert answers.grade(c, "1/3")["score"] == 0
    assert answers.grade(c, "a half, roughly") is None


def test_boolean_and_truth_table_keys_are_computed():
    b = {"type": "boolean", "prompt": "Simplify", "expected": "a + b"}
    assert answers.grade(b, "a + a'b")["score"] == 2
    assert answers.grade(b, "ab")["score"] == 0
    t = {"type": "truthtable", "expression": "a b'", "vars": ["a", "b"]}
    assert answers.table_key(t) == [0, 0, 1, 0]
    assert answers.grade(t, ["0", "0", "1", "0"])["score"] == 2
    assert answers.grade(t, "0011")["score"] < 2
    assert answers.verify(t, "")


def test_trace_cards_from_the_lecture_code():
    card = cards.trace_card({"id": "abc", "topic": "Selection Sort"})
    assert card and card["type"] == "trace" and card["steps_expected"] >= 1
    import algo_check as ac
    right = [" ".join(ac._key(s)) for s in ac.trace(card["alg"], card["data"], None, "code")["steps"]]
    assert answers.grade(card, right)["score"] == 2
    assert answers.grade(card, ["1 2 3"])["score"] == 0
    assert cards.trace_card({"id": "x", "topic": "Recursion"}) is None


def test_generated_pack_keeps_only_trusted_typed_checks():
    entry = {"topic": "Git", "ideas": [{"id": "i1", "label": "staging"}, {"id": "i2", "label": "keys"}]}
    hits = [{"text": PAGE, "file": "git.md", "page": 1, "path": "Modules/x/git.md"}]
    raw = {"ideas": [
        {"id": "i1", "teach": ["t"], "reteach": ["r"], "checks": [], "excerpt": 1, "quote": "Use git add to stage the file",
         "typed": {"type": "parsons", "prompt": "Order these", "order": ["git add notes.txt", "git commit -m \"first\"", "git push origin main"]}},
        {"id": "i2", "teach": ["t"], "reteach": ["r"], "checks": [], "excerpt": 1, "quote": "A primary key uniquely identifies each row",
         "typed": {"type": "cloze", "prompt": "Fill in", "text": "A {{1}} key identifies nothing.", "blanks": [["primary"]]}}]}
    out = cards.verify_pack(raw, hits, entry)
    assert out["i1"]["typed"]["type"] == "parsons"
    assert out["i2"]["typed"] is None                                     # its filled-in sentence isn't on the page


def test_typed_answer_is_marked_at_once_and_logged(tmp_path):
    import json
    import mistakes
    import results
    import test_flow as tf
    from flow import ideas, session
    tf.setup_function(None)
    session.GRADER = None   # a typed answer must not need the AI grader at all
    v = tf.make_vault(tmp_path)
    entry = ideas.module_ideas(v, tf.M)[1]           # Capture Groups: no bank questions
    idea = entry["ideas"][0]
    f = cards.pack_file(v, tf.M, entry["topic"])
    f.parent.mkdir(parents=True, exist_ok=True)
    schema = "CREATE TABLE t(name TEXT, age INT); INSERT INTO t VALUES ('a', 20), ('b', 30);"
    f.write_text(json.dumps({"version": 2, "hash": entry["hash"], "ideas": {idea["id"]: {
        "teach": ["t"], "reteach": ["r"], "predict": None, "checks": [], "verified": True, "tag": "[course ✓: x p.1]",
        "typed": {"type": "sql", "prompt": "Names of people over 25", "schema": schema,
                  "expected_query": "SELECT name FROM t WHERE age > 25"}}}}), encoding="utf-8")
    pool = cards.checks_for(v, tf.M, entry, idea, [])
    assert pool[0]["type"] == "sql"
    card = session._serve(pool[0] | {"kind": "check"}, tf.M, "learn")
    assert "expected_query" not in card and card["schema"]
    assert session.sql_preview(card["card_id"], "SELECT count(*) FROM t")["rows"] == [[2]]
    out = session.answer(v, tf.M, card["card_id"], "SELECT name FROM t", seconds=20)
    assert out["feedback"]["status"] == "done" and out["feedback"]["correct"] is False   # marked now, no waiting
    row = results.load(v)[-1]
    assert row["type"] == "code" and row["source"] == "flow-learn" and row["marks"] == 0
    assert any(m["concept"] == entry["topic"] for m in mistakes.load(v))
