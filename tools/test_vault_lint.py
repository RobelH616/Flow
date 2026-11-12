import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import vault_lint


TODAY = dt.date(2026, 11, 15)


def put(vault, name, text=""):
    path = vault / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_link_forms_and_broken(tmp_path):
    put(tmp_path, "Target.md")
    put(tmp_path, "folder/Named.md")
    put(tmp_path, "image.png", "x")
    put(tmp_path, "Source.md", """[[Target]] [[Target|alias]] [[Target#Heading]] [[Target#^block]]
[[folder/Named]] ![[image.png]] [go](folder/Named.md)
[[Missing]] [[Missing|alias]] [[Missing#Heading]] [[Missing#^block]] [[folder/Missing]] ![[missing.png]] [bad](nope.md)""")
    got = vault_lint.lint(tmp_path, TODAY)
    assert [(x["link"], x["line"]) for x in got["broken"]] == [
        ("Missing", 3), ("Missing|alias", 3), ("Missing#Heading", 3),
        ("Missing#^block", 3), ("folder/Missing", 3), ("missing.png", 3), ("nope.md", 3)]


def test_code_comments_folder_case_and_excluded_targets(tmp_path):
    put(tmp_path, "A.md", "```\n[[No]]\n``` `[[No2]]` <!-- [[No3]] -->\n[[CONCEPTS/Thing]] [[Coding/hidden]]")
    put(tmp_path, "Modules/M/Concepts/Thing.md")
    put(tmp_path, "Coding/hidden.md")
    got = vault_lint.lint(tmp_path, TODAY)
    assert got["notes"] == 2
    assert got["broken"] == []


def test_orphans_self_links_and_stale_sources(tmp_path):
    old = put(tmp_path, "Modules/M/Concepts/Old.md", "[[Old]]")
    put(tmp_path, "Modules/M/Lectures/Linked.md")
    put(tmp_path, "Library/Notes/Library.md")
    put(tmp_path, "Saved/Explanations/Saved.md")
    put(tmp_path, "Ref.md", "[[Linked]]")
    fresh = put(tmp_path, "Modules/M/Concepts/Fresh.md", "---\nupdated: 2026-11-10\n---")
    stamp = dt.datetime(2025, 1, 1).timestamp()
    os.utime(old, (stamp, stamp)); os.utime(fresh, (stamp, stamp))
    got = vault_lint.lint(tmp_path, TODAY, stale_days=120)
    assert [x["note"] for x in got["orphans"]] == ["Library/Notes/Library.md", "Modules/M/Concepts/Fresh.md", "Modules/M/Concepts/Old.md", "Saved/Explanations/Saved.md"]
    assert [(x["note"], x["updated"]) for x in got["stale"]] == [("Modules/M/Concepts/Old.md", "2025-01-01")]


def test_read_only_no_new_files(tmp_path):
    path = put(tmp_path, "Modules/M/Concepts/A.md", "[[#Heading]] [[{{placeholder}}]]")
    before = {p.relative_to(tmp_path): (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    vault_lint.lint(tmp_path, TODAY)
    after = {p.relative_to(tmp_path): (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before
    assert path.exists()
