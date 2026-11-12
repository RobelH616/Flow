"""Source tags checked when a job finishes, the vault health endpoint, and the tutor's level block.
Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_borrowed_hub.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub  # noqa: E402
import source_tags  # noqa: E402

client = hub.app.test_client()
PAGES = {("lec-03.pdf", 21): "Karnaugh maps: axes are in Gray code order."}


def job(result, **kw):
    return {"id": "j1", "title": "t", "prompt": "", "kind": "chat", "result": result, "checks": [], "log": [], "chat_id": "c1"} | kw


def test_ask_course_output_marks_its_pages_as_verified_and_tags_are_checked(monkeypatch):
    monkeypatch.setattr(source_tags, "index_lookup", lambda module="": lambda f, p: PAGES.get((Path(f).name.lower(), p)))
    monkeypatch.setattr(hub, "modules", lambda: [])
    j = job("")
    hub.handle_event(j, {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": 'python tools/ask_course.py "q" --module "CA"'}}]}})
    hub.handle_event(j, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "tu1", "content":
        "VERIFIED (lecture files, 1/1 quotes checked word-for-word, 2026-11-15 10:00) · saved to [[x]]\n\nans\n\nSOURCES:\n[1] lec-03.pdf p.21: axes are in Gray code order"}]}})
    assert j["_verified"] == [["lec-03.pdf", 21]] and j["checks"] == [{"ok": True, "sources": 1}]
    j["result"] = "[course: lec-03.pdf p.21] Gray code order.\n\n[course: lec-09.pdf p.4] Invented.\n\n[added] Background."
    monkeypatch.setitem(hub.JOBS, "j1", j)
    hub.check_source_tags(j)
    assert j["result"].startswith("[course ✓: lec-03.pdf p.21] Gray code order.")
    assert "[generated: the cited source (lec-09.pdf p.4) is not in your lecture files] Invented." in j["result"]
    assert (j["sources"]["verified"], j["sources"]["missing"], j["sources"]["added"]) == (1, 1, 1)


def test_a_page_verified_earlier_in_the_same_chat_still_counts(monkeypatch):
    monkeypatch.setattr(source_tags, "index_lookup", lambda module="": lambda f, p: PAGES.get((Path(f).name.lower(), p)))
    monkeypatch.setattr(hub, "modules", lambda: [])
    earlier = job("old", id="j0", _verified=[["lec-03.pdf", 21]])
    now = job("[course: lec-03.pdf p.21] Again.", id="j2")
    other = job("[course: lec-03.pdf p.21] Elsewhere.", id="j3", chat_id="c2")
    for j in (earlier, now, other):
        monkeypatch.setitem(hub.JOBS, j["id"], j)
    hub.check_source_tags(now)
    hub.check_source_tags(other)
    assert now["result"].startswith("[course ✓:") and other["result"].startswith("[course: lec-03.pdf p.21]")


def test_an_answer_without_tags_is_left_exactly_as_it_was():
    j = job("Plain answer with [a link](#/cards) and [[A Note]].")
    hub.check_source_tags(j)
    assert j["result"] == "Plain answer with [a link](#/cards) and [[A Note]]." and "sources" not in j


def test_the_tutor_prompt_carries_the_tag_rule_and_the_maths_rule():
    assert "{SOURCE_RULE}" not in hub.TUTOR_PROMPT and "[course: <file> p.<N>" in hub.TUTOR_PROMPT
    assert "math_equiv.py" in hub.TUTOR_PROMPT and "--check check --recall" in hub.TUTOR_PROMPT
    s = hub.TUTOR_MODES["socratic"]
    for must in ("PLACEMENT", "One question per message", "2-3 failed attempts", "--check retest", "cli.py final", "just tell me"):
        assert must in s


def test_vault_health_reports_and_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "_lint_cache", {})
    d = tmp_path / "Modules" / "M" / "Concepts"
    d.mkdir(parents=True)
    (d / "A.md").write_text("# A\nSee [[B]] and [[Gone]] and [[Gone Too|x]].\n", encoding="utf-8")
    (d / "B.md").write_text("# B\n", encoding="utf-8")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    r = client.get("/api/vault-health").get_json()
    assert r["notes"] == 2 and r["broken_total"] == 2
    assert r["broken"] == [{"note": "Modules/M/Concepts/A.md", "links": [{"link": "Gone", "line": 2}, {"link": "Gone Too|x", "line": 2}]}]
    assert [o["note"] for o in r["orphans"]] == ["Modules/M/Concepts/A.md"]
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()} == before


def test_level_block_gives_the_map_and_due_retests(monkeypatch):
    import datetime as dt
    today = dt.date.today()
    topic = lambda last, now=0.9, **kw: {"module": "M", "prereqs": [], "now": now, "known": 0.9, "last": last, "fading": False,  # noqa: E731
                                         "due": last, "retention": now} | kw
    m = {"topics": {"Sets": topic(today.isoformat(), prereqs=["Logic"]), "Logic": topic((today - dt.timedelta(days=20)).isoformat()),
                    "Old One": topic((today - dt.timedelta(days=30)).isoformat(), now=0.5)},
         "levels": {"Sets": {"level": 3, "name": "can do with help", "need": "x", "why": ""},
                    "Logic": {"level": 4, "name": "independent", "need": "y", "why": ""},
                    "Old One": {"level": 3, "name": "can do with help", "need": "z", "why": ""}}}
    monkeypatch.setattr(hub, "learner_model", lambda: m)
    monkeypatch.setattr(hub.topic_history, "concepts_in", lambda msg: [])
    text = hub.level_context("teach me", "M", "Sets", "socratic")
    assert "Sets" in text and "3/5 can do with help" in text and "<- current focus" in text and "Logic" in text
    assert "Re-tests due" in text and "Old One (level 3, last checked 30 days ago)" in text
    assert hub.level_context("teach me", "M", "Sets", "project") == ""       # not a course-teaching mode
    assert "Re-tests due" not in hub.level_context("q", "M", "Sets", "exam")  # the map, but no surprise questions mid-exam
