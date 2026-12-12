"""Run code for Flow's code / output / terminal cards in the WSL sandbox (tools/sandbox_run.sh: a throwaway copy,
no network, no Windows drives, time/memory limits). Nothing runs on Windows itself.

  run(files, cmd)   -> {"rc", "out", "ok"}      files: {name: text}, written to a fresh folder that is removed after
  LANGS             how each course language is built and run, and how a test file reports (PASS/FAIL lines)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
VAULT = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)

# name of the student's file, the test file, and the command (tests print one "PASS <name>" / "FAIL <name>" line each)
LANGS = {
    "python": {"file": "solution.py", "tests": "test_solution.py", "run": "python3 main.py", "test": "python3 test_solution.py"},
    "c": {"file": "solution.c", "tests": "tests.c", "run": "gcc -std=c11 -Wall -o main main.c && ./main",
          "test": "gcc -std=c11 -w -o t tests.c && ./t"},   # tests.c does #include "solution.c"
    "haskell": {"file": "Solution.hs", "tests": "Tests.hs", "run": "runghc Main.hs", "test": "runghc Tests.hs"},
    "bash": {"file": "solution.sh", "tests": "tests.sh", "run": "bash main.sh", "test": "bash tests.sh"},
}
MAIN = {"python": "main.py", "c": "main.c", "haskell": "Main.hs", "bash": "main.sh"}


def wsl_path(p: Path) -> str:
    p = p.resolve()
    return f"/mnt/{p.drive[0].lower()}{p.as_posix()[2:]}"


def run(files: dict[str, str], cmd: str, timeout: int = 20) -> dict:
    work = VAULT / ".hub" / "flow" / "run" / uuid.uuid4().hex[:10]
    work.mkdir(parents=True)
    try:
        for name, text in files.items():
            if "/" in name or "\\" in name or name.startswith("."):
                raise ValueError(f"bad file name {name!r}")
            (work / name).write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        env = {**os.environ, "MSYS_NO_PATHCONV": "1", "SBX_TIME": str(timeout)}
        r = subprocess.run(["wsl", "-e", "sh", wsl_path(TOOLS / "sandbox_run.sh"), wsl_path(work),
                            wsl_path(TOOLS / ".cache" / "wsl-pylib"), cmd],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout + 40)
        out = (r.stdout + r.stderr)[-8000:]
        if r.returncode == 124:
            out += f"\n(stopped after {timeout} s: an infinite loop?)"
        return {"rc": r.returncode, "out": out, "ok": r.returncode == 0}
    except FileNotFoundError:
        return {"rc": -1, "out": "WSL isn't available, so the code can't run safely.", "ok": False, "unavailable": True}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "out": "Timed out.", "ok": False}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def tally(out: str) -> tuple[int, int, list[str]]:
    """(passed, total, failed names) from PASS/FAIL lines."""
    p = re.findall(r"^PASS\b\s*(.*)$", out, re.M)
    f = re.findall(r"^FAIL\b\s*(.*)$", out, re.M)
    return len(p), len(p) + len(f), [x.strip() for x in f]


def same_output(a: str, b: str) -> bool:
    norm = lambda s: "\n".join(l.rstrip() for l in s.replace("\r\n", "\n").strip().splitlines())   # noqa: E731
    return norm(a) == norm(b)
