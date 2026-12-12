"""Deeper checks on a practice solution, beyond pass/fail tests. Everything runs inside the WSL sandbox.

- C: compiles with -Wall -Wextra and UBSan (undefined behaviour), runs the public tests under Valgrind
  (out-of-bounds reads/writes, use-after-free, leaks), and runs cppcheck (static analysis).
  (AddressSanitizer can't run under the sandbox's memory limit, so Valgrind does the memory checking.)
- Haskell: compiles with -Wall, runs HLint (style and simplification hints). QuickCheck is installed for property tests.
- Verilog: compiles with Icarus Verilog (-Wall) and runs the testbench.
- SQL: runs the solution against the fixture with sqlite3, and lints it with sqlfluff (on Windows via uvx: it only
  reads the SQL text, never runs it).
- Shell: ShellCheck (quoting, word splitting, portability: the classic shell-script bugs).
- C also gets clang-tidy (bugprone patterns, readability) and Verilog gets Verilator's strict lint, when installed.

    python tools/code_quality.py "Practice/Imperative and Functional Programming/003-linked-list"

Prints one section per check. Used by the check-code skill; the student never needs to run it.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])


def wsl_path(p: Path) -> str:
    p = p.resolve()
    return f"/mnt/{p.drive[0].lower()}{p.as_posix()[2:]}"


SANDBOX = wsl_path(VAULT / "tools" / "sandbox_run.sh")
PYLIB = wsl_path(VAULT / "tools" / ".cache" / "wsl-pylib")


def sandbox(folder: Path, cmd: str) -> tuple[int, str]:
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    r = subprocess.run(["wsl", "-e", "sh", SANDBOX, wsl_path(folder), PYLIB, cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=120)
    return r.returncode, (r.stdout + r.stderr).strip()


def need(tool: str, cmd: str) -> str:
    """Run cmd only if the tool is installed in WSL; otherwise say so (exit 0, so it isn't reported as a finding)."""
    return f"if command -v {tool} >/dev/null 2>&1; then {cmd}; else echo 'NOT INSTALLED: {tool}'; fi"


def checks_for(folder: Path) -> list[tuple[str, str]]:
    names = {p.name for p in folder.iterdir()}
    c_files = sorted(n for n in names if n.endswith(".c"))
    if c_files:
        tests = [n for n in c_files if n.startswith("test")]
        sol = [n for n in c_files if n not in tests]
        build = " ".join(sol + tests)
        out = [("Compiler warnings (-Wall -Wextra)", f"gcc -Wall -Wextra -std=c11 -fsyntax-only {' '.join(sol)}"),
               ("Static analysis (cppcheck)",
                f"cppcheck -q --enable=warning,style,performance,portability --std=c11 {' '.join(sol)}"),
               ("Bug patterns and readability (clang-tidy)",
                need("clang-tidy", "clang-tidy --quiet --checks='-*,bugprone-*,clang-analyzer-*,cert-*,readability-*,"
                     "-readability-magic-numbers,-readability-identifier-length,-cert-err33-c,"
                     # the lecture code uses one-line ifs and plain fprintf; flagging those would teach the wrong thing
                     "-readability-braces-around-statements,-clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling' "
                     f"{' '.join(sol)} -- -std=c11 2>/dev/null"))]
        if tests:
            out += [("Undefined behaviour (UBSan) while running the public tests",
                     f"gcc -g -std=c11 -fsanitize=undefined -fno-sanitize-recover=all -o t_ub {build} -lm && ./t_ub"),
                    ("Memory errors and leaks (Valgrind) while running the public tests",
                     f"gcc -g -O0 -std=c11 -o t_vg {build} -lm && valgrind -q --leak-check=full --show-leak-kinds=definite "
                     f"--errors-for-leak-kinds=definite --error-exitcode=3 ./t_vg >/dev/null")]
        return out
    hs = sorted(n for n in names if n.endswith(".hs"))
    if hs:
        sol = [n for n in hs if not n.lower().startswith("test")] or hs
        return [("GHC warnings (-Wall)", f"ghc -Wall -fno-code {' '.join(sol)}"),
                ("Style and simplification hints (HLint)", f"hlint --no-exit-code {' '.join(sol)}")]
    v = sorted(n for n in names if n.endswith(".v") or n.endswith(".sv"))
    if v:
        design = [n for n in v if not n.lower().startswith("tb")] or v
        return [("Strict lint (Verilator)", need("verilator", "verilator --lint-only -Wall -Wno-BLKSEQ -Wno-DECLFILENAME -Wno-EOFNEWLINE "
                                                                  f"{' '.join(design)}")),
                ("Icarus Verilog compile + testbench", f"iverilog -g2012 -Wall -o t_v {' '.join(v)} && vvp -n t_v")]
    sh = sorted(n for n in names if n.endswith(".sh"))
    if sh:
        return [("Shell script pitfalls (ShellCheck)", need("shellcheck", f"shellcheck -x {' '.join(sh)}"))]
    if "solution.sql" in names:
        fixture = next((n for n in sorted(names) if n.endswith((".db", ".sqlite"))), None)
        if fixture:
            return [("Runs against the fixture (sqlite3)", f"sqlite3 -bail {fixture} < solution.sql")]
    return []


def local_checks(folder: Path) -> list[tuple[str, list[str]]]:
    """Linters that only read the file, so they're safe outside the sandbox."""
    if (folder / "solution.sql").exists():
        return [("SQL style and errors (sqlfluff)", ["uvx", "sqlfluff", "lint", "--dialect", "sqlite", "--disable-progress-bar",
                                                     "--nocolor",
                                                     # skip pure layout/capitalisation rules; keep ambiguity, aliasing, structure
                                                     "--exclude-rules", "layout,capitalisation", "solution.sql"])]
    return []


def main():
    folder = (VAULT / sys.argv[1]) if not Path(sys.argv[1]).is_absolute() else Path(sys.argv[1])
    checks = checks_for(folder)
    for title, cmd in local_checks(folder):
        try:
            r = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            out = (r.stdout + r.stderr).strip()
            print(f"## {title}: {'OK' if r.returncode == 0 else 'FINDINGS'}")
            if out and r.returncode:
                print(out[:3000])
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"## {title}: couldn't run ({e})")
        print()
    if not checks:
        print("No extra checks for this language (tests only).")
        return
    for title, cmd in checks:
        code, out = sandbox(folder, cmd)
        runs_tests = "./t_" in cmd or "vvp" in cmd or "sqlite3" in cmd   # their output is test output, not findings
        linter = cmd.startswith("if command -v")   # ShellCheck/clang-tidy/Verilator exit non-zero when they find something
        if runs_tests:
            status = "OK" if code == 0 else f"PROBLEMS FOUND (exit {code})"
        else:
            status = ("NOT INSTALLED YET" if out.startswith("NOT INSTALLED") else
                      "OK" if code == 0 and not out else ("FINDINGS" if code == 0 or (linter and out) else f"FAILED (exit {code})"))
        print(f"## {title}: {status}")
        if out:
            print(out[:3000])
        print()


if __name__ == "__main__":
    main()
