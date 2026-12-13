"""The Obsidian layer (Study mode §8e): the app writes the facts about your learning into the vault, Obsidian Bases
turn them into dashboards, and a few properties you set by hand steer Flow.

What it writes (and only this: everything else in a note stays byte-for-byte, CRLF kept):
  concept notes   app-owned properties, edited line by line in place: est (learner model now x100), next_retest,
                  open_mistakes, active_misconceptions, misconceptions (links), coverage (% of the note in ideas);
                  marker blocks <!-- app:start my-misconceptions --> / exam-traps under their own headings
  lecture notes   `concepts` (links) and a `concepts` body block, so the Lecture coverage view works
  Learning/       Learning.base, Home.md (once), Top Traps.md (a block), Misconceptions/<Name>.md, created only for a
                  misconception seen twice or with a confident error
  Journal/<day>   one `## Study session` block per day, replaced in place
  .obsidian/types.json   missing property types added; an existing type is never changed

What it reads back (read_overrides, at session start and after each flush; plain frontmatter, Obsidian needn't run):
  focus: true        the topic goes first in Study
  skip: true         the topic leaves the plan (shown as skipped by you)
  my_confidence      orders untested topics
  my_status          on a misconception note: fixed (retests stop, one pre-exam check stays; a later wrong answer
                     makes it active again) or ignore (out of retests and Top Traps)
Edits to app-owned keys are put back on the next write and logged to .hub/obsidian_sync/conflicts.jsonl, except a
hand-set `status: fixed` on a misconception note, which becomes `my_status: fixed`.

Writes are quiet: a block or property whose content hasn't changed isn't written (hashes in
.hub/obsidian_sync/hashes.json), and Flow calls `schedule()` after each answer: one flush 2 s after the last one.

    python tools/obsidian_sync.py            full pass now
    python tools/obsidian_sync.py --dry-run  what would change
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import threading
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))

APP_KEYS = {"concept": ["est", "next_retest", "open_mistakes", "active_misconceptions", "misconceptions", "coverage"],
            "lecture": ["concepts"],
            "misconception": ["mc_id", "aliases", "topics", "module", "class", "count", "first_seen", "last_seen",
                              "last_retest", "next_retest", "status", "max_confidence_when_wrong", "high_conf_errors",
                              "closing", "reflection", "tags"]}
USER_KEYS = {"focus", "skip", "my_confidence", "my_status"}
TYPES = {"est": "number", "next_retest": "date", "open_mistakes": "number", "active_misconceptions": "number",
         "misconceptions": "multitext", "coverage": "number", "concepts": "multitext", "focus": "checkbox",
         "skip": "checkbox", "my_confidence": "number", "my_status": "text", "mc_id": "text", "topics": "multitext",
         "count": "number", "first_seen": "date", "last_seen": "date", "last_retest": "date", "high_conf_errors": "number",
         "closing": "text", "reflection": "text", "max_confidence_when_wrong": "text", "class": "text", "status": "text"}
MARK = re.compile(r"<!-- app:start ([\w-]+) -->\n?(.*?)<!-- app:end \1 -->", re.S)
DIR = ".hub/obsidian_sync"
_lock = threading.RLock()
_timer: threading.Timer | None = None


# ---------------------------------------------------------------- low-level: files, frontmatter, blocks
def _read(p: Path) -> tuple[str, bool]:
    raw = p.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def _write(p: Path, text: str, crlf: bool, mtime: float | None = None, dry: list | None = None):
    if dry is not None:
        dry.append(str(p))
        return
    if mtime is not None and p.exists() and p.stat().st_mtime != mtime:   # changed under us: try again next flush
        raise RuntimeError(f"{p.name} changed while writing")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
    os.replace(tmp, p)


def split_fm(text: str) -> tuple[str, str]:
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---", 4)
    if end < 0:
        return "", text
    return text[4:end + 1], text[end + 1:]


def read_props(text: str) -> dict:
    fm, _ = split_fm(text)
    try:
        import yaml
        d = yaml.safe_load(fm) or {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _yaml_val(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(json.dumps(str(x), ensure_ascii=False) for x in v) + "]"
    s = str(v)
    return json.dumps(s, ensure_ascii=False) if re.search(r"[:#\[\]{}\"',&*!|>%@`]|^\s|\s$", s) else s


def set_keys(text: str, d: dict) -> str:
    """Set frontmatter keys line by line: the key's line (and a block list under it) is replaced in place; a new key
    goes at the end. Every other line stays exactly as it was."""
    fm, body = split_fm(text)
    if not text.startswith("---\n"):
        return "---\n" + "".join(f"{k}: {_yaml_val(v)}".rstrip() + "\n" for k, v in d.items()) + "---\n" + text
    for k, v in d.items():
        line = f"{k}: {_yaml_val(v)}".rstrip()
        m = re.search(rf"^{re.escape(k)}:[^\n]*\n(?:[ \t]+-[^\n]*\n)*", fm, re.M)
        fm = (fm[:m.start()] + line + "\n" + fm[m.end():]) if m else fm + line + "\n"
    return "---\n" + fm + body


def replace_block(text: str, name: str, inner: str, heading: str = "", before: str = "## Flashcards",
                  lead: str = "") -> str:
    """Swap the contents of <!-- app:start name --> ... <!-- app:end name -->. Missing: add it under `heading`
    (made, with `lead` under it, just before `before` if that heading exists, else at the end)."""
    block = f"<!-- app:start {name} -->\n{inner.rstrip()}\n<!-- app:end {name} -->"
    for m in MARK.finditer(text):
        if m.group(1) == name:
            return text[:m.start()] + block + text[m.end():]
    if heading:
        h = re.search(rf"^{re.escape(heading)}[ \t]*\n", text, re.M)
        if h:
            return text[:h.end()] + block + "\n" + text[h.end():]
        add = f"{heading}\n" + (lead + "\n" if lead else "") + block + "\n\n"
        b = re.search(rf"^{re.escape(before)}\b", text, re.M) if before else None
        if b:
            return text[:b.start()] + add + text[b.start():]
        return text.rstrip("\n") + "\n\n" + add
    return text.rstrip("\n") + "\n\n" + block + "\n"


# ---------------------------------------------------------------- the writer
class Writer:
    """Collects every change for one pass and writes each file at most once, only if it changed."""

    def __init__(self, vault: Path, dry: bool = False):
        self.vault = vault
        self.dry = [] if dry else None
        self.files: dict[Path, list] = {}
        self.hf = vault / DIR / "hashes.json"
        try:
            self.hashes = json.loads(self.hf.read_text(encoding="utf-8"))
        except Exception:
            self.hashes = {}
        self.conflicts: list[dict] = []

    def load(self, p: Path) -> tuple[str, bool, float] | None:
        if p not in self.files:
            if not p.exists():
                return None
            text, crlf = _read(p)
            self.files[p] = [text, crlf, p.stat().st_mtime, text]
        f = self.files[p]
        return f[0], f[1], f[2]

    def create(self, p: Path, text: str):
        if p not in self.files and not p.exists():
            self.files[p] = [text, False, None, None]

    def edit(self, p: Path, fn):
        if self.load(p) is None and p not in self.files:
            return
        self.files[p][0] = fn(self.files[p][0])

    def flush(self) -> list[str]:
        out = []
        for p, (text, crlf, mtime, orig) in self.files.items():
            if text == orig:
                continue
            key = str(p.relative_to(self.vault))
            h = hashlib.sha1(text.encode()).hexdigest()
            try:
                _write(p, text, crlf, mtime, self.dry)
                out.append(key)
                self.hashes[key] = h
            except Exception as e:
                print("obsidian_sync:", e)
        if self.dry is None:
            self.hf.parent.mkdir(parents=True, exist_ok=True)
            self.hf.write_text(json.dumps(self.hashes, indent=0), encoding="utf-8")
            if self.conflicts:
                with (self.vault / DIR / "conflicts.jsonl").open("a", encoding="utf-8") as fh:
                    for c in self.conflicts:
                        fh.write(json.dumps(c, ensure_ascii=False) + "\n")
        return out


def readable(slug: str) -> str:
    return re.sub(r"[\\/:*?\"<>|#^\[\]]", "", slug.replace("-", " ")).strip().capitalize()[:80] or "Misconception"


def concept_notes(vault: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for p in sorted(vault.glob("Modules/*/Concepts/**/*.md")):
        out.setdefault(p.stem, p)
    return out


def mc_groups(items: list[dict]) -> dict[str, list[dict]]:
    """Mistakes grouped by misconception slug, else by repeat_of chain (keyed by the first record's id)."""
    by_id = {m["id"]: m for m in items}
    groups: dict[str, list[dict]] = {}
    for m in items:
        if m.get("class") == "fragile":
            continue
        if m.get("misconception"):
            key = m["misconception"]
        else:
            r, seen = m, set()
            while r.get("repeat_of") and r["repeat_of"] in by_id and r["id"] not in seen:
                seen.add(r["id"])
                r = by_id[r["repeat_of"]]
            key = "chain-" + r["id"]
        groups.setdefault(key, []).append(m)
    return groups


def wants_note(ms: list[dict]) -> bool:
    import mistakes
    count = sum(mistakes.occurrences(m) for m in ms)
    return count >= 2 or any(m.get("hc") for m in ms)


def _status(ms: list[dict]) -> str:
    st = [m.get("status", "open") for m in ms]
    return "fixed" if all(s == "fixed" for s in st) else "improving" if all(s in ("fixed", "improving") for s in st) else "active"


def _closing(ms: list[dict]) -> str:
    import mistakes
    open_ = [m for m in ms if m.get("status") != "fixed"]
    if not open_:
        return "done"
    m = open_[0]
    need = 4 if m.get("hc") else 3
    days = len({r["date"] for r in mistakes.counted(m)}) if m.get("schema") == 2 else 0
    return f"{min(days, need)}/{need}"


def sync(vault: Path = VAULT, dry: bool = False, today: dt.date | None = None) -> dict:
    """One full pass. Returns {"written": [...], "overrides": {...}}."""
    import mistakes
    with _lock:
        today = today or dt.date.today()
        w = Writer(vault, dry)
        items = mistakes.load(vault)
        ov = read_overrides(vault, items, w)
        notes = concept_notes(vault)
        try:
            from learner import events, model
            mdl = model.build(vault, events.load(vault), today)["topics"]
        except Exception:
            mdl = {}
        cov = {}
        for f in (vault / ".hub" / "flow" / "coverage").glob("*.json"):
            try:
                for t, d in json.loads(f.read_text(encoding="utf-8")).get("topics", {}).items():
                    cov[t] = d.get("pct")
            except Exception:
                pass
        groups = mc_groups(items)
        mc_note: dict[str, str] = {}   # group key -> note name
        for key, ms in groups.items():
            if not wants_note(ms):
                continue
            name = readable(key if not key.startswith("chain-") else (ms[0].get("summary") or key)[:60])
            mc_note[key] = name
            _write_mc(w, vault, key, name, ms, ov)
        # concept notes
        by_concept: dict[str, list[dict]] = {}
        for m in items:
            by_concept.setdefault(m["concept"], []).append(m)
        for c, p in notes.items():
            ms = by_concept.get(c, [])
            live = [m for m in ms if m.get("status") != "fixed" and m.get("class") != "fragile" and m.get("my_status") not in ("fixed", "ignore")]
            mcs = sorted({mc_note[k] for k, g in groups.items() if k in mc_note and any(m["concept"] == c for m in g)})
            active = sorted({mc_note[k] for k, g in groups.items() if k in mc_note and any(m["concept"] == c for m in g)
                             and _status(g) != "fixed" and ov["my_status"].get(k) not in ("fixed", "ignore")})
            due = sorted(m.get("due") for m in live if m.get("due"))
            now = (mdl.get(c) or {}).get("now")
            props = {"est": round(now * 100) if now is not None else "", "next_retest": due[0] if due else "",
                     "open_mistakes": len(live), "active_misconceptions": len(active),
                     "misconceptions": [f"[[{n}]]" for n in mcs], "coverage": cov.get(c, "")}
            cur = read_props(w.load(p)[0]) if w.load(p) else {}
            if not ms and not cur.get("est") and props["est"] == "" and props["coverage"] == "" and "## My misconceptions" not in w.load(p)[0]:
                continue   # nothing to say about this one yet: the note isn't touched
            last = w.hashes.get("props:" + str(p.relative_to(vault)), {})
            for k in ("est", "open_mistakes", "active_misconceptions", "coverage"):   # a hand edit of an app key: put back, logged
                if k in cur and k in last and str(cur[k]) != str(last[k]) and str(cur[k]) != str(props[k]):
                    w.conflicts.append({"at": dt.datetime.now().isoformat(timespec="seconds"), "path": str(p.relative_to(vault)),
                                        "key": k, "found": cur[k], "now": props[k]})
            w.hashes["props:" + str(p.relative_to(vault))] = {k: props[k] for k in ("est", "open_mistakes", "active_misconceptions", "coverage")}
            w.edit(p, lambda t, props=props: set_keys(t, {k: v for k, v in props.items() if v not in ("", []) or k in read_props(t)}))
            lines = [f"- [[{n}]] ×{sum(1 for k, g in groups.items() if mc_note.get(k) == n for m in g if m['concept'] == c)}"
                     + (" (fixed)" if n not in active else "") for n in mcs] or ["- none yet"]
            w.edit(p, lambda t, lines=lines: replace_block(t, "my-misconceptions", "\n".join(lines), "## My misconceptions",
                                                           lead="![[Learning.base#Here]]"))
            traps = _traps_for(ms)
            if traps or "exam-traps" in w.load(p)[0]:
                w.edit(p, lambda t, traps=traps: replace_block(t, "exam-traps", "\n".join(traps) or "- none yet", "## Exam traps"))
        _lectures(w, vault, notes)
        for ov_p in sorted(vault.glob("Modules/*/_Overview.md")):
            if w.load(ov_p):
                w.edit(ov_p, lambda t: replace_block(t, "learning-views", "## Weak topics\n![[Learning.base#Module weak]]\n\n"
                                                     "## Traps\n![[Learning.base#Module traps]]\n\n## Exam-ready\n![[Learning.base#Exam-ready]]",
                                                     "## Your learning", before=""))
        _learning(w, vault, items, mc_note, groups, ov)
        _types(w, vault)
        written = w.flush()
        return {"written": written, "overrides": {k: (sorted(v) if isinstance(v, set) else v) for k, v in ov.items()},
                "conflicts": w.conflicts}


def _traps_for(ms: list[dict]) -> list[str]:
    out = []
    for m in ms:
        r = m.get("reflection") or {}
        if r.get("check") and m.get("my_status") != "ignore":
            line = f"- Check: {r['check']}" + (f" (you thought: {r['thought']})" if r.get("thought") else "")
            if line not in out:
                out.append(line)
    return out[:8]


def _write_mc(w: Writer, vault: Path, key: str, name: str, ms: list[dict], ov: dict):
    import mistakes
    p = vault / "Learning" / "Misconceptions" / f"{name}.md"
    conf = {"sure": 3, "high": 3, "unsure": 2, "low": 1, "guess": 1}
    worst = max((m.get("confidence") or "" for m in ms), key=lambda c: conf.get(c, 0), default="")
    retests = sorted(r["date"] for m in ms for r in m.get("retests", []))
    dues = sorted(m.get("due") for m in ms if m.get("due") and m.get("status") != "fixed")
    refl = next((m["reflection"] for m in reversed(ms) if m.get("reflection")), {})
    props = {"mc_id": key, "aliases": [key], "topics": [f"[[{t}]]" for t in dict.fromkeys(m["concept"] for m in ms)],
             "module": ms[0].get("module", ""), "class": ms[-1].get("class", ""),
             "count": sum(mistakes.occurrences(m) for m in ms),
             "first_seen": min(m["date"] for m in ms), "last_seen": max(m["date"] for m in ms),
             "last_retest": retests[-1] if retests else "", "next_retest": dues[0] if dues else "",
             "status": _status(ms), "max_confidence_when_wrong": worst, "high_conf_errors": sum(1 for m in ms if m.get("hc")),
             "closing": _closing(ms),
             "reflection": " / ".join(x for x in (refl.get("thought"), refl.get("because"), refl.get("check")) if x)[:300],
             "tags": ["misconception"]}
    if not p.exists():
        w.create(p, "---\nmy_status:\n---\n# " + name + "\n\n_Anything you write outside the app blocks stays yours._\n")
    w.edit(p, lambda t: set_keys(t, props))
    topics = "Topics: " + ", ".join(f"[[{t}]]" for t in dict.fromkeys(m["concept"] for m in ms))
    w.edit(p, lambda t: replace_block(t, "topics", topics))
    ev = "\n".join(f"- {m['date']} · {m['concept']}: you wrote \"{(m.get('mine') or '')[:120]}\"; expected \"{(m.get('expected') or '')[:120]}\""
                   + (f" · {m['status']}" if m.get("status") else "") for m in ms[-8:])
    w.edit(p, lambda t: replace_block(t, "evidence", "## What happened\n" + ev))
    if ov["reactivated"].get(key):
        w.edit(p, lambda t: replace_block(t, "note", "> [!warning] You marked this fixed, but got it wrong again on "
                                          f"{ov['reactivated'][key]}. Clear `my_status` once it's really fixed."))


def _lectures(w: Writer, vault: Path, notes: dict[str, Path]):
    for p in sorted(vault.glob("Modules/*/Lectures/*.md")):
        got = w.load(p)
        if not got:
            continue
        text = got[0]
        m = re.search(r"^## Concepts covered\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
        names = re.findall(r"\[\[([^\]|#]+)", m.group(1)) if m else []
        names = [n.strip() for n in names if n.strip() in notes]
        if not names:
            continue
        links = [f"[[{n}]]" for n in dict.fromkeys(names)]
        w.edit(p, lambda t, links=links: set_keys(t, {"concepts": links}))
        w.edit(p, lambda t, links=links: replace_block(t, "concepts", "![[Learning.base#Lecture coverage]]\n\nConcepts: " + ", ".join(links)))


BASE = """# Made by the Study Hub (tools/obsidian_sync.py). Edit freely: the app reads the Study queue view's rules too.
filters:
  or:
    - file.hasTag("concept")
    - file.inFolder("Learning/Misconceptions")
formulas:
  active: 'file.inFolder("Learning/Misconceptions") && status != "fixed" && my_status != "fixed" && my_status != "ignore"'
  overdue: 'if(next_retest, (today() - date(next_retest)).days, "")'
  ready: 'if(est >= 80 && open_mistakes == 0 && active_misconceptions == 0, 1, 0)'
  band: 'if(est.isEmpty(), "untested", if(est < 50, "weak", if(est < 80, "shaky", "strong")))'
views:
  - type: table
    name: Weak now
    limit: 20
    filters:
      and:
        - file.hasTag("concept")
        - skip != true
        - or:
            - est < 50
            - focus == true
            - open_mistakes > 0
    order: [file.name, module, est, mastery, open_mistakes, next_retest, focus]
    sort:
      - property: est
        direction: ASC
  - type: table
    name: Top misconceptions
    groupBy:
      property: module
      direction: ASC
    filters: formula.active
    order: [file.name, class, count, high_conf_errors, last_seen]
    sort:
      - property: count
        direction: DESC
  - type: table
    name: High-confidence errors
    filters:
      and:
        - formula.active
        - high_conf_errors > 0
    order: [file.name, module, max_confidence_when_wrong, high_conf_errors, reflection]
  - type: table
    name: Due for retest
    filters:
      and:
        - formula.active
        - next_retest <= today()
    order: [file.name, module, next_retest, formula.overdue, closing]
  - type: table
    name: Exam-ready
    filters: file.hasTag("concept") && skip != true
    groupBy:
      property: module
      direction: ASC
    order: [file.name, est, formula.band, formula.ready, coverage]
    summaries:
      formula.ready: Average
  - type: table
    name: Study queue
    filters:
      and:
        - file.hasTag("concept")
        - skip != true
        - or:
            - focus == true
            - est < 60
            - next_retest <= today()
    order: [file.name, module, est, focus, next_retest]
  - type: list
    name: Here
    filters:
      and:
        - file.inFolder("Learning/Misconceptions")
        - file.hasLink(this.file)
    order: [file.name, status, count, reflection]
  - type: table
    name: Lecture coverage
    filters:
      and:
        - file.hasTag("concept")
        - this.file.hasLink(file)
    order: [file.name, est, formula.band, open_mistakes, coverage]
  - type: table
    name: Module weak
    filters:
      and:
        - file.hasTag("concept")
        - file.inFolder(this.file.folder)
        - est < 60
    order: [file.name, est, open_mistakes]
  - type: table
    name: Module traps
    filters:
      and:
        - formula.active
        - this.file.folder == "Modules/" + module
    order: [file.name, count, reflection]
"""

HOME = """# Learning

How it works: the Study Hub writes what it knows about your learning into these notes; set `focus` or `skip` on a
concept note, or `my_status` (fixed / ignore) on a misconception note, and Flow follows it.

## Weak now
![[Learning.base#Weak now]]

## Due for retest
![[Learning.base#Due for retest]]

## High-confidence errors
![[Learning.base#High-confidence errors]]

## Exam-ready
![[Learning.base#Exam-ready]]

[[Top Traps]]
"""


def _learning(w: Writer, vault: Path, items: list[dict], mc_note: dict, groups: dict, ov: dict):
    import mistakes
    lb = vault / "Learning" / "Learning.base"
    w.create(lb, BASE)
    w.create(vault / "Learning" / "Home.md", HOME)
    tt = vault / "Learning" / "Top Traps.md"
    w.create(tt, "# Top traps\n\nThe things to check in the exam, from your own mistakes. Read it 48 h, 24 h and on the "
                 "morning of each exam.\n")
    rank = []
    for key, name in mc_note.items():
        g = groups[key]
        if ov["my_status"].get(key) == "ignore" or _status(g) == "fixed":
            continue
        refl = next((m["reflection"] for m in reversed(g) if m.get("reflection")), {})
        score = sum(mistakes.occurrences(m) for m in g) + 2 * sum(1 for m in g if m.get("hc"))
        line = f"- [[{name}]] ×{sum(mistakes.occurrences(m) for m in g)}"
        if refl:
            line += " · " + " / ".join(f"{a} {refl[b]}" for a, b in (("thought", "thought"), ("because", "because"), ("check", "check")) if refl.get(b))
        else:
            line += f" · {(g[-1].get('why') or g[-1].get('summary') or '')[:140]}"
        rank.append((g[0].get("module", ""), -score, max(m["date"] for m in g), line))
    out = []
    for mod in sorted({r[0] for r in rank}):
        rows = sorted([r for r in rank if r[0] == mod], key=lambda r: (r[1], r[2]))
        out.append(f"## {mod or 'Other'}\n" + "\n".join(r[3] for r in rows[:10]))
    w.edit(tt, lambda t: replace_block(t, "top-traps", "\n\n".join(out) or "Nothing yet: misconceptions you make twice, "
                                                                        "or confidently, appear here."))
    if w.dry is None:
        try:
            mistakes.top_traps(vault)   # the JSON twin, for Flow
        except Exception:
            pass


def _types(w: Writer, vault: Path):
    p = vault / ".obsidian" / "types.json"
    if not (vault / ".obsidian").exists():
        return
    try:
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"types": {}}
    except Exception:
        return
    types = cur.setdefault("types", {})
    for k, v in TYPES.items():
        if k not in types:
            types[k] = v
        elif types[k] != v:
            w.conflicts.append({"at": dt.datetime.now().isoformat(timespec="seconds"), "path": ".obsidian/types.json",
                                "key": k, "found": types[k], "wanted": v})
    text = json.dumps(cur, indent=2) + "\n"
    if p.exists():
        w.edit(p, lambda t: text if json.loads(t or "{}") != cur else t)
    else:
        w.create(p, text)


# ---------------------------------------------------------------- read-back
def read_overrides(vault: Path = VAULT, items: list[dict] | None = None, w: Writer | None = None) -> dict:
    """What you set by hand in Obsidian. Also applies my_status to the mistake records (an optional field)."""
    import mistakes
    out = {"focus": set(), "skip": set(), "my_confidence": {}, "my_status": {}, "reactivated": {}}
    for c, p in concept_notes(vault).items():
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        if not any(k in text for k in ("focus:", "skip:", "my_confidence:")):
            continue
        d = read_props(text)
        if d.get("focus") is True:
            out["focus"].add(c)
        if d.get("skip") is True:
            out["skip"].add(c)
        if isinstance(d.get("my_confidence"), (int, float)):
            out["my_confidence"][c] = d["my_confidence"]
    seen_f = vault / DIR / "overrides.json"
    try:
        seen = json.loads(seen_f.read_text(encoding="utf-8"))
    except Exception:
        seen = {}
    for p in sorted((vault / "Learning" / "Misconceptions").glob("*.md")):
        d = read_props(p.read_text(encoding="utf-8"))
        key = str(d.get("mc_id") or "")
        if not key:
            continue
        ms = str(d.get("my_status") or "").strip().lower()
        if not ms and str(d.get("status") or "") == "fixed" and items is not None:
            g = mc_groups(items).get(key, [])
            if g and _status(g) != "fixed":   # a hand-set status: it becomes my_status
                ms = "fixed"
                if w is not None:
                    w.edit(p, lambda t: set_keys(t, {"my_status": "fixed"}))
                    w.conflicts.append({"at": dt.datetime.now().isoformat(timespec="seconds"), "path": str(p.relative_to(vault)),
                                        "key": "status", "found": "fixed", "now": "my_status: fixed"})
        if ms in ("fixed", "ignore", "active"):
            out["my_status"][key] = ms
            seen.setdefault(key, {"status": ms, "at": dt.date.today().isoformat()})
            if seen[key]["status"] != ms:
                seen[key] = {"status": ms, "at": dt.date.today().isoformat()}
    # apply to the records: evidence after the override beats it
    items = mistakes.load(vault) if items is None else items
    groups = mc_groups(items)
    changed = False
    for key, ms in out["my_status"].items():
        since = seen.get(key, {}).get("at", "")
        for m in groups.get(key, []):
            wrong_after = any(not r.get("correct") and r["date"] > since for r in m.get("retests", [])) or m["date"] > since
            want = ms if ms != "active" else ""
            if ms == "fixed" and wrong_after:
                out["reactivated"][key] = max([r["date"] for r in m.get("retests", []) if not r.get("correct")] + [m["date"]])
                want = ""
            if (m.get("my_status") or "") != want:
                m["my_status"] = want
                changed = True
    for key, g in groups.items():   # cleared in Obsidian: cleared on the records
        if key not in out["my_status"]:
            for m in g:
                if m.get("my_status"):
                    m["my_status"] = ""
                    changed = True
    if changed and (w is None or w.dry is None):
        mistakes.save(vault, items)
    if w is None or w.dry is None:
        seen_f.parent.mkdir(parents=True, exist_ok=True)
        seen_f.write_text(json.dumps(seen, indent=1), encoding="utf-8")
    return out


_OV_CACHE: dict = {}


def overrides_cached(vault: Path, max_age: float = 30.0) -> dict:
    """read_overrides without the record updates, cached for Flow's planner (cheap: reads frontmatter only)."""
    import time
    k = str(vault)
    hit = _OV_CACHE.get(k)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    out = {"focus": set(), "skip": set(), "my_confidence": {}}
    for c, p in concept_notes(vault).items():
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        if "focus:" not in text and "skip:" not in text and "my_confidence:" not in text:
            continue
        d = read_props(text)
        if d.get("focus") is True:
            out["focus"].add(c)
        if d.get("skip") is True:
            out["skip"].add(c)
        if isinstance(d.get("my_confidence"), (int, float)):
            out["my_confidence"][c] = d["my_confidence"]
    _OV_CACHE[k] = (time.time(), out)
    return out


# ---------------------------------------------------------------- daily note and the debounced flush
def session_summary(vault: Path, day: dt.date | None = None):
    day = day or dt.date.today()
    rows = []
    f = vault / "Progress" / "results.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith('{"date": "' + day.isoformat()) and '"source": "flow-' in line:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    if not rows:
        return
    import mistakes
    ms = mistakes.load(vault)
    new = [m for m in ms if m["date"] == day.isoformat() and m.get("class") != "fragile"]
    fixed = [m for m in ms if m.get("status") == "fixed" and any(r["date"] == day.isoformat() for r in m.get("retests", []))]
    right = sum(1 for r in rows if r.get("marks", 0) >= r.get("of", 1))
    try:
        st = json.loads((vault / "Progress" / "flow" / "study.json").read_text(encoding="utf-8"))
        mins = round(sum((st.get("days", {}).get(day.isoformat()) or {}).values()))
    except Exception:
        mins = 0
    mods = sorted({r.get("module", "") for r in rows})
    text = (f"- {len(rows)} answers, {right} right ({round(100 * right / len(rows))}%), about {mins} min · {', '.join(mods)}\n"
            f"- mistakes: {len(new)} new" + (f" ({', '.join('[[' + m['concept'] + ']]' for m in new[:6])})" if new else "")
            + f", {len(fixed)} fixed\n- [[Top Traps]] · [[Home|Learning]]")
    p = vault / "Journal" / f"{day}.md"
    if not p.exists():
        try:
            import journal
            journal._day_note(vault, day)
        except Exception:
            return
    text0, crlf = _read(p)
    new_text = replace_block(text0, "study-summary", text, "## Study session", before="")
    if new_text != text0:
        _write(p, new_text, crlf, p.stat().st_mtime)


def schedule(vault: Path, delay: float = 2.0):
    """Called after each answer: one sync 2 s after the last one (single background timer)."""
    global _timer
    if os.environ.get("OBSIDIAN_SYNC_OFF"):
        return
    with _lock:
        if _timer:
            _timer.cancel()
        _timer = threading.Timer(delay, _run, args=(vault,))
        _timer.daemon = True
        _timer.start()


def _run(vault: Path):
    try:
        sync(vault)
        session_summary(vault)
        _OV_CACHE.clear()
    except Exception as e:
        print("obsidian_sync:", e)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    r = sync(VAULT, dry=a.dry_run)
    print(("would write" if a.dry_run else "wrote"), len(r["written"]), "file(s)")
    for p in r["written"][:60]:
        print("  ", p)
    if r["conflicts"]:
        print(len(r["conflicts"]), "conflict(s) logged")
    if not a.dry_run:
        session_summary(VAULT)
