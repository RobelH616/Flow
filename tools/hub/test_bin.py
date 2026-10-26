"""Run: uv run --with pytest --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_bin.py

Paper bin: delete moves a paper and everything belonging to it into Papers/.bin; restore puts it all back."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def make_paper(vault: Path):
    d = vault / "Papers" / "Mathematics A"
    (d / "working").mkdir(parents=True)
    (d / ".attempts").mkdir()
    (d / "Quiz 1.md").write_text("---\nstatus: todo\n---\n<!-- answer:q1 -->\n![[q1.png]]\n<!-- /answer -->\n", encoding="utf-8")
    (d / "Quiz 1 - Marked.md").write_text("feedback", encoding="utf-8")
    (d / "working" / "q1.png").write_bytes(b"png")
    (d / "working" / "other.png").write_bytes(b"png")   # belongs to another paper: must stay
    (d / ".attempts" / "Quiz 1.json").write_text("{}", encoding="utf-8")
    (d / ".schemes").mkdir()
    (d / ".schemes" / "Quiz 1 - Mark Scheme.md").write_text("scheme", encoding="utf-8")
    (d / ".schemes" / "Quiz 1 - sources.md").write_text("sources", encoding="utf-8")
    (d / ".schemes" / "Quiz 10 - Mark Scheme.md").write_text("another paper's", encoding="utf-8")   # must stay
    return d


def test_delete_and_restore(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "BIN", tmp_path / "Papers" / ".bin")
    d = make_paper(tmp_path)
    r = client.post("/api/paper/delete", json={"path": "Papers/Mathematics A/Quiz 1.md"}).get_json()
    assert r["ok"]
    assert not (d / "Quiz 1.md").exists() and not (d / "Quiz 1 - Marked.md").exists()
    assert not (d / "working" / "q1.png").exists() and not (d / ".attempts" / "Quiz 1.json").exists()
    assert (d / "working" / "other.png").exists() and (d / ".schemes" / "Quiz 10 - Mark Scheme.md").exists()
    assert not (d / ".schemes" / "Quiz 1 - Mark Scheme.md").exists()
    assert [p["name"] for p in hub.papers()] == []
    b = client.get("/api/bin").get_json()
    assert [x["name"] for x in b] == ["Quiz 1"] and b[0]["files"] == 6

    assert client.post("/api/bin/restore", json={"id": b[0]["id"]}).get_json()["ok"]
    for f in ("Quiz 1.md", "Quiz 1 - Marked.md", "working/q1.png", ".attempts/Quiz 1.json", ".schemes/Quiz 1 - Mark Scheme.md", ".schemes/Quiz 1 - sources.md"):
        assert (d / f).exists(), f
    assert client.get("/api/bin").get_json() == []


def test_restore_refuses_to_overwrite_and_purge(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "BIN", tmp_path / "Papers" / ".bin")
    d = make_paper(tmp_path)
    bid = client.post("/api/paper/delete", json={"path": "Papers/Mathematics A/Quiz 1.md"}).get_json()["id"]
    (d / "Quiz 1.md").write_text("a new paper with the same name", encoding="utf-8")
    assert client.post("/api/bin/restore", json={"id": bid}).status_code == 409
    assert (d / "Quiz 1.md").read_text(encoding="utf-8") == "a new paper with the same name"
    assert client.post("/api/bin/purge", json={"id": bid}).get_json()["ok"]
    assert client.get("/api/bin").get_json() == []
    assert client.post("/api/bin/purge", json={"id": "../x"}).status_code == 404


def test_only_papers_can_be_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    monkeypatch.setattr(hub, "BIN", tmp_path / "Papers" / ".bin")
    make_paper(tmp_path)
    (tmp_path / "CLAUDE.md").write_text("x", encoding="utf-8")
    assert client.post("/api/paper/delete", json={"path": "CLAUDE.md"}).status_code == 400
    assert client.post("/api/paper/delete", json={"path": "Papers/Mathematics A/Quiz 1 - Marked.md"}).status_code == 400
