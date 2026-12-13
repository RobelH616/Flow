"""Rewrite concept notes as full, in-depth notes from the lecturers' own pages.

The first notes were short summaries (a sentence, a paragraph, one example). This rewrites the teaching sections of
each concept note (In one sentence, Explanation, Worked examples, Common mistakes, How it's examined) from the
lecture's pages in the local index, one lecture at a time. Everything else in the note is kept as it is:
frontmatter (mastery, tested), Related, Gaps and Flashcards.

A rewritten note gets `depth: full` in its frontmatter, so the run can be stopped and resumed.

    python tools/deepen_notes.py                          # every note not yet rewritten
    python tools/deepen_notes.py --module "Mathematics A"
    python tools/deepen_notes.py --lecture "L07-2 Booth Recoding"   # one lecture (name prefix)
    python tools/deepen_notes.py --jobs 3                 # lectures in parallel
"""
from __future__ import annotations
import os

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_index  # noqa: E402
from gen_notes import CLAUDE, MODEL, obsidian_math  # noqa: E402

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
MAX_CHARS = 200_000
_STR = {"type": "string"}
SCHEMA = {"type": "object", "required": ["concepts"], "properties": {"concepts": {"type": "array", "items": {
    "type": "object", "required": ["name", "one_sentence", "explanation", "examples", "common_mistakes", "exam"],
    "properties": {"name": _STR, "one_sentence": _STR, "explanation": _STR, "examples": _STR,
                   "common_mistakes": _STR, "exam": _STR}}}}}

PROMPT = """You are writing the definitive revision notes for a first-year Computer Science student at Bristol who
is aiming for near full marks. These notes replace the lecture for them, so they must be COMPLETE and IN DEPTH, not
a summary. Module: {module}. Lecture: {lecture}.

Rewrite each of these concept notes (their current short versions are shown) using ONLY the lecture pages below:
{concepts}

For each concept return:
- "name": exactly as given.
- "one_sentence": a precise one-sentence definition.
- "explanation": the full teaching text in markdown. Cover EVERYTHING the pages say about this concept: every
  definition, rule, law, step of every algorithm/procedure, every case and edge case, the reasoning behind design
  choices, and how it connects to the neighbouring ideas. Use ### subheadings, numbered steps, tables (truth tables,
  comparisons, opcode/command tables) and code blocks where the pages use them. Use the pages' exact notation and
  terminology. Explain the WHY, not just the what. Typically 600-1500 words; longer if the pages cover more.
- "examples": several worked examples in markdown, step by step, showing every intermediate step (each trace line,
  each bit, each derivation step, each command and its output). Use the pages' own examples first, then add your own
  in the same style if the pages give fewer than two; label added ones "(practice example)". Check every value.
- "common_mistakes": a bulleted list of the specific errors students make with this, and how to avoid each.
- "exam": how this is likely to be examined (question styles, what a full-marks answer must include), based on the
  pages' emphasis.
Rules: never invent course facts that the pages don't support (your own practice examples are fine, but their
answers must be correct). Cite the source file in brackets like [lec-07-2_n.pdf p.5] after key facts.
Maths as $...$ or $$...$$ (never \\( \\) or \\[ \\]). Escape backslashes and newlines properly in the JSON."""


def frontmatter(text: str) -> tuple[str, str]:
    if text.startswith("---\n"):
        end = text.index("\n---", 4)
        return text[4:end], text[end + 4:]
    return "", text


def lecture_files(module: str, lecture: Path | None) -> list[str]:
    """Indexed files the lecture note was made from (its `source:` line names them, loosely)."""
    if not lecture or not lecture.exists():
        return []
    fm, _ = frontmatter(lecture.read_text(encoding="utf-8"))
    src = (re.search(r"^source:\s*(.*)$", fm, re.M) or [None, ""])[1]
    src = src.lower()
    out = []
    # "lec-07-1_s/_n", "COMS10016_02.pdf", "'03-regex slides'": a file counts when its name, or its name without a
    # short _n/_q/_s suffix, appears in the source line
    for (p,) in course_index.connect().execute("SELECT path FROM files WHERE module=? ORDER BY path", (module,)):
        stem = Path(p).stem.lower()
        if any(len(s) >= 5 and re.search(rf"(?<![\w-]){re.escape(s)}(?![a-z0-9])", src)
               for s in {stem, re.sub(r"_[a-z]{1,2}$", "", stem)}) and "solution" not in p.lower():
            out.append(p)
    return out


def pages_for(module: str, lecture: Path | None, names: list[str]) -> list[tuple[str, int, str]]:
    c = course_index.connect()
    picked, size = [], 0

    def add(path, page, text):
        nonlocal size
        if (path, page) in {(p, n) for p, n, _ in picked} or size + len(text) > MAX_CHARS:
            return
        picked.append((path, page, text))
        size += len(text)

    for f in lecture_files(module, lecture):
        for n, t in c.execute("SELECT page, text FROM pages WHERE path=? ORDER BY CAST(page AS INT)", (f,)):
            add(f, int(n), t)
    for name in names:   # concepts can draw on pages outside the lecture's own files
        for h in course_index.search(module, name, k=4, hybrid=False):
            add(h["path"], int(h["page"]), h["text"])
    return picked


def section(body: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1).strip() if m else ""


def rewrite(path: Path, c: dict):
    text = path.read_text(encoding="utf-8")
    fm, body = frontmatter(text)
    title = re.search(r"^# .*$", body, re.M).group(0)
    keep = "".join(f"## {t}\n{section(body, t) or '-'}\n\n" for t in ("Related", "Gaps"))
    # the Obsidian layer's sections (app marker blocks and anything written around them) survive a rewrite
    keep += "".join(f"## {t}\n{section(body, t)}\n\n" for t in ("My misconceptions", "Exam traps", "Explanations")
                    if section(body, t))
    cards = body[body.index("## Flashcards"):] if "## Flashcards" in body else "## Flashcards\n#flashcards\n"
    fm = fm if re.search(r"^depth:", fm, re.M) else fm.rstrip("\n") + "\ndepth: full"
    path.write_text(f"""---
{fm.strip()}
---
{title}

## In one sentence
{c['one_sentence'].strip()}

## Explanation
{c['explanation'].strip()}

## Worked examples
{c['examples'].strip()}

## Common mistakes
{c['common_mistakes'].strip()}

## How it's examined
{c['exam'].strip()}

{keep}{cards}""", encoding="utf-8")


def run(module: str, lecture_name: str, notes: list[Path]) -> str:
    lecture = VAULT / "Modules" / module / "Lectures" / f"{lecture_name}.md"
    names = [p.stem for p in notes]
    pages = pages_for(module, lecture if lecture_name else None, names)
    if not pages:
        return f"SKIP {module} / {lecture_name}: no lecture pages found"
    current = "\n\n".join(f"### {p.stem}\n{frontmatter(p.read_text(encoding='utf-8'))[1][:3000]}" for p in notes)
    material = "\n\n".join(f'<page file="{Path(f).name}" n={n}>\n{t}\n</page>' for f, n, t in pages)
    prompt = PROMPT.format(module=module, lecture=lecture_name or "(several)", concepts=current) + "\n\nPAGES:\n" + material
    try:
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
                            "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"],
                           input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=1800, cwd=tempfile.gettempdir())
        out = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
        return f"FAIL {module} / {lecture_name}: {str(e)[:100]}"
    if out.get("is_error") or not out.get("structured_output"):
        return f"FAIL {module} / {lecture_name}: {(out.get('result') or 'no output')[:150]}"
    by_name = {p.stem.lower(): p for p in notes}
    done = 0
    for c in obsidian_math(out["structured_output"]["concepts"]):
        p = by_name.get(c.get("name", "").strip().lower())
        if p:
            rewrite(p, c)
            done += 1
    return f"OK {module} / {lecture_name}: {done}/{len(notes)} notes rewritten ({len(pages)} pages read)"


def todo(module: str = "", lecture: str = "") -> dict[tuple[str, str], list[Path]]:
    groups = defaultdict(list)
    for p in sorted(VAULT.glob(f"Modules/{module or '*'}/Concepts/*.md")):
        fm, _ = frontmatter(p.read_text(encoding="utf-8"))
        if re.search(r"^depth:\s*full", fm, re.M):
            continue
        lec = (re.search(r'^lecture:\s*"?\[\[([^\]]+)\]\]', fm, re.M) or [None, ""])[1]
        if lecture and not lec.startswith(lecture):
            continue
        groups[(p.parent.parent.name, lec)].append(p)
    # big lectures in batches of 6, so each reply stays within the output limit
    out = {}
    for (m, lec), ps in groups.items():
        for i in range(0, len(ps), 6):
            out[(m, lec, i)] = ps[i:i + 6]
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="")
    ap.add_argument("--lecture", default="")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    course_index.build(quiet=True)
    jobs = todo(a.module, a.lecture)
    print(f"{sum(len(v) for v in jobs.values())} notes in {len(jobs)} batches", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        futures = [ex.submit(run, m, lec, notes) for (m, lec, _), notes in jobs.items()]
        for i, f in enumerate(as_completed(futures), 1):   # report each batch as it finishes, not in queue order
            print(f"[{i}/{len(futures)}] {f.result()}", flush=True)
