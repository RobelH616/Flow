"""Source tags: every point in an explanation or generated answer says where it comes from, and the hub checks it.

The tutor starts each paragraph or bullet that states subject content with one tag:

    [course: lec-03-2_n.pdf p.21, Karnaugh maps]   from the lecturers' files (file + page, optional heading on that page;
                                                   several sources separated by ";"; text files use "line N")
    [added]                                        true background the AI added: not in the student's materials
    [generated]                                    made by the AI: an example, an analogy, a practice question, a model
                                                   answer the materials don't contain

The hub never takes a [course: ...] tag on trust. `check` looks every cited file and page up in the local page index
(tools/course_index.py) and rewrites the tag to say what it found:

    [course ✓: file p.N, Heading]   the page exists AND a quote from it was verified word-for-word by ask_course.py
                                    in this conversation
    [course: file p.N]              the page exists, but nothing from it was quote-checked in this conversation
    [generated: the cited source (...) is not in your lecture files]
                                    no such file or page: it is no longer presented as course content

A heading that isn't on the cited page is dropped. Tags inside code blocks are left alone.

The idea of labelling every point as from-the-materials / AI-added / AI-generated is from Exam Cram Coach
(ZeKaiNie/universal-examprep-skill, MIT); this is a separate implementation on this hub's page index, no code copied.

    python tools/source_tags.py check "<answer text or path to a .md file>" [--module "<Module>"]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TAG = re.compile(r"\[(course(?: ✓)?|added|generated)(?::[ \t]*([^\]\n]*))?\]")
REF = re.compile(r"^(?P<file>.+?)[,\s]+(?:p\.?|pp\.?|page|line|l\.)\s*(?P<n>\d+)(?:\s*[-–]\s*\d+)?(?:\s*[,·:]\s*(?P<h>.+))?$", re.I)
FENCE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
CODE = re.compile(r"`[^`\n]+`")
# a line of ask_course.py's SOURCES list: "[2] lec-03-2_n.pdf p.21: quote..." (unverified ones say "quote NOT found")
ASK_SOURCE = re.compile(r"^\[\d+\] (?P<file>.+?) (?:p\.|line )(?P<n>\d+)(?P<bad> \(quote NOT found[^)]*\))?:", re.M)
RULE = (
    "SOURCE TAGS (every reply that states subject content): start EACH paragraph or bullet that states content with "
    "exactly one tag, so the student always knows where a point comes from.\n"
    "   `[course: <file> p.<N>, <heading on that page>]` = it is in their lecturers' files, and you have the file and page "
    "from ask_course.py or course_index.py output in THIS conversation (text files: `line <N>`; two sources: separate "
    "with `;`; the heading is optional and must be copied from the page). Never write a course tag from memory, and "
    "never guess a file name or page.\n"
    "   `[added]` = correct background you are adding that their materials do not contain (or that ask_course.py could "
    "not find). Say when it may differ from how their lecturer does it.\n"
    "   `[generated]` = something you made: an example, analogy, mnemonic, practice question, or a model answer the "
    "materials do not give.\n"
    "   ONLY USEFUL EXTRAS (student, 2026-12-08): add [added] or [generated] material only if it helps the student "
    "understand THIS topic or answer exam questions on it (a clarifying example, a contrast that prevents a common "
    "mistake, an exam trap, a worked step). No general background, history, trivia or tangents beyond the topic.\n"
    "   If ask_course.py reports UNVERIFIED or does not cover a point, that point is NOT course content: tag it [added] "
    "or [generated], and if the student asked what the course says, tell them plainly that it is not in their materials "
    "rather than presenting your own answer as the lecturer's. A paragraph that mixes sources gets split. Questions "
    "you ask the student, marking of their answer and housekeeping lines need no tag. The hub checks every course "
    "tag against the page index and relabels any that does not match a real page as [generated].")


def squash(s: str) -> str:
    s = s.replace("ﬁ", "fi").replace("ﬂ", "fl")
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def key(file: str, page: int) -> tuple[str, int]:
    return (Path(file.strip().strip("`*\"'")).name.lower(), int(page))


def verified_from(tool_output: str) -> list[list]:
    """The (file, page) pairs whose quotes ask_course.py verified, read from its printed SOURCES list."""
    return [[m["file"].strip(), int(m["n"])] for m in ASK_SOURCE.finditer(tool_output or "") if not m["bad"]]


def parse_refs(body: str) -> list[dict]:
    out = []
    for part in re.split(r"\s*;\s*", body.strip()):
        if not part:
            continue
        m = REF.match(part.strip())
        out.append({"raw": part.strip(), "file": m["file"].strip().strip("`*\"'") if m else "", "page": int(m["n"]) if m else None,
                    "heading": (m["h"] or "").strip().strip("\"'“”") if m else ""})
    return out


def check(text: str, lookup, verified=()) -> tuple[str, dict]:
    """Check every tag in `text`. `lookup(file, page)` returns the page's text, or None when there is no such file or
    page; `verified` is the (file, page) pairs quote-checked in this conversation. Returns the rewritten text and a
    summary {course, verified, unchecked, missing, added, generated, bad: [what was cited but not found]}."""
    ok = {key(f, n) for f, n in verified}
    s = {"course": 0, "verified": 0, "unchecked": 0, "missing": 0, "added": 0, "generated": 0, "bad": []}
    code: list[str] = []
    hide = lambda m: f"\x00{code.append(m.group(0)) or len(code) - 1}\x00"  # noqa: E731
    work = FENCE.sub(hide, text or "")
    # a file name written as `code` inside a tag is still a citation (a whole tag inside `code` is an example: left alone)
    work = re.sub(r"(?<!`)\[course(?: ✓)?:[^\]\n]*\]", lambda m: m.group(0).replace("`", ""), work)
    work = CODE.sub(hide, work)

    def one(m: re.Match) -> str:
        kind, body = m.group(1), (m.group(2) or "").strip()
        if not kind.startswith("course"):
            s[kind] += 1
            return m.group(0)
        good, all_verified, bad = [], True, []
        for r in parse_refs(body):
            page = lookup(r["file"], r["page"]) if r["file"] and r["page"] is not None else None
            if page is None:
                bad.append(r["raw"])
                continue
            unit = "p." if r["file"].lower().endswith(".pdf") else "line "
            head = r["heading"] if r["heading"] and len(squash(r["heading"])) >= 3 and squash(r["heading"]) in squash(page) else ""
            good.append(f"{r['file']} {unit}{r['page']}" + (f", {head}" if head else ""))
            all_verified = all_verified and key(r["file"], r["page"]) in ok
        s["bad"] += bad
        if not good:
            s["missing"] += 1
            cited = "; ".join(bad) or "no file and page given"
            return f"[generated: the cited source ({cited}) is not in your lecture files]"
        s["course"] += 1
        s["verified" if all_verified else "unchecked"] += 1
        return f"[course{' ✓' if all_verified else ''}: {'; '.join(good)}]"

    out = TAG.sub(one, work)
    for _ in range(2):   # inline code is hidden after fenced blocks, and neither contains the other's placeholder twice over
        out = re.sub(r"\x00(\d+)\x00", lambda m: code[int(m.group(1))], out)
    return out, s


def index_lookup(module: str = ""):
    """lookup() over the local page index: a file is found by name (the module in focus first, then any module)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import course_index
    db = course_index.connect()
    files: dict[str, list[tuple[str, str]]] = {}
    for path, mod in db.execute("SELECT path, module FROM files"):
        files.setdefault(Path(path).name.lower(), []).append((path, mod))

    def lookup(file: str, page: int) -> str | None:
        hits = sorted(files.get(Path(file).name.lower(), []), key=lambda pm: (pm[1] != module, pm[0]))
        for path, _ in hits:
            if path.lower().endswith(".pdf"):
                text = course_index.page_text(path, page)
            else:   # text files are indexed in chunks named by their first line
                row = db.execute("SELECT text FROM pages WHERE path=? AND CAST(page AS INTEGER)<=? ORDER BY CAST(page AS INTEGER) DESC LIMIT 1",
                                 (path, page)).fetchone()
                text = row[0] if row else ""
            if text:
                return text
        return None

    return lookup


def badge(s: dict) -> str:
    """One line for the student: what the tags in an answer add up to."""
    parts = []
    if s.get("verified"):
        parts.append(f"{s['verified']} from your materials (quote-checked)")
    if s.get("unchecked"):
        parts.append(f"{s['unchecked']} cited to a real page, not quote-checked")
    if s.get("added"):
        parts.append(f"{s['added']} AI-added")
    if s.get("generated") or s.get("missing"):
        parts.append(f"{s.get('generated', 0) + s.get('missing', 0)} AI-generated")
    if s.get("missing"):
        parts.append(f"{s['missing']} cited a page that doesn't exist (relabelled)")
    return " · ".join(parts)


if __name__ == "__main__":
    import argparse
    import json
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("text")
    c.add_argument("--module", default="")
    a = ap.parse_args()
    src = Path(a.text).read_text(encoding="utf-8") if len(a.text) < 300 and Path(a.text).is_file() else a.text
    new, summary = check(src, index_lookup(a.module))
    print(new)
    print("\n" + json.dumps(summary, ensure_ascii=False))
