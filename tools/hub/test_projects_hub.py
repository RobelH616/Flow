"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_projects_hub.py

Projects: create from a roadmap task, edit files, tick milestones, run in the sandbox (plots come back), task notes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_project_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    r = client.post("/api/project/new", json={"title": "**1 · Neural net from scratch**", "from_task": "**1 · Neural net from scratch** (Y1)"}).get_json()
    d = r["dir"]
    assert d == "Projects/1-neural-net-from-scratch"
    pj = client.get(f"/api/project?dir={d}").get_json()
    assert pj["meta"]["run_cmd"] == "python3 main.py" and len(pj["milestones"]) == 1
    client.post("/api/project/file", json={"dir": d, "path": "main.py", "content":
        "import os\nimport numpy as np\nimport matplotlib.pyplot as plt\nos.makedirs('outputs', exist_ok=True)\n"
        "print('mean', np.arange(5).mean())\nplt.plot([1, 2]); plt.savefig('outputs/p.png')\n"})
    assert client.post("/api/project/file", json={"dir": d, "path": "../../escape.py", "content": "x"}).status_code == 400
    m = pj["milestones"][0]
    assert client.post("/api/project/milestone", json={"dir": d, "index": m["i"], "text": m["text"], "done": True}).get_json()["ok"]
    out = client.post("/api/project/run", json={"dir": d}).get_json()
    assert out["ok"] and "mean 2.0" in out["output"], out
    pj = client.get(f"/api/project?dir={d}").get_json()
    assert pj["outputs"] == ["outputs/p.png"] and pj["milestones"][0]["done"]
    assert client.get(f"/api/project/raw?dir={d}&path=outputs/p.png").status_code == 200
    assert client.get(f"/api/project/raw?dir={d}&path=main.py").status_code == 404     # only run outputs are served
    n = client.post("/api/roadmap/note", json={"text": "Watch 3Blue1Brown's *Essence of Linear Algebra* series"}).get_json()
    assert n["path"].startswith("Roadmap notes/") and (tmp_path / n["path"]).exists()


def test_roadmap_task_deep_dive(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    (tmp_path / "Progress").mkdir()
    (tmp_path / "Progress" / "Roadmap.md").write_text("---\ntitle: R\n---\n## Plan\n### Y1\n- [ ] Build micrograd (Karpathy)\n- [ ] Read MML ch 2\n", encoding="utf-8")
    started = []
    monkeypatch.setattr(hub, "start_job", lambda *a, **k: started.append((a, k)) or "j1")
    d = client.get("/api/roadmap/task?i=0").get_json()
    assert not d["exists"] and not d["has_guide"] and d["next"] == 1 and d["prev"] is None
    assert client.post("/api/roadmap/deepen", json={"i": 0, "text": "Wrong text"}).status_code == 409
    assert client.post("/api/roadmap/deepen", json={"i": 0, "text": "Build micrograd (Karpathy)"}).get_json()["job"] == "j1"
    assert started[0][1]["extra"]["tools"] == ["WebSearch", "WebFetch"] and "Build micrograd" in started[0][0][1]
    note = tmp_path / d["note"]
    note.write_text(note.read_text(encoding="utf-8").replace("## Notes", "## Guide\nWhy.\n## Steps\n- [ ] Write Value class: done when tests pass\n## Notes"), encoding="utf-8")
    d = client.get("/api/roadmap/task?i=0").get_json()
    assert d["has_guide"] and d["steps"][0]["text"].startswith("Write Value class")
    assert client.post("/api/roadmap/step", json={"path": d["note"], "index": 0, "text": d["steps"][0]["text"], "done": True}).get_json()["ok"]
    assert "- [x] Write Value class" in note.read_text(encoding="utf-8")
    assert client.post("/api/roadmap/step", json={"path": "Progress/Roadmap.md", "index": 0, "text": "x", "done": True}).status_code == 400
    assert client.get("/api/roadmap").get_json()["tasks"][0]["guide"]
