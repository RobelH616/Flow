"""The lecturers' problem sheets (labs, worksheets, exercise sheets), each placed right after the lecture it practises.

Placement, in order of trust:
1. `tools/config/problem_sheets.json` overrides: {"<module>": {"<sheet stem>": "<lecture name>"}}.
2. A lecture note that names the sheet (e.g. `source: ... lab-01_q and lab-01_s`): the LAST such lecture in reading
   order, so the sheet comes once everything it uses has been taught.
3. Otherwise the lecture whose title, topics and headings best match the sheet's own text (from the local page index),
   ties going to the later lecture.
New sheets are picked up by themselves: the sync drops them in Sources/ and indexes them, and this re-reads on change.

Run `python tools/problem_sheets.py` to print where every sheet lands.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent
DB = VAULT / ".hub" / "course_index.sqlite"
OVERRIDES = VAULT / "tools" / "config" / "problem_sheets.json"
CACHE = VAULT / ".hub" / "problem_sheets.json"

# question sheets, and how to find their solutions (same folder)
QUESTION = re.compile(r"^(lab-\d+_q|COMS10016_Task\d+|\d\d-[\w-]+ lab|sheet[\w-]*?|worksheet[\w-]*|exercises?[\w-]*|problems?[\w-]*|tutorial[\w-]*|.+_questions|.+-question|.+_q)$", re.I)
SKIP = re.compile(r"dyslexic|cheat ?sheet|coursework|encrypt", re.I)
STOP = set("""a an and are as at be but by can do does for from has have how if in into is it its of on or that the
their then there these this to was we what when where which while will with you your our use using used write show
given give following question questions answer answers sheet worksheet lab exercise part each one two also not
should must may let define function functions example consider make sure try more than any all""".split())


def solution_for(f: Path) -> str | None:
    s = f.stem
    cands = [re.sub(r"_q$", "_s", s), re.sub(r"_questions$", "_solutions", s), re.sub(r"-question$", "-solution", s),
             re.sub(r"^sheet", "answer", s), re.sub(r"^worksheet", "answers", s), s + "_solutions", s + "-solutions"]
    for c in cands:
        if c != s and (f.parent / (c + f.suffix)).exists():
            return (f.parent / (c + f.suffix)).relative_to(VAULT).as_posix()
    return None


def sheets(module: str) -> list[Path]:
    src = VAULT / "Modules" / module / "Sources"
    if not src.exists():
        return []
    out = []
    for f in sorted(src.rglob("*")):
        if f.suffix.lower() not in (".pdf", ".md") or (f.suffix.lower() == ".md" and not f.stem.endswith(" lab")):
            continue
        if ".bundles" in f.parts or SKIP.search(f.as_posix()) or not QUESTION.match(f.stem):
            continue
        if re.match(r"^w\d\d-", f.stem):   # Maths A worksheets: matched by lecture code in hub.worksheets_for
            continue
        out.append(f)
    return out


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP]


def sheet_text(path: str) -> str:
    if not DB.exists():
        return ""
    try:
        rows = sqlite3.connect(DB).execute("SELECT text FROM pages WHERE path=? ORDER BY CAST(page AS INT) LIMIT 4",
                                           (path,)).fetchall()
    except sqlite3.Error:
        return ""
    return " ".join(r[0] for r in rows)


def lecture_text(lec: dict) -> tuple[str, str]:
    """(what the note says about its sources, the words describing what it teaches)"""
    try:
        raw = (VAULT / lec["path"]).read_text(encoding="utf-8")
    except OSError:
        raw = ""
    heads = " ".join(re.findall(r"^#+ (.+)$", raw, re.M))
    about = " ".join([lec["name"], lec.get("title") or "", " ".join(lec.get("concepts") or []), heads])
    return raw, about


SITE = {"Imperative": ("imperative.js", "C"), "Functional": ("functional.js", "F")}


def site_week(f: Path) -> tuple[int, str] | None:
    """(teaching week, lecture prefix) the COMS10016 unit site lists this sheet in (its cached copy of the site)."""
    strand = next((k for k in SITE if k in f.parts), None)
    if not strand:
        return None
    js_name, prefix = SITE[strand]
    cache = VAULT / "tools" / ".cache" / "coms10016" / js_name
    try:
        sys.path.insert(0, str(VAULT / "tools"))
        import lecture_order
        rows = lecture_order.schedule(cache.read_text(encoding="utf-8"))
    except Exception:
        return None
    weeks = [r["week"] for r in rows if f.name in r["files"]]
    return (min(weeks), prefix) if weeks else None


def note_week(raw: str) -> int | None:
    m = re.search(r"^week:\s*(\d+)", raw.split("\n---", 1)[0], re.M)
    return int(m.group(1)) if m else None


def use_vault(vault: Path):
    """Point at another vault (the hub's tests use a temporary one)."""
    global VAULT, DB, OVERRIDES, CACHE
    VAULT = Path(vault).resolve()
    DB, OVERRIDES, CACHE = VAULT / ".hub" / "course_index.sqlite", VAULT / "tools" / "config" / "problem_sheets.json", VAULT / ".hub" / "problem_sheets.json"


def assign(module: str, lectures: list[dict], vault: Path | None = None) -> dict[str, list[dict]]:
    """{lecture name: [sheet, ...]} for this module. `lectures` are hub.lectures(module), in reading order."""
    if vault is not None and Path(vault).resolve() != VAULT:
        use_vault(vault)
    files = sheets(module)
    if not files or not lectures:
        return {}
    site = VAULT / "tools" / ".cache" / "coms10016"
    key = json.dumps(["v3", [x.stat().st_mtime for x in sorted(site.glob("*.js"))] if site.exists() else [], module, [(rel(f), f.stat().st_mtime) for f in files], [l["name"] for l in lectures],
                      OVERRIDES.stat().st_mtime if OVERRIDES.exists() else 0,
                      DB.stat().st_mtime if DB.exists() else 0])
    cache = {}
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
        if cache.get(module, {}).get("key") == key:
            return cache[module]["map"]
    except (OSError, ValueError):
        cache = {}
    over = {}
    try:
        over = json.loads(OVERRIDES.read_text(encoding="utf-8")).get(module, {})
    except (OSError, ValueError):
        pass
    texts = [lecture_text(l) for l in lectures]
    docs = [Counter(words(a)) for _, a in texts]
    df = Counter(w for d in docs for w in d)
    n = len(docs)
    names = [l["name"] for l in lectures]
    out: dict[str, list[dict]] = {}
    for f in files:
        stem, path = f.stem, rel(f)
        where, how = None, ""
        if over.get(stem) in names:
            where, how = over[stem], "set by hand"
        if not where and stem.endswith(" lab"):   # Software Tools "03-regex lab" goes with "W03 ..."
            hits = [n for n in names if n.startswith("W" + stem[:2])]
            if hits:
                where, how = hits[-1], "same week as the lecture"
        if not where:   # the unit site lists it in a week: after the last lecture of that strand up to then
            sw_ = site_week(f)
            if sw_:
                hits = [i for i, (raw, _) in enumerate(texts)
                        if names[i].startswith(sw_[1]) and (note_week(raw) or 99) <= sw_[0]]
                if hits:
                    where, how = names[hits[-1]], f"week {sw_[0]} on the unit site"
        if not where:   # a lecture note names it: the last one in reading order
            base = re.sub(r"_q$|_questions$|-question$", "", stem)
            hits = [i for i, (raw, _) in enumerate(texts)
                    if re.search(rf"(?<![\w-]){re.escape(stem)}(?![\w-])|(?<![\w-]){re.escape(base)}_[qs](?![\w-])", raw)]
            if hits:
                where, how = names[hits[-1]], "named in the lecture notes"
        if not where:   # closest match by content (idf-weighted overlap with each lecture's topics and headings)
            sw = Counter(words(sheet_text(path)))
            if sw:
                scores = []
                for i, d in enumerate(docs):
                    s = sum(min(sw[w], 3) * math.log(1 + n / df[w]) for w in d if w in sw)
                    scores.append(s / math.sqrt(1 + sum(d.values())))
                best = max(scores)
                if best > 0:
                    i = max(k for k, s in enumerate(scores) if s >= best * 0.97)
                    where, how = names[i], "matched by content"
        if not where:
            continue
        num = re.search(r"Task(\d+)", stem) or re.search(r"\d+", stem)
        lab = stem.lower().startswith("lab") or stem.endswith(" lab") or "_Task" in stem
        label = ("Lab " if lab else "Problem sheet ") + (str(int(num.group(num.lastindex or 0))) if num else stem)
        if stem.endswith(" lab"):
            label = f"Lab {int(stem[:2])}: " + stem[3:-4].replace("-", " ")
        if not num:   # misc-revision_q -> "Revision sheet"
            words_ = [w for w in re.split(r"[-_ ]+", re.sub(r"_q$|_questions$|-question$", "", stem)) if w.lower() not in ("misc",)]
            label = " ".join(words_).capitalize() + " sheet"
        if "bonus" in stem.lower():
            label = "Bonus sheet " + (str(int(num.group(num.lastindex or 0))) if num else "")
        out.setdefault(where, []).append({"name": label.strip(), "file": stem, "path": path, "kind": "worksheet",
                                          "lecture": where, "solutions": solution_for(f), "placed": how})
    cache[module] = {"key": key, "map": out}
    try:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    except OSError:
        pass
    return out


def rel(p: Path) -> str:
    return p.resolve().relative_to(VAULT).as_posix()


if __name__ == "__main__":
    sys.path.insert(0, str(VAULT / "tools" / "hub"))
    import hub  # noqa: E402
    for m in sorted(p.parent.name for p in (VAULT / "Modules").glob("*/_Overview.md")):
        got = assign(m, hub.lectures(m))
        for lec, ss in got.items():
            for s in ss:
                print(f"{m[:28]:28} {s['file']:22} -> {lec}  ({s['placed']}{', + solutions' if s['solutions'] else ''})")
