"""Everything the student has already done on a topic, so an explanation can build on it instead of starting cold:
marked answers (with confidence), recorded mistakes and the misconception behind each, retest outcomes, flashcards
they keep missing, and their current mastery.

The hub finds the topics a tutor message is about (concept names in the message, plus the best-matching topic notes
in the vault) and puts this block in front of the message, with instructions to hammer the misconceptions down.

    python tools/topic_history.py "Two's Complement" "Carry and Overflow Conditions"
    python tools/topic_history.py --from-text "why does adding two positive numbers give a negative?"
"""
from __future__ import annotations
import os

import argparse
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
import mistakes  # noqa: E402
import results  # noqa: E402
import practice_log  # noqa: E402

HOW = ("(Their history on this topic is below. Build the explanation on it: start from what they've shown they know; "
       "take each recorded misconception head-on (say what they thought, why it's tempting, and the concrete case that "
       "breaks it, using the lecture's notation); if an earlier explanation didn't stick, explain it from a different "
       "angle rather than repeating it; finish with ONE question that someone holding the misconception would get "
       "wrong, then record the outcome with `python tools/mistakes.py result <id> correct|wrong`.)")


def concept_paths(vault: Path = VAULT) -> dict[str, Path]:
    return {p.stem: p for p in vault.glob("Modules/*/Concepts/*.md")}


def concepts_in(text: str, vault: Path = VAULT, limit: int = 3) -> list[str]:
    """Concept names that appear in the text (longest first, so 'Two's Complement Representation' beats 'Two's Complement')."""
    plain = lambda s: re.sub(r"\s+", " ", re.sub(r"['’`]", "", s.lower()))  # noqa: E731  ("twos complement" = "Two's Complement")
    low = " " + plain(text) + " "
    found = []
    for name in sorted(concept_paths(vault), key=len, reverse=True):
        n = plain(name)
        if len(n) >= 4 and re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", low) and not any(n in plain(f) for f in found):
            found.append(name)
    return found[:limit]


def _mastery(p: Path) -> str:
    t = p.read_text(encoding="utf-8", errors="replace")
    fm = t[4:t.find("\n---", 4)] if t.startswith("---\n") else ""
    get = lambda k: (re.search(rf"^{k}:[ \t]*(.*)$", fm, re.M) or [None, ""])[1].strip()  # noqa: E731
    m, c, n = get("mastery"), get("code"), get("tested") or "0"
    return f"mastery {m or 'untested'}" + (f", code {c}" if c else "") + f", tested {n}×"


def history(names: list[str], vault: Path = VAULT) -> str:
    paths = concept_paths(vault)
    rows = results.load(vault)
    ms = mistakes.load(vault)
    misses: dict[str, list[str]] = {}
    log = vault / "Progress" / "flashcards" / "reviews.jsonl"
    if log.exists():
        for l in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(l) if l.strip() else {}
            a = e.get("after") or {}
            if e.get("type") == "review" and e.get("grade") == "again" and a.get("path"):
                misses.setdefault(Path(a["path"]).stem, []).append(a.get("q", ""))
    lessons = practice_log.load_lessons(vault)   # what the coach spotted on practice problems tied to these topics
    blocks = []
    for name in names:
        if name not in paths:
            continue
        lines = [f"### {name} ({_mastery(paths[name])})"]
        mine = [r for r in rows if name in r.get("concepts", [])][-6:]
        for r in mine:
            where = Path(r["paper"]).stem if r.get("paper") else r.get("source", "")
            lines.append(f"- answered {r['q']} ({where}, {r['date'][:10]}): {r['marks']:g}/{r['of']:g}"
                         + (f", said '{r['confidence']}'" if r.get("confidence") else "")
                         + (" ← confident but wrong" if r.get("confidence") == "sure" and r["of"] and r["marks"] / r["of"] < .5 else ""))
        for m in [m for m in ms if m["concept"] == name][-5:]:
            res = " ".join("✓" if x.get("correct") else "✗" for x in m.get("retests", []))
            lines.append(f"- mistake [{m['id']}] {m['status']}{' REPEATED' if m.get('repeats') else ''}: Q \"{m['question'][:120]}\" | "
                         f"they said \"{m['mine'][:100]}\" | correct \"{m['expected'][:120]}\""
                         + (f" | likely misconception: {m['why'][:160]}" if m.get("why") else "")
                         + (f" [{m['misconception']}]" if m.get("misconception") else "")
                         + (f" | pattern: {m['pattern']}" if m.get("pattern") else "")
                         + (" | RELAPSE of one that had been fixed" if m.get("relapse") else "")
                         + (f" | retests {res}" if res else ""))
        for x in [x for x in lessons if name in x.get("topics", [])][-4:]:
            lines.append(f"- coding lesson [{x['kind']}] on {x['title']} ({x['date']}): {x['text'][:140]}")
        for q in sorted(set(misses.get(name, [])))[:4]:
            lines.append(f"- flashcard missed {misses[name].count(q)}×: {q[:120]}")
        if len(lines) == 1:
            lines.append("- nothing attempted yet on this topic: find their level with one quick question before explaining")
        blocks.append("\n".join(lines))
    return (HOW + "\n" + "\n".join(blocks) + "\n") if blocks else ""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--from-text", default="")
    a = ap.parse_args()
    print(history(a.names or concepts_in(a.from_text)) or "(no matching topics)")
