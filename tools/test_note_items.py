"""Run: uvx pytest -q tools/test_note_items.py

2026-12-07: an explanation of Unix Pipelines and Redirection covered stderr/tee/pipefail but none of the note's text
utilities, then Test me asked about sort/uniq/wc -l. The checklist must list every item, and coverage must see the gap."""
import note_items

NOTE = """# Unix Pipelines and Redirection

## Explanation
Streams:
- **Output Redirection**: `command > file` overwrites; `command >> file` appends `stdout`.
- **Pipes**: `cmd1 | cmd2` routes `stdout` into `stdin`.
- **Process Substitution & Heredoc**: `<(command)` as a file; `<<<"string"` into `stdin`.
- **Core Text Utilities**:
  - `cat`: Output file contents.
  - `sort`: Sort lines.
  - `uniq`: Filter adjacent duplicates (preceded by `sort`).
  - `wc -l`: Count lines.

## Common mistakes
Using `uniq` on unsorted input.

## Flashcards
#flashcards
What is the difference between '>' and '>>'?::'>' overwrites, '>>' appends.
Which utility compares two files line-by-line?::diff.
"""


def test_every_item_listed_with_identifying_terms():
    its = note_items.items(NOTE)
    terms = [i["terms"] for i in its]
    assert ["cat"] in terms and ["sort"] in terms and ["uniq"] in terms and ["wc"] in terms
    assert any(set(t) == {">", ">>"} for t in terms)
    assert any("<(" in t and "<<<" in t for t in terms)
    assert not any(i["label"].startswith("**Core Text Utilities**") for i in its)   # a heading bullet is not an item
    assert any(t == ["diff"] for t in terms)          # a flashcard naming something new is an item
    assert not any(i["where"] == "flashcard" and set(i["terms"]) <= {">", ">>"} for i in its)   # a repeat is not


def test_coverage_sees_what_an_explanation_skipped(tmp_path):
    c = tmp_path / "Modules" / "Software Tools" / "Concepts"
    c.mkdir(parents=True)
    (c / "Unix Pipelines and Redirection.md").write_text(NOTE, encoding="utf-8")
    e = tmp_path / "Saved" / "Explanations"
    e.mkdir(parents=True)
    (e / "Unix Pipelines and Redirection.md").write_text(
        "## 2026-12-07 20:40 · Teach me\n`>` overwrites and `>>` appends; `2>&1` and `tee` and a category of pipes `|`.\n"
        "**Covered from your note:** cat, sort, uniq, wc\n**Check later:** sort before uniq\n", encoding="utf-8")
    cov = note_items.coverage("Unix Pipelines and Redirection", tmp_path)
    missing = " ".join(cov["not_explained"])
    for t in ("`cat`", "`sort`", "`uniq`", "`wc -l`", "<(command)", "diff"):
        assert t in missing, t        # "category" isn't `cat`; the Covered/Check later lines don't count
    assert any("Output Redirection" in x for x in cov["explained"]) and any("Pipes" in x for x in cov["explained"])
    p = note_items.checklist_prompt("Unix Pipelines and Redirection", tmp_path)
    assert "Cover EVERY item" in p and "`wc -l`" in p and "Covered from your note:" in p and "No question at the end" in p
