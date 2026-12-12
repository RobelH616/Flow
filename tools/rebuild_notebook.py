# /// script
# requires-python = ">=3.11"
# dependencies = ["pypdf>=4.0"]
# ///
"""Rebuild a module's NotebookLM notebook compactly (NotebookLM allows 100 sources per notebook).

Each lecture is uploaded as its notes (_n) only, since they contain the slides too; each lab's question (_q) +
solution (_s) become one PDF. Files listed in tools/duplicates.json and "Dyslexic" layout copies are skipped.
Everything goes into a NEW notebook; the old one is left untouched (its id is kept as `notebooklm_old:`).
Only the lecturers' files are uploaded (no web pages).

    uv run tools/rebuild_notebook.py "Computer Architecture"
"""
import os
import json
import re
import subprocess
import sys
from pathlib import Path

from pypdf import PdfWriter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
_dups = VAULT / "tools" / "duplicates.json"   # files another, more detailed file already contains (dedupe_sources.py)
DUPLICATES = set(json.loads(_dups.read_text(encoding="utf-8"))["duplicates"]) if _dups.exists() else set()


def merge(parts: list[Path], out: Path):
    w = PdfWriter()
    for p in parts:
        w.append(str(p))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as f:
        w.write(f)


def bundles(src: Path) -> list[Path]:
    """Return the list of files to upload, creating merged PDFs in Sources/.bundles/ where pairs exist."""
    out_dir = src / ".bundles"
    files = sorted(p for p in src.rglob("*.pdf") if ".bundles" not in p.parts)
    by_name = {p.name: p for p in files}
    used, upload = set(), []
    for p in files:
        m = re.match(r"(lec-\d\d-\d)_[sn]\.pdf$", p.name)
        if m and p.name not in used:
            # the lecture notes (_n) already contain every slide (_s) plus the explanation: upload the notes alone
            notes, slides = by_name.get(f"{m.group(1)}_n.pdf"), by_name.get(f"{m.group(1)}_s.pdf")
            upload.append(notes or slides)
            used.update(x.name for x in (notes, slides) if x)
            continue
        m = re.match(r"(lab-\d\d)_[qs]\.pdf$", p.name)
        if m and p.name not in used:
            pair = [by_name.get(f"{m.group(1)}_q.pdf"), by_name.get(f"{m.group(1)}_s.pdf")]
            pair = [x for x in pair if x]
            out = out_dir / f"{m.group(1)} question+solution.pdf"
            if len(pair) == 2:
                if not out.exists():
                    merge(pair, out)
                upload.append(out)
            else:
                upload.append(pair[0])
            used.update(x.name for x in pair)
            continue
        if p.name not in used and not re.search(r"-v2\.pdf$", p.name) and "Dyslexic" not in p.name \
                and p.relative_to(VAULT).as_posix() not in DUPLICATES:
            upload.append(p)
            used.add(p.name)
    return upload


def main():
    module = sys.argv[1]
    mdir = VAULT / "Modules" / module
    ov = mdir / "_Overview.md"
    text = ov.read_text(encoding="utf-8")
    old = re.search(r"^notebooklm:\s*(\S+)", text, re.M).group(1)
    files = bundles(mdir / "Sources")
    print(f"{len(files)} sources to upload (was one per file)")
    r = subprocess.run([NLM, "create", f"{module} (compact)", "--json"], capture_output=True, text=True, encoding="utf-8")
    new = re.search(r'"id":\s*"([^"]+)"', r.stdout).group(1)
    print("new notebook", new)
    ok = 0
    for f in files:
        res = subprocess.run([NLM, "source", "add", str(f), "-n", new], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode == 0:
            ok += 1
        else:
            print("FAIL", f.name, (res.stdout + res.stderr).strip()[-120:])
    print(f"uploaded {ok}/{len(files)}")
    if ok == len(files):
        text = re.sub(r"^notebooklm:\s*\S+", f"notebooklm: {new}\nnotebooklm_old: {old}", text, count=1, flags=re.M)
        ov.write_text(text, encoding="utf-8")
        print("switched the module to the new notebook; old one kept as notebooklm_old")
    else:
        print("NOT switched: fix the failures and re-run (already-merged bundles are reused)")


if __name__ == "__main__":
    main()
