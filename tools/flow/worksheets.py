"""Worksheets as Flow cards: the lecturers' own questions, one at a time, after a lecture's last topic is checked.

  sheets(vault, module)            [{lecture, name, file, solutions, n}] placed like the hub's reading order
                                   (Maths A `NN-...` <-> `wNN-..._questions.pdf`; other modules via problem_sheets)
  questions(vault, sheet)          [{n, stars, text, solution}] parsed from the questions + solutions PDFs
  map_idea(entries, text)          the idea a question practises (best word overlap in the lecture's topics)
  instant(typed, solution)         a short typed answer checked against the official solution (letters, numbers,
                                   maths by math_equiv): True/False, or None when it can't tell (then: self-mark)
"""
from __future__ import annotations

import re
from pathlib import Path

Q_HEAD = re.compile(r"^(\*{1,3})\s*(\d+)\.\s+", re.M)
_cache: dict = {}


def _text(path: Path) -> str:
    """The PDF's text (pypdf), kept in memory and on disk (.hub/flow/ws_text/) so a restart doesn't re-read every sheet."""
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _cache:
        import hashlib
        vault = next((p for p in path.parents if (p / ".hub").is_dir()), None)
        disk = vault / ".hub" / "flow" / "ws_text" / (hashlib.sha1(repr(key).encode()).hexdigest()[:16] + ".txt") if vault else None
        if disk and disk.exists():
            _cache[key] = disk.read_text(encoding="utf-8")
        else:
            from pypdf import PdfReader
            _cache[key] = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
            if disk:
                try:
                    disk.parent.mkdir(parents=True, exist_ok=True)
                    disk.write_text(_cache[key], encoding="utf-8")
                except OSError:
                    pass
    return _cache[key]


def _clean(s: str) -> str:
    lines = [l for l in s.splitlines() if not re.fullmatch(r"\s*\d{1,2}\s*", l)]   # page numbers
    return "\n".join(lines).strip()


class _Plain:
    def __init__(self, m):
        self._m = m

    def group(self, i):
        return "" if i == 1 else self._m.group(1)

    def start(self):
        return self._m.start()

    def end(self):
        return self._m.end()


def _split(text: str) -> dict[int, tuple[str, str]]:
    out: dict[int, tuple[str, str]] = {}
    ms = list(Q_HEAD.finditer(text))
    if not ms:   # later sheets number plainly ("1.", "2."), no stars: keep only the running 1, 2, 3...
        want, ms = 1, []
        for m in re.finditer(r"^(\d{1,2})\.\s*(?=\S|\n)", text, re.M):
            if int(m.group(1)) == want:
                ms.append(m)
                want += 1
        ms = [_Plain(m) for m in ms]
    for k, m in enumerate(ms):
        end = ms[k + 1].start() if k + 1 < len(ms) else len(text)
        out[int(m.group(2))] = (m.group(1), _clean(text[m.end():end]))
    return out


def questions(vault: Path, sheet: dict) -> list[dict]:
    qp = vault / sheet["file"]
    if not qp.exists():
        return []
    qs = _split(_text(qp))
    sols = _split(_text(vault / sheet["solutions"])) if sheet.get("solutions") and (vault / sheet["solutions"]).exists() else {}
    out = []
    for n, (stars, body) in sorted(qs.items()):
        sol = ""
        if n in sols:
            sb = sols[n][1]
            sol = sb.split("Solution:", 1)[1].strip() if "Solution:" in sb else sb
        out.append({"n": n, "stars": len(stars), "text": re.sub(r"\n(?!\(\w\)|\(\d\))", " ", body), "solution": re.sub(r"\n(?!\(\w\)|\(\d\))", " ", sol)})
    return out


def sheets(vault: Path, module: str) -> list[dict]:
    """Every worksheet the module has, tied to the lecture it follows."""
    out = []
    src = vault / "Modules" / module / "Sources"
    lectures = sorted(p.stem for p in (vault / "Modules" / module / "Lectures").glob("*.md"))
    by_code = {l.split(" ", 1)[0]: l for l in lectures}
    seen = set()
    for f in sorted(src.rglob("w[0-9][0-9]-*_questions.pdf")):
        code = f.stem.split("_")[0][1:]   # "01-booleans"
        lec = next((l for c, l in by_code.items() if c == code or c.startswith(code[:3])), None)
        sol = next(iter(sorted(f.parent.glob(f"{f.stem.replace('_questions', '_solutions')}.pdf"))), None)
        out.append({"lecture": lec or code, "name": f"Worksheet {int(code[:2])}: {code[3:].replace('-', ' ')}", "file": f.relative_to(vault).as_posix(),
                    "solutions": sol.relative_to(vault).as_posix() if sol else "", "id": f.stem.replace("_questions", "")})
        seen.add(f.relative_to(vault).as_posix())
    try:   # other modules: placed by tools/problem_sheets.py (the hub's own matcher)
        import problem_sheets
        lec_dicts = [{"name": l, "path": f"Modules/{module}/Lectures/{l}.md"} for l in lectures]
        for lec, shs in problem_sheets.assign(module, lec_dicts, vault=vault).items():
            for sh in shs:
                p = sh.get("path", "")
                if p and p not in seen and p.lower().endswith(".pdf"):
                    out.append({"lecture": lec, "name": sh.get("name") or Path(p).stem, "file": p, "solutions": sh.get("solutions") or "",
                                "id": Path(p).stem, "unparsed": True})
    except Exception as e:   # a bad sheet must never break Study
        print("flow: worksheets:", e)
    return out


def map_idea(entries: list[dict], text: str, strict: bool = False) -> tuple[str, str] | None:
    """(topic, idea id) of the idea this question practises most; else the first idea of the lecture's last topic."""
    from . import cards
    best, score = None, 0.0
    for e in entries:
        for i in e["ideas"]:
            s = cards._overlap(i, text)
            if s > score:
                best, score = (e["topic"], i["id"]), s
    if best:
        return best
    if strict:
        return None
    for e in reversed(entries):
        if e["ideas"]:
            return e["topic"], e["ideas"][0]["id"]
    return None


MIN_BY_STARS = {1: 2.0, 2: 4.0, 3: 6.0}   # minutes a question takes, by its stars


def classify(vault: Path, sheet: dict, entries: list[dict]) -> list[tuple[dict, tuple[str, str] | None, bool]]:
    """[(question, (topic, idea id), core)], core questions first. Core = the question practises an idea that is in the
    budget (taught in fast pace); the rest are optional: still there, shown as optional."""
    full = [e | {"ideas": e["ideas"] + e.get("deferred_ideas", [])} for e in entries]
    kept = {i["id"] for e in entries for i in e["ideas"]}
    rows = []
    for q in questions(vault, sheet):
        mp_ = map_idea(full, q["text"], strict=True)
        rows.append((q, mp_ or map_idea(full, q["text"]), bool(mp_ and mp_[1] in kept)))
    return sorted(rows, key=lambda r: not r[2])


def minutes(rows) -> tuple[float, float]:
    """(core minutes, optional minutes) for classified rows."""
    core = sum(MIN_BY_STARS.get(q["stars"], 3.0) for q, _, c in rows if c)
    return core, sum(MIN_BY_STARS.get(q["stars"], 3.0) for q, _, c in rows if not c)


def instant(typed: str, solution: str) -> bool | None:
    """A short typed answer against the official solution's first line. None = can't tell (the student self-marks)."""
    t = (typed or "").strip()
    first = (solution or "").strip().splitlines()[0] if (solution or "").strip() else ""
    first = first.split(".")[0] if len(first) > 60 else first
    if not t or not first or len(first) > 60:
        return None
    norm = lambda x: re.sub(r"[\s().,;:]+", "", x.lower())
    if norm(t) == norm(first):
        return True
    letters = lambda x: sorted(set(re.findall(r"\b[a-e]\b|\(([a-e])\)", x.lower())) - {""})
    if re.fullmatch(r"[\s(a-e),and]+", first.lower()) and re.fullmatch(r"[\s(a-e),and]+", t.lower()):
        a = sorted({c for c in re.sub(r"\band\b", "", first.lower()) if c in "abcde"})
        b = sorted({c for c in re.sub(r"\band\b", "", t.lower()) if c in "abcde"})
        return a == b
    try:
        import math_equiv
        r = math_equiv.compare(t, first).get("verdict", "")
        return True if r == "equivalent" else (False if r == "different" else None)
    except Exception:
        return None
