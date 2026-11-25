"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with pypdf pytest -q tools/hub/test_cram_hub.py

Cram plan through the hub: built from the vault's lectures, written to Progress/Cram plan.md, settings saved to
Progress/cram.json, and a lecture ticked Studied drops out of the plan."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def lecture(vault, module, name, order, concepts):
    d = vault / "Modules" / module / "Lectures"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"---\norder: \"{order}\"\nterm: TB1\n---\n# {name}\n\n## Concepts covered\n"
                                  + "".join(f"- [[{c}]]\n" for c in concepts), encoding="utf-8")


def test_cram_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    hub._model_cache.clear()
    for m, pre in (("Software Tools", "W"), ("Mathematics A", "M"), ("Imperative and Functional Programming", "C")):
        for i in range(3):
            lecture(tmp_path, m, f"{pre}0{i} Lecture", f"0{i}", [f"{pre}{i} topic {k}" for k in range(3)])
    p = client.get("/api/cram").get_json()
    assert set(p["modules"]) == {"Software Tools", "Mathematics A", "Imperative and Functional Programming"}
    learn = [i for d in p["days"] for i in d["items"] if i["kind"] == "learn"]
    assert len(learn) == 9
    note = (tmp_path / "Progress" / "Cram plan.md").read_text(encoding="utf-8")
    assert "[[W00 Lecture]]" in note

    client.post("/api/lecture/studied", json={"path": "Modules/Software Tools/Lectures/W00 Lecture.md", "done": True})
    p = client.get("/api/cram").get_json()
    assert p["modules"]["Software Tools"]["studied"] == 1
    assert "W00 Lecture" not in [i.get("lecture") for d in p["days"] for i in d["items"]]

    p = client.post("/api/cram/settings", json={"hours": 6, "days_off": ["2026-12-20"]}).get_json()
    assert p["settings"]["hours"] == 6 and (tmp_path / "Progress" / "cram.json").exists()


def test_mock_generate_is_gated_and_nothing_builds_in_the_background(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    hub._model_cache.clear()
    lecture(tmp_path, "Software Tools", "W01 Lecture", "01", ["Shells"])
    ms = {m["module"]: m for m in client.get("/api/mocks").get_json()}
    st = ms["Software Tools"]
    assert st["can_generate"] is False and st["learnt"] == {"ok": False, "studied": 0, "total": 1, "missing": ["W01 Lecture"]}
    r = client.post("/api/mockgen", json={"module": "Software Tools"})
    assert r.status_code == 409 and "Learn every" in r.get_data(as_text=True)
    r = client.post("/api/mock/start", json={"module": "Software Tools"})
    assert r.status_code == 409                       # no ready mock, and starting never writes one
    assert not any(j.get("kind") == "mock" and j["status"] == "running" for j in hub.JOBS.values())
