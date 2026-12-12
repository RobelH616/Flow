"""STUDY_VAULT points the tools at another vault folder; unset, they use the folder they live in."""
import os
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def _vault(env_value):
    env = dict(os.environ)
    env.pop("STUDY_VAULT", None)
    if env_value:
        env["STUDY_VAULT"] = env_value
    code = "import sys; sys.path.insert(0, sys.argv[1]); import results, cram; print(results.VAULT); print(cram.VAULT)"
    out = subprocess.check_output([sys.executable, "-c", code, str(TOOLS)], env=env, text=True)
    return [Path(line) for line in out.splitlines()]


def test_default_is_parent_of_tools():
    assert _vault(None) == [TOOLS.parent, TOOLS.parent]


def test_env_overrides(tmp_path):
    assert _vault(str(tmp_path)) == [tmp_path, tmp_path]
