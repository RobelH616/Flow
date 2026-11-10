"""Run: uvx pytest -q tools/hub/test_focus_logic.py   (needs node)

Study Mode's detection logic is JavaScript (it runs in the page), so its recorded cases are run through node."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_recorded_detection_cases():
    r = subprocess.run(["node", str(Path(__file__).parent / "focus_cases_run.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_double_clap_traces():
    r = subprocess.run(["node", str(Path(__file__).parent / "clap_cases_run.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
