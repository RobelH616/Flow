"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with sympy pytest -q tools/test_flow_coverage.py

§8c: every line of a note and every slide page maps to an idea (or is a listed gap), ids survive rebuilds,
the four mastery stages, Read mode, the Source drawer, old links -> Flow, Find inside Flow."""
import datetime as dt
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "hub"))
import test_flow as tf  # noqa: E402
from flow import coverage, ideas, mastery, planner, reader, study  # noqa: E402
from test_study import Clock, vault as study_vault  # noqa: E402

M = tf.M
A = "Character Classes and Anchors"

EVERY_KIND = """---
module: Software Tools
lecture: "[[W03 Regular Expressions]]"
prereqs: []
tags: [concept]
---
# Character Classes and Anchors

## In one sentence
Brackets match one character; anchors pin a match to a place.

## Explanation
A regular expression describes a set of strings. Each part of it matches some text in order.
- **Bracket Expressions `[...]`**: Matches exactly one character from the set.
  - a nested point folds into its parent bullet
- **Start Anchor `^`**: Anchors the match to the start of a line.

1. Read the pattern left to right.
2. Match each piece against the text.

| Pattern | Matches |
|---|---|
| `[abc]` | one of a, b, c |

```
grep '^From' mbox
```

$$ L = \\{a, b\\} $$

> [!tip] Remember the caret has two meanings.

## Example
Matching `^[A-Z]` against "Hello" succeeds because H is uppercase at the start.

## How it's examined
Usually as an MCQ asking which strings a pattern matches.

## Non-examinable history
Ken Thompson put regular expressions into QED in the 1960s.

## Gaps
- 2026-12-10: something (tutor)

## Flashcards
#flashcards
What does `^` do outside brackets?::Anchors to the start of a line.
"""

GAP_FIRST = EVERY_KIND.replace("## Example\n", "## Notation\n$$ x^2 $$\n\n## Example\n")


def mk(tmp_path, note=EVERY_KIND, pages=None, stage="pages"):
    v = tf.make_vault(tmp_path)
    (v / "Modules" / M / "Concepts" / f"{A}.md").write_text(note, encoding="utf-8")
    lec = v / "Modules" / M / "Lectures" / "W03 Regular Expressions.md"
    lec.write_text(lec.read_text(encoding="utf-8").replace('order: "W03"', 'order: "W03"\nsource: "the source named \'w03_s.pdf\'"'), encoding="utf-8")
    src = v / "Modules" / M / "Sources"
    src.mkdir(parents=True, exist_ok=True)
    (src / "w03_s.pdf").write_bytes(b"%PDF-1.4 test")
    db = v / ".hub" / "course_index.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(db)
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS pages USING fts5(module UNINDEXED, path UNINDEXED, page UNINDEXED, text)")
    for page, text in (pages or []):
        c.execute("INSERT INTO pages VALUES (?,?,?,?)", (M, f"Modules/{M}/Sources/w03_s.pdf", page, text))
    c.commit()
    c.close()
    ideas._memo.clear()
    ideas.STAMP_TTL = 0
    return v


SLIDE_BRACKET = ("Bracket expressions: a bracket expression matches exactly one character from the set listed inside "
                 "the brackets, for example [a-z0-9] matches one lowercase letter or digit in the text being searched.")
SLIDE_OFFTOPIC = ("Locale collation orders and POSIX equivalence classes determine how ranges behave under different "
                  "language settings, which changes results on some systems when sorting multilingual inputs quietly.")


def setup_function(_):
    ideas.STAMP_TTL = 0
    planner.CLOCK = Clock(dt.datetime(2026, 12, 11, 14, 0))
    planner._memo.clear()


def teardown_function(_):
    planner.CLOCK = None


# ---------------------------------------------------------------- spans and the coverage map
def test_every_span_kind_maps_and_volatile_sections_are_not_spans():
    sps = coverage.spans(EVERY_KIND)
    kinds = {s["kind"] for s in sps}
    assert {"heading", "sentence", "bullet", "step", "table_row", "code", "example", "examined", "other", "summary"} <= kinds
    assert not any("something (tutor)" in s["text"] or "::" in s["text"] for s in sps)   # Gaps / Flashcards
    bullet = next(s for s in sps if "Bracket Expressions" in s["text"])
    assert "nested point" in bullet["text"]   # sub-bullets fold into their parent
    assert not any(s["kind"] == "table_row" and "Pattern" in s["text"] for s in sps)   # header row skipped
    assert all(s["nonexam"] for s in sps if "Thompson" in s["text"])
    text = EVERY_KIND.split("\n---\n", 1)[1]
    for s in sps:   # offsets point at the span in the body
        if s["kind"] != "heading":
            assert text[s["start"]:s["end"]].strip()[:12] == s["text"].strip()[:12]


def test_coverage_has_no_gaps_when_every_kind_is_taught(tmp_path):
    v = mk(tmp_path)
    cov = coverage.build(v, M)
    t = cov["topics"][A]
    assert t["gaps"] == [] and t["pct"] == 100
    e = ideas.topic_entry(v, M, A)
    assert any(i["origin"] == "span" and i["where"] == "example" for i in e["ideas"])
    assert e["nonexam_ideas"] and not any("Thompson" in i["label"] for i in e["ideas"])   # out of the counts


def test_unmapped_display_maths_and_unmatched_slide_are_gaps_and_fix_clears_them(tmp_path, monkeypatch):
    v = mk(tmp_path, GAP_FIRST, pages=[(1, "Regular expressions"), (2, SLIDE_BRACKET), (3, SLIDE_OFFTOPIC)])
    from flow import explain
    monkeypatch.setattr(explain, "request", lambda *a, **k: "off")
    cov = coverage.build(v, M)
    t = cov["topics"][A]
    slide_gaps = [g for g in t["gaps"] if "#p=" in g]
    note_gaps = [g for g in t["gaps"] if "#p=" not in g]
    assert slide_gaps == [f"Modules/{M}/Sources/w03_s.pdf#p=3"]   # p.1 is trivial, p.2 is anchored
    assert len(note_gaps) == 1 and t["pct"] < 100
    anchored = next(s for s in t["slides"] if s["page"] == 2)
    assert anchored["ideas"]
    for g in t["gaps"]:
        assert coverage.fix(v, M, A, "gap", g)["ok"]
    cov = coverage.build(v, M)
    assert cov["topics"][A]["gaps"] == [] and cov["topics"][A]["pct"] == 100
    e = ideas.topic_entry(v, M, A)
    assert {i["origin"] for i in e["ideas"]} >= {"slide", "manual"}
    a = coverage.audit(v, M, cov)
    assert not a["gaps"] and {x["idea"] for x in a["no_teach"]}   # nothing generated in tests: every idea listed


def test_rebuild_keeps_ids_marks_changed_adds_new_and_retires_deleted(tmp_path):
    v = mk(tmp_path)
    old = {i["label"]: i for i in ideas.topic_entry(v, M, A)["ideas"]}
    start = next(i for k, i in old.items() if "Start Anchor" in k)
    br = next(i for k, i in old.items() if "Bracket Expressions" in k)
    st = study.load(v)
    st["ideas"][start["id"]] = study._idea_rec(M, A, state="learned", taught="2026-12-10T10:00", checked="2026-12-10T10:05")
    st["ideas"][br["id"]] = study._idea_rec(M, A, state="learned", taught="2026-12-10T10:00", checked="2026-12-10T10:05")
    study.save(v, st)
    f = v / "Modules" / M / "Concepts" / f"{A}.md"
    t = f.read_text(encoding="utf-8")
    t = t.replace("Anchors the match to the start of a line.", "Anchors the match to the very start of a line.")
    t = t.replace('## Example\nMatching `^[A-Z]` against "Hello" succeeds because H is uppercase at the start.\n', "")
    t = t.replace("- **Start Anchor", "- **End Anchor `$`**: Anchors the match to the end of a line.\n- **Start Anchor")
    f.write_text(t, encoding="utf-8")
    new = ideas.topic_entry(v, M, A)["ideas"]
    by = {i["id"]: i for i in new}
    assert by[br["id"]]["status"] == "same"                               # unchanged: same id, stages kept
    assert by[start["id"]]["status"] == "changed" and by[start["id"]]["changed_at"]
    s = mastery.stages(study.load(v)["ideas"][start["id"]], by[start["id"]])
    assert s["taught"] and not s["checked"]                                # reworded: checked again
    assert mastery.stages(study.load(v)["ideas"][br["id"]], by[br["id"]])["checked"]
    assert any("End Anchor" in i["label"] and i["status"] == "new" for i in new)
    assert ideas.retired(v, M)                                              # the deleted step


def test_old_learn_ids_carry_over():
    note = EVERY_KIND
    old = ideas.idea_id(f"Modules/{M}/Concepts/{A}.md", next(i["label"] for i in ideas.note_items.items(note)), "explanation")
    new = [i["id"] for i in coverage.map_ideas(note, ideas.split(note, f"Modules/{M}/Concepts/{A}.md", A), f"Modules/{M}/Concepts/{A}.md", A)[0]]
    assert old in new


# ---------------------------------------------------------------- mastery stages
def test_retained_needs_a_later_study_day_and_again_decays():
    rec = {}
    t = dt.datetime(2026, 12, 11, 23, 0)
    mastery.mark(rec, "taught", t)
    mastery.mark(rec, "checked", t)
    assert not mastery.mark(rec, "retained", dt.datetime(2026, 12, 12, 3, 30))   # before 04:00: still the same study day
    assert mastery.mark(rec, "retained", dt.datetime(2026, 12, 12, 4, 30))
    rec["mixed"] = "2026-12-12T05:00"
    mastery.decay(rec)
    assert not rec.get("retained") and not rec.get("mixed") and rec["checked"]


def test_fully_learned_only_when_every_condition_holds(tmp_path):
    v = mk(tmp_path)
    e = ideas.topic_entry(v, M, A)
    st = {"ideas": {i["id"]: {"taught": "a", "checked": "b", "retained": "c", "mixed": "d"} for i in e["ideas"]}}
    cov = coverage.build(v, M)
    assert mastery.topic_status(e, st, cov)["fully_learned"]
    assert not mastery.topic_status(e, st, cov, {"no_check": [{"topic": A, "idea": e["ideas"][0]["id"]}]})["fully_learned"]
    st["ideas"][e["ideas"][0]["id"]].pop("mixed")
    s = mastery.topic_status(e, st, cov)
    assert not s["fully_learned"] and s["header"].startswith(f"taught {len(e['ideas'])}/{len(e['ideas'])}")


def test_no_check_is_detected(tmp_path, monkeypatch):
    v = mk(tmp_path)
    from flow import cards
    monkeypatch.setattr(cards, "checks_for", lambda *a, **k: [])
    a = coverage.audit(v, M, write=False)
    assert len(a["no_check"]) == len(ideas.topic_entry(v, M, A)["ideas"]) + len(ideas.topic_entry(v, M, "Capture Groups")["ideas"])


# ---------------------------------------------------------------- Read mode, Source drawer
def test_read_mode_marks_taught_and_puts_each_check_after_its_last_span(tmp_path):
    v = study_vault(tmp_path)
    r = reader.read_view(v, M, A)
    e = ideas.topic_entry(v, M, A)
    pos = {s["sid"]: k for k, s in enumerate(r["spans"])}
    for i in e["ideas"]:
        if i["spans"]:
            last = max(pos[s] for s in i["spans"] if s in pos)
            assert i["id"] in r["spans"][last]["checks"]   # its check comes straight after its last span
    for s in r["spans"]:
        reader.seen(v, M, A, s["sid"])
    r2 = reader.read_view(v, M, A)
    assert all(s["seen"] for s in r2["spans"])
    st = study.load(v)
    assert all(st["ideas"][i["id"]].get("taught") for i in e["ideas"] if i["spans"])
    c = reader.read_check(v, M, A, e["ideas"][0]["id"])
    assert c["kind"] == "check" and c["role"] == "readcheck"


def test_source_drawer_highlights_the_note_lines(tmp_path):
    v = mk(tmp_path, pages=[(2, SLIDE_BRACKET)])
    coverage.build(v, M)
    e = ideas.topic_entry(v, M, A)
    br = next(i for i in e["ideas"] if "Bracket Expressions" in i["label"])
    s = reader.source(v, M, br["id"])
    hl = [x for x in s["note"]["spans"] if x["highlight"]]
    assert hl and "Bracket Expressions" in hl[0]["md"] and any(not x["highlight"] for x in s["note"]["spans"])
    f = reader.source(v, M, file=f"Modules/{M}/Sources/w03_s.pdf", page=2)   # the page opens at the idea it's mapped to
    assert f["mapped"] and f["slides"][0]["page"] == 2 and f["slides"][0]["png"].startswith("/api/flow/slide.png")
    assert reader.source(v, M, file=f"Modules/{M}/Sources/w03_s.pdf", page=9)["mapped"] is False


# ---------------------------------------------------------------- old links -> Flow
def test_every_old_link_form_resolves(tmp_path):
    v = mk(tmp_path)
    note = f"Modules/{M}/Concepts/{A}.md"
    q = lambda s: s.replace(" ", "%20")
    assert reader.resolve(v, f"#/topic?path={q(note)}") == f"#/flow?module={q(M)}&topic={q(A)}&view=read"
    src = reader.resolve(v, f"#/note?path={q(note)}&line=17")
    assert "view=source" in src and "&idea=" in src
    assert "view=read" in reader.resolve(v, f"#/note?path={q(f'Modules/{M}/Lectures/W03 Regular Expressions.md')}")
    assert "view=source&file=" in reader.resolve(v, f"#/read?path={q(f'Modules/{M}/Sources/w03_s.pdf')}&page=4")
    assert reader.resolve(v, "#/home") == "#/flow" and reader.resolve(v, "#/") == "#/flow"
    for old in ("#/drill", "#/papers", "#/note?path=Saved/x.md", "#/cards", "#/schedule"):
        assert reader.resolve(v, old).startswith("#/legacy/")


def test_flow_never_links_to_the_old_topic_or_note_pages():
    root = Path(__file__).parent / "hub" / "static" / "flow"
    for f in root.glob("*.js"):
        t = f.read_text(encoding="utf-8")
        assert "#/legacy/topic" not in t and "#/legacy/note" not in t, f.name


def test_find_ideas_have_flow_links(tmp_path):
    v = mk(tmp_path)
    hits = ideas.find(v, M, "bracket expressions")
    assert hits and all(h["href"].startswith("#/flow?") for h in hits)


def test_ai_slide_check_anchors_covered_pages_and_turns_real_gaps_into_ideas(tmp_path):
    from flow import slide_check
    v = mk(tmp_path, pages=[(1, "Regular expressions"), (3, SLIDE_OFFTOPIC), (4, "Anchors recap: ^ and $ " * 6)])
    cov = coverage.build(v, M)
    gaps = [g for t in cov["topics"].values() for g in t["gaps"] if "#p=" in g]
    assert len(gaps) == 2
    groups = slide_check.pending(v, M)
    assert sum(len(g["pages"]) for g in groups) == 2 and groups[0]["ideas"]
    seen = {}

    def fake(system, prompt):
        seen["prompt"] = prompt
        yield '{"page":1,"verdict":"gap","ideas":[],"summary":"Locale settings change how bracket ranges behave."}\n'
        yield '{"page":2,"verdict":"covered","ideas":[1],"summary":""}\n'
        yield {"total_cost_usd": 0.01}
    s = slide_check.run(v, M, runner=fake, log=lambda *_: None)
    assert s["gap"] == 1 and s["covered"] == 1 and "Ideas the student will be taught" in seen["prompt"]
    cov = coverage.build(v, M)
    assert not [g for t in cov["topics"].values() for g in t["gaps"] if "#p=" in g]
    labels = [i["label"] for e in ideas.module_ideas(v, M) for i in e["ideas"]]
    assert "Locale settings change how bracket ranges behave." in labels
    assert slide_check.run(v, M, runner=fake)["pages"] == 0          # checked once; a changed page is checked again
