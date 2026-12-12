"""Coding practice in Obsidian: every problem's note records what happened, and a profile built from all of them
makes the coach (and "Suggest one") adapt to the student. The more they practise, the better it targets them.

Each workspace's notes.md (Coding/<site>/<id>/notes.md, kept out of GitHub) is that problem's Obsidian note:
    ## Lessons    what the coach spotted (bug, edge-case, complexity, approach, style, language, testing)
    ## Timeline   started, every run (pass/fail, first error), hints, reviews, accepted
    ## Coach      every coach exchange, in full
Progress/coding_lessons.jsonl holds every lesson (with the course topics it touches) and Progress/Coding profile.md
sums them up: recurring lessons, hints and runs per solve, level per site, and what the coach should do about it.

    python tools/practice_log.py lesson "Coding/leetcode/two-sum" "Forgot the empty list" --kind edge-case
    python tools/practice_log.py profile            # rewrite Progress/Coding profile.md and print it
    python tools/practice_log.py context "Coding/leetcode/two-sum"   # what the coach is given
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
LESSONS = Path("Progress") / "coding_lessons.jsonl"
PROFILE = Path("Progress") / "Coding profile.md"
SECTIONS = ["Lessons", "Timeline", "Coach"]
KINDS = ["bug", "edge-case", "complexity", "approach", "style", "language", "testing"]
# what the coach should do when a kind of lesson keeps coming back
COACH_RULE = {
    "bug": "ask them to trace a small input by hand before running",
    "edge-case": "before any hint, ask them to list the edge cases (empty, one element, duplicates, limits)",
    "complexity": "ask for the time and space complexity before they code, and whether it fits the limits",
    "approach": "ask for the idea in one sentence and a pattern name before they code",
    "style": "point at one naming or structure fix per review, in the course style guide's terms",
    "language": "check the language feature they reach for, and link the course note that teaches it",
    "testing": "ask them to write a failing test first for the case they're fixing",
}
TITLE_RX = re.compile(r'^title:\s*"?(.*?)"?\s*$', re.M)


def _meta(readme: Path) -> dict:
    text = readme.read_text(encoding="utf-8").replace("\r\n", "\n") if readme.exists() else ""
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    out = {}
    for line in (m[1].splitlines() if m else []):
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def info(vault: Path, d: Path) -> dict:
    """What we know about a workspace from its README: title, site, id, url, language, course topics (note names)."""
    import coding
    m = _meta(d / "README.md")
    site = m.get("site", d.parent.name)
    topics = [Path(p).stem for p in re.findall(r'"([^"]+\.md)"', m.get("topics", ""))]
    return {"dir": d.relative_to(vault).as_posix(), "title": m.get("title", d.name), "site": site,
            "site_name": coding.SITE_LABEL(site), "id": m.get("problem", d.name), "url": m.get("url", ""),
            "language": m.get("language", ""), "topics": topics, "status": m.get("status", "")}


def _now() -> str:
    return f"{dt.datetime.now():%Y-%m-%d %H:%M}"


def ensure(vault: Path, d: Path) -> Path:
    """Make notes.md a proper Obsidian note for the problem (alias, links to the problem and its course topics, and the
    Lessons / Timeline / Coach sections). Anything already written in it is kept."""
    n, w = d / "notes.md", info(vault, d)
    raw = n.read_text(encoding="utf-8").replace("\r\n", "\n") if n.exists() else ""
    fm = re.match(r"---\n(.*?)\n---", raw, re.S)
    if not (fm and "aliases:" in fm[1]):   # new, or made before these notes existed: give it the header
        body = re.sub(r"\A---\n.*?\n---\n", "", raw, flags=re.S)
        body = re.sub(r"\A\s*# [^\n]*\n", "", body)        # the old "# Title: notes" heading
        name = f"{w['title']} ({w['site_name']})".replace('"', "'")
        links = [f"[Problem on {w['site_name']}]({w['url']})" if w["url"] else "", f"[[{w['dir']}/README|Workspace]]"]
        links += [f"[[{t}]]" for t in w["topics"]]
        raw = (f"---\ntags: [coding-notes, {w['site']}]\naliases: [\"{name}\"]\nsite: {w['site']}\nproblem: \"{w['id']}\"\n---\n"
               f"# {name}\n\n{' · '.join(x for x in links if x)}\n" + (f"\n{body.strip()}\n" if body.strip() else ""))
    for s in SECTIONS:
        if f"\n## {s}\n" not in raw:
            raw = raw.rstrip("\n") + f"\n\n## {s}\n"
    n.write_text(raw, encoding="utf-8")
    return n


def section(raw: str, name: str) -> str:
    """The text under a ## heading (up to the next one)."""
    raw = raw.replace("\r\n", "\n")
    head = f"\n## {name}\n"
    return raw.split(head, 1)[1].split("\n## ", 1)[0].strip() if head in raw else ""


def _append(n: Path, section: str, text: str) -> None:
    """Add text at the end of a section (before the next ## heading)."""
    raw = n.read_text(encoding="utf-8").replace("\r\n", "\n")
    i = raw.index(f"\n## {section}\n") + len(f"\n## {section}\n")
    j = raw.find("\n## ", i)
    j = len(raw) if j < 0 else j
    head, tail = raw[:j].rstrip("\n"), raw[j:]
    n.write_text(head + "\n" + text.rstrip("\n") + "\n" + tail, encoding="utf-8")


def event(vault: Path, d: Path, what: str) -> None:
    """One line on the problem's timeline."""
    n = ensure(vault, d)
    _append(n, "Timeline", f"- {_now()} · {what}")


def first_error(out: str) -> str:
    lines = [x.strip() for x in out.strip().splitlines() if x.strip()]
    err = next((x for x in lines if re.search(r"error|exception|traceback|assert|failed|segmentation|undefined", x, re.I)
                and not x.lower().startswith("traceback")), "")
    return (err or (lines[-1] if lines else ""))[:140]


def log_run(vault: Path, d: Path, code: int, out: str) -> None:
    m = re.search(r"(\d+) passed", out)
    f = re.search(r"(\d+) failed", out)
    tests = f" · {int(m[1]) if m else 0}/{(int(m[1]) if m else 0) + (int(f[1]) if f else 0)} tests" if (m or f) else ""
    what = "run ✓" if code == 0 else f"run ✗ exit {code}"
    err = "" if code == 0 else f" · {first_error(out)}"
    event(vault, d, f"{what}{tests}{err}".replace("\n", " "))


def kind_of_message(msg: str) -> str:
    m = msg.lower()
    if m.startswith("review my"):
        return "review"
    if m.startswith("explain the error"):
        return "error explained"
    if "hint" in m:
        return "hint"
    return "coach"


def log_coach(vault: Path, d: Path, msg: str, reply: str) -> None:
    """The whole exchange under ## Coach, and a one-line pointer on the timeline (so hints and reviews are counted)."""
    n = ensure(vault, d)
    kind = kind_of_message(msg)
    _append(n, "Timeline", f"- {_now()} · {kind}")
    you = msg if len(msg) < 1500 else msg[:1500] + " …"
    _append(n, "Coach", f"\n### {_now()} · {kind}\n**You:** {you}\n\n**Coach:** {reply.strip()}\n")


def load_lessons(vault: Path) -> list[dict]:
    f = vault / LESSONS
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()] if f.exists() else []


def lesson(vault: Path, d: Path, text: str, kind: str) -> dict:
    """Record one thing the coach spotted, in the problem's note and in the lessons log (the profile reads it)."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    w = info(vault, d)
    before = sum(x["kind"] == kind for x in load_lessons(vault))
    row = {"date": f"{dt.date.today()}", "dir": w["dir"], "site": w["site"], "title": w["title"], "kind": kind,
           "text": text.strip(), "topics": w["topics"], "repeat": before}
    (vault / LESSONS).parent.mkdir(parents=True, exist_ok=True)
    with (vault / LESSONS).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    n = ensure(vault, d)
    _append(n, "Lessons", f"- {row['date']} [{kind}] {row['text']}" + (f" _(seen {before + 1}× across problems)_" if before else ""))
    write_profile(vault)
    return row


def stats(vault: Path) -> list[dict]:
    """Per workspace: runs, hints, reviews and whether it was accepted, read from each note's timeline."""
    out = []
    for rd in sorted((vault / "Coding").glob("*/*/README.md")):
        d = rd.parent
        w = info(vault, d)
        tl = section((d / "notes.md").read_text(encoding="utf-8"), "Timeline") if (d / "notes.md").exists() else ""
        runs = len(re.findall(r"^- .* · run [✓✗]", tl, re.M)) or (len((d / ".runs.log").read_text(encoding="utf-8").splitlines()) if (d / ".runs.log").exists() else 0)
        out.append(w | {"runs": runs, "hints": len(re.findall(r"^- .* · hint$", tl, re.M)), "reviews": len(re.findall(r"^- .* · review$", tl, re.M)),
                        "accepted": w["status"] == "accepted"})
    return out


def level(vault: Path, site: str) -> int:
    """How far up a site's ladder to suggest: one step for every 3 problems accepted with at most 1 hint, back one step
    when the last two accepted needed 3+ hints each."""
    acc = [s for s in stats(vault) if s["site"] == site and s["accepted"]]
    steps = sum(s["hints"] <= 1 for s in acc) // 3
    if len(acc) >= 2 and all(s["hints"] >= 3 for s in acc[-2:]):
        steps -= 1
    return max(0, steps)


def profile_text(vault: Path) -> str:
    st, ls = stats(vault), load_lessons(vault)
    acc = [s for s in st if s["accepted"]]
    lines = ["---", "tags: [progress, coding]", f"updated: {dt.date.today()}", "---", "# Coding profile", "",
             "_Written by the hub from every practice problem's note and `Progress/coding_lessons.jsonl`. The coach reads "
             "this before every reply, and Suggest one uses the levels below._", ""]
    if not st:
        return "\n".join(lines + ["Nothing practised yet."]) + "\n"
    by_site = Counter(s["site_name"] for s in st)
    lines.append(f"- **Problems:** {len(st)} started, {len(acc)} accepted ("
                 + ", ".join(f"{k} {v}" for k, v in by_site.most_common()) + ")")
    if acc:
        lines.append(f"- **Per accepted problem:** {sum(s['runs'] for s in acc) / len(acc):.1f} runs, "
                     f"{sum(s['hints'] for s in acc) / len(acc):.1f} hints; {sum(s['hints'] <= 1 for s in acc)} solved with ≤1 hint")
    langs = Counter(s["language"] for s in st if s["language"])
    if langs:
        lines.append("- **Languages:** " + ", ".join(f"{k} {v}" for k, v in langs.most_common()))
    levels = {s["site"]: level(vault, s["site"]) for s in st}
    if any(levels.values()):
        lines.append("- **Levels (Suggest one steps up):** " + ", ".join(f"{k} +{v}" for k, v in levels.items() if v))
    kinds = Counter(x["kind"] for x in ls)
    if kinds:
        lines += ["", "## Recurring lessons"]
        for k, c in kinds.most_common():
            recent = [x for x in ls if x["kind"] == k][-3:]
            lines.append(f"- **{k}** ×{c}: " + "; ".join(f"{x['text']} ([[{x['dir']}/notes|{x['title']}]])" for x in recent))
        lines += ["", "## What the coach should do"]
        lines += [f"- {k} ×{c}: {COACH_RULE[k]}" for k, c in kinds.most_common(3) if c >= 2 and k in COACH_RULE] \
            or ["- No lesson has come back twice yet: keep coaching normally."]
        tops = Counter(t for x in ls for t in x.get("topics", []))
        if tops:
            lines += ["", "## Course topics behind the lessons", ""] + [f"- [[{t}]] ×{c}" for t, c in tops.most_common(8)]
    open_ = [s for s in st if not s["accepted"]]
    if open_:
        lines += ["", "## Unfinished", ""] + [f"- [[{s['dir']}/notes|{s['title']}]] ({s['site_name']}, {s['runs']} runs, {s['hints']} hints)" for s in open_[:10]]
    return "\n".join(lines) + "\n"


def write_profile(vault: Path) -> str:
    text = profile_text(vault)
    (vault / PROFILE).parent.mkdir(parents=True, exist_ok=True)
    (vault / PROFILE).write_text(text, encoding="utf-8")
    return text


def context(vault: Path, d: Path, limit: int = 7000) -> str:
    """Everything Obsidian knows that matters for coaching this problem: its own note (lessons, timeline, the last
    coach exchanges), the student's coding profile, their history on its course topics, and the most relevant notes."""
    n = ensure(vault, d)
    w = info(vault, d)
    raw = n.read_text(encoding="utf-8")
    sec = lambda s: section(raw, s)  # noqa: E731
    timeline = "\n".join(sec("Timeline").splitlines()[-12:])
    coach = sec("Coach")[-2500:]
    prof = (vault / PROFILE).read_text(encoding="utf-8") if (vault / PROFILE).exists() else write_profile(vault)
    prof = prof.split("---\n", 2)[-1]
    out = (f"(This problem's Obsidian note, {w['dir']}/notes.md: build on it, don't repeat a hint already given, and "
           f"don't re-teach a lesson they've shown they've fixed.\nLessons:\n{sec('Lessons') or '(none yet)'}\n"
           f"Timeline (latest):\n{timeline or '(just started)'}\n" + (f"Earlier coaching (latest part):\n{coach}\n" if coach else "") + ")\n"
           f"(Their coding profile, Progress/Coding profile.md: aim at their recurring lessons.\n{prof[:2000]})\n")
    try:
        import topic_history
        import vault_index
        out += topic_history.history(w["topics"]) if w["topics"] else ""
        out += vault_index.context(" ".join([w["title"], *w["topics"]]), "")
    except Exception:
        pass
    return out[:limit + 4000]


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lesson", help="record something the coach spotted")
    a.add_argument("dir")
    a.add_argument("text")
    a.add_argument("--kind", required=True, choices=KINDS)
    sub.add_parser("profile", help="rewrite Progress/Coding profile.md")
    c = sub.add_parser("context", help="what the coach is given for a problem")
    c.add_argument("dir")
    x = ap.parse_args()
    if x.cmd == "lesson":
        r = lesson(VAULT, VAULT / x.dir, x.text, x.kind)
        print(f"Recorded in {r['dir']}/notes.md" + (f" (this kind of lesson has come up {r['repeat'] + 1}×)" if r["repeat"] else ""))
    elif x.cmd == "profile":
        print(write_profile(VAULT))
    else:
        print(context(VAULT, VAULT / x.dir))
