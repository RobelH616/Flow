"""The lecturers' files a lecture note was made from (its `source:` names them in words): slides, notes, chapters,
code. Shared by the hub (`hub.lecture_files` adds worksheets on top) and Flow's coverage map, which can't import hub."""
from __future__ import annotations

import re
from pathlib import Path

FILE_KINDS = [(r"^lab-\d\d_s$|_solutions$|^answer", "solutions"), (r"^lab|lab$", "lab"), (r"_questions$|^sheet|^w\d\d-", "worksheet"),
              (r"_s$|slides", "slides"), (r"_n$|notes", "notes"), (r"^chap", "chapter")]
EXTS = (".pdf", ".md", ".hs", ".c", ".v", ".sh", ".sql")


def file_kind(p: Path) -> str:
    if p.suffix.lower() in (".hs", ".c", ".h", ".v", ".sh", ".sql"):
        return "code"
    stem = p.stem.lower()
    return next((k for rx, k in FILE_KINDS if re.search(rx, stem)), "notes" if p.suffix.lower() == ".pdf" else "file")


def tokens(src: str) -> set[str]:
    t = {x.lower() for x in re.findall(r"[\w-]+(?:\.[\w-]+)*\.(?:pdf|hs|c|md|v|sh|sql)\b", src)}   # COMS10016_13.pdf
    t |= {x.lower() for x in re.findall(r"'([^']+)'", src)}
    for base, a, b in re.findall(r"\b((?:lec|lab)-\d\d(?:-\d)?)_(\w)/_(\w)\b", src):   # lec-05-1_s/_n → both
        t |= {f"{base}_{a}".lower(), f"{base}_{b}".lower()}
    t |= {x.lower() for x in re.findall(r"\b((?:lec|lab|chap)-[\w-]+)\b", src)}
    for a, b in re.findall(r"\b(sheet\d\d)/(answer\d\d)\b", src):
        t |= {a.lower(), b.lower()}
    t |= {x.lower() for x in re.findall(r"\b[A-Za-z][\w-]{7,}\b", src)}   # a bare file name: StructuralInductiveProofs
    return {x.strip(" .") for x in t if x.strip(" .")}


def source_of(text: str) -> str:
    m = re.search(r"^source:\s*(.*)$", text.split("\n---", 1)[0] if text.startswith("---") else "", re.M)
    return (m.group(1) if m else "").strip().strip('"')


def files(vault: Path, module: str, src: str) -> list[dict]:
    toks = tokens(src)
    out, seen = [], set()
    root = vault / "Modules" / module / "Sources"
    for f in sorted(root.rglob("*")) if root.exists() else []:
        if not f.is_file() or ".bundles" in f.parts or "Dyslexic" in f.name or f.suffix.lower() not in EXTS:
            continue
        if f.name.lower() in toks or f.stem.lower() in toks or f.name.lower().removesuffix(".pdf") in toks:
            if f.name not in seen:
                seen.add(f.name)
                out.append({"name": f.name, "path": f.relative_to(vault).as_posix(), "kind": file_kind(f)})
    return out


def for_lecture(vault: Path, module: str, lecture_note: Path) -> list[dict]:
    try:
        return files(vault, module, source_of(lecture_note.read_text(encoding="utf-8", errors="replace")))
    except OSError:
        return []
