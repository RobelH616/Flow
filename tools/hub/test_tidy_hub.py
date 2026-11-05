"""Inbox only counts new uploads, wrong-folder slide links still open, explanations can be hidden on the hub only,
and problem sheets sit after the lecture they practise."""
import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
hub = importlib.import_module("hub")


def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "INBOX", tmp_path / "00 Inbox")
    monkeypatch.setattr(hub, "STATE", tmp_path / ".hub")
    monkeypatch.setattr(hub, "HIDDEN_EXPL", tmp_path / ".hub" / "hidden-explanations.json")
    (tmp_path / ".hub").mkdir()
    return hub.app.test_client()


def test_inbox_counts_only_new_files(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    inbox = tmp_path / "00 Inbox"
    inbox.mkdir()
    for n in ("a.png", "b.pdf"):
        (inbox / n).write_bytes(b"x")
    assert hub.inbox_files() == ["a.png", "b.pdf"]
    hub.file_away_inbox({"inbox_files": ["a.png", "b.pdf"]})
    assert hub.inbox_files() == []
    (inbox / "c.pdf").write_bytes(b"x")                 # the next upload counts just itself
    assert hub.inbox_files() == ["c.pdf"]
    assert len(list((inbox / ".processed").rglob("*.*"))) == 2


def test_wrong_folder_links_find_the_real_file(tmp_path, monkeypatch):
    client = setup(tmp_path, monkeypatch)
    real = tmp_path / "Modules" / "IFP" / "Sources" / "Imperative" / "COMS10016_01.pdf"
    real.parent.mkdir(parents=True)
    real.write_bytes(b"%PDF")
    assert hub.find_source("Modules/IFP/Sources/COMS10016_01.pdf") == "Modules/IFP/Sources/Imperative/COMS10016_01.pdf"
    fixed = hub.fix_file_links("see [p.13](/file/Modules/IFP/Sources/COMS10016_01.pdf#page=13)")
    assert fixed == "see [p.13](/file/Modules/IFP/Sources/Imperative/COMS10016_01.pdf#page=13)"
    r = client.get("/file/Modules/IFP/Sources/COMS10016_01.pdf")
    assert r.status_code == 302 and r.headers["Location"].endswith("/Imperative/COMS10016_01.pdf")
    assert client.get("/api/resolve-file?path=Modules/IFP/Sources/nope.pdf").get_json()["path"] is None


def test_hiding_an_explanation_keeps_it_in_obsidian(tmp_path, monkeypatch):
    client = setup(tmp_path, monkeypatch)
    f = tmp_path / "Saved" / "Explanations" / "Sets.md"
    f.parent.mkdir(parents=True)
    body = ("# Explanations: Sets\n\n## 2026-10-30 19:12 · Teach me\n> **You asked:**\n> what is a set\n\nA collection.\n\n"
            "## 2026-10-31 10:00 · Explanation\n> **You asked:**\n> why\n\nBecause.\n")
    f.write_text(body, encoding="utf-8")
    path = "Modules/CA/Concepts/Sets.md"
    items = client.get(f"/api/topic/explanations?path={path}").get_json()["items"]
    assert len(items) == 2 and not any(x["hidden"] for x in items)
    client.post("/api/topic/explanations/hide", json={"path": path, "id": items[0]["id"], "hidden": True})
    items = client.get(f"/api/topic/explanations?path={path}").get_json()["items"]
    assert [x["hidden"] for x in items] == [True, False]
    assert f.read_text(encoding="utf-8") == body      # nothing removed from the vault


def test_problem_sheets_follow_their_lecture(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    m = "Computer Architecture"
    (tmp_path / "Modules" / m / "Sources" / "Labs").mkdir(parents=True)
    (tmp_path / "Modules" / m / "Lectures").mkdir(parents=True)
    for f in ("lab-04_q.pdf", "lab-04_s.pdf"):
        (tmp_path / "Modules" / m / "Sources" / "Labs" / f).write_bytes(b"%PDF")
    for name, order, src in (("L03 Gates", "03", "lec-03"), ("L04 Sequential Logic", "04", "lec-04, lab-04_q, lab-04_s")):
        (tmp_path / "Modules" / m / "Lectures" / f"{name}.md").write_text(
            f"---\norder: \"{order}\"\nsource: \"{src}\"\n---\n# {name}\n## Concepts covered\n", encoding="utf-8")
    seq = hub.reading_order(m)
    kinds = [(s["kind"], s["name"]) for s in seq]
    assert kinds == [("lecture", "L03 Gates"), ("lecture", "L04 Sequential Logic"), ("worksheet", "Lab 4")]
    assert seq[-1]["solutions"].endswith("lab-04_s.pdf")


def test_software_tools_labs_follow_their_week(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    m = "Software Tools"
    (tmp_path / "Modules" / m / "Sources" / "Labs").mkdir(parents=True)
    (tmp_path / "Modules" / m / "Lectures").mkdir(parents=True)
    (tmp_path / "Modules" / m / "Sources" / "Labs" / "03-regex lab.md").write_text("# regex lab", encoding="utf-8")
    for name, order in (("W03 Regular Expressions", "03"), ("W04 Git Basics", "04")):
        (tmp_path / "Modules" / m / "Lectures" / f"{name}.md").write_text(
            f"---\norder: \"{order}\"\n---\n# {name}\n## Concepts covered\n", encoding="utf-8")
    kinds = [(s["kind"], s["name"]) for s in hub.reading_order(m)]
    assert kinds == [("lecture", "W03 Regular Expressions"), ("worksheet", "Lab 3: regex"), ("lecture", "W04 Git Basics")]
