import pytest

import projects


def test_create_list_and_milestones(tmp_path):
    d = projects.create(tmp_path, "Neural net from scratch", from_task="**1 · Neural net from scratch** (Y1 spring)")
    assert d.name == "neural-net-from-scratch" and (d / "main.py").exists() and (d / "data").is_dir()
    readme = d / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8").replace("- [ ] Milestone 1: ",
                      "- [x] Load MNIST into arrays\n- [ ] Forward pass matches a hand calculation"), encoding="utf-8")
    ps = projects.projects(tmp_path)
    assert ps[0]["title"] == "Neural net from scratch" and (ps[0]["done"], ps[0]["milestones"]) == (1, 2)
    assert ps[0]["run_cmd"] == "python3 main.py"
    assert projects.create(tmp_path, "Neural net from scratch") == d          # idempotent


def test_files_and_safety(tmp_path):
    d = projects.create(tmp_path, "X")
    (d / "data" / "big.bin").write_bytes(b"x")
    names = [f["path"] for f in projects.files(d)]
    assert "main.py" in names and "README.md" in names and not any(n.startswith("data/") for n in names)
    with pytest.raises(ValueError):
        projects.safe_file(d, "../../CLAUDE.md")
    assert projects.safe_file(d, "src/model.py") == (d / "src" / "model.py").resolve()
