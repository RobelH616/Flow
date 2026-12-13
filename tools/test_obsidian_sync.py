"""The Obsidian layer (§8e): tools/obsidian_sync.py and obsidian_migrate.py on a temp vault."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mistakes  # noqa: E402
import obsidian_migrate  # noqa: E402
import obsidian_sync as osync  # noqa: E402

D0 = dt.date(2026, 12, 1)
NOTE = """---\r\nmodule: CA\r\ntags:\r\n  - concept\r\n  - mastery/weak\r\nmastery: 40\r\n---\r\n# Two's Complement\r\n\r\nMy own words here.\r\n\r\n## Gaps\r\n-\r\n\r\n## Flashcards\r\n#flashcards\r\nQ::A\r\n"""


def vault(tmp_path):
    n = tmp_path / "Modules" / "CA" / "Concepts" / "Two's Complement.md"
    n.parent.mkdir(parents=True)
    n.write_bytes(NOTE.encode())
    (tmp_path / "Modules" / "CA" / "Concepts" / "Overflow.md").write_text("---\ntags: [concept]\n---\n# Overflow\n", encoding="utf-8")
    lec = tmp_path / "Modules" / "CA" / "Lectures" / "L01 Numbers.md"
    lec.parent.mkdir(parents=True)
    lec.write_text("---\nweek: 1\n---\n# L01\n\n## Concepts covered\n- [[Two's Complement]]\n- [[Overflow]]\n", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "types.json").write_text(json.dumps({"types": {"count": "text", "aliases": "aliases"}}), encoding="utf-8")
    return n


def add(v, concept="Two's Complement", slug="carry-out-means-overflow", conf="", day=D0):
    return mistakes.add(v, concept, f"Is 0111+0001 an overflow? ({concept}{day})", "No", "Yes", "concept", why="used the carry-out",
                        misconception=slug, confidence=conf, today=day)


def test_crlf_and_text_outside_markers_kept_and_quiet_rewrites(tmp_path):
    n = vault(tmp_path)
    add(tmp_path)
    osync.sync(tmp_path)
    raw = n.read_bytes().decode()
    assert "\r\n" in raw and "\n" not in raw.replace("\r\n", "")
    assert "My own words here.\r\n" in raw and "Q::A" in raw and "open_mistakes: 1" in raw
    assert "<!-- app:start my-misconceptions -->" in raw and raw.index("## My misconceptions") < raw.index("## Flashcards")
    m0 = n.stat().st_mtime_ns
    for _ in range(10):
        osync.sync(tmp_path)
    assert n.stat().st_mtime_ns == m0                                  # nothing changed: nothing written


def test_misconception_note_only_at_count_two_or_a_confident_error(tmp_path):
    vault(tmp_path)
    add(tmp_path)
    osync.sync(tmp_path)
    assert not list((tmp_path / "Learning" / "Misconceptions").glob("*.md"))
    add(tmp_path, concept="Overflow", day=D0 + dt.timedelta(days=1))   # the same wrong idea in another topic
    osync.sync(tmp_path)
    notes = list((tmp_path / "Learning" / "Misconceptions").glob("*.md"))
    assert len(notes) == 1
    d = osync.read_props(notes[0].read_text(encoding="utf-8"))
    assert d["count"] == 2 and d["mc_id"] == "carry-out-means-overflow" and d["status"] == "active"
    add(tmp_path, slug="zero-has-two-forms", conf="sure")
    osync.sync(tmp_path)
    assert len(list((tmp_path / "Learning" / "Misconceptions").glob("*.md"))) == 2
    assert "Carry out means overflow" in (tmp_path / "Learning" / "Top Traps.md").read_text(encoding="utf-8")


def test_my_status_honoured_and_expires_on_a_later_wrong_answer(tmp_path):
    vault(tmp_path)
    a = add(tmp_path, conf="sure")
    osync.sync(tmp_path)
    p = next((tmp_path / "Learning" / "Misconceptions").glob("*.md"))
    p.write_text(osync.set_keys(p.read_text(encoding="utf-8"), {"my_status": "fixed"}), encoding="utf-8")
    osync.sync(tmp_path)
    rec = mistakes.load(tmp_path)[0]
    assert rec["my_status"] == "fixed" and not mistakes.retest_due(rec, dt.date.today())
    mistakes.result(tmp_path, a["id"], False, today=dt.date.today() + dt.timedelta(days=1))
    osync.sync(tmp_path)
    assert mistakes.load(tmp_path)[0]["my_status"] == ""                # evidence beats the override
    assert "got it wrong again" in p.read_text(encoding="utf-8")


def test_hand_set_status_becomes_my_status(tmp_path):
    vault(tmp_path)
    add(tmp_path, conf="sure")
    osync.sync(tmp_path)
    p = next((tmp_path / "Learning" / "Misconceptions").glob("*.md"))
    p.write_text(osync.set_keys(p.read_text(encoding="utf-8"), {"status": "fixed"}), encoding="utf-8")
    r = osync.sync(tmp_path)
    d = osync.read_props(p.read_text(encoding="utf-8"))
    assert d["my_status"] == "fixed" and d["status"] == "active" and r["conflicts"]


def test_types_merge_keeps_existing_types(tmp_path):
    vault(tmp_path)
    osync.sync(tmp_path)
    t = json.loads((tmp_path / ".obsidian" / "types.json").read_text(encoding="utf-8"))["types"]
    assert t["count"] == "text" and t["aliases"] == "aliases" and t["est"] == "number" and t["focus"] == "checkbox"


def test_dry_run_migration_writes_nothing_and_apply_is_idempotent(tmp_path):
    n = vault(tmp_path)
    add(tmp_path, conf="sure")
    before = n.read_bytes()
    r = obsidian_migrate.run(tmp_path)
    assert r["would_write"] and n.read_bytes() == before and not (tmp_path / "Learning").exists()
    r = obsidian_migrate.run(tmp_path, apply=True)
    assert r["backup"] and Path(r["backup"]).exists() and (tmp_path / "Learning" / "Learning.base").exists()
    assert obsidian_migrate.run(tmp_path)["would_write"] == []
    lec = (tmp_path / "Modules" / "CA" / "Lectures" / "L01 Numbers.md").read_text(encoding="utf-8")
    assert "concepts: [\"[[Two's Complement]]\", \"[[Overflow]]\"]" in lec


def test_base_parses_and_every_formula_used_is_defined(tmp_path):
    import re
    import yaml
    b = yaml.safe_load(osync.BASE)
    used = set(re.findall(r"formula\.(\w+)", osync.BASE))
    assert used <= set(b["formulas"]) and {v["name"] for v in b["views"]} >= {"Weak now", "Here", "Study queue", "Lecture coverage"}


def test_focus_and_skip_read_back(tmp_path):
    n = vault(tmp_path)
    n.write_text(osync.set_keys(n.read_text(encoding="utf-8"), {"focus": True}), encoding="utf-8")
    o = (tmp_path / "Modules" / "CA" / "Concepts" / "Overflow.md")
    o.write_text(osync.set_keys(o.read_text(encoding="utf-8"), {"skip": True, "my_confidence": 70}), encoding="utf-8")
    r = osync.read_overrides(tmp_path)
    assert r["focus"] == {"Two's Complement"} and r["skip"] == {"Overflow"} and r["my_confidence"] == {"Overflow": 70}


def test_mastery_tag_works_with_block_lists_and_deepen_and_note_items_ignore_blocks(tmp_path):
    import mastery
    import note_items
    n = vault(tmp_path)
    mastery.update(tmp_path, "Two's Complement", 95, absolute=True)
    t = n.read_text(encoding="utf-8")
    assert "  - mastery/strong" in t and "mastery/weak" not in t
    txt = "## Explanation\n- Real idea about carries\n<!-- app:start exam-traps -->\n- Check: the sign bit\n<!-- app:end exam-traps -->\n"
    assert all("sign bit" not in i["label"] for i in note_items.items(txt))


def test_the_app_blocks_dont_change_a_notes_hash(tmp_path):
    from flow import ideas
    n = vault(tmp_path)
    before = ideas.content_hash(n.read_text(encoding="utf-8"))
    add(tmp_path, conf="sure")
    osync.sync(tmp_path)
    assert "my-misconceptions" in n.read_text(encoding="utf-8")
    assert ideas.content_hash(n.read_text(encoding="utf-8")) == before   # cached explanations stay valid
