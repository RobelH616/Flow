"""What the tutor has learned about HOW this student learns, kept honest: every line must point at the evidence.

The learner model's numbers are computed. This is the part that can't be: which explanations landed, which didn't,
how they like to work. The discipline is borrowed from DeepTutor's memory design (HKUDS/DeepTutor, Apache-2.0; no
code copied): observations are short, written as what the student DID rather than what they ARE, each cites at
least one record that exists in the vault, and they are removed with a stated reason when they stop being true.

    python tools/learner/notes.py add --section worked --text "Sets clicked once ⊂ vs ⊆ was shown on one concrete pair" --ref "[[Sets]]" --ref mistake:e5aa370b28
    python tools/learner/notes.py edit <id> --text "..." [--ref ...]
    python tools/learner/notes.py remove <id> --reason contradicted|superseded|stale|low-signal
    python tools/learner/notes.py show

Stored in Progress/learner/observations.json, shown in Progress/learner/How I learn.md, and given to the tutor with
every message (through the learner model's summary).
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[2])
SECTIONS = {"worked": "Explanations that worked", "failed": "Explanations that didn't land",
            "habits": "How they work", "prefers": "What they've asked for"}
REASONS = ("contradicted", "superseded", "stale", "low-signal")
MAX_CHARS = 240
# words that turn one observation into a claim about the person; allowed only inside the student's quoted words
VAGUE = re.compile(r"\b(always|never|mastered|expert|genius|loves|hates|fully understands?|deeply|truly|passionate|naturally)\b", re.I)


def _file(vault: Path) -> Path:
    return vault / "Progress" / "learner" / "observations.json"


def load(vault: Path = VAULT) -> dict:
    f = _file(vault)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"entries": [], "removed": []}


def _save(vault: Path, data: dict):
    f = _file(vault)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    (f.parent / "How I learn.md").write_text(markdown(data), encoding="utf-8")


def resolve(vault: Path, ref: str) -> str:
    """A reference that exists, in its stored form, or '' if it points at nothing."""
    ref = ref.strip()
    if ref.startswith("mistake:"):
        f = vault / "Progress" / "mistakes.json"
        ids = {m["id"] for m in json.loads(f.read_text(encoding="utf-8"))} if f.exists() else set()
        return ref if ref.split(":", 1)[1] in ids else ""
    name = re.sub(r"^\[\[|\]\]$", "", ref).split("|")[0].split("#")[0].strip()
    if not name:
        return ""
    p = vault / (name if name.endswith(".md") else name + ".md")
    if "/" in name and p.exists():
        return f"[[{p.relative_to(vault).as_posix()[:-3]}]]"
    for hit in vault.rglob(Path(name).name + ("" if name.endswith(".md") else ".md")):
        if not any(part.startswith(".") for part in hit.relative_to(vault).parts):
            return f"[[{hit.stem}]]"
    return ""


def check(vault: Path, section: str, text: str, refs: list[str]) -> tuple[str, list[str]]:
    text = re.sub(r"\s+", " ", text).strip()
    if section not in SECTIONS:
        raise ValueError(f"section must be one of {', '.join(SECTIONS)}")
    if not 12 <= len(text) <= MAX_CHARS:
        raise ValueError(f"an observation is one specific sentence (12-{MAX_CHARS} characters); this is {len(text)}")
    unquoted = re.sub(r"[\"“”'‘’][^\"“”'‘’]*[\"“”'‘’]", "", text)
    if (m := VAGUE.search(unquoted)):
        raise ValueError(f"'{m.group(0)}' claims more than one piece of evidence can show: say what they did, and when")
    good = [r for r in (resolve(vault, r) for r in refs) if r]
    if not good:
        raise ValueError("needs at least one --ref that exists: a note name ([[Sets]], a chat, a marked paper) or mistake:<id>")
    return text, list(dict.fromkeys(good))


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def add(vault: Path, section: str, text: str, refs: list[str], today: dt.date | None = None) -> dict:
    text, refs = check(vault, section, text, refs)
    data = load(vault)
    for e in data["entries"]:
        a, b = _words(e["text"]), _words(text)
        if e["section"] == section and a and len(a & b) / len(a | b) >= 0.7:
            raise ValueError(f"already recorded as {e['id']}: \"{e['text']}\". Use `edit {e['id']}` to sharpen it or add evidence.")
    e = {"id": "o" + hashlib.sha1(f"{section}|{text}".encode()).hexdigest()[:8], "section": section, "text": text, "refs": refs,
         "added": f"{today or dt.date.today()}", "updated": f"{today or dt.date.today()}"}
    data["entries"].append(e)
    _save(vault, data)
    return e


def edit(vault: Path, oid: str, text: str = "", refs: list[str] = (), today: dt.date | None = None) -> dict:
    data = load(vault)
    e = next(x for x in data["entries"] if x["id"] == oid)
    new_text, new_refs = check(vault, e["section"], text or e["text"], list(refs) + e["refs"])
    e |= {"text": new_text, "refs": new_refs, "updated": f"{today or dt.date.today()}"}
    _save(vault, data)
    return e


def remove(vault: Path, oid: str, reason: str, today: dt.date | None = None) -> dict:
    if reason not in REASONS:
        raise ValueError(f"reason must be one of {', '.join(REASONS)}")
    data = load(vault)
    e = next(x for x in data["entries"] if x["id"] == oid)
    data["entries"].remove(e)
    data["removed"].append(e | {"removed": f"{today or dt.date.today()}", "reason": reason})
    _save(vault, data)
    return e


def text(vault: Path = VAULT, today: dt.date | None = None) -> str:
    """For prompts: each observation with how long ago it was last confirmed (so stale ones are treated with care)."""
    today = today or dt.date.today()
    es = load(vault)["entries"]
    if not es:
        return ""
    lines = ["How they learn (each line is backed by a record; add to it with `python tools/learner/notes.py add`, "
             "and remove a line that no longer holds):"]
    for key, title in SECTIONS.items():
        mine = [e for e in es if e["section"] == key]
        if mine:
            lines.append(f"{title}: " + "; ".join(
                f"[{e['id']}] {e['text']} ({(today - dt.date.fromisoformat(e['updated'])).days} days ago)" for e in mine))
    return "\n".join(lines)


def markdown(data: dict) -> str:
    out = ["---", "tags: [progress, learner-model]", "---", "# How I learn", "",
           "_What the tutor has noticed about how you learn. Every line points at the note or mistake it came from. "
           "Written by `tools/learner/notes.py`; tell the tutor if a line is wrong and it will remove it._", ""]
    for key, title in SECTIONS.items():
        mine = [e for e in data["entries"] if e["section"] == key]
        if mine:
            out += [f"## {title}", ""] + [f"- {e['text']} ({', '.join(e['refs'])}; {e['updated']})" for e in mine] + [""]
    return "\n".join(out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("--section", required=True, choices=list(SECTIONS)); p.add_argument("--text", required=True)
    p.add_argument("--ref", action="append", default=[])
    p = sub.add_parser("edit"); p.add_argument("id"); p.add_argument("--text", default=""); p.add_argument("--ref", action="append", default=[])
    p = sub.add_parser("remove"); p.add_argument("id"); p.add_argument("--reason", required=True, choices=REASONS)
    sub.add_parser("show")
    a = ap.parse_args()
    try:
        if a.cmd == "add":
            print("recorded", add(VAULT, a.section, a.text, a.ref)["id"])
        elif a.cmd == "edit":
            print("updated", edit(VAULT, a.id, a.text, a.ref)["id"])
        elif a.cmd == "remove":
            print("removed", remove(VAULT, a.id, a.reason)["id"])
        else:
            print(text() or "Nothing recorded yet.")
    except (ValueError, StopIteration) as e:
        raise SystemExit(f"not recorded: {e or 'no observation with that id'}")
