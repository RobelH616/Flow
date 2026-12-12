"""One-off catch-up (2026-12-05): the Haskell half of IFP only had lecture notes F01-F09 (to sheet04), although the
lecturers' files for every later week are in the vault (the functional site's order: sheet05 Laziness, Functors;
sheet06 Parsers, Applicatives; sheet07 IO (+ the Katamari Haskacy program), Monoids; sheet08 Monads, Data.Map;
sheet09 Data Transformations). Writes those lecture + concept notes with tools/gen_notes.py from the indexed files
(skips any that already exist), then reorders lectures and deepens the new notes like the sync does.
Optional reading (HistoryOfHaskell, HowFPMattered, copro = Gibbons' "How to Design Co-Programs") is not a lecture.

    python tools/catchup_haskell.py
"""
import os
import subprocess
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
M = "Imperative and Functional Programming"
CODE = f"Modules/{M}/Sources/Functional/Code/"
UNITS = [
    ("F10 Laziness", "LazinessBP.hs and LazinessLive.hs", ["LazinessBP.hs", "LazinessLive.hs"]),
    ("F11 Functors", "FunctorBP.hs and FunctorLive.hs", ["FunctorBP.hs", "FunctorLive.hs", "FunctorTemplate.hs"]),
    ("F12 Parsers", "ParsersBP.hs and ParsersLive.hs", ["ParsersBP.hs", "ParsersLive.hs"]),
    ("F13 Applicatives", "ApplicativeChessParsingBP.hs, ApplicativeChessParsingLive.hs and ApplicativeLiveFinal.hs",
     ["ApplicativeChessParsingBP.hs", "ApplicativeChessParsingLive.hs", "ApplicativeLiveFinal.hs"]),
    ("F14 IO", "IOBP.hs, IOLive.hs and the KatamariHaskacy IO program",
     ["IOBP.hs", "IOLive.hs", "KatamariHaskacyBP.hs", "KatamariHaskacyLive.hs"]),
    ("F15 Monoids", "Monoids.pdf", ["Monoids.pdf"]),
    ("F16 Monads", "MonadsBP.hs and MonadsLive.hs", ["MonadsBP.hs", "MonadsLive.hs"]),
    ("F17 Data.Map", "DataMap.pdf", ["DataMap.pdf"]),
    ("F18 Data Transformations", "DataTransLive.hs", ["DataTransLive.hs", "DataTransTemplate.hs"]),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ok = 0
    for title, scope, files in UNITS:
        paths = [CODE + f for f in files if (VAULT / CODE / f).exists()]
        r = subprocess.run([sys.executable, str(VAULT / "tools" / "gen_notes.py"), M, title, f"the sources {scope}", "--files", *paths],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=VAULT)
        line = (r.stdout.strip().splitlines() or [r.stderr.strip()[-200:] or "?"])[-1]
        print(f"{title}: {line}", flush=True)
        ok += r.returncode == 0
    for tool in ("lecture_order.py", "deepen_notes.py"):
        args = [sys.executable, str(VAULT / "tools" / tool)] + (["--module", M, "--lecture", "F1"] if tool == "deepen_notes.py" else [])
        subprocess.run(args, capture_output=True, cwd=VAULT)
    print(f"done: {ok}/{len(UNITS)}")


if __name__ == "__main__":
    main()
