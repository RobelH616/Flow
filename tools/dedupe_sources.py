"""Find lecture files that repeat another file's content, and keep only the most detailed one.

The lecturers publish the same material more than once: Computer Architecture has slides (lec-*_s) and lecture
notes (lec-*_n = the same slides plus written explanation); Mathematics A has notes (NN-topic.pdf) and slides
(NN-topic_slides.pdf). A file only counts as a duplicate when nearly all of its words also appear in the detailed
version (checked from the page text, not assumed from the name).

The files stay in the vault and the hub (the Slides tab still opens them). What changes:
- NotebookLM: duplicates are removed from (and never re-uploaded to) the module notebooks, saving sources.
- Local search: duplicates are skipped, so a search doesn't return the same slide twice.

    python tools/dedupe_sources.py                 # report the pairs and the overlap
    python tools/dedupe_sources.py --write         # save the list to tools/duplicates.json (used by index + sync)
    python tools/dedupe_sources.py --nlm-delete    # remove the duplicates from NotebookLM (needs NotebookLM signed in)
"""
from __future__ import annotations
import os

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
import course_index  # noqa: E402

LIST = VAULT / "tools" / "duplicates.json"
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
THRESHOLD = 0.9   # share of the copy's distinct words that must also be in the detailed file


def pairs() -> list[tuple[Path, Path]]:
    """(copy, detailed) candidates by the lecturers' naming conventions."""
    out = []
    ca = VAULT / "Modules" / "Computer Architecture" / "Sources" / "Lectures"
    for s in sorted(ca.glob("lec-*_s.pdf")):
        n = s.with_name(s.name.replace("_s.pdf", "_n.pdf"))
        if n.exists():
            out.append((s, n))
    ma = VAULT / "Modules" / "Mathematics A" / "Sources"
    for s in sorted(ma.rglob("*_slides.pdf")):
        stem = s.name[:-len("_slides.pdf")]
        notes = [p for p in ma.rglob(f"{stem}*.pdf") if p != s and "_slides" not in p.name and "Dyslexic" not in p.name]
        if not notes:  # 05-predicate_slides.pdf ↔ 05-predicates.pdf
            notes = [p for p in ma.rglob(f"{stem[:-1]}*.pdf") if p != s and "_slides" not in p.name and "Dyslexic" not in p.name
                     and not re.search(r"(questions|solutions)", p.name)]
        if len(notes) == 1:
            out.append((s, notes[0]))
    # Imperative: some lectures also have "extended lecture slides" (COMS10016_06_Arrays_OB.pdf, 08-09_..._OB.pdf)
    imp = VAULT / "Modules" / "Imperative and Functional Programming" / "Sources" / "Imperative"
    # (_OR files are the only version of their lecture, so they never pair)
    for ext in sorted(imp.glob("COMS10016_*_OB.pdf")):
        m = re.match(r"COMS10016_(\d\d)(?:-(\d\d))?_", ext.name)
        for n in range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1) if m else []:
            base = imp / f"COMS10016_{n:02d}.pdf"
            if base.exists():
                out.append((base, ext))
    return out


def text(path: Path) -> str:
    rel = path.relative_to(VAULT).as_posix()
    rows = course_index.connect().execute("SELECT text FROM pages WHERE path=?", (rel,)).fetchall()
    return " ".join(r[0] for r in rows).lower()


def words(path: Path) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", text(path)))


def check() -> list[dict]:
    res = []
    for copy, detailed in pairs():
        a = words(copy)
        # PDF extraction drops spaces differently in each file ("anoutput" vs "an output"), so compare against the
        # detailed file's letters with all spacing removed
        flat = re.sub(r"[^a-z]", "", text(detailed))
        cover = sum(1 for w in a if w in flat) / len(a) if a else 0.0
        res.append({"copy": copy.relative_to(VAULT).as_posix(), "detailed": detailed.relative_to(VAULT).as_posix(),
                    "overlap": round(cover, 3), "duplicate": cover >= THRESHOLD})
    # (not by length: slide decks repeat a page for each animation step, so they can be longer than the notes)
    return res


def load() -> set[str]:
    """Vault-relative paths of files that are duplicates of a more detailed file."""
    return set(json.loads(LIST.read_text(encoding="utf-8"))["duplicates"]) if LIST.exists() else set()


def nlm_delete():
    dups = {Path(d).name for d in load()}
    dup_stems = {Path(d).stem for d in dups}
    for ov in sorted(VAULT.glob("Modules/*/_Overview.md")):
        nb = re.search(r"^notebooklm:\s*(\S+)", ov.read_text(encoding="utf-8"), re.M)
        if not nb:
            continue
        r = subprocess.run([NLM, "source", "list", "-n", nb.group(1), "--json"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        d = json.loads(r.stdout[r.stdout.find("{"):])
        if d.get("error"):
            raise SystemExit(f"NotebookLM: {d.get('message', '')[:120]}  (run: notebooklm login)")
        titles = {s.get("title", "") for s in d.get("sources", [])}
        for s in d.get("sources", []):
            title = s.get("title", "")
            merged = re.match(r"(lec-\d\d-\d) slides\+notes", title)
            if title in dups or Path(title).stem in dup_stems:
                subprocess.run([NLM, "source", "delete", s["id"], "-n", nb.group(1), "--yes"], capture_output=True)
                print(f"  removed from NotebookLM: {ov.parent.name} / {title}")
            elif merged:
                # a merged slides+notes upload: swap it for the notes alone (about half the size, same content)
                notes = next(ov.parent.glob(f"Sources/**/{merged.group(1)}_n.pdf"), None)
                if not notes:
                    continue
                if notes.name not in titles:
                    r = subprocess.run([NLM, "source", "add", str(notes), "-n", nb.group(1)], capture_output=True,
                                       text=True, encoding="utf-8", errors="replace")
                    if r.returncode != 0:
                        print(f"  ! couldn't add {notes.name}, so kept {title}")
                        continue
                subprocess.run([NLM, "source", "delete", s["id"], "-n", nb.group(1), "--yes"], capture_output=True)
                print(f"  replaced in NotebookLM: {ov.parent.name} / {title} → {notes.name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--nlm-delete", action="store_true")
    a = ap.parse_args()
    if a.nlm_delete:
        nlm_delete()
        sys.exit()
    res = check()
    for r in res:
        print(f"{'DUP ' if r['duplicate'] else 'keep'} {r['overlap']:.0%}  {Path(r['copy']).name}  →  {Path(r['detailed']).name}")
    print(f"{sum(r['duplicate'] for r in res)} of {len(res)} pairs are duplicates")
    if a.write:
        LIST.write_text(json.dumps({"duplicates": sorted(r["copy"] for r in res if r["duplicate"]), "pairs": res},
                                   indent=1), encoding="utf-8")
        print(f"saved {LIST.relative_to(VAULT)}")
