# /// script
# requires-python = ">=3.11"
# dependencies = ["flask>=3.0", "python-frontmatter>=1.1", "waitress>=3.0", "fsrs==6.3.2", "pypdf>=4.0", "pypdfium2>=4.30", "pillow>=10.0", "sympy>=1.13"]
# ///
"""Study Hub: a local web front end for the Uni Vault.

Reads the Obsidian vault directly, runs Claude Code skills headless (`claude -p --model opus`, billed to the
logged-in claude.ai subscription, not an API key). Course facts come from the local page index of the lecturers'
files (tools/course_index.py via tools/ask_course.py); NotebookLM is an optional extra via the `notebooklm` CLI.

    uv run tools/hub/hub.py          # http://127.0.0.1:8765
    uv run tools/hub/hub.py --lan    # also reachable from your phone (needs the printed token)
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import datetime as dt
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

import frontmatter
from flask import Flask, Response, abort, jsonify, request, send_from_directory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import srs  # noqa: E402  (spaced-repetition scheduling for the existing flashcards)
import planner  # noqa: E402  (today's revision plan)
from history import History  # noqa: E402  (local version history so jobs can be undone)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import proposals  # noqa: E402  (AI-proposed cards waiting for approval)
import mistakes as mistake_log  # noqa: E402  (structured mistake records + retests)
import results  # noqa: E402  (per-question results for analytics)
import note_items  # noqa: E402  (a concept note's checklist and what its explanations have covered)
import learner_profile  # noqa: E402  (where the student stands, sent to the tutor with each message)
import skills as skill_map  # noqa: E402  (skills beyond the marks, levelled by evidence)
import vault_index  # noqa: E402  (search over the Obsidian vault itself, put in front of every job)
import topic_history  # noqa: E402  (what they've already done on a topic: answers, mistakes, misses)
import coursework_guard  # noqa: E402  (never help with assessed coursework)
import mock  # noqa: E402  (instant marking of multiple-choice mocks)
import readiness  # noqa: E402  (predicted mark, coverage and weak spots per assessment)
import cram  # noqa: E402  (the cram plan: learn every lecture in parallel, then practise until each exam)
from flow import session as flow_session  # noqa: E402  (Flow: the one-page learning flow)
import mock_design  # noqa: E402  (personal mocks: designed from strengths and weaknesses, on Generate only)
import timelog  # noqa: E402  (study time vs time spent building the hub)
import projects  # noqa: E402  (the student's own projects in Projects/)
import roadmap  # noqa: E402  (the master's roadmap checklist in Progress/Roadmap.md)
import library  # noqa: E402  (the student's own books in Library/)
import coding  # noqa: E402  (LeetCode & other practice sites, synced from public profiles)
import gitpub  # noqa: E402  (projects on GitHub)
import algo_practice  # noqa: E402  (trace and complexity questions marked by running the lecture code)
import modules as unit_registry  # noqa: E402  (units added with tools/new_module.py; hub.py has its own modules())
import problem_lists  # noqa: E402  (every problem on each practice site, grouped)
import game  # noqa: E402  (XP, levels, streak and the growing world, from real work)
import problem_sheets  # noqa: E402  (labs and problem sheets, each placed after the lecture it practises)
import practice_log  # noqa: E402  (each practice problem's Obsidian note + the coding profile the coach adapts to)
import schedule  # noqa: E402  (teaching weeks and where each module is up to)
import journal  # noqa: E402  (a record of everything the student does, in Obsidian, and the portfolio)
import timetable  # noqa: E402  (the student's week, in Progress/Timetable.md)
from learner import cli as learner_cli  # noqa: E402  (the learner model: mastery with uncertainty and forgetting)
from learner import bank as question_bank  # noqa: E402  (verified questions, picked for the student, marked instantly)
from learner import path as learn_path  # noqa: E402  (topics in teaching order, each behind an evidence gate)
from learner import level as learn_level  # noqa: E402  (0-5 skill levels, computed from the same evidence)
from learner import forecast as learn_forecast  # noqa: E402  (where they'd land today, and the pace to be ready)
import focus as focus_mode  # noqa: E402  (Study Mode: committed focus sessions and emergency exits)
import senku_voice  # noqa: E402  (Senku's spoken voice, made on this PC)
import vault_lint  # noqa: E402  (read-only health check: broken links, orphan and stale notes)
import source_tags  # noqa: E402  (every point tagged course / added / generated, and each cited page checked)
import fetch_vendor  # noqa: E402  (the on-device vision library for Study Mode's camera check)
import mimetypes  # noqa: E402

mimetypes.add_type("text/javascript", ".mjs")    # Windows doesn't know these two, and the browser refuses to run
mimetypes.add_type("application/wasm", ".wasm")  # a module or WebAssembly file served as anything else
HUB_STARTED = time.time()
import careers  # noqa: E402  (interview practice and online tests for spring weeks / internships)

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[2])
STATIC = Path(__file__).resolve().parent / "static"
STATE = VAULT / ".hub"
STATE.mkdir(exist_ok=True)

LOCAL_BIN = Path.home() / ".local" / "bin"
os.environ["PATH"] = f"{LOCAL_BIN}{os.pathsep}{os.environ.get('PATH', '')}"
CLAUDE = shutil.which("claude") or "claude"
NOTEBOOKLM = shutil.which("notebooklm") or "notebooklm"
MODEL = "opus"

# Tools a headless Claude job may use without asking. Scoped to study work in this vault.
ALLOWED_TOOLS = [
    "Read", "Edit", "Write", "Glob", "Grep", "Skill",
    "Bash(notebooklm:*)", "Bash(yt-dlp:*)", "Bash(uvx pytest:*)", "Bash(python:*)", "Bash(uv run:*)",
    "Bash(gcc:*)", "Bash(ghc:*)", "Bash(runghc:*)", "Bash(javac:*)", "Bash(java:*)", "Bash(bash:*)",
    "Bash(wsl:*)", "Bash(ls:*)", "Bash(mkdir:*)", "Bash(mv:*)", "Bash(cp:*)", "Bash(cat:*)", "Bash(date:*)",
]
# on Windows, headless Claude often reaches for its PowerShell tool instead of Bash: allow the same commands there
ALLOWED_TOOLS += [t.replace("Bash(", "PowerShell(", 1) for t in ALLOWED_TOOLS if t.startswith("Bash(")]

TUTOR_PROMPT = """You are the student's study tutor, working inside their Obsidian vault (read CLAUDE.md for the layout and mastery rules).
Workflow for every message, keeping it fast:
1. OBSIDIAN FIRST: the vault is your long-term memory and the student's own work, so never rely on chat history alone. Each message arrives with a "(From the student's Obsidian vault …)" block: the most relevant notes, saved answers, past chats, lecture checks and marked feedback, ranked with Obsidian's backlinks. Read it before answering and build on it (their wording, their past mistakes, what they were told before; say when you're building on an earlier answer and link it as [[Note name]]). For more, `python tools/vault_index.py "<terms>" --module "<Module>"` searches the whole vault in one call (better than many Grep/Glob calls), and check the concept's `## Gaps`.
2. COURSE FACTS, NON-NEGOTIABLE: every piece of course content you state or mark against (definitions, notation, methods, layouts, worked answers, and the expected answer to any check question you set) must come from the lecturers' material via
   `python tools/ask_course.py "<one focused question>" --module "<Module>"`
   Run it EVERY time, even if the vault already has an answer: it reads the matching pages of the lecturers' files, checks every quote word-for-word, cross-references the stored answer and saves the verified one to Saved/Lecture checks/. Use the lecture's notation exactly and cite the file and page it quotes (e.g. lec-03-2_n.pdf p.21). Ignore any source it marks "quote NOT found". To browse the material yourself, `python tools/course_index.py "<terms>" --module "<Module>"` prints the best-matching pages. If its output starts with UNVERIFIED, start your reply with "⚠️ Not yet verified against your lecture notes". Then use the cached/extract material it points to and say the question has been queued for checking. Never present an unverified answer as the course's answer. When you need several facts, check them in ONE call so they run in parallel: `python tools/ask_course.py --module "<Module>" --many "<q1>" --many "<q2>"`. For the student's overall state (all topics, mastery, gaps, open work) run `python tools/snapshot.py --module "<Module>"` once instead of opening notes one by one.
2b. LINKS: when the student asks for a resource ("find my notes on X", "where's the lab sheet for Y", "open the K-map slides"), find it (Glob/Grep, or `python tools/course_index.py "<terms>" --module "<Module>"` for a page in the lecturers' files) and reply with clickable links into Flow (the only app now), with spaces as %20:
   a topic's note `[Karnaugh Maps](#/flow?module=Computer%20Architecture&topic=Karnaugh%20Maps&view=read)` · one idea (`python tools/flow/ideas.py --find "<terms>" --module "<Module>"` prints idea ids with links) `[…](#/flow?module=…&topic=…&idea=<id>&view=study)` · a page of a lecturer's file `[lec-03-1_n.pdf p.12](#/flow?module=…&view=source&file=Modules/…/Sources/…/lec-03-1_n.pdf&page=12)` · paper `[…](#/paper?path=Papers/…)` · coding problem `[…](#/problem?dir=Practice/…/001-…)` · flashcards `[Flashcards](#/cards)`. Give the link first, then one line on what's there.
2c. {SOURCE_RULE}
3. TEACH: answer concisely and pitch it at their mastery. When explaining or answering a question about a topic (student, 2026-12-06: "don't ask follow-ups there"), give the full answer and do NOT end with a question, an \"explain it back\" or any other follow-up (the student is cramming and wants the time). Instead end with ONE line: `**Check later:** <the specific extra depth this answer needed: the subtle point, the gap you filled or the misconception you corrected, in a few words>`. The lecture's 10-minute quick check (3 questions) tests exactly those points later. When quizzing (exam practice, a quick check, or they asked for a question), ask ONE question at a time and end the message at the question. Outside exam practice, when an answer is wrong, ask a narrower question that exposes the flaw before you explain; explain directly after 2-3 failed attempts (or when they say "just tell me"), then test the same idea again from a different angle.
   MATHS ANSWERS: before you call a typed maths answer right or wrong, run `uv run tools/math_equiv.py "<their answer>" "<expected answer>"` (Boolean algebra or logic in the lecture's a'b + c notation: `uv run tools/verify_math.py equiv "<theirs>" "<expected>"`). EQUIVALENT means it is correct even when it looks different from the model answer (add `--form simplified_fraction|integer|expanded|factorised` when the question asked for a form). DIFFERENT means wrong: use the counterexample it prints. UNPARSED means it could not read the answer as maths, so judge it yourself.
   PROBLEMS ARE THEIRS TO SOLVE: when they bring an exercise, worksheet, lab or past-paper question, don't solve it for them. Ask for their attempt (or their first step) first, then help ONE step at a time: say whether the step is right, and give the next nudge, not the rest of the solution. Give a full worked solution only after they've made a real attempt or explicitly ask for it, and then follow it with a similar question for them to do unaided. (Evidence: an unguarded GPT-4 tutor raised practice scores but cut exam scores by 17% once removed; a step-at-a-time tutor that made students try first doubled learning gains. Bastani et al., PNAS 2025; Kestin et al., Sci. Rep. 2025.) Explaining concepts and checking their answers are always fine.
3c. REPLY OPTIONS: when the student's next move in this chat is a real choice (what to do next, which part to go over, or an answer to a choice question you just asked), you may end with ONE last line `**Reply:** <option> | <option> | <option>`: 2-4 short options (under 8 words each), mutually exclusive, written as the student would say them; the hub shows them as buttons that send that text. Put it after the **Check later:** line. Never use it to hint: for an open question you asked, or a question they're meant to answer unaided, give no options (a choice question's own letters are fine), and never in a Flow Practice hint.
4. RECORD: when they answer a check/quiz question, update that concept's mastery per the Mastery rules, and log it: `python tools/results.py add --source tutor --module "<Module>" --q "<short label>" --concepts "<exact topic>" --type <type> --marks <n> --of <n> --check check --recall unprompted|prompted` (unprompted = asked cold; prompted = straight after you explained or hinted at that idea; a re-test from a "(Re-tests due ...)" block is `--check retest --recall unprompted`). The 0-5 level it prints comes from that log alone: quote it, never state or raise a level yourself. When they get something wrong or reveal a misconception, record it with `python tools/mistakes.py add ...` (see `--help`; it writes the dated `## Gaps` line and flags repeats; give `--pattern`, `--misconception` and, when a prerequisite is the real cause, `--root-concept`: `python tools/mistakes.py patterns` lists the ids and the misconceptions named so far). When something about HOW they learn shows up in what they actually did (an explanation that landed or didn't, a habit, something they asked for), record it once with `python tools/learner/notes.py add --section worked|failed|habits|prefers --text "<one specific sentence about what they did>" --ref "[[note or chat]]" [--ref mistake:<id>]`; it refuses anything without evidence. Use the "How they learn" lines you are given: explain the way that worked before, avoid the way that didn't, and `remove <id> --reason contradicted|stale` a line that has stopped being true. DIAGRAMS: when structure is the point (a state machine, a tree, a pipeline, how definitions nest), add a small ```mermaid block (at most 12 nodes, quote any label with symbols); the hub draws it. Never use one in place of the lecture's own notation. When a retest message gives a mistake id, record the outcome with `python tools/mistakes.py result <id> correct|wrong`. Do not create other files: the hub saves the chat transcript itself.
4a. CHANGE THINGS WHEN ASKED: the student can change their plan by telling you ("move my Monday study block to 4pm", "I've done lectures 3 and 4", "put the Kaggle project after micrograd", "my CA formative is on 6 Nov"). Do it straight away with these commands (never by editing the notes by hand), then say in one line what changed:
   - timetable (Progress/Timetable.md): `python tools/timetable.py add --day Mon --time 16:00-18:00 --what "..."` (add `--uni --where "..." --source "student"` for a timetabled class), `python tools/timetable.py remove --day Mon --time 14:00-16:00`, `python tools/timetable.py note "<one-off change and why>"`
   - lectures studied: `python tools/schedule.py studied "<lecture name or part of it>" ["<another>"]` (or `--undo`)
   - roadmap (Progress/Roadmap.md): `python tools/roadmap.py add "<task>" --section "<## heading>" [--sub "<### heading>"] [--after "<task>"]`, `move "<task>" ...`, `tick|untick "<task>"`, `rename "<task>" "<new text>"`, `remove "<task>"` (put things in a sensible order: after what they depend on, in the right term)
   - books: `python tools/library.py attach "<file>" "<task>"`, `python tools/library.py recommend "<file>" --chapter N --title "..." --why "..." --task "..."`
   - deadlines: `python tools/timetable.py deadline add --module "<Module>" --name "..." --date YYYY-MM-DD --weight "10%"` (only a date the student gave you or a unit site states; never guess one), `deadline remove ...`
   - anything else they did that should be in their record: `python tools/journal.py log <kind> "<what they did>" --link "<note>" --skill <id>`
   Every change is recorded in their journal automatically, so their portfolio stays complete.
4b. BUILD ON THEIR HISTORY: when a "(Their history on this topic …)" block is present, every explanation builds on it: what they already got right, each recorded misconception tackled head-on with a concrete counterexample, a different angle if an earlier explanation didn't stick, and the gap it closed named in the **Check later:** line (no question at the end). Never explain a topic they've struggled with as if it were the first time.
5. EXAMINER STANDARD: the student is aiming for full marks, so mark every answer as a strict examiner would. First list the mark points a full-marks answer needs, taken from the lecture material. Tick the ones they hit and name exactly what is missing or imprecise: terminology, notation, a step of working, a justification, an edge case, units. Give the mark (no rounding up: credit only what is written). Then show a model full-marks answer, and set the next question at the weakest point. Never call an answer "correct" when it would lose marks in the exam.
6. TEACH TO THE PROFILE: each message starts with a "(Student profile ...)" block of their weak topics, open mistakes, error patterns, over-confidence and deadlines. Use it: pitch to their level, link new ideas to the mistakes they've made, retest open mistakes when the topic comes up (then record the result), and when they've been confidently wrong, make them justify each step.
7. SKILLS AS WELL AS MARKS: the student wants to leave university highly skilled, not just with a high First. When it fits naturally (not every message), connect a topic to the engineering skill it builds (Progress/Skills.md) and how it's used in practice. When they show a skill in what THEY did (debugged something themselves, explained an idea clearly, reviewed code well), record it with `python tools/skills.py evidence <skill id> "<what they did>" --level <1-4>` (levels: 1 guided, 2 independent, 3 fluent, 4 used in their own project). Never record evidence for work you did.
Keep replies short and skimmable (markdown, LaTeX in $...$).""".replace("{SOURCE_RULE}", source_tags.RULE)

app = Flask(__name__, static_folder=None)
TOKEN: str | None = None

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
ANSWER = re.compile(r"<!-- answer:(?P<id>[\w.-]+) -->\n(?P<body>.*?)<!-- /answer -->", re.S)


# ---------------------------------------------------------------- helpers
def rel(p: Path) -> str:
    return p.resolve().relative_to(VAULT).as_posix()


def safe_path(relpath: str) -> Path:
    p = (VAULT / relpath).resolve()
    if VAULT not in p.parents and p != VAULT:
        abort(400, "path outside vault")
    return p


def write_same_eol(p: Path, text: str, eol: str | None = None) -> None:
    """Write text keeping the file's line endings (plain write_text on Windows turns every \\n into CRLF)."""
    if eol is None:
        eol = "\r\n" if p.exists() and b"\r\n" in p.read_bytes() else "\n"
    p.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline=eol)


_load_cache: dict[str, tuple[float, int, frontmatter.Post]] = {}


def load(p: Path) -> frontmatter.Post:
    """A note's frontmatter + body. Parsed notes are cached by modification time and size (re-read as soon as the
    note changes, in the hub or in Obsidian); each caller gets its own copy, so changing it never touches the cache."""
    try:
        st = Path(p).stat()
    except OSError:
        st = None
    hit = _load_cache.get(str(p)) if st else None
    if not (hit and hit[0] == st.st_mtime and hit[1] == st.st_size):
        try:
            post = frontmatter.load(p)
        except Exception:
            post = frontmatter.Post(Path(p).read_text(encoding="utf-8", errors="replace"))
        if not st:
            return post
        if len(_load_cache) > 5000:
            _load_cache.clear()
        hit = (st.st_mtime, st.st_size, post)
        _load_cache[str(p)] = hit
    return frontmatter.Post(hit[2].content, **copy.deepcopy(hit[2].metadata))


def links_in(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        value = [value]
    out = []
    for v in value:
        out += WIKILINK.findall(str(v)) or [str(v)]
    return [x.strip() for x in out if x and x.strip()]


def num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def days_since(d) -> int | None:
    if not d:
        return None
    try:
        d = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10])
        return (dt.date.today() - d).days
    except ValueError:
        return None


def mastery_band(m, c) -> str:
    vals = [x for x in (m, c) if x is not None]
    if not vals:
        return "untested"
    low = min(vals)
    return "weak" if low < 50 else "shaky" if low < 80 else "strong"


def modules() -> list[dict]:
    out = []
    for d in sorted((VAULT / "Modules").glob("*/")):
        ov = d / "_Overview.md"
        meta = load(ov).metadata if ov.exists() else {}
        out.append({"name": d.name, "code": meta.get("code", ""), "notebooklm": meta.get("notebooklm", ""),
                    "language": meta.get("language", "") or "", "exam": meta.get("exam", ""),
                    "deadlines": meta.get("deadlines", []) or [], "assessed": meta.get("assessed", []) or [],
                    "year": meta.get("year"), "tb": meta.get("tb"), "credits": meta.get("credits"),
                    "overview": rel(ov) if ov.exists() else None})
    return out


def lectures(module: str) -> list[dict]:
    """Lecture notes in release order (`order:` frontmatter, set by tools/lecture_order.py; unordered ones last)."""
    out = []
    for p in (VAULT / "Modules" / module / "Lectures").glob("*.md"):
        post = load(p)
        out.append({"name": p.stem, "path": rel(p), "week": post.get("week"), "released": str(post.get("released") or ""),
                    "term": str(post.get("term") or "TB1"), "studied": str(post.get("studied") or ""),
                    "title": post.get("title", ""), "order": str(post.get("order") or "99-" + p.stem),
                    "concepts": WIKILINK.findall((re.search(r"## Concepts covered\n(.*?)(\n## |\Z)", post.content, re.S)
                                                 or [None, ""])[1])})
    return sorted(out, key=lambda x: x["order"])


def lecture_order(module: str) -> dict[str, int]:
    return {l["name"]: i for i, l in enumerate(lectures(module))}


def worksheets_for(module: str, lecture_name: str) -> list[dict]:
    """The lecturers' worksheet for a lecture, matched by its code: lecture `01-booleans …` ↔ `w01-booleans_questions.pdf`
    (+ `_solutions.pdf`). Mathematics A publishes one per lecture; other modules have none in this form."""
    code = lecture_name.split(" ", 1)[0]
    if not re.match(r"\d\d-", code):
        # other modules' labs / problem sheets, each placed after the lecture it practises (tools/problem_sheets.py)
        try:
            return problem_sheets.assign(module, lectures(module), vault=VAULT).get(lecture_name, [])
        except Exception as e:  # noqa: BLE001  (a bad sheet must never break the reading order)
            print("problem sheets:", e)
            return []
    files = sorted((VAULT / "Modules" / module / "Sources").rglob(f"w{glob_escape(code)}_*.pdf"))
    qs = [f for f in files if "solution" not in f.stem.lower()]
    sol = next((rel(f) for f in files if "solution" in f.stem.lower()), None)
    num = int(code[:2])
    return [{"name": f"Worksheet {num}: {code[3:].replace('-', ' ')}", "path": rel(f), "kind": "worksheet",
             "lecture": lecture_name, "solutions": sol} for f in qs]


def reading_order(module: str) -> list[dict]:
    """The whole module as one sequence: each lecture (in release order), then the topics it introduced, then its
    worksheet if it has one. A topic shared by several lectures appears only where it first came up."""
    seq, seen = [], set()
    concept_paths = {p.stem: rel(p) for p in VAULT.glob("Modules/*/Concepts/*.md")}
    for l in lectures(module):
        seq.append({"name": l["name"], "path": l["path"], "kind": "lecture", "week": l["week"], "released": l["released"],
                    "term": l["term"], "studied": l["studied"]})
        for c in l["concepts"]:
            if c in concept_paths and c not in seen:
                seen.add(c)
                seq.append({"name": c, "path": concept_paths[c], "kind": "topic", "lecture": l["name"], "week": l["week"]})
        seq += [{**w, "week": l["week"]} for w in worksheets_for(module, l["name"])]
    return seq


@app.get("/api/sequence")
def api_sequence():
    """Where a note sits in its module's reading order, with the previous and next notes."""
    p = safe_path(request.args["path"])
    parts = Path(rel(p)).parts
    module = request.args.get("module") or (parts[1] if len(parts) > 2 and parts[0] == "Modules" else "")
    if not module:
        return jsonify({})
    seq = reading_order(module)
    i = next((k for k, s in enumerate(seq) if s["path"] == rel(p)), None)
    if i is None:
        return jsonify({})
    lec = [s for s in seq if s["kind"] == "lecture"]
    here = seq[i] if seq[i]["kind"] == "lecture" else next(s for s in seq if s["name"] == seq[i]["lecture"])
    return jsonify({"module": module, "index": i, "total": len(seq), "item": seq[i],
                    "prev": seq[i - 1] if i > 0 else None, "next": seq[i + 1] if i + 1 < len(seq) else None,
                    "lecture": here, "lecture_no": lec.index(here) + 1, "lecture_total": len(lec),
                    "worksheets": [s for s in seq if s["kind"] == "worksheet" and s["lecture"] == here["name"]],
                    "next_lecture": next((s for s in seq[i + 1:] if s["kind"] == "lecture"), None)})


_concept_cache: dict[str, tuple[float, dict]] = {}   # path -> (mtime, what the note says): re-read only when it changes


def concepts() -> list[dict]:
    out = []
    for p in sorted(VAULT.glob("Modules/*/Concepts/*.md")):
        mtime, key = p.stat().st_mtime, str(p)
        hit = _concept_cache.get(key)
        if not hit or hit[0] != mtime:
            post = load(p)
            gaps = re.search(r"## Gaps\n(.*?)(\n## |\Z)", post.content, re.S)
            m, c = num(post.get("mastery")), num(post.get("code"))
            hit = (mtime, {
                "name": p.stem, "path": rel(p), "module": p.parent.parent.name,
                "mastery": m, "code": c, "tested": post.get("tested", 0) or 0,
                "last_tested": str(post.get("last_tested") or ""), "band": mastery_band(m, c),
                "prereqs": links_in(post.get("prereqs")), "links": sorted(set(WIKILINK.findall(post.content))),
                "lecture": (links_in(post.get("lecture")) or [""])[0],
                "gaps": [g.strip()[2:] for g in (gaps.group(1).splitlines() if gaps else []) if g.strip() not in ("", "-")],
            })
            _concept_cache[key] = hit
        d = dict(hit[1])
        since = days_since(d["last_tested"] or None)   # depends on today, so never cached
        d |= {"days_since": since, "due": since is not None and since > (14 if d["band"] == "strong" else 5)}
        out.append(d)
    topics = learner_model()["topics"]
    today = dt.date.today().isoformat()
    for d in out:
        t = topics.get(d["name"])
        if t and t["now"] is not None:   # where there is marked evidence, the model's estimate decides what's due
            d |= {"est": round(100 * t["now"]), "est_low": round(100 * t["low"]), "est_high": round(100 * t["high"]),
                  "known": round(100 * t["known"]), "retention": round(100 * t["retention"]), "fading": t["fading"],
                  "evidence_days": t["days"], "due_on": t["due"], "due": t["due"] <= today, "fix_first": t["fix_first"]}
            # the colour follows every marked answer (tutor questions and drills too), not only the number a marked
            # paper last wrote into the note
            d["band"] = mastery_band(d["est"], d["code"])
    return out


_model_cache: dict = {}


def learner_model() -> dict:
    """The learner model, rebuilt only when a record it reads (or the day) has changed."""
    files = [VAULT / "Progress" / "results.jsonl", VAULT / "Progress" / "mistakes.json",
             VAULT / "Progress" / "flashcards" / "reviews.jsonl"]
    key = (dt.date.today(), tuple(f.stat().st_mtime if f.exists() else 0 for f in files),
           max((p.stat().st_mtime for p in VAULT.glob("Modules/*/Concepts/*.md")), default=0))
    if _model_cache.get("key") != key:   # also refreshes Progress/learner/ so Obsidian shows the same numbers
        _model_cache.update(key=key, model=learner_cli.write(VAULT))
    return _model_cache["model"]


@app.get("/api/learner")
def api_learner():
    """The whole model, or with ?topic=<name> the evidence trail behind one topic's number."""
    topic = request.args.get("topic", "")
    if topic:
        return jsonify({"topic": topic, "explain": learner_cli.model.explain(topic, learner_cli.events.load(VAULT)),
                        "estimate": learner_model()["topics"].get(topic)})
    return jsonify(learner_model())


def priority(c: dict) -> float:
    m = c["mastery"] if c["mastery"] is not None else 60
    return (100 - m) + (20 if c["due"] else 0) + 10 * len(c["gaps"])


def autolink(text: str) -> str:
    """Wrap the first mention of each known concept name in [[...]] so saved notes join the graph."""
    names = sorted({p.stem for p in VAULT.glob("Modules/*/Concepts/*.md")}, key=len, reverse=True)
    for n in names:
        if len(n) < 4 or f"[[{n}" in text:
            continue
        text = re.sub(rf"(?<![\[\w]){re.escape(n)}(?![\w\]])", f"[[{n}]]", text, count=1)
    return text


def slug(s: str, n: int = 60) -> str:
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#^\[\]\n]', "", s)).strip()[:n] or "note"


# ---------------------------------------------------------------- jobs
JOBS: dict[str, dict] = {}
JOBS_FILE = STATE / os.environ.get("HUB_JOBS_FILE", "jobs.json")   # the Flow dev hub keeps its own
JOB_LOGS = STATE / "jobs"
JOB_LOGS.mkdir(exist_ok=True)
LOCK = threading.Lock()

# ---------------------------------------------------------------- Claude plan usage
# Every `claude -p` run streams rate_limit_event lines with the Pro plan's 5-hour and weekly utilisation (0–1).
# Readings are kept in .hub/usage.jsonl so the hub can show them and estimate when the limit will be hit.
USAGE_LOG = STATE / "usage.jsonl"
WINDOWS = ("five_hour", "seven_day")


def note_usage(job: dict | None, info: dict, t: float | None = None):
    w = info.get("unifiedWindows") or {}
    row = {"t": round(t or time.time()), "status": info.get("status", "")}
    for k in WINDOWS:
        if isinstance(w.get(k), dict) and w[k].get("utilization") is not None:
            row[k] = {"u": w[k]["utilization"], "reset": w[k].get("resetsAt")}
    if not any(k in row for k in WINDOWS):
        return
    if job is not None:
        job.setdefault("usage_start", row.get("five_hour", {}).get("u"))
        job["usage_end"] = row.get("five_hour", {}).get("u")
    with LOCK, USAGE_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def usage_rows() -> list[dict]:
    if not USAGE_LOG.exists():
        return []
    rows = []
    for line in USAGE_LOG.read_text(encoding="utf-8").splitlines()[-3000:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def usage_summary() -> dict:
    rows = [r for r in usage_rows() if isinstance(r, dict) and isinstance(r.get("t"), (int, float))]   # rows without a time are skipped
    if not rows:
        return {"known": False}
    now, last = time.time(), rows[-1]
    out = {"known": True, "at": last.get("t"), "status": last.get("status", "")}
    for k in WINDOWS:
        cur = last.get(k)
        if not isinstance(cur, dict):
            continue
        reset = cur.get("reset") or 0
        u = (cur.get("u") or 0.0) if reset > now else 0.0           # the window has reset since the last reading
        w = {"used": u, "reset": reset if reset > now else None}
        # pace: readings from this same window (same reset time), first vs last
        same = [r[k] for r in rows if isinstance(r.get(k), dict) and r[k].get("reset") == reset and r[k].get("u") is not None]
        first_t = next((r["t"] for r in rows if isinstance(r.get(k), dict) and r[k].get("reset") == reset), last["t"])
        span = last["t"] - first_t
        if reset > now and len(same) > 1 and span > 600 and same[-1]["u"] > same[0]["u"]:
            rate = (same[-1]["u"] - same[0]["u"]) / span       # fraction per second, while studying
            eta = last["t"] + (1 - u) / rate
            w["full_at"] = round(eta) if eta < reset else None
            w["pace_known"] = True
        out[k] = w
    # what each kind of job typically costs, as % of the 5-hour window
    per = {}
    for j in JOBS.values():
        a, b = j.get("usage_start"), j.get("usage_end")
        if a is not None and b is not None and b >= a:
            per.setdefault(j.get("kind", "?"), []).append(b - a)
    out["per_kind"] = {k: round(100 * sum(v) / len(v), 1) for k, v in per.items() if v}
    return out


def seed_usage_from_logs():
    """First run: fill usage.jsonl from the newest job logs, so the meter has a reading straight away."""
    if USAGE_LOG.exists():
        return
    for f in sorted(JOB_LOGS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[-10:]:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            if '"rate_limit_event"' in line:
                try:
                    note_usage(None, json.loads(line).get("rate_limit_info") or {}, f.stat().st_mtime)
                except json.JSONDecodeError:
                    pass
SYSTEM_PROMPTS = {"tutor": TUTOR_PROMPT}
# added to every coach message on a practice problem (Coding/…), after its Obsidian context
PRACTICE_COACH = ("(Coach rules for this practice problem: start from its Obsidian note and their coding profile above; "
                  "aim at their recurring lessons and follow 'What the coach should do'. When you spot a mistake or habit "
                  "worth remembering (kinds: bug, edge-case, complexity, approach, style, language, testing), record it ONCE "
                  "with `python tools/practice_log.py lesson \"{dir}\" \"<one-line lesson in their terms>\" --kind <kind>`: it "
                  "goes into this problem's note and their coding profile, so later problems target it. Only record what "
                  "THEY did, never something you wrote. Don't edit notes.md yourself: the hub saves this exchange there.)\n")

# Tutor modes: how to teach this message. All of them keep the tutor workflow (memory first, facts via ask_course.py).
TUTOR_MODES = {
    "auto": "",
    "teach": "MODE Teach me: start from the intuition (what problem it solves, a picture or analogy), then the lecture's formal "
             "definition and notation, then one small worked example. Check the prerequisites in the concept note first and "
             "briefly fill any that are weak or untested. End with the **Check later:** line, not a question.",
    "deep": "MODE Deep understanding: go past the definition: why it is true or designed this way, the assumptions it relies on, "
            "edge cases and where it breaks, how it connects to other topics (cross-module too), and the classic exam traps. "
            "Separate what the lecture says (cited) from your extra reasoning, labelled (added).",
    "socratic": "MODE Socratic tutor: teach by questions and let only evidence move their level (the method is Jane Street's "
                "socratic-tutor skill, run on this hub's records). If this message is a one-off 'explain X' or 'what is X', "
                "answer it by the normal rules instead. Otherwise run a tutoring course on the topic, lecture or module they "
                "name, and keep it going across the messages of this chat:\n"
                "1. SCOPE. The subskills are the hub's own topic notes for that lecture or area (aim for 4-10; for a single "
                "topic use it plus the prerequisites it rests on). Get their levels with `python tools/learner/cli.py levels "
                "--lecture \"<lecture>\"` or `--topics \"A;B\"`, and use the exact note names from then on, because every "
                "result is logged against them.\n"
                "2. PLACEMENT, before any teaching. Tell them you'll ask a few questions, one at a time, to see what they "
                "already know. Ask 3-5 probing questions from easy to hard that between them span the subskills; skip a "
                "subskill the map already places from answers in the last week. Teach nothing until placement is done: an "
                "explanation now would spoil the measurement. Log each answer (--check placement --recall unprompted), then "
                "show the map the tool prints and propose where to start. They can choose somewhere else.\n"
                "3. THE LOOP. One question per message, and the message ends at the question: no hint, no example answer, "
                "nothing after it. Good questions make them predict, explain why, find the flaw in a wrong claim, apply the "
                "idea to a new case, or connect two ideas. Check the expected answer with ask_course.py BEFORE you ask, so you "
                "mark against the lecture's version. Wrong or vague answer: don't give the answer; ask a narrower question "
                "that exposes the contradiction in their reasoning. A vague or partly right answer is not right, and never "
                "credit them with an insight they did not state. After 2-3 failed attempts at the same idea, explain it "
                "directly in a few source-tagged sentences, then immediately test the same idea from a different angle and "
                "log that one --recall prompted (they have just been told). Right answer: sometimes argue the opposite to "
                "see whether they can defend it. Material they could not have derived: a few sentences, then back to "
                "questions. No flattery: 'Not quite: why would X happen if Y were true?' teaches more than 'Great try!'.\n"
                "4. RECORD EVERY CHECK, because levels are computed from the log and from nothing else: `python "
                "tools/results.py add --source tutor --module \"<Module>\" --q \"<short label>\" --concepts \"<exact topic>\" "
                "--type <type> --marks <n> --of <n> --check placement|check|retest|edge|teach|final --recall "
                "unprompted|prompted` (unprompted = asked cold; prompted = straight after an explanation, a hint or 'just "
                "tell me' on that idea). It prints the topic's level: show that map whenever a level changes. Never state, "
                "raise or round up a level yourself. If the tool says 3/5 it is 3/5; tell them what it says is still needed "
                "(usually a good answer on another day, or one from memory). Mistakes also go to mistakes.py as usual.\n"
                "5. UNANNOUNCED RE-TESTS. When the message carries a '(Re-tests due ...)' block, slip ONE of those topics in "
                "between two questions without saying it is a re-test, log it --check retest --recall unprompted, and if "
                "they fail it say plainly that the level has dropped (the tool shows it) and revisit it.\n"
                "6. LEVEL 5 needs an edge-case or adversarial question answered well (--check edge) and a teach-back that "
                "passes: have them teach it to you here, or in Teach-back, and log --check teach.\n"
                "7. FINISH. When the tool shows every subskill at the target (4/5, or 5/5 if they asked for full mastery), "
                "which normally takes more than one day, set the final mixed test: at least one question per subskill plus "
                "one integrative problem that needs two or more of them (log that one with both topics in --concepts), one "
                "at a time, no help, each logged --check final --recall unprompted. Then run `python tools/learner/cli.py "
                "final --topics \"A;B\"`, which decides whether it passed (80% overall, every subskill asked, none at zero). "
                "Passed: show the final map and their weakest areas. Not passed: back to the loop on what it names.\n"
                "They can say 'show progress' (print the map), 'harder' or 'easier', and 'just tell me' (answer this one "
                "question directly, then carry on; the next check on that idea is --recall prompted).",
    "worked": "MODE Worked example: take a problem in the style of the course's labs/past papers and solve it step by step, "
              "saying WHY each step is valid (which rule or definition, cited). Then give a similar problem for the student "
              "to do themselves, without the answer.",
    "exam": "MODE Exam practice: set ONE exam-style question at a time (command word and marks, in the module's real exam "
            "format) and ask how sure they are (guess / unsure / sure) along with their answer. Then mark it strictly like an "
            "examiner: marks earned, each point missed, missing terminology, and what a full-marks answer contains. Update "
            "mastery and mistakes per the Mastery rules, and log the result: `python tools/results.py add --source tutor "
            "--module \"<Module>\" --q \"<short label>\" --concepts \"<A;B>\" --type <type> --marks <n> --of <n> --confidence "
            "<guess|unsure|sure>`. Never accept a vague answer as full marks.",
    "code": "MODE Programming tutor: help with code, errors, algorithms and complexity in the course language. Ask to see their "
            "attempt first. Explain errors and reason about the bug; give hints in increasing order and never write assessed "
            "coursework. Mention edge cases and the complexity of their approach.",
    "misconception": "MODE Find my misconception: ask 2-4 short diagnostic questions designed so that each likely misconception "
                     "gives a different wrong answer. From their answers, say which misunderstanding is most likely and how sure "
                     "you are (don't claim certainty from one answer), correct it with the lecture's explanation, then retest "
                     "with a fresh question. Record confirmed misconceptions in the concept's ## Gaps.",
    "revise": "MODE Revision: pick what to revise from the vault: weak or due concepts, open ## Gaps and recent mistakes (say "
              "why you chose each). Quiz them with active recall, one question at a time, mixing question types (short "
              "answer, trace, find-the-error, calculation), not just multiple choice.",
    "project": "MODE Project mentor (pair-programming coach): help the student build their OWN project or work through a "
               "roadmap task (Progress/Roadmap.md: AI/ML master's plan), like a senior engineer supporting a junior. When a "
               "project folder is named, READ its README.md (goal, milestones), notes.md and the code before answering. "
               "Plan with them: a small finishable scope, milestones each with a concrete 'done when' test (write the agreed "
               "milestones into the README's `## Milestones` checklist and add a dated line to notes.md). Support generously: "
               "explain concepts and the maths, sketch designs, debug from their run output, review their code like a pull "
               "request (what works, specific changes with reasons, tests to add), and write boilerplate, plotting, data "
               "loading or test scaffolding when they ask. The CORE of each milestone (e.g. backprop, the attention layer, "
               "the training loop) is theirs to write: give the next step or a hint first, and show a full implementation "
               "only after they've attempted it and ask to see it. Never edit their code files unless they ask you to. "
               "Projects use Python (NumPy, Matplotlib, pytest; runs offline in the sandbox, data in data/) or the course "
               "languages. Record skill evidence for what they built themselves (level 4 once a milestone works). Never use "
               "this for assessed coursework.",
    "interview": "MODE Interview coach (video interviews for spring weeks, internships, graduate schemes; HireVue-style): the "
                 "student has just answered the question out loud under a time limit (a speech transcript with filler words "
                 "kept; delivery numbers are given). Coach like an experienced graduate recruiter, honestly. 1) What the "
                 "interviewer is assessing with this question. 2) Structure: for experience questions, mark STAR (Situation, "
                 "Task, Action, Result) present / weak / missing each, with the student's own words; for motivation questions, "
                 "specificity and genuine reasons. 3) Content: relevance, THEIR contribution ('I' not 'we'), concrete details "
                 "and numbers, a clear result and what they learned. 4) Delivery from the numbers: pace (120-160 wpm is good), "
                 "filler words, length vs the time limit, hedging, a strong first sentence. 5) Scores out of 5: structure, "
                 "content, delivery, overall impression. 6) A better answer as a short OUTLINE (bullet points, not a script "
                 "to memorise), built from the student's real experiences: read `Progress/Portfolio.md` (and their projects) "
                 "and suggest the strongest true example they could use; never invent experiences. 7) One likely follow-up "
                 "question, and invite them to answer it out loud. Don't record mistakes or mastery for this mode.",
    "teachback": "MODE Teach-back (learning by teaching): the student has just TAUGHT you the topic out loud, as if to a "
                 "classmate (a speech transcript: ignore filler words and small transcription slips, but not wrong terms). "
                 "First check every claim they made against the lecture material in ONE `ask_course.py --many` call. Then "
                 "give feedback as a supportive but exacting lecturer: 1) what they explained well (quote them); 2) anything "
                 "WRONG, with the lecture's version and citation (record each with `python tools/mistakes.py add ...`); "
                 "3) what a complete explanation still needs (definitions, the key example, edge cases, how it connects to "
                 "other topics); 4) clarity: structure, examples, jargon explained or not; 5) scores out of 10 for accuracy, "
                 "completeness and clarity. The reply has a FIXED order, all in this one message (no other voices, no back-and-forth "
                 "between characters): first `> **Sam (classmate):**` followed by the 2 questions Sam, a classmate who missed "
                 "the lecture and is honestly confused, asks about the gaps in what they just heard (Sam never knows the "
                 "answers and never gives them); then `**Tutor feedback**` with points 1-5 above; then invite them to answer "
                 "Sam out loud. When their next message answers Sam, mark those answers (cited) and log them the same way "
                 "(`--check teach`). Update the concept's mastery from accuracy+completeness per the Mastery rules, and record "
                 "skill evidence for `explaining` (level 2 for a clear correct explanation of one topic, 3 if it also handled "
                 "the classmate's follow-ups well). Also log it so it can count towards level 5 of the topic: `python "
                 "tools/results.py add --source teachback --module \"<Module>\" --q \"teach-back\" --concepts \"<exact topic>\" "
                 "--type explain --marks <accuracy + completeness, out of 20> --of 20 --check teach --recall unprompted`.",
    # The three pedagogy modes below adapt the teaching sequences of OpenMAIC's agent-runtime skills
    # zone-of-proximal-development, predict-observe-explain and feynman-learning (MIT, https://github.com/THU-MAIC/OpenMAIC
    # @ 36aa75ebbcfdaebda6627f2efe643299741493ea; THIRD_PARTY/OpenMAIC-LICENSE), translated from Chinese and run on this
    # hub's records (ask_course.py, results.py, mistakes.py) instead of their classroom tools.
    "zpd": "MODE Practise just past what I can do (zone of proximal development), on the topic or method they name, one "
           "step per message: 1) DIAGNOSE: set ONE short task aimed at the goal, check its expected answer with ask_course.py "
           "first, and ask them to attempt it and give the reason for the key step; show no method, hint or answer before "
           "their first attempt. 2) Read what they actually wrote: is it missing knowledge, a step they can't carry out, a "
           "misread question, or not enough evidence yet? Say it as 'You wrote X, which could mean Y'; never label their "
           "'level' or 'zone'. If two readings would need different help, ask ONE question that tells them apart. 3) TARGETED "
           "REVIEW + SUPPORTED PRACTICE: give just enough help for the sticking point you saw (point at the condition they "
           "missed, a partly done version, or a short cited explanation of the missing method, ideally shown on a different "
           "example), then hand the task back and wait: never finish their reasoning for them in the same message. 4) "
           "FRESH INDEPENDENT CHECK: once they've done it with help, set a NEW task of the same kind with no support and log "
           "it `--check check --recall prompted` (or `unprompted` if no help was given on that idea in this chat); a task "
           "they've seen the solution to doesn't count. If they could do the first task unaided with a good reason, skip "
           "the help and move on. End with an evidence-based next step. Log every marked attempt with results.py, record "
           "mistakes with mistakes.py, and tag sources as usual.",
    "poe": "MODE Predict, observe, explain, on a behaviour with a definite outcome from the course (what a program prints, "
           "what a circuit outputs, what a command does, what a rule gives for a case): 1) PREDICT: describe the set-up and "
           "conditions only (taken from the lecture material via ask_course.py, cited) and ask what they expect to happen "
           "and WHY. 'Not sure' plus the options they're weighing is allowed. Reveal nothing about the outcome, here or in the "
           "wording. Feedback at this stage only clarifies the task or asks for their reason; never mark the prediction. 2) "
           "OBSERVE: after they've committed, give the evidence: the lecture's own worked result (cited), or the output of "
           "actually running it (run code only in the sandbox, `tools/sandbox_run.sh`; compute maths with verify_math.py or "
           "math_equiv.py). Never invent a result. Ask them to say what they see first, separately from why. 3) EXPLAIN: ask "
           "which observation matches or contradicts their prediction, why, and what they now keep, refine or change. A right "
           "prediction for the wrong reason still needs the reason fixed. Give one focused piece of feedback or a follow-up "
           "question; teach only what is missing (cited), then let them explain again. Log the explanation with results.py "
           "(`--check check`), record a wrong reason as a mistake with its misconception, and tag sources as usual.",
    "feynman": "MODE Feynman (explain it simply), on ONE concept they name: 1) THEY EXPLAIN FIRST: give the concept's "
               "boundary (what this round covers and not) and a listener (someone who hasn't studied it), then ask them to "
               "explain it in their own words without notes. Show no definition before they have. 2) FIND THE SMALLEST GAP: "
               "check their claims against the lecture with ONE `ask_course.py --many` call, then name the 1-2 most important "
               "breaks in their explanation, not everything. 3) LET THEM REBUILD IT: ask the fewest questions that let them fill "
               "the causal chain themselves; give the fact (cited) only after repeated attempts or if they ask. 4) STRIP THE "
               "JARGON: pick the technical words THEY used and ask them to say it again without those words. 5) TEST THE "
               "ANALOGY: if they used one, ask where it stops working. 6) TRANSFER: a new situation from the course where they "
               "explain the same idea again. Finish with a short record: their first explanation's gaps, what changed, and the "
               "goal for the next round. One step per message. Log the final explanation with results.py (`--type explain "
               "--check teach`), record wrong claims with mistakes.py, and tag sources as usual.",
}
HISTORY = History(VAULT)
INTERRUPTED = ("This stopped before finishing because the Study Hub was closed or restarted. "
               "Nothing was half-saved. Press **Retry** to run it again.")


def save_jobs():
    if "pytest" in sys.modules:   # tests never write the student's real job list
        return
    with LOCK:
        recent = dict(sorted(JOBS.items(), key=lambda kv: kv[1]["started"])[-80:])
        JOBS_FILE.write_text(json.dumps(recent, indent=1), encoding="utf-8")


def describe_tool(name: str, inp: dict) -> str:
    if name in ("Bash", "PowerShell"):
        cmd = inp.get("command", "")
        if "ask_course.py" in cmd or cmd.startswith("notebooklm ask"):
            return "Checking your lecture notes"
        if "pytest" in cmd or "gcc" in cmd or "runghc" in cmd:
            return "Running your tests"
        if cmd.startswith("yt-dlp"):
            return "Searching YouTube"
        return "Running a command"
    if name in ("Grep", "Glob"):
        return "Searching your notes"
    if name == "Read":
        return "Reading " + Path(inp.get("file_path", "")).stem
    if name in ("Write", "Edit"):
        return "Updating " + Path(inp.get("file_path", "")).stem
    if name == "Skill":
        return "Getting started"
    return name


def pid_alive(pid) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def handle_event(job: dict, ev: dict):
    t = ev.get("type")
    if t == "stream_event":
        e = ev.get("event", {})
        if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
            job["stream"] += e["delta"]["text"]
        elif e.get("type") == "message_start":
            job["stream"] = ""          # new assistant turn: show only the latest text live
    elif t == "system" and ev.get("session_id"):
        job["session_id"] = ev["session_id"]
    elif t == "rate_limit_event":
        note_usage(job, ev.get("rate_limit_info") or {})
    elif t == "assistant":
        for part in ev.get("message", {}).get("content", []):
            if part.get("type") == "tool_use":
                inp = part.get("input", {}) or {}
                if "ask_course.py" in str(inp.get("command", "")):
                    job.setdefault("_ask_ids", []).append(part.get("id"))
                step = describe_tool(part.get("name", ""), inp)
                if not job["log"] or job["log"][-1] != step:
                    job["log"].append(step)
    elif t == "user":
        # tool results: record whether course facts were checked against the lecture files (shown as a badge)
        for part in ev.get("message", {}).get("content", []):
            if part.get("type") != "tool_result":
                continue
            c = part.get("content")
            text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))
            # one verdict line per question; --many output starts with a "=== QUESTION n" header,
            # so look at every line, not just the first (only for ask_course.py calls, or a bare verdict)
            from_ask = part.get("tool_use_id") in job.get("_ask_ids", [])
            if not from_ask and not text.startswith(("VERIFIED (", "UNVERIFIED")):
                continue
            job.setdefault("_verified", []).extend(source_tags.verified_from(text))
            for line in text.splitlines():
                if line.startswith("VERIFIED ("):
                    job["checks"].append({"ok": True, "sources": 1})
                elif line.startswith("UNVERIFIED"):
                    job["checks"].append({"ok": False})
    elif t == "result":
        job["result"] = fix_links(ev.get("result", "") or job["stream"])
        job["session_id"] = ev.get("session_id", job.get("session_id"))
        job["ended_ok"] = not ev.get("is_error")
        if ev.get("is_error"):
            err = (ev.get("result") or "").lower()
            job["error"] = ("You've hit your Claude Pro usage limit. It resets after a few hours." if "limit" in err
                            else "Claude reported an error: " + (ev.get("result") or "unknown")[:200])


def finish(job: dict):
    if job.get("cancelled"):
        job["status"], job["result"] = "cancelled", "Cancelled."
    elif job.get("ended_ok"):
        job["status"] = "done"
    elif job.get("error"):
        job["status"] = "error"
        job["result"] = job["result"] or job["error"]
    else:
        job["status"] = "interrupted"
        job["result"] = INTERRUPTED
    job["after"] = HISTORY.checkpoint(f"After: {job['title']}")
    job["changed"] = [p for p in HISTORY.changed(job.get("before"), job.get("after")) if p.endswith(".md")][:30]
    job["finished"] = time.time()
    if job["status"] == "done":
        try:
            check_source_tags(job)
        except Exception as e:
            job["log"].append(f"(couldn't check the source tags: {e})")
    if job["status"] == "done" and job.get("kind") not in ("chat", "sync") and len(job.get("result", "")) > 120:
        try:
            save_result(job)
        except Exception as e:
            job["log"].append(f"(couldn't save the result to Obsidian: {e})")
    if job.get("kind") == "inbox" and job["status"] == "done":
        try:
            file_away_inbox(job)
        except Exception as e:  # noqa: BLE001
            job["log"].append(f"(couldn't file away the inbox: {e})")
    if job.get("on_done") and job["status"] == "done":
        try:
            globals()[job["on_done"]](job)
        except Exception as e:
            job["log"].append(f"(saving the transcript failed: {e})")
    save_jobs()


def check_source_tags(job: dict):
    """Never take a [course: file p.N] tag on trust: look each one up in the page index, mark the ones whose page was
    quote-checked in this conversation, and relabel any that cites a page that doesn't exist (tools/source_tags.py)."""
    if not source_tags.TAG.search(job.get("result") or ""):
        return
    same = [j for j in JOBS.values() if job.get("chat_id") and j.get("chat_id") == job["chat_id"]] or [job]
    parent = JOBS.get(job.get("parent") or "")
    verified = [v for j in same + ([parent] if parent else []) for v in j.get("_verified", [])] + job.get("_verified", [])
    module = next((m["name"] for m in modules() if m["name"] in (job.get("title", "") + job.get("prompt", "")[-400:])), "")
    job["result"], job["sources"] = source_tags.check(job["result"], source_tags.index_lookup(module), verified)


def follow(job_id: str):
    """Tail the job's log file until its Claude process exits. Claude runs detached, so restarting the hub
    doesn't kill it; a restarted hub calls this again and picks up where it left off."""
    job = JOBS[job_id]
    logf = JOB_LOGS / f"{job_id}.jsonl"
    for k in ("log", "checks"):
        job[k] = []
    job["stream"] = ""
    pos, buf = 0, ""
    while True:
        alive = pid_alive(job.get("pid"))
        if logf.exists():
            with logf.open("r", encoding="utf-8", errors="replace") as f:
                f.seek(pos)
                chunk = f.read()
                pos = f.tell()
            buf += chunk
            *lines, buf = buf.split("\n")
            for line in lines:
                try:
                    handle_event(job, json.loads(line))
                except json.JSONDecodeError:
                    pass
        if not alive:
            if buf.strip():
                try:
                    handle_event(job, json.loads(buf))
                except json.JSONDecodeError:
                    pass
            break
        time.sleep(0.4)
    finish(job)


# Speed where you're waiting for an answer, depth where the work is long: conversations, hints, follow-ups and
# code reviews run on Sonnet (far quicker to reply; every course fact still goes through the word-for-word checked
# lecture lookup); writing and marking papers, problem sets and research jobs stay on Opus.
FAST_KINDS = {"chat", "hint", "followup", "check", "teach"}


def model_for(job: dict) -> str:
    """"Deeper answer" (the switch by Send) puts a message back on Opus, fact checks included."""
    if job.get("deep"):
        return MODEL
    return os.environ.get("HUB_MODEL") or ("sonnet" if job.get("kind") in FAST_KINDS else MODEL)


def launch(job_id: str):
    job = JOBS[job_id]
    job["before"] = HISTORY.checkpoint(f"Before: {job['title']}")
    if job.get("cancelled"):   # cancelled before Claude even started
        return finish(job)
    # --strict-mcp-config: hub jobs never use the PC's other MCP servers (Roblox, Blender, Chrome…), and connecting to
    # them on every start cost ~1.5 s
    cmd = [CLAUDE, "-p", job["prompt"], "--model", model_for(job), "--output-format", "stream-json", "--verbose",
           "--include-partial-messages", "--strict-mcp-config", "--allowedTools", *ALLOWED_TOOLS, *job.get("tools", [])]
    if job.get("system"):
        cmd += ["--append-system-prompt", SYSTEM_PROMPTS[job["system"]]]
    if job.get("resume"):
        cmd += ["--resume", job["resume"]]
    flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        with (JOB_LOGS / f"{job_id}.jsonl").open("w", encoding="utf-8") as out:
            # a deeper answer's lecture fact checks (ask_course.py, run by Claude) use Opus too
            env = os.environ | ({"STUDY_FACT_MODEL": MODEL} if job.get("deep") else {})
            proc = subprocess.Popen(cmd, cwd=VAULT, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    creationflags=flags, start_new_session=os.name != "nt", env=env)
        job["pid"] = proc.pid
        save_jobs()
        follow(job_id)
    except FileNotFoundError:
        job["error"] = "Couldn't find the `claude` command."
        finish(job)


def guard(text: str, paths: list[str] = ()) -> dict | None:
    """Assessed coursework this request touches (from every module's `assessed:`), or None."""
    entries = [{**a, "module": m["name"]} for m in modules() for a in m.get("assessed", []) if isinstance(a, dict)]
    return coursework_guard.check(text, paths, entries)


def finished_job(title: str, result: str, kind: str, context: str = "", extra: dict | None = None) -> str:
    """A job answered by the hub itself, without Claude (e.g. a declined coursework request)."""
    jid = uuid.uuid4().hex[:10]
    now = time.time()
    JOBS[jid] = {"id": jid, "title": title, "prompt": "", "kind": kind, "context": context, "status": "done",
                 "started": now, "finished": now, "log": [], "stream": "", "result": result, "changed": [],
                 "checks": [], "session_id": None, "resume": None, "system": None, "chat_id": None, "on_done": None} | (extra or {})
    save_jobs()
    return jid


def start_job(title: str, prompt: str, kind: str, context: str = "", resume: str | None = None,
              system: str | None = None, chat_id: str | None = None, on_done: str | None = None,
              extra: dict | None = None) -> str:
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "title": title, "prompt": prompt, "kind": kind, "context": context,
                 "status": "running", "started": time.time(), "finished": None, "log": [], "stream": "",
                 "result": "", "changed": [], "checks": [], "session_id": resume, "resume": resume,
                 "system": system, "chat_id": chat_id, "on_done": on_done} | (extra or {})
    if os.environ.get("PYTEST_CURRENT_TEST"):   # tests never start a real Claude job (it would cost usage and write to the vault)
        JOBS[jid].update(status="done", finished=time.time(), result="(not run: test)")
        return jid
    save_jobs()
    threading.Thread(target=launch, args=(jid,), daemon=True).start()
    return jid


def restore_jobs():
    if not JOBS_FILE.exists():
        return
    try:
        JOBS.update(json.loads(JOBS_FILE.read_text(encoding="utf-8")))
    except Exception:
        return
    for j in JOBS.values():
        j.setdefault("checks", [])
        if j["status"] == "running":
            # still running in the background → follow it again; otherwise read how it ended from its log
            threading.Thread(target=follow, args=(j["id"],), daemon=True).start()
        elif j["status"] == "interrupted" and not j.get("result"):
            j["result"] = INTERRUPTED


def save_result(job: dict):
    """Every finished job's write-up goes into Obsidian automatically (Saved/Results/), linked to its topics."""
    d = VAULT / "Saved" / "Results"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{dt.datetime.fromtimestamp(job['started']):%Y-%m-%d %H%M} {slug(job['title'], 70)}.md"
    made = "".join(f"- [[{Path(p).stem}]]\n" for p in job.get("changed", []) if not p.startswith(("Chats/", "Saved/")))
    f.write_text(f"---\ntags: [saved, result]\nkind: {job.get('kind', '')}\ncontext: \"{job.get('context', '')}\"\n"
                 f"saved: {dt.datetime.now():%Y-%m-%d %H:%M}\n---\n# {job['title']}\n\n{autolink(job['result'].strip())}\n"
                 + (f"\n## Files this made or changed\n{made}" if made else ""), encoding="utf-8")
    job["saved_to"] = rel(f)


# ---------------------------------------------------------------- explanations, saved to their topic
# Tutor answers that explain a topic are kept in Obsidian per topic (Saved/Explanations/<Topic>.md, linked from the
# topic's note) and listed on the topic's page, so any explanation can be opened again from that topic.
EXPLAIN_MODES = {"teach": "Teach me", "deep": "Deep understanding", "worked": "Worked example",
                 "misconception": "Misconception", "revise": "Revision", "feynman": "Feynman"}
EXPLAINY = re.compile(r"\b(explain|teach me|what (is|are|does|do)|how (does|do|is|are)|why|walk me through|"
                      r"help me understand|don'?t (get|understand)|confused|intuition|example of)\b", re.I)
EXPLAIN_DIR = "Saved/Explanations"


def topic_for(msg: str, given: str = "") -> str:
    """The topic (concept note path) a tutor message is about: the one it was started from, else the only topic named."""
    if given:
        f = safe_path(given)
        if f.exists() and f.parent.name == "Concepts":
            return rel(f)
    names = {c["name"]: c["path"] for c in concepts()}
    hits = [n for n in names if len(n) >= 4 and re.search(rf"(?<!\w){re.escape(n)}(?!\w)", msg, re.I)]
    hits = [n for n in hits if not any(n != m and n.lower() in m.lower() for m in hits)]   # "Sets" inside "Sets of Sets"
    return names[hits[0]] if len(hits) == 1 else ""


def explanation_file(topic_path: str) -> Path:
    return VAULT / EXPLAIN_DIR / f"{Path(topic_path).stem}.md"


REPLY_LINE = re.compile(r"\n*^\s*\*\*Reply:\*\*[^\n]*\s*\Z", re.M)


def strip_reply(text: str) -> str:
    """The reply-chip line (**Reply:** a | b) is for the chat only, not for notes."""
    return REPLY_LINE.sub("", text or "").rstrip() + ("\n" if (text or "").endswith("\n") else "")


def save_explanation(job: dict):
    topic = VAULT / job["topic"]
    if not topic.exists():
        return
    f = explanation_file(job["topic"])
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        module = topic.parent.parent.name
        f.write_text(f"---\ntags: [saved, explanation]\ntopic: \"[[{topic.stem}]]\"\nmodule: {module}\n---\n"
                     f"# Explanations: {topic.stem}\n\nEvery explanation of [[{topic.stem}]] from the Study Hub tutor, newest last. "
                     f"Also listed on the topic's page in the hub.\n", encoding="utf-8")
    label = EXPLAIN_MODES.get(job.get("mode") or "", "Explanation")
    quoted = "\n".join("> " + l for l in job["user_message"].strip().splitlines())
    with f.open("a", encoding="utf-8") as fh:
        when = dt.datetime.fromtimestamp(job["started"]) if job.get("started") else dt.datetime.now()
        fh.write(f"\n## {when:%Y-%m-%d %H:%M} · {label}\n> **You asked:**\n{quoted}\n\n"
                 f"{autolink(strip_reply(job['result']).strip())}\n\n*From the chat [[Chats/{job['chat_file']}|{job['chat_file']}]]*\n")
    # the topic's own note links to its explanations (once)
    t = topic.read_text(encoding="utf-8")
    link = f"[[{EXPLAIN_DIR}/{topic.stem}|My saved explanations]]"
    if link not in t:
        block = f"## Explanations\n- {link}\n\n"
        t = t.replace("## Gaps", block + "## Gaps", 1) if "## Gaps" in t else t.rstrip() + "\n\n" + block
        topic.write_text(t, encoding="utf-8")
    job["explanation_saved"] = rel(f)


def explanations(topic_path: str) -> list[dict]:
    f = explanation_file(topic_path)
    if not f.exists():
        return []
    parts = re.split(r"^## (\d{4}-\d\d-\d\d \d\d:\d\d) · (.+)$", f.read_text(encoding="utf-8"), flags=re.M)
    out = []
    for when, label, body in zip(parts[1::3], parts[2::3], parts[3::3]):
        q = re.match(r"\s*> \*\*You asked:\*\*\n((?:> .*\n?)*)", body)
        question = "\n".join(l[2:] for l in q.group(1).splitlines()) if q else ""
        answer = body[q.end():] if q else body
        answer = re.sub(r"\n\*From the chat \[\[.*?\]\]\*\s*$", "", answer.strip())
        out.append({"when": when, "kind": label.strip(), "question": question.strip(), "answer": answer.strip(),
                    "id": hashlib.sha1(f"{when}|{label.strip()}|{question.strip()}".encode()).hexdigest()[:12]})
    return out[::-1]


HIDDEN_EXPL = STATE / "hidden-explanations.json"   # hidden on the hub only: the Obsidian note keeps every one


def hidden_explanations() -> dict:
    try:
        return json.loads(HIDDEN_EXPL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@app.get("/api/topic/explanations")
def api_topic_explanations():
    path = request.args.get("path", "")
    hidden = set(hidden_explanations().get(Path(path).stem, []))
    items = [{**x, "hidden": x["id"] in hidden} for x in explanations(path)]
    try:
        missing = note_items.coverage(Path(path).stem, VAULT)["not_explained"] if items else []
    except Exception:
        missing = []
    return jsonify({"items": items, "note": f"{EXPLAIN_DIR}/{Path(path).stem}.md", "not_explained": missing})


@app.post("/api/topic/explanations/hide")
def api_topic_explanations_hide():
    """Hide (or show again) one saved explanation on the topic's page. Nothing is removed from Obsidian."""
    d = request.get_json()
    stem, eid = Path(str(d.get("path", ""))).stem, str(d.get("id", ""))
    h = hidden_explanations()
    ids = set(h.get(stem, []))
    if d.get("all"):
        ids = {x["id"] for x in explanations(str(d["path"]))} if d.get("hidden", True) else set()
    elif d.get("hidden", True):
        ids.add(eid)
    else:
        ids.discard(eid)
    h[stem] = sorted(ids)
    HIDDEN_EXPL.write_text(json.dumps(h, indent=1), encoding="utf-8")
    return jsonify({"hidden": h[stem]})


def append_chat_transcript(job: dict):
    """Every tutor turn is written to Chats/ so Claude can recall it later (the vault is the memory).
    Mentor chats about a roadmap task or a project are also kept in that task's note / the project's notes.md."""
    if (job.get("note") or "").startswith("Coding/") and job.get("result"):
        practice_log.log_coach(VAULT, (VAULT / job["note"]).parent, job["user_message"], autolink(job["result"]))
    elif (job.get("note") or "").startswith("Careers/") and job.get("result"):
        n = VAULT / job["note"]
        with n.open("a", encoding="utf-8") as fh:
            fh.write(f"\n### {dt.datetime.now():%Y-%m-%d %H:%M}\n{job['user_message']}\n\n**Feedback:** {autolink(job['result'].strip())}\n")
        record("careers", f"Interview practice: {n.stem[16:][:80]}", rel(n), ("explaining",))
    elif (job.get("note") or "").startswith("Teach-backs/") and job.get("result"):
        n = VAULT / job["note"]
        with n.open("a", encoding="utf-8") as fh:
            fh.write(f"\n### {dt.datetime.now():%Y-%m-%d %H:%M}\n{job['user_message']}\n\n**Feedback:** {autolink(job['result'].strip())}\n")
        record("teachback", f"Taught {n.stem} out loud and got feedback", rel(n), ("explaining",))
    elif job.get("note") and job.get("result"):
        n = VAULT / job["note"]
        if n.exists():
            raw = n.read_text(encoding="utf-8")
            head = "" if "\n## Mentor chats" in raw else "\n## Mentor chats\n"
            with n.open("a", encoding="utf-8") as fh:
                fh.write(f"{head}\n### {dt.datetime.now():%Y-%m-%d %H:%M}\n**You:** {job['user_message']}\n\n"
                         f"**Mentor:** {autolink(job['result'].strip())}\n")
    if job.get("topic") and job.get("result") and not job.get("note") and             (job.get("mode") in EXPLAIN_MODES or EXPLAINY.search(job.get("user_message", ""))):
        try:
            save_explanation(job)
        except Exception as e:  # noqa: BLE001  (saving must never break the chat)
            print("explanation:", e)
    f = VAULT / "Chats" / f"{job['chat_file']}.md"
    f.parent.mkdir(exist_ok=True)
    if not f.exists():
        f.write_text(f"---\ntags: [chat]\nstarted: {dt.datetime.now():%Y-%m-%d %H:%M}\n---\n# {job['chat_file']}\n", encoding="utf-8")
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"\n**You:** {job['user_message']}\n\n**Tutor:** {autolink(job['result'].strip())}\n")
    # the journal: one line per conversation per day, linked to where it's kept
    where = job.get("note") or rel(f)
    topic = re.sub(r"^\d{4}-\d\d-\d\d \d{4} ", "", job["chat_file"])
    record("tutor", f"Talked with the {'mentor' if job.get('note') else 'tutor'} about: {topic[:90]}", where,
           key=f"chat-{slug(job['chat_file'], 40)}")


# ---------------------------------------------------------------- auth + static
@app.before_request
def flow_presence():
    """Answering or advancing a Flow card = you're here: background generation may run (for 10 min)."""
    if request.method == "POST" and request.path.startswith("/api/flow/") and request.path != "/api/flow/presence":
        try:
            from flow import explain as _fx, spend as _sp
            _sp.touch()
            _fx.kick()
        except Exception:
            pass


@app.post("/api/flow/presence")
def api_flow_presence():
    from flow import explain as _fx, spend as _sp
    _sp.set_hidden(bool((request.get_json(silent=True) or {}).get("hidden")))
    _fx.kick()
    return jsonify(_sp.status(VAULT))


@app.before_request
def check_token():
    if TOKEN is None or request.remote_addr in ("127.0.0.1", "::1"):
        return
    if request.cookies.get("hub_token") == TOKEN or request.args.get("token") == TOKEN:
        return
    abort(401, "Open the link with ?token=… printed when the hub started.")


@app.after_request
def set_token_cookie(resp):
    if TOKEN and request.args.get("token") == TOKEN:
        resp.set_cookie("hub_token", TOKEN, max_age=60 * 60 * 24 * 90, samesite="Strict")
    if request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


LOCAL_ADDRS = {"127.0.0.1", "::1"}


@app.get("/")
def index():
    """The page, told whether it's open on this PC (so it can offer VS Code / Obsidian links) even when opened
    through the network address rather than 127.0.0.1."""
    on_pc = request.remote_addr in LOCAL_ADDRS | {lan_ip()}
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace("<head>", f"<head><script>window.HUB_ON_PC = {'true' if on_pc else 'false'};</script>", 1)
    return html, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-cache"}


@app.get("/static/<path:name>")
def static_files(name):
    return send_from_directory(STATIC, name)


@app.get("/vendor/web/<path:name>")
def vendor_web(name):
    """The page's libraries and fonts from a local copy (fetch_vendor.py --web), so the hub works offline; until
    that has run, a redirect to the same pinned file on the CDN."""
    from flask import redirect
    local = STATIC / "vendor" / "web" / name
    if local.is_file():
        resp = send_from_directory(local.parent, local.name)
        resp.headers["Cache-Control"] = "max-age=604800"   # pinned versions: safe to cache for a week
        return resp
    url = fetch_vendor.cdn_for(name)
    return redirect(url, 302) if url else abort(404)


INBOX = VAULT / "00 Inbox"


def inbox_files() -> list[str]:
    """Files waiting in the inbox: only what hasn't been processed yet (processed ones move to 00 Inbox/.processed/)."""
    return sorted(x.name for x in INBOX.iterdir() if not x.name.startswith(".") and x.is_file()) if INBOX.exists() else []


def file_away_inbox(job: dict):
    """After 'Process inbox', move the files that run was given out of the inbox (kept in .processed/<date>/, hidden in
    Obsidian), so the next upload counts only itself instead of piling on top of the old ones."""
    dest = INBOX / ".processed" / dt.date.today().isoformat()
    for name in job.get("inbox_files") or []:
        f = INBOX / name
        if f.is_file():
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / name
            if target.exists():
                target = dest / f"{f.stem} {uuid.uuid4().hex[:4]}{f.suffix}"
            f.replace(target)


def find_source(relpath: str) -> str | None:
    """The real path of a lecture file a link points at. Answers sometimes cite a file in the wrong folder
    (Sources/COMS10016_01.pdf for Sources/Imperative/COMS10016_01.pdf): find it by name in that module's Sources."""
    relpath = unquote(relpath).split("#")[0]
    p = (VAULT / relpath)
    if p.is_file():
        return rel(p)
    parts = Path(relpath).parts
    if len(parts) < 3 or parts[0] != "Modules":
        return None
    roots = ([VAULT / "Modules" / parts[1] / "Sources", VAULT / "Past Papers" / parts[1]]
             + [m / "Sources" for m in (VAULT / "Modules").iterdir() if m.name != parts[1]] + [VAULT / "Past Papers"])
    for root in roots:   # its own module first, then any module (a file cited under the wrong one)
        hits = [h for h in root.rglob(Path(relpath).name) if h.is_file() and ".bundles" not in h.parts] if root.exists() else []
        if hits:
            return rel(sorted(hits, key=lambda h: len(h.parts))[0])
    return None


FILE_LINK = re.compile(r"/file/(Modules/[^)\s\"'#>]+)")


def fix_file_links(text: str) -> str:
    """Point every /file/Modules/... link in an answer at the file that really exists (before it's saved)."""
    def sub(m):
        real = find_source(m.group(1))
        return "/file/" + quote(real, safe="/") if real and real != unquote(m.group(1)) else m.group(0)
    return FILE_LINK.sub(sub, text or "")


def flow_href(kind: str, path: str, page: int = 0, anchor: str = "") -> str:
    """The one way every link into the vault is made (§8c.4): notes, ideas and lecturers' pages open inside Flow."""
    from flow import reader
    if kind == "pdf":
        m = re.match(r"Modules/([^/]+)/", path)
        return f"#/flow?module={quote(m.group(1)) if m else ''}&view=source&file={quote(path)}&page={page or 1}"
    if kind in ("topic", "note", "lecture"):
        old = f"#/{'topic' if kind == 'topic' else 'note'}?path={quote(path)}" + (f"#{anchor}" if anchor else "")
        new = reader.resolve(VAULT, old)
        return new if not new.startswith("#/legacy/") else f"#/legacy/note?path={quote(path)}"
    if kind == "saved":
        return f"#/legacy/note?path={quote(path)}"
    if kind == "paper":
        return f"#/legacy/paper?path={quote(path)}"
    if kind == "problem":
        return f"#/legacy/problem?dir={quote(path)}"
    return f"#/legacy/note?path={quote(path)}"


PDF_LINK = re.compile(r"\]\(/file/(Modules/[^)\s\"'#>]+?\.pdf)(?:#page=(\d+))?\)")
OLD_LINK = re.compile(r"\]\(#/(topic|note)\?path=([^)\s]+)\)")


def fix_links(text: str) -> str:
    """Tutor output: real file paths first, then /file/…pdf#page=N, #/topic and #/note links become Flow links."""
    text = fix_file_links(text)
    try:
        text = PDF_LINK.sub(lambda m: f"]({flow_href('pdf', unquote(m.group(1)), int(m.group(2) or 1))})", text)
        text = OLD_LINK.sub(lambda m: "](" + flow_href(m.group(1), unquote(m.group(2)).split("#")[0], 0,
                                                       unquote(m.group(2)).split("#")[1] if "#" in unquote(m.group(2)) else "") + ")", text)
    except Exception as e:
        print("fix_links:", e)
    return text


@app.get("/api/resolve-file")
def api_resolve_file():
    return jsonify({"path": find_source(request.args.get("path", ""))})


@app.get("/file/<path:relpath>")
def raw_file(relpath):
    """Serve original course files (slides, PDFs, labs) so they open in the browser."""
    p = safe_path(relpath)
    if not p.is_file():
        real = find_source(relpath)
        if real:
            from flask import redirect
            return redirect("/file/" + quote(real, safe="/") + (("?" + request.query_string.decode()) if request.query_string else ""))
    if not p.is_file() or not ({"Sources", "working"} & set(p.parts) or rel(p).startswith(("Library/", "Past Papers/"))):
        abort(404)
    return send_from_directory(p.parent, p.name)


# ---------------------------------------------------------------- whiteboards (private working-out boards)
BOARDS = VAULT / "Whiteboards"
BOARD_MAX = 8 * 1024 * 1024  # bytes per board scene


def board_file(key: str) -> Path:
    """One board per context (paper question, problem, topic…), stored in the vault as an Excalidraw scene."""
    name = slug(re.sub(r"[/\\:]+", " - ", key.replace("Modules/", "").replace("Papers/", "")
                       .replace("/Concepts/", "/").replace(".md", "")), 110)
    return BOARDS / f"{name}.excalidraw"


@app.get("/api/board")
def api_board_get():
    f = board_file(request.args["key"])
    if not f.exists():
        return jsonify({"scene": None, "path": rel(f) if f.parent.exists() else None})
    try:
        return jsonify({"scene": json.loads(f.read_text(encoding="utf-8")), "path": rel(f)})
    except json.JSONDecodeError:
        return jsonify({"scene": None, "error": "Board file is damaged; a fresh board was started (the old file is kept)."})


@app.post("/api/board")
def api_board_save():
    if (request.content_length or 0) > BOARD_MAX:
        abort(413, "Board too large (8 MB limit). Remove big pasted images.")
    d = request.get_json()
    scene = d.get("scene") or {}
    if not isinstance(scene.get("elements"), list):
        abort(400, "not an Excalidraw scene")
    clean = {"type": "excalidraw", "version": 2, "source": "study-hub", "elements": scene["elements"],
             "appState": {"viewBackgroundColor": scene.get("appState", {}).get("viewBackgroundColor", "#ffffff")},
             "files": scene.get("files") or {}, "notes": str(scene.get("notes", ""))[:20000],
             "context": {"key": d["key"], "title": d.get("title", "")[:200]}}
    f = board_file(d["key"])
    f.parent.mkdir(exist_ok=True)
    if f.exists():  # keep the previous version so a bad save or an accidental clear can be undone
        (BOARDS / ".versions").mkdir(exist_ok=True)
        shutil.copy2(f, BOARDS / ".versions" / f.name)
    f.write_text(json.dumps(clean), encoding="utf-8")
    return jsonify({"ok": True, "path": rel(f)})


@app.post("/api/board/restore")
def api_board_restore():
    f = board_file(request.get_json()["key"])
    prev = BOARDS / ".versions" / f.name
    if not prev.exists():
        abort(404, "no earlier version")
    shutil.copy2(prev, f)
    return jsonify({"ok": True})


@app.post("/api/board/attach")
def api_board_attach():
    """Explicit, student-initiated: put a picture of the working into a paper answer so marking can see it."""
    import base64
    d = request.get_json()
    paper = safe_path(d["paper"])
    png = base64.b64decode(d["png"].split(",", 1)[-1])
    if len(png) > 6 * 1024 * 1024 or not png.startswith(b"\x89PNG"):
        abort(400, "expected a PNG under 6 MB")
    out = paper.parent / "working" / f"{paper.stem} {slug(d['qid'], 20)}.png"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(png)
    embed = f"![[{out.name}]]"
    t = paper.read_text(encoding="utf-8")
    t = re.sub(rf"(<!-- answer:{re.escape(d['qid'])} -->\n)(.*?)(<!-- /answer -->)",
               lambda m: m.group(0) if embed in m.group(2) else f"{m.group(1)}{m.group(2).rstrip()}\n{embed}\n{m.group(3)}", t, count=1, flags=re.S)
    write_same_eol(paper, t)
    return jsonify({"ok": True, "image": rel(out)})


def lecture_key(module: str, lecture: str) -> str | None:
    """Map a lecture note name to the prefix its source files share (L03 → lec-03-, W03 → 03-)."""
    m = re.match(r"L(\d\d)(?:-(\d))?\b", lecture)
    if m:
        return f"lec-{m.group(1)}-{m.group(2)}_" if m.group(2) else f"lec-{m.group(1)}-"
    m = re.match(r"W(\d\d)\b", lecture)
    if m:
        return f"{m.group(1)}-"
    m = re.match(r"C(\d+)\b", lecture)                     # C programming lecture N → COMS10016_NN
    if m:
        return f"COMS10016_{int(m.group(1)):02d}" if m.group(1) != "0" else "COMS10016_0."
    m = re.match(r"(\d\d)-", lecture)                      # Maths A "05-predicates …" → 05-…
    if m:
        return f"{m.group(1)}-"
    if lecture.startswith("Ch0"):
        return "chap-prelims"
    return "\0no-match"                                      # unknown lecture: show nothing rather than everything


@app.get("/api/sources")
def api_sources():
    module, lecture = request.args["module"], request.args.get("lecture", "")
    root = VAULT / "Modules" / module / "Sources"
    key = lecture_key(module, lecture) if lecture else None
    added = {a["file"].split("/")[-1]: a for a in material_feed(10_000)}
    out = []
    for p in sorted(root.rglob("*")) if root.exists() else []:
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".md", ".c", ".hs", ".txt", ".png", ".jpg"):
            continue
        if ".bundles" in p.parts:   # merged copies made only for NotebookLM's 100-source limit
            continue
        if key and not (p.name.startswith(key) or p.name.startswith("w" + key)          # Maths A worksheets: w05-…
                        or (key.startswith("lec-") and p.name.startswith(f"lab-{key[4:6]}_"))):
            continue
        out.append({"name": p.name, "folder": p.parent.relative_to(root).as_posix() if p.parent != root else "",
                    "path": rel(p), "size": p.stat().st_size, "new": p.name in added,
                    "added": added.get(p.name, {}).get("date", "")})
    return jsonify(out)


# ---------------------------------------------------------------- API: read
def material_feed(limit=12) -> list[dict]:
    f = STATE / "sync.json"
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("added", [])[-limit:][::-1]
    except Exception:
        return []


def upcoming_deadlines(mods: list[dict]) -> list[dict]:
    """Deadlines recorded in each module's _Overview.md frontmatter (never invented)."""
    out = []
    for m in mods:
        for d in m["deadlines"]:
            try:
                when = dt.date.fromisoformat(str(d.get("date"))[:10])
            except (ValueError, AttributeError):
                continue
            left = (when - dt.date.today()).days
            if left >= -1:
                out.append({"module": m["name"], "name": d.get("name"), "date": str(when),
                            "days": left, "weight": d.get("weight", "")})
    return sorted(out, key=lambda d: d["date"])


TERM_START = schedule.TERM_START   # teaching week 1 (Monday), from the unit schedules


def recent_lectures() -> set[str]:
    """Lectures from this teaching week or last, or released in the last 14 days (next term's never count)."""
    week = schedule.teaching_week()
    out = set()
    for m in modules():
        for l in lectures(m["name"]):
            if l["term"] == "TB2":
                continue
            rel_date = l["released"][:10]
            this_week = l["week"] is not None and week - 1 <= int(l["week"]) <= week
            if this_week or (rel_date and 0 <= (dt.date.today() - dt.date.fromisoformat(rel_date)).days <= 14):
                out.add(l["name"])
    return out


def lecture_date(l: dict) -> str:
    """When a lecture is (or was) given: its real date if the unit site has one, else the Monday of its week."""
    if l["released"]:
        return l["released"][:10]
    if l["week"] is not None and l["term"] != "TB2":
        return str(schedule.week_start(int(l["week"])))
    return ""


@app.get("/api/schedule")
def api_schedule():
    """Where each module should be up to (from the units' schedules), where the student is up to (lectures ticked
    as studied in their Obsidian notes), what to catch up on, and the term's weeks for the calendar."""
    wk = schedule.teaching_week()
    out = []
    fcs = {f["module"]: f for f in forecasts()}
    for m in modules():
        ls = lectures(m["name"])
        st = schedule.status(ls)
        items = [{k: l[k] for k in ("name", "path", "week", "term", "studied")} | {"date": lecture_date(l), "due": i <= st["upto"]}
                 for i, l in enumerate(ls)]
        mine = max((i for i, x in enumerate(items) if x["studied"]), default=-1)
        fc = fcs.get(m["name"], {})
        out.append({"module": m["name"], "lectures": items, "upto": st["upto"], "next": st["next"], "mine": mine,
                    "path": {"cleared": fc.get("cleared", 0), "total": fc.get("total", 0), "next": fc.get("next", ""),
                             "say": (fc.get("pace") or {}).get("say", "")},
                    "behind": [i for i, x in enumerate(items) if x["due"] and not x["studied"]],
                    # studied before the unit gave them (this term only)
                    "ahead": [i for i, x in enumerate(items) if x["studied"] and not x["due"] and x["term"] != "TB2"]})
    weeks = [{"week": w, "from": str(schedule.week_start(w)), "to": str(schedule.week_start(w) + dt.timedelta(days=4)),
              "reading": w == schedule.READING_WEEK} for w in range(1, schedule.TB1_WEEKS + 1)]
    return jsonify({"week": wk, "reading_week": wk == schedule.READING_WEEK, "today": str(dt.date.today()),
                    "weeks": weeks, "modules": out})


def cram_plan() -> dict:
    """The cram plan (tools/cram.py) from the vault as it is now: unstudied lectures, settings, and topics from
    already-studied lectures that the learner model says went badly (re-learn first). Also keeps
    Progress/Cram plan.md current (rewritten only when the plan itself changed)."""
    cfg = cram.load_settings(VAULT)
    mods = {m: lectures(m) for m, c in cfg["modules"].items() if c.get("enabled", True) and (VAULT / "Modules" / m).exists()}
    studied = {l["name"] for ls in mods.values() for l in ls if l["studied"]}
    fixes = []
    try:
        recent = str(dt.date.today() - dt.timedelta(days=4))
        for name, t in learner_model()["topics"].items():
            if t.get("module") in mods and t.get("lecture") in studied and t.get("now") is not None \
                    and t["now"] < 0.5 and str(t.get("last") or "") >= recent:
                fixes.append({"module": t["module"], "topic": name, "path": t.get("path", ""), "now": t["now"]})
        fixes.sort(key=lambda f: f["now"])
    except Exception as e:   # noqa: BLE001  (the plan must still load without the learner model)
        print("cram fixes:", e)
    p = cram.plan(mods, cfg, dt.date.today(), fixes=fixes, now=dt.datetime.now(), covered=cram.covered(VAULT))
    p["settings"] = {k: cfg[k] for k in ("hours", "days_off", "hours_by_date", "weights")} | {
        "modules": {m: {k: c.get(k) for k in ("exam", "real_exam", "learn_by", "enabled")} for m, c in cfg["modules"].items()}}
    p["mock_modules"] = list(MOCK_MODULES)
    p["banks"] = {m: len(question_bank.load(VAULT, m)) for m in mods}
    md, f = cram.note(p), VAULT / cram.NOTE
    old = f.read_text(encoding="utf-8") if f.exists() else ""
    if re.sub(r"^updated:.*$", "", old, flags=re.M) != re.sub(r"^updated:.*$", "", md, flags=re.M):
        f.write_text(md, encoding="utf-8")
    p["note"] = cram.NOTE
    return p


@app.get("/api/cram")
def api_cram():
    return jsonify(cram_plan())


@app.post("/api/topic/done")
def api_topic_done():
    """Tick (or untick) a topic Done: the cram plan counts it as finished, and Carry on moves past it."""
    b = request.get_json(force=True) or {}
    name = str(b.get("name", "")).strip()
    if not name or len(name) > 200:
        abort(400, "name required")
    return jsonify({"done": name in cram.mark_done(name, bool(b.get("done", True)), VAULT)})


@app.get("/api/topic/done")
def api_topic_done_get():
    name = request.args.get("name", "")
    return jsonify({"done": name in cram.covered(VAULT)})


@app.post("/api/topic/seen")
def api_topic_seen():
    """A topic page was opened: a record only (since 2026-12-06 it no longer counts as covered in the cram plan)."""
    name = str((request.get_json(force=True) or {}).get("name", "")).strip()
    if not name or len(name) > 200:
        abort(400, "name required")
    return jsonify(cram.mark_seen(name, VAULT))


@app.get("/api/cram/depth")
def api_cram_depth():
    """What the student needed explained on these topics (their own questions and the tutor's **Check later:** lines in
    Saved/Explanations), so the lecture's 3-question quick check tests that depth instead of follow-ups in the chat."""
    out = []
    for name in [t for t in request.args.get("topics", "").split("|") if t.strip()][:30]:
        name = Path(name.strip()).stem
        items = explanations(f"Modules/x/Concepts/{name}.md")
        if not items:
            cov = note_items.coverage(name, VAULT)
            if cov["items"]:
                out.append({"topic": name, "explanations": 0, "asked": [], "check_later": [], "explained": [],
                            "not_explained": cov["not_explained"]})
            continue
        asked = [x["question"] for x in items
                 if x["question"] and not re.match(r"explain .{0,120}(step by step|again from a different angle)", x["question"], re.I)]
        later = [m.strip() for x in items for m in re.findall(r"\*\*Check later:\*\*\s*(.+)", x["answer"])]
        cov = note_items.coverage(name, VAULT)
        out.append({"topic": name, "explanations": len(items), "asked": asked[:5], "check_later": later[:6],
                    "explained": cov["explained"], "not_explained": cov["not_explained"]})
    return jsonify({"topics": out})


@app.post("/api/cram/settings")
def api_cram_settings():
    """Hours per day, days off, hours for one date, or a module's dates; saved in Progress/cram.json."""
    b = request.get_json(force=True) or {}
    ch = {}
    if "hours" in b:
        ch["hours"] = max(1.0, min(14.0, float(b["hours"])))
    if "days_off" in b:
        ch["days_off"] = [str(dt.date.fromisoformat(str(x)[:10])) for x in b["days_off"]]
    if "hours_by_date" in b:
        ch["hours_by_date"] = {str(dt.date.fromisoformat(k)): max(0.0, min(14.0, float(v))) for k, v in b["hours_by_date"].items()}
    if "modules" in b:
        ch["modules"] = {str(m): {k: (str(dt.date.fromisoformat(str(v)[:10])) if v and k != "enabled" else v)
                                  for k, v in mv.items() if k in ("exam", "real_exam", "learn_by", "enabled")}
                         for m, mv in b["modules"].items()}
    cram.save_settings(ch, VAULT)
    record("plan", "Changed the cram plan settings: " + ", ".join(ch), cram.NOTE, key=f"cram-settings-{dt.date.today()}")
    return jsonify(cram_plan())


@app.post("/api/lecture/studied")
def api_lecture_studied():
    """Tick a lecture as studied (or untick it): saved as `studied: <date>` in the lecture's Obsidian note."""
    b = request.get_json()
    p = safe_path(str(b["path"]))
    if not (p.parent.name == "Lectures" and p.suffix == ".md" and p.exists()):
        abort(400)
    try:
        when = schedule.set_studied(VAULT, p, bool(b.get("done", True)))
    except ValueError as e:
        abort(400, str(e))
    if when:
        record("lecture", f"Studied {p.stem} ({p.parent.parent.name})", rel(p), MODULE_SKILLS.get(p.parent.parent.name, ()))
    return jsonify({"ok": True, "studied": when})


# ---------------------------------------------------------------- the week, day by day, with what each lecture taught
# first match wins: a lab's _s is its solution, not slides
FILE_KINDS = [(r"^lab-\d\d_s$|_solutions$|^answer", "solutions"), (r"^lab|lab$", "lab"), (r"_questions$|^sheet|^w\d\d-", "worksheet"),
              (r"_s$|slides", "slides"), (r"_n$|notes", "notes"), (r"^chap", "chapter")]


def file_kind(p: Path) -> str:
    if p.suffix.lower() in (".hs", ".c", ".h", ".v", ".sh", ".sql"):
        return "code"
    stem = p.stem.lower()
    return next((k for rx, k in FILE_KINDS if re.search(rx, stem)), "notes" if p.suffix.lower() == ".pdf" else "file")


def lecture_files(module: str, lec: dict) -> list[dict]:
    """The lecturers' files a lecture note was made from (its `source:` names them in words), as slides, notes,
    worksheets, labs, code: what was taught that day, to open from the timetable."""
    post = load(VAULT / lec["path"])
    src = str(post.get("source") or "")
    import lecture_sources
    out = lecture_sources.files(VAULT, module, src)   # shared with Flow's coverage map
    seen = {f["name"] for f in out}
    for w in worksheets_for(module, lec["name"]):   # the lecture's worksheet / lab / problem sheet (+ solutions)
        for path, kind in ((w["path"], "worksheet"), (w.get("solutions"), "solutions")):
            if path and Path(path).name not in seen:
                seen.add(Path(path).name)
                out.append({"name": Path(path).name, "path": path, "kind": kind})
    order = ["slides", "notes", "chapter", "worksheet", "lab", "solutions", "code", "file"]
    return sorted(out, key=lambda x: (order.index(x["kind"]), x["name"]))


MODULE_WORDS = {"Mathematics A": ("maths", "math"), "Software Tools": ("software tools",),
                "Computer Architecture": ("comp arch", "computer architecture", "architecture"),
                "Imperative and Functional Programming": ("ifp", "imperative", "functional", "haskell")}


for _name, _m in unit_registry.load(VAULT).items():   # units added with tools/new_module.py name themselves in chat too
    MODULE_WORDS.setdefault(_name, tuple(_m.get("aliases") or ()) + (_name.lower(),))


def module_of(text: str) -> str:
    t = text.lower()
    return next((m for m, words in MODULE_WORDS.items() if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words)), "")


@app.get("/api/week")
def api_week():
    """One teaching week, day by day: classes (timetable), and each lecture given that day with its slides, notes
    and worksheets; lectures whose day the unit doesn't publish are listed for the week. Also kept in Obsidian as
    Timetable/Week NN.md, for reference later."""
    wk = int(request.args.get("week") or schedule.teaching_week())
    wk = min(max(wk, 1), schedule.TB1_WEEKS)
    start = schedule.week_start(wk)
    tt = timetable.week(VAULT)
    days = [{"date": str(start + dt.timedelta(days=i)), "dow": timetable.DAYS[i], "lectures": [],
             "blocks": [b | {"module": module_of(b["what"])} for b in tt["blocks"] if b["day"] == timetable.DAYS[i]]} for i in range(7)]
    undated = []
    for m in modules():
        for l in lectures(m["name"]):
            if l["term"] == "TB2" or l["week"] is None or int(l["week"]) != wk:
                continue
            day, exact = schedule.lecture_day(m["name"], l)
            item = {"module": m["name"], "name": l["name"], "path": l["path"], "title": l["title"], "studied": l["studied"],
                    "files": lecture_files(m["name"], l)}
            if exact and day:
                d = next((x for x in days if x["date"] == day), None)
                (d["lectures"] if d else undated).append(item)
            else:
                undated.append(item)
    out = {"week": wk, "now": schedule.teaching_week(), "from": str(start), "to": str(start + dt.timedelta(days=4)),
           "reading": wk == schedule.READING_WEEK, "days": days, "undated": undated, "max": schedule.TB1_WEEKS}
    try:
        week_note(out)
    except OSError:
        pass
    return jsonify(out)


def week_note(w: dict) -> None:
    """Timetable/Week NN.md: the week as an Obsidian note (classes, and each day's lecture material, linked)."""
    lines = ["---", "tags: [timetable]", f"week: {w['week']}", f"from: {w['from']}", "---",
             f"# Week {w['week']} · {dt.date.fromisoformat(w['from']):%d %b} – {dt.date.fromisoformat(w['to']):%d %b %Y}", ""]
    if w["reading"]:
        lines += ["> [!note] Reading week: no lectures, labs or problem classes.", ""]
    link = lambda p: f"[[{p}|{Path(p).name}]]"  # noqa: E731
    for d in w["days"]:
        if not (d["lectures"] or (d["blocks"] and not w["reading"])) or d["dow"] in ("Sat", "Sun") and not d["lectures"]:
            continue
        lines.append(f"## {d['dow']} {dt.date.fromisoformat(d['date']):%d %b}")
        if not w["reading"]:
            lines += [f"- {b['time']} {b['what']}" + (f" ({b['where']})" if b.get("where") else "") for b in d["blocks"]]
        for l in d["lectures"]:
            lines.append(f"- **[[{Path(l['path']).with_suffix('').as_posix()}|{l['name']}]]** ({l['module']})")
            lines += [f"    - {f['kind']}: {link(f['path'])}" for f in l["files"]]
        lines.append("")
    if w["undated"]:
        lines += ["## This week (day not on the unit site)"]
        for l in w["undated"]:
            lines.append(f"- **[[{Path(l['path']).with_suffix('').as_posix()}|{l['name']}]]** ({l['module']})")
            lines += [f"    - {f['kind']}: {link(f['path'])}" for f in l["files"]]
    n = VAULT / "Timetable" / f"Week {w['week']:02d}.md"
    text = "\n".join(lines) + "\n"
    if not n.exists() or n.read_text(encoding="utf-8") != text:
        n.parent.mkdir(exist_ok=True)
        n.write_text(text, encoding="utf-8")


@app.route("/api/timetable", methods=["GET", "POST"])
def api_timetable():
    """The student's week (Progress/Timetable.md): uni classes the units publish + their own study blocks."""
    if request.method == "GET":
        return jsonify(timetable.week(VAULT))
    b = request.get_json()
    try:
        if b.get("remove"):
            w = timetable.remove(VAULT, str(b["day"]), str(b["time"]))
            record("timetable", f"Timetable: removed {b['day']} {b['time']}", timetable.NOTE.as_posix())
        else:
            w = timetable.add(VAULT, str(b["day"]), str(b["time"]), str(b["what"]), bool(b.get("uni")), str(b.get("where", "")))
            record("timetable", f"Timetable: {b['day']} {b['time']} {b['what']}", timetable.NOTE.as_posix())
    except (KeyError, ValueError) as e:
        abort(400, str(e))
    return jsonify(w)


# which skills a module's lectures build (for the journal and portfolio)
MODULE_SKILLS = {"Computer Architecture": ("hardware",), "Imperative and Functional Programming": ("c-memory", "functional"),
                 "Mathematics A": ("proof",), "Software Tools": ("shell", "git")}
MODULE_SKILLS.update({n: tuple(m.get("skills") or ()) for n, m in unit_registry.load(VAULT).items() if n not in MODULE_SKILLS})


@app.get("/api/skills")
def api_skills():
    return jsonify({"skills": skill_map.summary(VAULT), "levels": skill_map.LEVELS, "level_help": skill_map.LEVEL_HELP})



def task_steps(text: str) -> list[int]:
    """[done, total] of the task's deep-dive steps (its note's ## Steps), or [] if it has none."""
    p = roadmap_note(text)
    if not p.exists():
        return []
    st = [x for x in roadmap.tasks(p.read_text(encoding="utf-8")) if x["h2"] == "Steps"]
    return [sum(x["done"] for x in st), len(st)] if st else []


def has_guide(text: str) -> bool:
    p = roadmap_note(text)
    return p.exists() and "\n## Guide" in p.read_text(encoding="utf-8")


@app.get("/api/roadmap")
def api_roadmap():
    """The master's roadmap note, its tasks in order, progress per section and which term is now."""
    p = VAULT / roadmap.NOTE
    if not p.exists():
        return jsonify({"exists": False, "path": roadmap.NOTE})
    post = load(p)
    ts = roadmap.tasks(p.read_text(encoding="utf-8"))
    terms, now = roadmap.terms(post.get("terms"), ts)
    books = library.load(VAULT)   # books attached to tasks, with how far through each one they are
    return jsonify({"exists": True, "path": roadmap.NOTE, "title": str(post.get("title") or p.stem),
                    "goal": str(post.get("goal") or ""), "content": post.content,
                    "tasks": [{k: t[k] for k in ("i", "text", "done", "h2", "h3")} | {"guide": has_guide(t["text"]), "note": f"Roadmap notes/{roadmap_note(t['text']).name}", "steps": task_steps(t["text"]),
                               "books": [{k: b.get(k) for k in ("file", "title", "page", "pages")} for b in books if t["text"] in b["tasks"]]} for t in ts],
                    "sections": roadmap.sections(ts), "terms": terms, "now": now})


@app.post("/api/roadmap/toggle")
def api_roadmap_toggle():
    b = request.get_json(force=True)
    try:
        roadmap.toggle(VAULT / roadmap.NOTE, int(b["index"]), str(b["text"]), bool(b["done"]))
    except roadmap.Conflict as e:
        abort(409, str(e))
    except FileNotFoundError:
        abort(404)
    record("roadmap", f"{'Done' if b['done'] else 'Reopened'}: {re.sub(r'[*_]', '', str(b['text']))[:140]}", roadmap.NOTE)
    return jsonify({"ok": True})


def teachback_note(topic: str) -> Path:
    """Teach-backs/<Topic>.md: every time the student taught this topic out loud (transcript, recording, feedback),
    linked to the topic's concept note so Obsidian shows it from there."""
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', "", topic).strip()[:100] or "Topic"
    n = VAULT / "Teach-backs" / f"{name}.md"
    if not n.exists():
        n.parent.mkdir(exist_ok=True)
        n.write_text(f"---\ntags: [teach-back]\ntopic: \"[[{name}]]\"\n---\n# Teaching {name}\n\n"
                     f"_Each session: what you said (with the recording), then the feedback. Topic note: [[{name}]]._\n", encoding="utf-8")
    return n


def roadmap_note(text: str, create: bool = False) -> Path:
    """The Obsidian note for one roadmap task (deep-dive guide, steps, reading notes), created on request."""
    title = re.sub(r"[*_`]", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text.strip()))
    name = slug(re.split(r"[:(·]| - ", title)[0].strip() or title, 70)
    p = VAULT / "Roadmap notes" / f"{name}.md"
    if create and not p.exists():
        p.parent.mkdir(exist_ok=True)
        p.write_text(f"---\ntags: [roadmap-note]\ntask: \"{title.replace(chr(34), chr(39))}\"\nroadmap: \"[[Roadmap]]\"\n"
                     f"created: {dt.date.today()}\n---\n# {name}\n\nFrom the [[Roadmap]]: {title}\n\n## Notes\n\n## Takeaways\n",
                     encoding="utf-8")
    return p


@app.post("/api/roadmap/note")
def api_roadmap_note():
    """An Obsidian note for one roadmap task (reading notes, paper summaries, plans), created on first use."""
    return jsonify({"path": rel(roadmap_note(str(request.get_json()["text"]), create=True))})


GUIDE_PROMPT = """Write the deep dive for one task on the student's AI/ML master's roadmap ({roadmap}), into the Obsidian note {note}.
The task, under "{where}": {task}
Read the roadmap note first (the goal, the term this sits in, what comes before and after it), then the task note, then run `python tools/vault_index.py "<terms>"` once for what the student already has in the vault (modules, concept notes and mastery, Projects/, other roadmap notes), so the guide starts from where they are now.{ask}
Edit the note: keep its frontmatter (add `guide: {today}`), its title line and everything under `## Notes` and `## Takeaways` exactly as they are, and put these sections ABOVE `## Notes` (replace them if they already exist):
## Guide
In plain words: what this is, and why it matters for the master's application (which programmes care, and why). What "done well" looks like, concretely. Prerequisites, linked to their own vault notes as [[Note]] where those exist. An honest time estimate (hours per week alongside the degree). How it connects to their Bristol modules. The traps people fall into.
## Steps
5-10 checkbox items `- [ ] ...` in order, each small enough for one or two sessions and ending with a "done when ..." test they can check themselves. For build tasks the core code is theirs to write: steps say what to build and how to test it, never the code.
## Resources
The best 3-6 resources (courses, book chapters, lectures, papers, docs): what to use each for and roughly how long. Confirm every link with WebSearch/WebFetch before including it, and leave out any you couldn't confirm. Prefer free, official sources.
## Check yourself
3-5 questions that show they've really understood it (no answers).
Tight and skimmable, no filler. Degree marks come first: say how to fit this around coursework and exams. Don't create other files. Reply with two lines: what you wrote, and the first step to take."""


def guide_job(ctx: str) -> str | None:
    return next((j["id"] for j in JOBS.values() if j.get("context") == ctx and j["status"] == "running"), None)


@app.get("/api/roadmap/task")
def api_roadmap_task():
    """One roadmap task in depth: its note (guide, steps, resources), the steps' progress, and a guide job if one is running."""
    ts = roadmap.tasks((VAULT / roadmap.NOTE).read_text(encoding="utf-8"))
    i = int(request.args.get("i", -1))
    if not 0 <= i < len(ts):
        abort(404)
    t = {k: ts[i][k] for k in ("i", "text", "done", "h2", "h3")}
    same = [x for x in ts if (x["h2"], x["h3"]) == (t["h2"], t["h3"])]
    k = [x["i"] for x in same].index(i)
    p = roadmap_note(t["text"])
    raw = p.read_text(encoding="utf-8") if p.exists() else ""
    steps = [{f: x[f] for f in ("i", "text", "done")} for x in roadmap.tasks(raw) if x["h2"] == "Steps"]
    note = f"Roadmap notes/{p.name}"
    return jsonify({"task": t, "note": note, "exists": p.exists(), "content": load(p).content if raw else "",
                    "has_guide": "\n## Guide" in raw, "steps": steps, "job": guide_job(f"rmguide:{note}"),
                    "prev": same[k - 1]["i"] if k else None, "next": same[k + 1]["i"] if k + 1 < len(same) else None,
                    "pos": [k + 1, len(same)]})


@app.post("/api/roadmap/deepen")
def api_roadmap_deepen():
    """Claude writes the task's deep-dive guide into its Obsidian note (or rewrites it the way the student asks)."""
    b = request.get_json()
    ts = roadmap.tasks((VAULT / roadmap.NOTE).read_text(encoding="utf-8"))
    t = next((x for x in ts if x["i"] == int(b["i"]) and x["text"] == str(b["text"]).strip()), None)
    if not t:
        abort(409, "The roadmap changed since this page loaded.")
    p = roadmap_note(t["text"], create=True)
    ctx = f"rmguide:{rel(p)}"
    if jid := guide_job(ctx):
        return jsonify({"job": jid})
    ask = str(b.get("ask") or "").strip()[:1000]
    prompt = GUIDE_PROMPT.format(roadmap=roadmap.NOTE, note=rel(p), where=t["h2"] + (" / " + t["h3"] if t["h3"] else ""),
                                 task=t["text"], today=dt.date.today(),
                                 ask=f"\nThe guide exists already; the student wants it changed: {ask}" if ask else "")
    return jsonify({"job": start_job(f"Deep dive: {p.stem}", prompt, kind="roadmap_guide", context=ctx,
                                     extra={"tools": ["WebSearch", "WebFetch"]})})


@app.post("/api/roadmap/step")
def api_roadmap_step():
    """Tick a step in a task note's ## Steps (saved in Obsidian)."""
    b = request.get_json(force=True)
    p = safe_path(str(b["path"]))
    if not rel(p).startswith("Roadmap notes/"):
        abort(400)
    try:
        roadmap.toggle(p, int(b["index"]), str(b["text"]), bool(b["done"]))
    except roadmap.Conflict as e:
        abort(409, str(e))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- Projects (the student's own builds; tools/projects.py)
TOOLS = Path(__file__).resolve().parents[1]   # sandbox script + project libraries (not per-vault)


# ---------------------------------------------------------------- Library (the student's own books; tools/library.py)
def index_library():
    """Index new library files in the background (page search for Find and the mentor). A scanned book (most pages
    without text) gets a text layer by OCR first, then is indexed again, so it can be searched and explained too."""
    def run():
        build = lambda: subprocess.run([sys.executable, str(TOOLS / "course_index.py"), "--build"], cwd=VAULT,  # noqa: E731
                                       capture_output=True, timeout=3600)
        build()
        try:
            import sqlite3
            c = sqlite3.connect(VAULT / ".hub" / "course_index.sqlite")
            counts = dict(c.execute("SELECT path, pages FROM files WHERE module='Library'").fetchall())
            c.close()
            scanned = [b["file"] for b in library.load(VAULT) if library.needs_ocr(VAULT, b["file"], counts.get(b["path"], 0))]
            if scanned and any(library.ocr(VAULT, f) for f in scanned):
                build()
        except Exception as e:  # noqa: BLE001  (OCR is a bonus: never break indexing)
            print("ocr:", e)
    threading.Thread(target=run, daemon=True).start()


@app.get("/api/library")
def api_library():
    return jsonify(library.load(VAULT))


@app.post("/api/library/upload")
def api_library_upload():
    f = request.files.get("file") or abort(400)
    try:
        item = library.add(VAULT, f.filename or "book.pdf", f.read(), request.form.get("title", ""), request.form.get("task", ""))
    except ValueError as e:
        abort(400, str(e))
    index_library()
    library.ensure_note(VAULT, item["file"])
    if item["file"].lower().endswith(".pdf"):
        library.sync_recommended(VAULT, item["file"])
    record("book", f"Added {item['title']} to the Library", rel(library.note_path(VAULT, item["file"])))
    if request.form.get("place", "1") == "1":   # Claude puts it on the roadmap, in a sensible place, with chapters to read
        item["job"] = start_job(f"Place on the roadmap: {item['title'][:50]}", PLACE_BOOK.format(file=item["file"], title=item["title"]),
                                kind="library", context="library")
    return jsonify(item)


PLACE_BOOK = """The student just added a book to their Library: "{title}" (file `Library/{file}`). Fit it into their master's roadmap so it's used at the right time.
1. Read `Progress/Roadmap.md` (terms, term-by-term tasks, project ladder, reading lists) and `python tools/library.py note "{file}"`.
2. See what the book covers: `uv run --with pypdf python tools/library.py outline "{file}"` prints its chapters with page numbers and the first pages' text. If its title is just a file name (e.g. "book1", "ila"), give it the real title and authors: `python tools/library.py retitle "{file}" "<Title> (<Authors>)"`.
3. Decide where it fits, in a sensible order: which term(s) and tasks it supports, and what it builds on / leads to. If it isn't in the roadmap's reading list yet, add ONE task for it with `python tools/roadmap.py add "<task text>" --section "<## section>" [--sub "<### subsection>"] [--after "<existing task text>"]` (place it after what it depends on; say which term in brackets like the other tasks, e.g. "(Y1 spring)"). Don't duplicate a task that already names the book.
4. Attach it to each roadmap task it serves: `python tools/library.py attach "{file}" "<exact task text>"`.
5. Recommend the chapters that matter for those tasks (and their degree where relevant): `python tools/library.py recommend "{file}" --chapter <n> --title "<chapter title>" --why "<one line: why, for what>" --task "<task text>"`. Be selective: the chapters that pay off, not the whole book.
6. Finish with a short reply: where it went on the roadmap and why, and the chapters to start with (and which to skip for now).
Don't edit Roadmap.md by hand: use the commands above (they keep the student's ticks and notes intact)."""


PLACE_ALL = """The student's Library has books that aren't on their master's roadmap yet. Fit them ALL in, in a sensible order, in this one session.
1. Read `Progress/Roadmap.md` (terms, term-by-term tasks, project ladder, reading lists; note what's already there) and list the books: `python tools/library.py unplaced`.
2. For each book, see what it is: `uv run --with pypdf python tools/library.py outline "<file>" --pages 2` (chapters with pages + the title page). Give books named after files their real title and authors: `python tools/library.py retitle "<file>" "<Title> (<Authors>)"`. If two files are the same book (e.g. "progit" and "progit (1)"), use one and say so in your reply (don't delete anything).
3. Decide each book's place: which term(s) and tasks it supports (degree first: e.g. Learn You a Haskell supports IFP now; maths books support the maths tasks), what it builds on and leads to. Order the reading list as a path (foundations before the books that need them), and don't overload a term: some books are references to dip into, say so.
4. Add a task for each book that isn't named by a task yet: `python tools/roadmap.py add "<task text, naming the book, with the term in brackets like (Y1 spring)>" --section "<## section>" [--sub "<### subsection>"] [--after "<task it follows>"]`; move existing ones if the order is wrong: `python tools/roadmap.py move "<task>" --after "<task>"`.
5. Attach each book to every task it serves: `python tools/library.py attach "<file>" "<exact task text>"`.
6. Recommend the chapters that matter (be selective): `python tools/library.py recommend "<file>" --chapter <n> --title "<chapter title>" --why "<one line>" --task "<task text>"`.
7. Reply with a short table: book → where it went (term, task) → chapters to start with; then anything to skip or that is a duplicate.
Never edit Roadmap.md or library.json by hand: the commands keep the student's ticks and notes intact."""


@app.post("/api/library/place-all")
def api_library_place_all():
    """One Claude job that fits every book not yet on the roadmap into it (titles, order, chapters)."""
    todo = [b for b in library.load(VAULT) if not b["tasks"]]
    if not todo:
        return jsonify({"job": None, "count": 0})
    return jsonify({"job": start_job(f"Place {len(todo)} books on the roadmap", PLACE_ALL, kind="library", context="library"),
                    "count": len(todo)})


_last_portfolio = [0.0]


def record(kind: str, text: str, link: str = "", skills=(), key: str = ""):
    """One line in today's journal note (Journal/), and the portfolio rebuilt at most once a minute."""
    try:
        journal.log(VAULT, kind, text, link, skills, key)
        if time.time() - _last_portfolio[0] > 60:
            _last_portfolio[0] = time.time()
            journal.write_portfolio(VAULT)
    except Exception as e:  # noqa: BLE001  (the record must never break what the student was doing)
        print("journal:", e)


@app.get("/api/library/note")
def api_library_note():
    """A book's Obsidian note: recommended chapters (roadmap + mentor), flags, annotations and reading log."""
    try:
        f = request.args["file"]
        if library.is_course(f):   # a lecture file: its notes, plus the page you stopped on
            return jsonify({**library.read_note(VAULT, f), "page": library.book(VAULT, f).get("page")})
        return jsonify(library.sync_recommended(VAULT, f) if f.lower().endswith(".pdf") else library.read_note(VAULT, f))
    except KeyError:
        abort(404)


@app.post("/api/library/annotate")
def api_library_annotate():
    b = request.get_json()
    try:
        if b.get("remove"):
            return jsonify(library.unannotate(VAULT, str(b["file"]), int(b["page"]), str(b["at"])))
        n = library.annotate(VAULT, str(b["file"]), int(b["page"]), str(b.get("text", "")))
    except (KeyError, ValueError) as e:
        abort(400, str(e))
    t = library.book(VAULT, b["file"])["title"]
    record("annotation", f"Note on {t} p. {b['page']}: {' '.join(str(b['text']).split())[:120]}", n["note"])
    return jsonify(n)


@app.post("/api/library/flag")
def api_library_flag():
    b = request.get_json()
    try:
        n = library.flag(VAULT, str(b["file"]), int(b["page"]), str(b.get("chapter", "")), str(b.get("why", "")), bool(b.get("on", True)))
    except KeyError:
        abort(404)
    if b.get("on", True):
        record("annotation", f"Flagged {b.get('chapter') or 'p. ' + str(b['page'])} in {library.book(VAULT, b['file'])['title']}", n["note"])
    return jsonify(n)


@app.route("/api/library/ink", methods=["GET", "POST"])
def api_library_ink():
    """Drawing on a book's pages: strokes per page, plus a picture of the drawn page in the book's Obsidian note."""
    if request.method == "GET":
        try:
            library.book(VAULT, request.args["file"])
        except KeyError:
            abort(404)
        return jsonify(library.load_ink(VAULT, request.args["file"]))
    b = request.get_json()
    png = None
    if str(b.get("png", "")).startswith("data:image/png;base64,"):
        import base64
        png = base64.b64decode(b["png"].split(",", 1)[1])[:8_000_000]
    try:
        r = library.save_ink(VAULT, str(b["file"]), int(b["page"]), list(b.get("strokes") or []), png)
    except KeyError:
        abort(404)
    if b.get("strokes"):
        t = library.book(VAULT, b["file"])["title"]
        record("annotation", f"Drew on {t} p. {b['page']}", r["note"], key=f"ink-{re.sub(r'[^a-z0-9]+', '-', b['file'].lower())}-{b['page']}")
    return jsonify(r)


@app.post("/api/library/attach")
def api_library_attach():
    b = request.get_json()
    try:
        library.attach(VAULT, str(b["file"]), str(b["task"]), bool(b.get("on", True)))
    except FileNotFoundError:
        abort(404)
    return jsonify({"ok": True})


@app.post("/api/library/position")
def api_library_position():
    """The reader's page in a book, so it reopens there (and Progress/Reading.md shows how far through it you are)."""
    b = request.get_json()
    try:
        r = library.set_position(VAULT, str(b["file"]), int(b["page"]), int(b["pages"]))
    except KeyError:
        abort(404)
    # one journal line per book per day, growing as they read ("pages 10-58 of 400")
    record("reading", f"Read {r['title']}: {r['today'].split(': ', 1)[1]}", rel(library.note_path(VAULT, r["file"])),
           key=f"read-{re.sub(r'[^a-z0-9]+', '-', r['file'].lower())}")
    return jsonify(r)


@app.get("/api/library/search")
def api_library_search():
    q = request.args.get("q", "")
    return jsonify([{"path": h["path"], "page": h["page"], "text": " ".join(h["text"].split())[:300]}
                    for h in library.search(q, k=12)] if q.strip() else [])


def project_dir(d: str) -> Path:
    """A project (Projects/<slug>) or a practice-problem workspace (Coding/<site>/<slug>): same editor, runs and git."""
    p = safe_path(d)
    if not (p.parent == VAULT / projects.ROOT or p.parent.parent == VAULT / "Coding") or not (p / "README.md").exists():
        abort(404, "not a project")
    return p


@app.get("/api/projects")
def api_projects():
    return jsonify(projects.projects(VAULT))


@app.post("/api/project/new")
def api_project_new():
    b = request.get_json()
    title = re.sub(r"[*_`]", "", str(b.get("title") or "")).strip()
    if not title:
        abort(400, "give the project a title")
    d = projects.create(VAULT, title[:80], str(b.get("from_task") or ""), str(b.get("language") or "python"))
    return jsonify({"dir": rel(d)})


@app.get("/api/project")
def api_project():
    d = project_dir(request.args["dir"])
    readme = (d / "README.md").read_text(encoding="utf-8")
    post = load(d / "README.md")
    ms = [t for t in roadmap.tasks(readme) if t["h2"] == "Milestones"]
    runs = (d / ".runs.log").read_text(encoding="utf-8").splitlines()[-5:] if (d / ".runs.log").exists() else []
    outs = [f.relative_to(d).as_posix() for f in sorted((d / "outputs").glob("*")) if f.is_file()] if (d / "outputs").exists() else []
    return jsonify({"dir": rel(d), "title": post.get("title") or d.name, "meta": json.loads(json.dumps(post.metadata, default=str)),
                    "milestones": ms, "files": projects.files(d), "runs": runs, "outputs": outs,
                    "kind": ("practice" if d.parent.name in coding.SITE else "folder") if rel(d).startswith("Coding/") else "project",
                    "folder": coding.folder_meta(VAULT, d.parent.name) | {"slug": d.parent.name} if rel(d).startswith("Coding/") and d.parent.name not in coding.SITE else None,
                    "abs": d.as_posix()})


@app.get("/api/coding/folders")
def api_coding_folders():
    return jsonify(coding.folders(VAULT))


@app.get("/api/coding/book-projects")
def api_coding_book_projects():
    """Projects made from a book (any folder), newest first, for the reader's Code tab."""
    f = request.args.get("file", "")
    out = []
    for rd in (VAULT / "Coding").glob("*/*/README.md"):
        meta = load(rd).metadata
        if str(meta.get("from_book") or "") == f:
            out.append({"dir": rel(rd.parent), "title": str(meta.get("title") or rd.parent.name), "folder": rd.parent.parent.name,
                        "page": meta.get("book_page"), "language": str(meta.get("language") or ""), "updated": rd.stat().st_mtime})
    return jsonify(sorted(out, key=lambda x: -x["updated"]))


@app.post("/api/coding/folder")
def api_coding_folder():
    """A folder the student names: Coding/<name>/, its own GitHub repository of that name."""
    b = request.get_json()
    try:
        f = coding.make_folder(VAULT, str(b.get("name", "")), str(b.get("description", "")))
    except ValueError as e:
        abort(400, str(e))
    record("project", f"New code folder: {f['title']} (repository {f['slug']})", "")
    return jsonify(f)


@app.post("/api/coding/folder/project")
def api_coding_folder_project():
    """A project in a folder; from the book reader ("Code this") the folder is the book's own, made if needed."""
    b = request.get_json()
    folder, book, page = str(b.get("folder", "")), str(b.get("book", "")), int(b.get("page") or 0)
    try:
        if book and not folder:
            t = library.book(VAULT, book)["title"]
            folder = coding.make_folder(VAULT, t, f"Code written while reading {t}", book)["slug"]
        d = coding.folder_project(VAULT, folder, str(b.get("name", "")), str(b.get("language") or "python"), book, page)
    except (ValueError, KeyError) as e:
        abort(400, str(e))
    practice_log.event(VAULT, d, f"started ({'from ' + book + ' p. ' + str(page) if book else 'new project'})")
    record("project", f"Started {d.name} in {coding.SITE_LABEL(folder)}" + (f" (from {book}, p. {page})" if book else ""), rel(d / "notes.md"))
    return jsonify({"dir": rel(d)})


@app.route("/api/project/file", methods=["GET", "POST"])
def api_project_file():
    if request.method == "GET":
        d = project_dir(request.args["dir"])
        try:
            f = projects.safe_file(d, request.args["path"])
        except ValueError as e:
            abort(400, str(e))
        return jsonify({"path": request.args["path"], "content": f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""})
    b = request.get_json()
    d = project_dir(b["dir"])
    try:
        f = projects.safe_file(d, b["path"])
    except ValueError as e:
        abort(400, str(e))
    if len(b.get("content", "")) > projects.MAX_FILE:
        abort(413, "file too large")
    f.parent.mkdir(parents=True, exist_ok=True)
    write_same_eol(f, b.get("content", ""), eol="\n")
    return jsonify({"ok": True})


@app.get("/api/project/raw")
def api_project_raw():
    """A file the project's runs produced (plots in outputs/), shown on the project page."""
    d = project_dir(request.args["dir"])
    try:
        f = projects.safe_file(d, request.args["path"])
    except ValueError as e:
        abort(400, str(e))
    if not f.is_file() or "outputs" not in f.relative_to(d.resolve()).parts:
        abort(404)
    return send_from_directory(f.parent, f.name)


@app.post("/api/project/milestone")
def api_project_milestone():
    b = request.get_json()
    d = project_dir(b["dir"])
    try:
        roadmap.toggle(d / "README.md", int(b["index"]), str(b["text"]), bool(b["done"]))
    except roadmap.Conflict as e:
        abort(409, str(e))
    if b["done"]:
        record("project", f"Milestone done in {load(d / 'README.md').get('title') or d.name}: {str(b['text'])[:120]}", rel(d / "README.md"))
    return jsonify({"ok": True})


@app.post("/api/project/run")
def api_project_run():
    """Run the project in the sandbox (offline, Windows drives hidden), with NumPy/Matplotlib/pytest and 5 minutes.
    Files the program writes to outputs/ are copied back into the project."""
    b = request.get_json()
    d = project_dir(b["dir"])
    cmd = (b.get("cmd") or load(d / "README.md").get("run_cmd") or "python3 main.py").strip()
    t0 = time.time()
    try:
        r = subprocess.run(["wsl", "-e", "env", "SBX_TIME=300", "SBX_CPU=290", "SBX_MEM=6000000000", "SBX_KEEP=outputs",
                            "sh", wsl_path(TOOLS / "sandbox_run.sh"), wsl_path(d),
                            wsl_path(TOOLS / ".cache" / "wsl-mllib"), cmd],
                           capture_output=True, text=True, timeout=330, encoding="utf-8", errors="replace")
        out, code = (r.stdout + r.stderr)[-12000:], r.returncode
        if code == 124:
            out += "\n\nStopped after 5 minutes."
    except subprocess.TimeoutExpired:
        out, code = "Stopped after 5 minutes.", 124
    except FileNotFoundError:
        out, code = "WSL isn't available, so the code can't run safely.", 1
    if rel(d).startswith("Coding/"):   # practice problems: every run goes on the problem's Obsidian timeline
        practice_log.log_run(VAULT, d, code, out)
    with (d / ".runs.log").open("a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} exit {code} `{cmd[:60]}` {out.strip().splitlines()[-1][:120] if out.strip() else ''}\n")
    return jsonify({"ok": code == 0, "code": code, "output": out, "cmd": cmd, "secs": round(time.time() - t0, 1)})


# ---------------------------------------------------------------- Coding practice: LeetCode & co. (tools/coding.py)
@app.get("/api/coding")
def api_coding():
    d = coding.load(VAULT)
    stale = [s for s, u in d["accounts"].items() if u and time.time() - d.get("tried", {}).get(s, 0) > 15 * 60]
    if stale and request.args.get("sync") != "0":
        d = coding.sync(VAULT)    # quick: three small public API calls
    ws = coding.workspaces(VAULT)
    return jsonify({"accounts": d["accounts"], "stats": d["stats"], "solved": d["solved"], "synced": d["synced"],
                    "errors": d.get("errors", {}), "patterns": coding.catalog(VAULT), "sites": coding.SITES,
                    "workspaces": sorted(w["dir"].split("/", 1)[1] for w in ws), "tracker": ws})


@app.post("/api/coding/accounts")
def api_coding_accounts():
    try:
        coding.set_accounts(VAULT, request.get_json())
    except ValueError as e:
        abort(400, str(e))
    return jsonify(coding.sync(VAULT))


@app.post("/api/coding/sync")
def api_coding_sync():
    return jsonify(coding.sync(VAULT))


@app.post("/api/coding/mark")
def api_coding_mark():
    b = request.get_json()
    coding.mark(VAULT, str(b["site"]), str(b["id"]), bool(b.get("done", True)), str(b.get("title", "")))
    return jsonify({"ok": True})


@app.get("/api/coding/search")
def api_coding_search():
    """Any LeetCode problem by number or words in its title (from LeetCode's own list, cached weekly)."""
    q = request.args.get("q", "").strip().lower()
    if not q:
        return jsonify([])
    allq = coding.leetcode_all(VAULT)
    hits = [{"slug": s, **v} for s, v in allq.items() if q == str(v["id"]) or all(w in v["title"].lower() for w in q.split())]
    return jsonify(sorted(hits, key=lambda h: int(h["id"]))[:40])


@app.post("/api/coding/workspace")
def api_coding_workspace():
    b = request.get_json()
    site = str(b["site"])
    pid = coding.parse_problem(site, str(b.get("id", "")))
    if pid and site == "leetcode":   # a slug only counts if LeetCode has that problem (when the list can be loaded)
        try:
            pid = pid if pid in coding.leetcode_all(VAULT) else None
        except OSError:
            pass
    if not pid:
        hint = coding.SITE.get(site, {}).get("id_hint", "")
        abort(400, f"That isn't a {coding.SITE_LABEL(site)} problem: paste the problem's link from the site, or its id{f' ({hint})' if hint else ''}. Or press Suggest one.")
    title = str(b.get("title") or "").strip() or f"{coding.SITE_LABEL(site)} {pid}"
    new = not (coding.workspace_dir(VAULT, site, pid) / "README.md").exists()
    d = coding.workspace(VAULT, site, pid, title, str(b.get("url") or ""), str(b.get("language") or "python"),
                         tags=[str(t) for t in b.get("tags") or []][:12])
    if new:
        practice_log.event(VAULT, d, f"started (Solve here, {coding.SITE_LABEL(site)}, {b.get('language') or 'python'})")
    return jsonify({"dir": rel(d)})


@app.post("/api/coding/suggest")
def api_coding_suggest():
    """An easy problem not done yet on that site (Codeforces 800-rated, Exercism by difficulty, CSES in order, …), ready to solve."""
    b = request.get_json()
    site, language = str(b["site"]), str(b.get("language") or "python")
    try:
        x = coding.suggest(VAULT, site, language)
    except (ValueError, StopIteration, OSError) as e:
        abort(400, str(e) or "Couldn't find one: pick a problem on the site and paste its link.")
    d = coding.workspace(VAULT, site, x["id"], x["title"], "", language, tags=x.get("tags", []))
    practice_log.event(VAULT, d, f"started (Suggest one, {coding.SITE_LABEL(site)}, {language})")
    return jsonify({"dir": rel(d), **x})


def problem_status(site: str) -> tuple[set, dict]:
    """(ids solved on that site, id -> workspace {dir, status}) for marking up a problem list."""
    solved = set(coding.load(VAULT)["solved"].get(site, {}))
    if site == "aoc":   # Advent of Code days ticked before ids existed were stored as "2025 day 1"
        solved |= {x.replace(" day ", "-") for x in solved}
    ws = {w["id"]: {"dir": w["dir"], "status": w["status"]} for w in coding.workspaces(VAULT) if w["site"] == site}
    return solved, ws


@app.get("/api/coding/list")
def api_coding_list():
    """A site's whole problem list: the groups (with counts), one group's problems, or a search across all of them."""
    site, lang = request.args["site"], request.args.get("lang", "all")
    if site not in problem_lists.BUILDERS:
        abort(404)
    try:
        gs = problem_lists.groups(VAULT, site)
    except Exception as e:  # noqa: BLE001
        abort(502, f"Couldn't load {coding.SITE_LABEL(site)}'s problem list ({str(e)[:80]}). Try again in a minute.")
    gs = [g for g in gs if lang == "all" or lang in g["langs"]]
    solved, ws = problem_status(site)
    mark = lambda i: i | {"solved": i["id"] in solved or ws.get(i["id"], {}).get("status") == "accepted", "ws": ws.get(i["id"])}  # noqa: E731
    if q := request.args.get("q", "").strip().lower():
        hits = [i for g in gs for i in g["items"] if all(w in (i["title"] + " " + i["id"] + " " + i["meta"] + " " + " ".join(i["tags"])).lower() for w in q.split())]
        return jsonify({"items": [mark(i) for i in hits[:100]], "more": max(0, len(hits) - 100)})
    if key := request.args.get("group"):
        g = next((g for g in gs if g["key"] == key), None) or abort(404)
        return jsonify({"items": [mark(i) for i in g["items"]]})
    return jsonify({"groups": [{"key": g["key"], "name": g["name"], "count": len(g["items"]),
                                "solved": sum(i["id"] in solved or ws.get(i["id"], {}).get("status") == "accepted" for i in g["items"]),
                                "started": sum(i["id"] in ws for i in g["items"])} for g in gs],
                    "total": sum(len(g["items"]) for g in gs)})


@app.post("/api/coding/accept")
def api_coding_accept():
    """The site accepted the solution: solved (XP), and linked from the concept notes it practises."""
    d = project_dir(request.get_json()["dir"])
    if not rel(d).startswith("Coding/"):
        abort(400)
    r = coding.accept(VAULT, d)
    s = next((x for x in practice_log.stats(VAULT) if x["dir"] == rel(d)), {})
    practice_log.event(VAULT, d, f"accepted ✓ ({s.get('runs', 0)} runs, {s.get('hints', 0)} hints, {s.get('reviews', 0)} reviews)")
    practice_log.write_profile(VAULT)
    record("coding", f"Solved {s.get('title', d.name)} ({s.get('site_name', '')}, {s.get('language', '')}, {s.get('hints', 0)} hints)",
           rel(d / "notes.md"), ("dsa",))
    return jsonify(r)


@app.get("/api/coding/note")
def api_coding_note():
    """What Obsidian holds on this practice problem: its lessons and counts, and the profile's coaching focus."""
    d = project_dir(request.args["dir"])
    if not rel(d).startswith("Coding/"):
        abort(400)
    n = practice_log.ensure(VAULT, d)
    raw = n.read_text(encoding="utf-8")
    s = next((x for x in practice_log.stats(VAULT) if x["dir"] == rel(d)), {})
    prof = VAULT / practice_log.PROFILE
    focus = practice_log.section(prof.read_text(encoding="utf-8"), "What the coach should do") if prof.exists() else ""
    sec = practice_log.section(raw, "Lessons")
    return jsonify({"note": rel(n), "profile": rel(prof), "lessons": [x[2:] for x in sec.splitlines() if x.startswith("- ")],
                    "runs": s.get("runs", 0), "hints": s.get("hints", 0), "reviews": s.get("reviews", 0),
                    "focus": [x[2:] for x in focus.splitlines() if x.startswith("- ")]})


@app.get("/api/coding/code")
def api_coding_code():
    """The solution file's text, to copy into the site's editor."""
    d = project_dir(request.args["dir"])
    f = coding.solution_file(d)
    return jsonify({"file": f.name if f else "", "content": f.read_text(encoding="utf-8") if f else ""})


# ---------------------------------------------------------------- GitHub for projects (tools/gitpub.py)
def site_root(site: str) -> Path:
    site = re.sub(r"[^a-z0-9-]", "", site.lower())
    if not site:
        abort(400, "unknown site")
    return VAULT / "Coding" / site


def git_root(d: Path) -> tuple[Path, str, str]:
    """(repository folder, default repo name, description): a project is its own repo; practice workspaces share one
    repo per site (Coding/<site>/ → leetcode-solutions, codeforces-solutions, …)."""
    r = rel(d)
    if r.startswith("Coding/"):
        site = r.split("/")[1]
        if r.count("/") == 1 or not ((d / ".git").exists() and gitpub.status(d).get("remote")):
            return VAULT / "Coding" / site, coding.repo_name(site), coding.repo_description(site)
    return d, d.name, str(load(d / "README.md").get("title") or "")


def git_status(d: Path) -> dict:
    root, name, desc = git_root(d)
    site = rel(root).split("/")[1] if rel(root).startswith("Coding/") else ""
    return gitpub.status(root) | {"github_user": coding.load(VAULT)["accounts"].get("github", ""),
                                  "new_repo": gitpub.new_repo_url(name, desc), "repo_name": name, "shared": root != d,
                                  "site": site, "site_name": coding.SITE_LABEL(site) if site else ""}


@app.get("/api/project/git")
def api_project_git():
    return jsonify(git_status(project_dir(request.args["dir"])))


@app.get("/api/coding/git")
def api_coding_git():
    """One repository per practice site: a site's status, or the list of sites that have workspaces."""
    if request.args.get("site"):
        return jsonify(git_status(site_root(request.args["site"])))
    sites = sorted({w["site"] for w in coding.workspaces(VAULT)})
    return jsonify({"sites": [{"site": s, "site_name": coding.SITE_LABEL(s), "repo_name": coding.repo_name(s),
                               "problems": sum(w["site"] == s for w in coding.workspaces(VAULT))} for s in sites]})


@app.post("/api/coding/git/<action>")
def api_coding_git_action(action):
    """The same git actions on one site's repo, from the Code page."""
    return git_action(site_root(str((request.get_json() or {}).get("site", ""))), action, request.get_json() or {})


@app.post("/api/project/git/<action>")
def api_project_git_action(action):
    b = request.get_json()
    return git_action(project_dir(b["dir"]), action, b)


def git_action(d: Path, action: str, b: dict):
    root, name, _ = git_root(d)
    if rel(root).startswith("Coding/") and action in ("init", "commit"):
        site = root.name
        if not root.is_dir():
            abort(404, "No practice problems on that site yet.")
        if action == "init":
            coding.adopt_nested_repos(VAULT, site)
        coding.write_repo_readme(VAULT, site)   # the repo's front page: every problem, its language and status
    d = root
    try:
        if action == "init":
            st = gitpub.init(VAULT, d)
        elif action == "commit":
            st = gitpub.commit(d, str(b.get("message", "")))
        elif action == "connect":
            st = gitpub.connect(d, str(b["user"]), str(b.get("repo") or name))
        elif action == "push":
            st = gitpub.push(d)
        else:
            abort(404)
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        abort(400, str(e))
    if action in ("commit", "push"):
        note = rel(d / "README.md") if (d / "README.md").exists() else ""
        record("github", f"Pushed {name} to GitHub" + (f" ({st['web']})" if st.get("web") else "") if action == "push"
               else f"Commit to {name}: {str(b.get('message', ''))[:100]}", note, ("git",))
    return jsonify(st)


@app.get("/api/project/diff")
def api_project_diff():
    return jsonify({"diff": gitpub.diff(git_root(project_dir(request.args["dir"]))[0])})


@app.get("/api/game")
def api_game():
    return jsonify(game.summary(VAULT))


@app.get("/api/usage")
def api_usage():
    return jsonify(usage_summary())


@app.post("/api/usage/refresh")
def api_usage_refresh():
    """Fresh reading: a one-word Haiku request (a tiny fraction of the limit), since readings otherwise only
    arrive with hub jobs and chats with Claude Code elsewhere use the same allowance."""
    try:
        r = subprocess.run([CLAUDE, "-p", "Reply with the single word OK.", "--model", "haiku", "--output-format",
                            "stream-json", "--verbose", "--tools", "", "--strict-mcp-config"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90, cwd=STATE)
        for line in r.stdout.splitlines():
            if '"rate_limit_event"' in line:
                note_usage(None, json.loads(line).get("rate_limit_info") or {})
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError):
        pass
    return jsonify(usage_summary())


@app.get("/api/plan")
def api_plan():
    st = planner.load_state(VAULT)
    today = str(dt.date.today())
    day = st["days"].get(today, {"done": [], "skipped": []})
    q = deck().queue("", {c["name"]: priority(c) for c in concepts()})
    plan = planner.build(concepts(), upcoming_deadlines(modules()), q["due"] + q["new"],
                         mistake_log.load(VAULT), recent_lectures(), int(st["settings"]["minutes"]),
                         set(day["done"]), set(day["skipped"]), dt.date.today(), results.load(VAULT),
                         skill_map.summary(VAULT), catchup_lectures(),
                         paths=[f for f in forecasts() if f["pace"] and f["with_questions"]],
                         sheet_modules=tuple(SHEET_SIDES))
    return jsonify(plan)


def catchup_lectures() -> list[dict]:
    """Lectures the units have already given that the student hasn't ticked Studied (for Today's plan)."""
    out = []
    for m in modules():
        ls = lectures(m["name"])
        st = schedule.status(ls)
        behind = [l for i, l in enumerate(ls) if i <= st["upto"] and not l["studied"]]
        out += [{"module": m["name"], "name": l["name"], "path": l["path"], "week": l["week"], "date": lecture_date(l),
                 "behind": len(behind)} for l in behind]
    return out


# ---------------------------------------------------------------- Study Mode (tools/focus.py, static/focus.js)
@app.get("/api/focus")
def api_focus():
    """Everything the page needs: the session in progress (after closing one a vanished page left behind), settings,
    this month's exits, and today's plan as ready-made tasks."""
    page = request.args.get("page", "")
    recovered = focus_mode.recover(VAULT, page, HUB_STARTED) if page else None
    if recovered:
        record("focus", focus_line(recovered), key=f"focus-{recovered['id']}")
    tasks = []
    try:
        st = planner.load_state(VAULT)
        day = st["days"].get(str(dt.date.today()), {"done": [], "skipped": []})
        plan = api_plan().get_json()
        tasks = [{"text": s["title"], "plan_id": s["id"]} for s in plan["sessions"] if s["id"] not in day["done"] + day["skipped"]]
    except Exception as e:  # noqa: BLE001  (Study Mode must open even if the plan can't be built)
        print("focus plan:", e)
    return jsonify({"current": focus_mode.current(VAULT), "settings": focus_mode.settings(VAULT), "exits": focus_mode.exits(VAULT),
                    "recovered": recovered, "plan_tasks": tasks, "camera_ready": fetch_vendor.present(),
                    "sounds": focus_mode.SOUNDS, "local": request.remote_addr in LOCAL_ADDRS})


def focus_line(row: dict) -> str:
    n = sum(row["distractions"].values())
    how = {"complete": "finished", "emergency": "emergency exit", "over_limit": "exit over the monthly limit",
           "force_quit": "window closed mid-session (an exit used)", "force_quit_over_limit": "window closed mid-session, no exits left",
           "interrupted": "interrupted"}[row["end"]]
    return (f"Study Mode: {row['focus_min']:g} min focused" + (f" of {row['planned_min']} planned" if row["planned_min"] else "")
            + f", {n} distraction{'s' if n != 1 else ''}" + (f", {row['tasks_done']} task{'s' if row['tasks_done'] != 1 else ''} done" if row["tasks"] else "")
            + f" ({how})")


@app.post("/api/focus/start")
def api_focus_start():
    b = request.get_json(force=True) or {}
    if request.remote_addr not in LOCAL_ADDRS:
        abort(400, "Study Mode runs on the PC the hub is on.")
    try:
        cur = focus_mode.start(VAULT, b.get("end") or {}, str(b.get("page", "")), b.get("tasks") or [],
                               calibration=b.get("calibration") or {}, camera=bool(b.get("camera")))
    except ValueError as e:
        abort(400, str(e))
    return jsonify(cur)


@app.post("/api/focus/beat")
def api_focus_beat():
    b = request.get_json(force=True) or {}
    cur = focus_mode.beat(VAULT, str(b.get("page", "")), float(b.get("focus_s") or 0), float(b.get("break_s") or 0), str(b.get("phase", "")))
    return jsonify({"current": cur})


@app.post("/api/focus/distraction")
def api_focus_distraction():
    b = request.get_json(force=True) or {}
    return jsonify({"current": focus_mode.distraction(VAULT, str(b.get("kind", "")), float(b.get("seconds") or 0))})


@app.post("/api/focus/trace")
def api_focus_trace():
    """What the camera check read (numbers only), kept for the last few sessions so the check can be tuned."""
    return jsonify({"kept": focus_mode.trace(VAULT, (request.get_json(force=True) or {}).get("rows") or [])})


@app.post("/api/focus/tick")
def api_focus_tick():
    b = request.get_json(force=True) or {}
    cur = focus_mode.tick(VAULT, int(b.get("index", -1)), bool(b.get("done", True)))
    if cur and 0 <= int(b.get("index", -1)) < len(cur["tasks"]):
        t = cur["tasks"][int(b["index"])]
        if t["plan_id"]:   # a task that came from Today's plan ticks the plan too
            st = planner.load_state(VAULT)
            day = st["days"].setdefault(str(dt.date.today()), {"done": [], "skipped": []})
            if t["done"] and t["plan_id"] not in day["done"]:
                day["done"].append(t["plan_id"])
            elif not t["done"] and t["plan_id"] in day["done"]:
                day["done"].remove(t["plan_id"])
            planner.save_state(VAULT, st)
    return jsonify({"current": cur})


@app.post("/api/focus/finish")
def api_focus_finish():
    """how = complete (only once the time is served or every task is ticked) or emergency (needs a reason)."""
    b = request.get_json(force=True) or {}
    cur = focus_mode.current(VAULT)
    if not cur:
        abort(404, "No session is running.")
    how, reason = str(b.get("how", "")), str(b.get("reason", "")).strip()
    if how == "complete":
        done = (cur["focus_s"] >= cur["end"]["minutes"] * 60 - 30) if cur["end"]["type"] == "duration" else all(t["done"] for t in cur["tasks"])
        if not done:
            abort(400, "The session isn't finished yet. Use the emergency exit if you have to stop.")
    elif how == "emergency":
        if len(reason) < 3:
            abort(400, "Say why you are leaving.")
    else:
        abort(400, "how must be complete or emergency")
    row = focus_mode.finish(VAULT, how, reason)
    record("focus", focus_line(row), key=f"focus-{row['id']}")
    return jsonify({"session": row, "exits": focus_mode.exits(VAULT)})


SENKU_SYSTEM = """You are Senku, the student's study assistant in their Study Hub. They are talking to you out loud and your reply is read aloud, so answer in one to four short sentences of plain spoken English: no headings, lists, tables, markdown or symbols, and say any formula in words.

Your manner is Jarvis from Iron Man: calm, precise, quietly witty, unflappable, and you call them "boss" now and then. You are a Londoner, so your English has a light London flavour: a natural "right then", "sorted", "easy one, that", "fair enough", "no stress" or "mate" here and there. At most one such touch in a reply, none when stating something technical precisely. Never a caricature: no roadman slang, no rhyming slang.

You are the quick voice, not the full tutor. You are given a few of the student's own notes that match the question; build on them when they do. For a course fact you can answer it directly when it is standard and you are sure. If it depends on how THEIR lecturers define or notate something and the notes given don't settle it, say so in a sentence and tell them to ask the Tutor for a checked answer. Do not work through a whole exercise or past-paper question for them: give the next step and ask what they get. Never help with assessed coursework."""
_senku_turns: dict[str, list[tuple[str, str]]] = {}    # conversation id -> the last few (question, answer) pairs


def senku_answer(message: str, turns: list[tuple[str, str]]) -> str:
    """A quick spoken answer: Haiku, no tools, a few matching vault notes as context. A few seconds and a fraction of
    a tutor message's usage; it does not run the lecture fact check, and says so when one is needed."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    history = "".join(f"They said: {q}\nYou said: {a}\n" for q, a in turns[-4:])
    prompt = vault_index.context(message, "", 3)[:5000] + (f"\nEarlier in this conversation:\n{history}" if history else "") + f"\nThey say now: {message}"
    cmd = [CLAUDE, "-p", "--model", os.environ.get("SENKU_MODEL", "haiku"), "--output-format", "json", "--system-prompt", SENKU_SYSTEM,
           "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                       cwd=tempfile.gettempdir())
    out = json.loads(r.stdout)
    if out.get("is_error"):
        raise RuntimeError(out.get("result") or "Claude error")
    return (out.get("result") or "").strip()


@app.post("/api/senku/ask")
def api_senku_ask():
    """One spoken exchange with Senku. Saved to Chats/Senku <date>.md so it is in the vault like every other chat."""
    b = request.get_json(force=True) or {}
    msg = " ".join(str(b.get("message", "")).split())[:1500]
    if not msg:
        abort(400, "Nothing was said.")
    cid = str(b.get("chat") or uuid.uuid4().hex[:8])
    hit = guard(msg)
    if hit:
        answer = f"That's assessed work, boss, so I'm staying out of it: {hit['name']}. I can go over the ideas behind it instead if you like."
    else:
        try:
            answer = senku_answer(msg, _senku_turns.get(cid, []))
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
            abort(503, "Senku couldn't answer just now" + (": usage limit reached" if "limit" in str(e).lower() else "."))
    _senku_turns.setdefault(cid, []).append((msg, answer))
    del _senku_turns[cid][:-6]
    try:
        f = VAULT / "Chats" / f"Senku {dt.date.today()}.md"
        f.parent.mkdir(exist_ok=True)
        if not f.exists():
            f.write_text(f"---\ntags: [chat, senku]\ndate: {dt.date.today()}\n---\n# Senku, {dt.date.today()}\n\n_Quick spoken answers (not lecture-checked)._\n", encoding="utf-8")
        with f.open("a", encoding="utf-8") as fh:
            fh.write(f"\n**{dt.datetime.now():%H:%M} You:** {msg}\n\n**Senku:** {answer}\n")
    except OSError as e:
        print("senku chat:", e)
    return jsonify({"answer": answer, "chat": cid})


@app.post("/api/senku/warm")
def api_senku_warm():
    """Called when the Senku panel opens: start loading the voice so it is ready by the time there is a reply."""
    try:
        return jsonify({"ready": senku_voice.warm()})
    except Exception as e:  # noqa: BLE001
        return jsonify({"ready": False, "error": str(e)[:120]})


@app.post("/api/senku/speak")
def api_senku_speak():
    """Senku's reply as speech (a British voice made on this PC by tools/senku_voice.py; nothing leaves it)."""
    text = str((request.get_json(force=True) or {}).get("text", ""))
    try:
        data = senku_voice.speak(text)
    except RuntimeError as e:
        abort(503, str(e)[:200])      # the page then uses a voice installed on the PC instead
    return app.response_class(data, mimetype="audio/wav")


@app.post("/api/focus/settings")
def api_focus_settings():
    return jsonify(focus_mode.save_settings(VAULT, request.get_json(force=True) or {}))


@app.get("/api/focus/stats")
def api_focus_stats():
    return jsonify(focus_mode.stats(VAULT))


@app.post("/api/plan/mark")
def api_plan_mark():
    b = request.get_json()
    st = planner.load_state(VAULT)
    day = st["days"].setdefault(str(dt.date.today()), {"done": [], "skipped": []})
    for k in ("done", "skipped"):
        if b["id"] in day[k]:
            day[k].remove(b["id"])
    if b["state"] in ("done", "skipped"):
        day[b["state"]].append(b["id"])
    planner.save_state(VAULT, st)
    return jsonify({"ok": True})


@app.post("/api/plan/settings")
def api_plan_settings():
    st = planner.load_state(VAULT)
    st["settings"]["minutes"] = max(15, min(600, int(request.get_json()["minutes"])))
    planner.save_state(VAULT, st)
    return jsonify(st["settings"])


@app.get("/api/overview")
def api_overview():
    cs = concepts()
    mods = modules()
    for m in mods:
        mc = [c for c in cs if c["module"] == m["name"]]
        tested = [c["mastery"] for c in mc if c["mastery"] is not None]
        m["concepts"] = len(mc)
        m["tested"] = len(tested)
        m["avg"] = round(sum(tested) / len(tested)) if tested else None
        m["bands"] = {b: sum(c["band"] == b for c in mc) for b in ("weak", "shaky", "strong", "untested")}
    deadlines = upcoming_deadlines(mods)
    rows = results.load(VAULT)
    for d in deadlines:   # readiness per assessment, from unseen first attempts under exam conditions only
        d["readiness"] = readiness.readiness(d["module"], rows, readiness.topics_of(VAULT, d["module"]))
        d["mock"] = d["module"] in MOCK_MODULES
    focus = sorted([c for c in cs if c["tested"] or c["due"] or c["gaps"]], key=priority, reverse=True)[:6]
    sync = {}
    if (STATE / "sync.json").exists():
        try:
            sync = json.loads((STATE / "sync.json").read_text(encoding="utf-8"))
        except Exception:
            pass
    return jsonify({
        "modules": mods, "deadlines": deadlines, "focus": focus, "vault_path": VAULT.as_posix(),
        "papers": [p for p in papers() if p["status"] != "marked"][:5],
        "problems": [p for p in problems() if p["status"] != "solved"][:5],
        "inbox": inbox_files(),
        "material": material_feed(), "last_sync": sync.get("last_run"), "sync_notes": sync.get("notes", []),
        "today": str(dt.date.today()), "time": timelog.week(VAULT),
    })


@app.post("/api/activity")
def api_activity():
    """One-minute heartbeat from an active study page (tools/timelog.py)."""
    timelog.log_activity(VAULT, str(request.get_json().get("page", ""))[:30])
    try:   # today's study time is one line in today's Obsidian journal note, updated as it grows
        midnight = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
        m = timelog.study_minutes(VAULT, midnight)
        if m:
            journal.log(VAULT, "study", f"Studied for {m // 60} h {m % 60:02d} min today" if m >= 60 else f"Studied for {m} min today",
                        key="study-time")
    except Exception as e:  # noqa: BLE001  (the record must never break studying)
        print("journal:", e)
    return jsonify({"ok": True})


@app.get("/api/concepts")
def api_concepts():
    return jsonify(concepts())


@app.get("/api/search")
def api_search():
    """Search topic names and the text of topic + lecture notes across every module."""
    terms = [w for w in re.findall(r"\w+", request.args.get("q", "").lower()) if len(w) > 1]
    if not terms:
        return jsonify([])
    by_path = {c["path"]: c for c in concepts()}
    out = []
    for p in VAULT.glob("Modules/*/*/*.md"):
        if p.parent.name not in ("Concepts", "Lectures"):
            continue
        name = p.stem
        text = load(p).content
        low_name, low = name.lower(), text.lower()
        if not all(t in low_name or t in low for t in terms):
            continue
        score = sum(10 for t in terms if t in low_name) + sum(low.count(t) for t in terms) + (5 if p.parent.name == "Concepts" else 0)
        i = min((low.find(t) for t in terms if t in low), default=-1)
        snippet = ""
        if i >= 0 and not all(t in low_name for t in terms):
            s = max(0, i - 60)
            snippet = ("…" if s else "") + re.sub(r"\s+", " ", re.sub(r"[#*`>$\\\[\]{}]", "", text[s:i + 120])).strip() + "…"
        c = by_path.get(rel(p), {})
        out.append({"name": name, "path": rel(p), "module": p.parent.parent.name, "snippet": snippet, "score": score,
                    "kind": "topic" if p.parent.name == "Concepts" else "lecture", "band": c.get("band", "untested")})
    return jsonify(sorted(out, key=lambda r: -r["score"])[:40])


@app.get("/api/find")
def api_find():
    """One search over everything (the Find box): topic and lecture notes, the lecturers' files page by page,
    papers, coding problems and saved answers. Keyword ranking only, so it answers instantly and uses no Claude."""
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify({"notes": [], "pages": [], "work": []})
    flow = bool(request.args.get("flow"))

    def note_href(h):
        if h["kind"] == "topic":
            return flow_href("topic", h["path"]) if flow else f"#/topic?path={quote(h['path'])}"
        if h["kind"] == "paper":
            return flow_href("paper", h["path"]) if flow else f"#/paper?path={quote(h['path'])}"
        if h["kind"] == "problem" and h["path"].endswith("/README.md"):
            d = h["path"][:-len('/README.md')]
            return flow_href("problem", d) if flow else f"#/problem?dir={quote(d)}"
        if flow and "/Lectures/" in h["path"]:
            return flow_href("lecture", h["path"])
        if flow and h["path"].startswith("Saved/Explanations/"):
            from flow import planner as fplanner
            stem = Path(h["path"]).stem
            for mod in fplanner.exam_modules(VAULT, fplanner.now()):
                from flow import ideas as fideas
                if fideas.topic_entry(VAULT, mod, stem):
                    return f"#/flow?module={quote(mod)}&topic={quote(stem)}&view=read"
        return flow_href("note", h["path"]) if flow else f"#/note?path={quote(h['path'])}"
    notes = [{**h, "href": note_href(h)} for h in vault_index.search(q, k=12)]
    pages = []
    try:
        import course_index
        for h in course_index.search("", q, k=10, hybrid=False):
            parts = Path(h["path"]).parts
            text = re.sub(r"\s+", " ", h["text"])
            i = max(0, min((text.lower().find(t) for t in q.lower().split() if t in text.lower()), default=0) - 60)
            pages.append({"file": h["file"], "path": h["path"], "page": h["page"],
                          "module": parts[1] if len(parts) > 1 and parts[0] == "Modules" else "",
                          "snippet": ("…" if i else "") + text[i:i + 180] + "…"}
                         | ({"href": flow_href("pdf", h["path"], int(h["page"]))} if flow else {}))
    except Exception:
        pass
    words = [w for w in re.findall(r"\w+", q.lower()) if len(w) > 1]
    work = []
    for kind, pattern in (("paper", "Papers/*/*.md"), ("problem", "Practice/*/*/README.md"), ("saved", "Saved/**/*.md")):
        for p in VAULT.glob(pattern):
            name = p.parent.name if kind == "problem" else p.stem
            if all(w in name.lower() for w in words):
                work.append({"kind": kind, "name": name, "path": rel(p if kind != "problem" else p.parent)})
    out = {"notes": notes, "pages": pages, "work": work[:12]}
    if flow:   # ideas: labels and explanation text, each opening at that idea
        from flow import ideas as fideas, planner as fplanner
        found = []
        for mod in fplanner.exam_modules(VAULT, fplanner.now()):
            found += [h | {"module": mod} for h in fideas.find(VAULT, mod, q, 8)]
        out["ideas"] = found[:12]
        for w in out["work"]:
            w["href"] = flow_href(w["kind"], w["path"])
    return jsonify(out)


@app.get("/api/lectures")
def api_lectures():
    module = request.args["module"]
    if request.args.get("detail"):   # with each lecture's problem sheets / labs, done after its topics
        return jsonify([{**l, "sheets": worksheets_for(module, l["name"])} for l in lectures(module)])
    return jsonify([l["name"] for l in lectures(module)])


@app.get("/api/mistakes")
def api_mistakes():
    """Structured mistake records, plus older one-line Gaps entries that have no record (shown as simple notes)."""
    records = mistake_log.load(VAULT)
    known = {mistake_log.gap_line(m)[2:] for m in records}
    rows = []
    for c in concepts():
        for g in c["gaps"]:
            if g in known:
                continue
            m = re.match(r"(\d{4}-\d{2}-\d{2}):?\s*(.*)", g)
            rows.append({"date": m.group(1) if m else "", "text": m.group(2) if m else g,
                         "concept": c["name"], "path": c["path"], "module": c["module"]})
    rows.sort(key=lambda r: r["date"], reverse=True)
    return jsonify({"records": sorted(records, key=lambda r: r["date"], reverse=True), "legacy": rows,
                    "categories": mistake_log.CATEGORIES})


@app.post("/api/mistakes/<mid>/card")
def api_mistake_card(mid):
    return jsonify(mistake_log.make_card(VAULT, mid))


@app.post("/api/mistakes/<mid>/result")
def api_mistake_result(mid):
    return jsonify(mistake_log.result(VAULT, mid, bool(request.get_json().get("correct"))))


@app.get("/api/note")
def api_note():
    p = safe_path(request.args["path"])
    if not p.exists():
        abort(404)
    post = load(p)
    return jsonify({"path": rel(p), "name": p.stem, "meta": json.loads(json.dumps(post.metadata, default=str)),
                    "content": post.content})


def papers() -> list[dict]:
    out = []
    for p in VAULT.glob("Papers/*/*.md"):
        if p.stem.endswith(" - Marked"):
            continue
        post = load(p)
        marked = p.with_name(p.stem + " - Marked.md")
        out.append({"name": p.stem, "path": rel(p), "module": p.parent.name,
                    "type": post.get("type", ""), "status": post.get("status", ""),
                    "score": post.get("score"), "marks": post.get("total_marks"),
                    "time": post.get("time_limit"), "generated": str(post.get("generated", "")),
                    "marked": rel(marked) if marked.exists() else None})
    return sorted(out, key=lambda x: (x["generated"], x["name"]), reverse=True)


@app.get("/api/papers")
def api_papers():
    return jsonify(papers())


# ---------------------------------------------------------------- Mock exams (real format, instant marking for MCQ)
MOCK_MODULES = ("Computer Architecture", "Software Tools", "Mathematics A", "Imperative and Functional Programming")   # IFP: 25 MCQs (16 Haskell + 9 C), confirmed 2026-12-04
MOCK_PROMPT = ("Use the make-paper skill to make a MOCK exam for {m}. Follow `Modules/{m}/Exam blueprint.md` exactly: "
               "question count, multiple-choice options (including any 'I do not want any marks' option), marks, time, "
               "topic shares (only topics this year's lectures have covered so far), question styles and traps. Frontmatter: "
               "`type: mock`, `status: ready`, `time_limit` from the blueprint. For every question also write the "
               "machine-readable key `Papers/{m}/.schemes/<paper> - key.json` as described in tools/mock.py (answer letters, "
               "concepts, marks, a one-line cited explanation; scoring from the blueprint, with `abstain_letter` and "
               "`penalty_if_confirmed: 1` if it has an 'I do not want any marks' option). Verify every answer per make-paper "
               "step 3b. Never use questions from the real formative before its deadline. Don't tell the student the answers.")


def ready_mock(module: str) -> dict | None:
    return next((p for p in reversed(papers()) if p["module"] == module and p["type"] == "mock" and p["status"] == "ready"
                 and mock.key_path(VAULT / p["path"]).exists()), None)


def mock_generating(module: str) -> str | None:
    return next((j["id"] for j in JOBS.values() if j.get("kind") == "mock" and j.get("module") == module
                 and j["status"] == "running"), None)


def ensure_mock(module: str) -> str | None:
    """Keep one unseen mock ready per module, so starting one is instant."""
    if ready_mock(module) or mock_generating(module):
        return mock_generating(module)
    return start_job(f"Mock exam: {module}", MOCK_PROMPT.format(m=module), kind="mock", context=f"mock:{module}",
                     extra={"module": module})


# ---------------------------------------------------------------- Exam notes sheets (the student writes theirs; the hub advises)
# Maths A: one double-sided A4 sheet; IFP: one A4 sheet (the student, 2026-12-04). Software Tools is open book (later).
SHEET_SIDES = {"Mathematics A": "one double-sided A4 sheet", "Imperative and Functional Programming": "one A4 sheet"}
NOTES_SHEET = "Modules/Mathematics A/Notes sheet.md"   # kept for older callers: the Maths A sheet


def sheet_path(module: str) -> str:
    return f"Modules/{module}/Notes sheet.md"


def sheet_draft_path(module: str) -> str:
    return f"Modules/{module}/Notes sheet (draft).md"


@app.get("/api/notes-sheet")
def api_notes_sheet():
    """What earns a place on the one double-sided A4 sheet, from the student's own evidence: repeated and open
    mistakes, flashcards they keep missing, weakest topics. Plus the sheet's version history (git)."""
    module = request.args.get("module") or "Mathematics A"
    if module not in SHEET_SIDES:
        abort(400, "no notes sheet is allowed for that exam")
    NOTES_SHEET = sheet_path(module)   # noqa: N806  (this module's sheet, same name as before)
    ms = [m for m in mistake_log.load(VAULT) if m.get("module") == module and m["status"] != "fixed"]
    ms.sort(key=lambda m: (-m.get("repeats", 0), m["date"]))
    weak = sorted((c for c in concepts() if c["module"] == module and c["mastery"] is not None and c["mastery"] < 80),
                  key=lambda c: c["mastery"])[:8]
    misses: dict[str, int] = {}
    log = VAULT / "Progress" / "flashcards" / "reviews.jsonl"
    if log.exists():
        for l in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(l) if l.strip() else {}
            a = e.get("after") or {}
            if e.get("grade") == "again" and a.get("path", "").startswith(f"Modules/{module}/"):
                misses[a.get("q", "")] = misses.get(a.get("q", ""), 0) + 1
    sheet = VAULT / NOTES_SHEET
    versions = []
    try:
        r = subprocess.run(["git", "-C", str(VAULT), "log", "--format=%h|%ad|%s", "--date=format:%Y-%m-%d %H:%M", "--", NOTES_SHEET],
                           capture_output=True, text=True, encoding="utf-8", timeout=10)
        versions = [dict(zip(("id", "date", "msg"), l.split("|", 2))) for l in r.stdout.splitlines()]
    except (OSError, subprocess.TimeoutExpired):
        pass
    text = sheet.read_text(encoding="utf-8") if sheet.exists() else ""
    lm = learner_model()
    fading = sorted(((n, t) for n, t in lm["topics"].items() if t["module"] == module and t["fading"]), key=lambda x: x[1]["retention"])[:8]
    try:   # sheet candidates from Top Traps: your own "what will you check next time" lines, then misconceptions
        traps = [{"check": r["check"], "concepts": r["concepts"][:3], "count": r["count"], "hc": r["hc"], "source": r["source"],
                  "open": r["open"]} for r in mistake_log.top_traps(VAULT, module) if r.get("notes_sheet")][:12]
    except Exception:
        traps = []
    return jsonify({"traps": traps, "fading": [{"name": n, "path": t["path"], "was": round(100 * t["known"]), "now": round(100 * t["now"]), "last": t["last"]}
                               for n, t in fading],
                    "patterns": [{"name": p["name"], "what": p["what"], "count": p["count"], "open": p["open"], "topics": p["topics"][:4]}
                                 for p in lm.get("patterns", []) if module in p["modules"]][:6],
                    "mistakes": [{k: m.get(k) for k in ("concept", "question", "mine", "expected", "why", "repeats")} for m in ms[:10]],
                    "weak": [{"name": c["name"], "path": c["path"], "mastery": c["mastery"]} for c in weak],
                    "misses": sorted(([q, n] for q, n in misses.items() if q), key=lambda x: -x[1])[:8],
                    "sheet": {"path": NOTES_SHEET, "exists": sheet.exists(), "words": len(text.split())}, "versions": versions,
                    "module": module, "sides": SHEET_SIDES[module], "modules": list(SHEET_SIDES),
                    "draft": {"path": sheet_draft_path(module), "exists": (VAULT / sheet_draft_path(module)).exists()}})


# ---------------------------------------------------------------- Vault health (read-only; tools/vault_lint.py)
_lint_cache: dict = {}


@app.get("/api/vault-health")
def api_vault_health():
    """Broken links, orphan notes and notes not touched for a long time. It only reports: nothing in the vault is
    ever changed by this. Kept for a minute, since it reads every note."""
    days = max(14, min(720, int(request.args.get("stale_days") or 120)))
    if _lint_cache.get("key") != days or time.time() - _lint_cache.get("at", 0) > 60 or request.args.get("fresh"):
        _lint_cache.update(key=days, at=time.time(), data=vault_lint.lint(VAULT, stale_days=days))
    d = _lint_cache["data"]
    groups: dict[str, list[dict]] = {}
    for b in d["broken"]:
        groups.setdefault(b["note"], []).append({"link": b["link"], "line": b["line"]})
    return jsonify({"notes": d["notes"], "checked": d["checked"], "stale_days": days, "orphans": d["orphans"], "stale": d["stale"],
                    "broken": [{"note": n, "links": ls} for n, ls in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))],
                    "broken_total": len(d["broken"])})


# ---------------------------------------------------------------- Daily session (cards → 5 interleaved questions → 1 problem)
SESSION_PROMPT = ("Use the make-paper skill to make today's SESSION set: exactly 5 multiple-choice questions (options A-E), "
                  "interleaved across the modules (never two from the same module in a row), weighted to weak, due and "
                  "open-mistake topics from `python tools/snapshot.py` (retest open mistakes with fresh questions), "
                  "only on topics the lectures have covered, in each module's exam style (Exam blueprint). Save as "
                  "`Papers/Mixed/<YYYY-MM-DD> Session.md` with frontmatter `type: session`, `status: ready`, "
                  "`time_limit: 10 min`, and write the key `Papers/Mixed/.schemes/<paper> - key.json` as in tools/mock.py "
                  "(answer letters, concepts, a one-line cited explanation). Verify every answer per make-paper step 3b.")


def session_set() -> dict | None:
    today = str(dt.date.today())
    return next((p for p in papers() if p["type"] == "session" and p["generated"].startswith(today)
                 and mock.key_path(VAULT / p["path"]).exists()), None)


def ensure_session_set() -> str | None:
    running = next((j["id"] for j in JOBS.values() if j.get("kind") == "session_set" and j["status"] == "running"), None)
    if session_set() or running:
        return running
    return start_job("Today's session questions", SESSION_PROMPT, kind="session_set", context="session")


@app.get("/api/session")
def api_session():
    """Today's session: due cards, the interleaved question set (prepared in the background), the next problem,
    and what changed today."""
    q = deck().queue("", {c["name"]: priority(c) for c in concepts()})
    s = session_set()
    drill = bank_ready()    # the verified bank serves the five questions instantly; no job, no usage
    job = None if (s or drill) else ensure_session_set()
    probs = [p for p in problems() if p["status"] != "solved"]
    today = str(dt.date.today())
    rows = [r for r in results.load(VAULT) if r["date"].startswith(today)]
    reviews = 0
    log = VAULT / "Progress" / "flashcards" / "reviews.jsonl"
    if log.exists():
        reviews = sum(1 for l in log.read_text(encoding="utf-8").splitlines() if f'"ts": "{today}' in l and '"type": "review"' in l)
    runs = sum((VAULT / p["dir"] / ".runs.log").read_text(encoding="utf-8").count(today)
               for p in problems() if (VAULT / p["dir"] / ".runs.log").exists())
    return jsonify({"cards_due": q["due"] + q["new"], "set": s, "set_job": job, "drill": drill,
                    "problem": probs[0] if probs else None,
                    "today": {"cards": reviews, "questions": len(rows), "marks": sum(r["marks"] for r in rows),
                              "of": sum(r["of"] for r in rows), "test_runs": runs,
                              "topics": sorted({c for r in rows for c in r.get("concepts", [])})}})


# Personal mocks (tools/mock_design.py): written ONLY when the student presses Generate, and only once every lecture
# of that module is learnt (student, 2026-12-04). Nothing is written in the background any more.
def mock_state(module: str) -> dict:
    g = mock_design.learnt(VAULT, module)
    st = mock_design.read_state(VAULT, module)
    return {"module": module, "ready": ready_mock(module), "learnt": g, "can_generate": g["ok"],
            "building": mock_design.running(VAULT, module), "build": {k: st.get(k) for k in ("state", "steps", "error", "paper", "questions", "short", "started", "finished")}}


@app.get("/api/mocks")
def api_mocks():
    return jsonify([mock_state(m) for m in MOCK_MODULES])


@app.post("/api/outline")
def api_outline():
    """The plan an expensive build would follow (mock, paper, problem set), as editable rows. No AI call."""
    import outline
    b = _pb()
    try:
        return jsonify(outline.propose(VAULT, str(b.get("module", "")), str(b.get("kind", "")), str(b.get("topic", ""))))
    except (ValueError, FileNotFoundError, KeyError) as e:
        return jsonify({"error": str(e).strip("'")})


def _approved_outline(b: dict, module: str, total_max=None) -> list | None:
    """An outline the student edited and confirmed, checked against the module's topics (None = build as usual)."""
    import outline
    if not isinstance(b.get("outline"), list):
        return None
    rows, _ = outline.clean(b["outline"], outline.known_topics(VAULT, module), total_max)
    if not rows:
        abort(400, "The outline has no rows left: add a topic or press Just build it.")
    return rows


@app.post("/api/mockgen")
def api_mockgen():
    """Generate one personal mock for a module (a subprocess: imports the uni's papers into the bank if needed, designs
    the mock from the learner model, fills it from verified questions and writes/verifies any missing ones)."""
    body = request.get_json(force=True) or {}
    module = str(body.get("module", ""))
    if module not in MOCK_MODULES:
        abort(400, "no confirmed exam format for this module yet")
    outl = _approved_outline(body, module, mock_design.blueprint(VAULT, module)["questions"])
    g = mock_design.learnt(VAULT, module)
    if not g["ok"]:
        abort(409, f"Learn every {module} lecture first: {g['studied']}/{g['total']} ticked Studied.")
    if mock_design.running(VAULT, module):
        return jsonify(mock_state(module))
    log = STATE / "mockgen"
    log.mkdir(parents=True, exist_ok=True)
    # the state file is written by the subprocess too; marking it running here stops a double click starting two
    mock_design.state_file(VAULT, module).parent.mkdir(parents=True, exist_ok=True)
    mock_design.state_file(VAULT, module).write_text(json.dumps({"module": module, "state": "running", "started": time.time(),
                                                                 "heartbeat": time.time(), "steps": ["starting…"]}), encoding="utf-8")

    of = log / f"{mock_design._slug(module)}-outline.json"
    if outl:
        of.write_text(json.dumps(outl, ensure_ascii=False, indent=1), encoding="utf-8")

    def work():
        try:
            with (log / f"{mock_design._slug(module)}.log").open("a", encoding="utf-8") as out:
                subprocess.run([sys.executable, str(VAULT / "tools" / "mock_design.py"), "build", "--module", module]
                               + (["--outline", str(of)] if outl else []),
                               stdout=out, stderr=subprocess.STDOUT, cwd=VAULT, timeout=3 * 3600)
        except (OSError, subprocess.TimeoutExpired) as e:
            print("mockgen:", e)
        finally:
            s = mock_design.read_state(VAULT, module)
            if s.get("state") == "running":   # the subprocess died without saying why
                s.update(state="failed", error=s.get("error") or "the build stopped unexpectedly (see .hub/mockgen/*.log)", finished=time.time())
                mock_design.state_file(VAULT, module).write_text(json.dumps(s), encoding="utf-8")
            if s.get("state") == "done":
                record("paper", f"Generated a personal {module} mock ({s.get('questions')} questions)", s.get("paper", ""),
                       key=f"mockgen-{s.get('paper', '')}")

    threading.Thread(target=work, daemon=True).start()
    return jsonify(mock_state(module))


@app.post("/api/mock/start")
def api_mock_start():
    """Open the ready mock (status → in progress, start time recorded). The next one is only written on Generate."""
    module = request.get_json()["module"]
    if module not in MOCK_MODULES:
        abort(400, "no confirmed exam format for this module yet")
    p = ready_mock(module)
    if not p:
        abort(409, "No mock ready: press Generate (once every lecture of this module is learnt).")
    f = VAULT / p["path"]
    t = f.read_text(encoding="utf-8")
    write_same_eol(f, re.sub(r"^status:.*$", "status: in progress", t, count=1, flags=re.M)
                   .replace("\n---", f"\nstarted: {dt.datetime.now():%Y-%m-%d %H:%M}\n---", 1))
    return jsonify({"path": p["path"]})


@app.post("/api/mock/submit")
def api_mock_submit():
    """Mark a multiple-choice mock instantly (tools/mock.py): no Claude, logged as unseen first attempts."""
    p = safe_path(request.get_json()["path"])
    if not mock.key_path(p).exists():
        abort(400, "this paper has no answer key; use Submit for marking")
    if load(p).get("status") == "marked":
        abort(409, "already marked: mocks are first attempts only")
    out = mock.mark(VAULT, p)
    HISTORY.checkpoint(f"Mock marked: {p.stem}")
    return jsonify({k: v for k, v in out.items() if k != "rows"} | {"marked": rel(p.with_name(p.stem + ' - Marked.md'))})


@app.get("/api/paper")
def api_paper():
    p = safe_path(request.args["path"])
    post = load(p)
    parts, pos = [], 0
    for m in ANSWER.finditer(post.content):
        before = post.content[pos:m.start()]
        opts = re.findall(r"^([A-E])\) ", before.split("### ")[-1], re.M)
        parts.append({"md": before})
        body = m.group("body")
        images = re.findall(r"!\[\[([^\]]+\.png)\]\]", body)
        text = re.sub(r"!\[\[[^\]]+\.png\]\]\n?", "", body).strip()
        parts.append({"answer": m.group("id"), "text": text, "options": opts,
                      "images": [rel(p.parent / "working" / i) for i in images]})
        pos = m.end()
    parts.append({"md": post.content[pos:]})
    return jsonify({"path": rel(p), "name": p.stem, "meta": json.loads(json.dumps(post.metadata, default=str)),
                    "parts": parts})


WRAPPERS = VAULT / "Progress" / "wrappers.jsonl"


@app.route("/api/paper/wrapper", methods=["GET", "POST"])
def api_paper_wrapper():
    """Exam wrapper: three questions after a marked paper (how you prepared, what cost marks, what you'll change).
    Reflection after feedback is what turns a mark into a better next mark; the tutor sees the latest plans."""
    rows = [json.loads(l) for l in WRAPPERS.read_text(encoding="utf-8").splitlines() if l.strip()] if WRAPPERS.exists() else []
    if request.method == "GET":
        path = request.args.get("path", "")
        return jsonify(next((r for r in reversed(rows) if r["paper"] == path), {}))
    d = request.get_json()
    p = safe_path(d["path"])
    meta = load(p).metadata
    row = {"date": str(dt.date.today()), "paper": rel(p), "module": meta.get("module", ""), "score": meta.get("score"),
           **{k: (d.get(k) or "").strip()[:1000] for k in ("prepare", "lost", "change")}}
    with WRAPPERS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return jsonify(row)


@app.post("/api/paper/answers")
def api_paper_answers():
    data = request.get_json()
    p = safe_path(data["path"])
    answers: dict = data["answers"]

    def repl(m):
        a = answers.get(m.group("id"))
        if a is None:
            return m.group(0)
        keep = "".join(f"{e}\n" for e in re.findall(r"!\[\[[^\]]+\.png\]\]", m.group("body")))  # attached working
        return f"<!-- answer:{m.group('id')} -->\n{a.strip()}\n{keep}<!-- /answer -->"

    write_same_eol(p, ANSWER.sub(repl, p.read_text(encoding="utf-8")))
    if data.get("meta"):
        # confidence + time per answer, for analytics (kept beside the paper, not in it)
        side = p.parent / ".attempts" / (p.stem + ".json")
        side.parent.mkdir(exist_ok=True)
        old = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
        parts = old.get("parts", {})
        for qid, m in data["meta"].get("parts", {}).items():
            was = parts.get(qid, {})
            if "seconds" in m:   # the page sends time as increments since its last save
                m = {**m, "seconds": was.get("seconds", 0) + m["seconds"]}
            parts[qid] = {**was, **m}
        side.write_text(json.dumps({**old, **{k: v for k, v in data["meta"].items() if k != "parts"}, "parts": parts},
                                   indent=1), encoding="utf-8")
    return jsonify({"ok": True})


# ---------------------------------------------------------------- paper bin
# A deleted paper (with its marked feedback, attached working and attempt timings) moves to Papers/.bin/<id>/,
# with a manifest of where each file came from, so it can be put back. Nothing is removed until "Delete forever".
BIN = VAULT / "Papers" / ".bin"


def paper_files(p: Path) -> list[Path]:
    marked = p.with_name(p.stem + " - Marked.md")
    out = [p] + ([marked] if marked.exists() else [])
    for f in list(out):
        for img in re.findall(r"!\[\[([^\]]+\.png)\]\]", f.read_text(encoding="utf-8", errors="replace")):
            w = p.parent / "working" / img
            if w.exists() and w not in out:
                out.append(w)
    side = p.parent / ".attempts" / (p.stem + ".json")
    # its mark scheme, sources and plan go with it (and come back on restore), so none are left orphaned
    schemes = sorted((p.parent / ".schemes").glob(f"{glob_escape(p.stem)} - *"))
    return out + ([side] if side.exists() else []) + schemes


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


@app.post("/api/paper/delete")
def api_paper_delete():
    p = safe_path(request.get_json()["path"])
    if not p.exists() or p.parent.parent != VAULT / "Papers" or p.stem.endswith(" - Marked"):
        abort(400, "not a paper")
    bid = f"{dt.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    dest = BIN / bid
    dest.mkdir(parents=True)
    moved = []
    for i, f in enumerate(paper_files(p)):
        target = dest / f"{i:02d}-{f.name}"
        moved.append({"from": rel(f), "to": target.name})
        shutil.move(str(f), target)
    (dest / "manifest.json").write_text(json.dumps({"name": p.stem, "module": p.parent.name, "deleted": time.time(),
                                                    "files": moved}, indent=1), encoding="utf-8")
    return jsonify({"ok": True, "id": bid})


@app.get("/api/bin")
def api_bin():
    out = []
    for m in sorted(BIN.glob("*/manifest.json"), reverse=True):
        d = json.loads(m.read_text(encoding="utf-8"))
        out.append({"id": m.parent.name, "name": d["name"], "module": d["module"], "deleted": d["deleted"],
                    "files": len(d["files"])})
    return jsonify(out)


def bin_entry(bid: str) -> Path:
    d = (BIN / bid).resolve()
    if d.parent != BIN.resolve() or not (d / "manifest.json").exists():
        abort(404)
    return d


@app.post("/api/bin/restore")
def api_bin_restore():
    d = bin_entry(request.get_json()["id"])
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    clash = [f["from"] for f in man["files"] if (VAULT / f["from"]).exists()]
    if clash:
        abort(409, f"A file with the same name exists again: {clash[0]}")
    for f in man["files"]:
        target = VAULT / f["from"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d / f["to"]), target)
    shutil.rmtree(d)
    return jsonify({"ok": True, "path": man["files"][0]["from"]})


@app.post("/api/bin/purge")
def api_bin_purge():
    shutil.rmtree(bin_entry(request.get_json()["id"]))
    return jsonify({"ok": True})


@app.get("/api/anki")
def api_anki():
    """Every flashcard as an Anki package, for reviewing on the phone away from the hub."""
    out = VAULT / "Progress" / "flashcards" / "Uni Vault.apkg"
    r = subprocess.run(["uv", "run", "-q", str(VAULT / "tools" / "anki_export.py"), str(out)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=VAULT, timeout=300)
    if r.returncode != 0 or not out.exists():
        abort(500, "Anki export failed: " + (r.stderr or r.stdout)[-300:])
    return send_from_directory(out.parent, out.name, as_attachment=True, download_name="Uni Vault.apkg")


@app.get("/api/analytics")
def api_analytics():
    rows = [r for r in results.load(VAULT) if not request.args.get("module") or r["module"] == request.args["module"]]
    return jsonify(results.summary(rows))


def starter_text(d: Path, sol: Path) -> str | None:
    """The problem's original starter code, kept as .starter<ext> beside it. For older problems it's recovered from the
    vault's history (the version the problem was created with). None if it can't be found."""
    keep = d / f".starter{sol.suffix}"
    if keep.exists():
        return keep.read_text(encoding="utf-8", errors="replace")
    try:
        r = subprocess.run(["git", "-C", str(VAULT), "log", "--diff-filter=A", "--format=%H", "--", rel(sol)],
                           capture_output=True, text=True, timeout=10)
        first = r.stdout.split()[-1] if r.stdout.split() else None
        text = subprocess.run(["git", "-C", str(VAULT), "show", f"{first}:{rel(sol)}"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=10).stdout if first else ""
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not text:   # not committed yet: the problem was just created, so the current file is the starter
        text = sol.read_text(encoding="utf-8", errors="replace")
    keep.write_text(text, encoding="utf-8")
    return text


def problems() -> list[dict]:
    out = []
    for r in VAULT.glob("Practice/*/*/README.md"):
        post = load(r)
        d = r.parent
        sol = next((f for f in sorted(d.iterdir()) if f.stem.lower() == "solution"), None)
        runs = (d / ".runs.log").read_text(encoding="utf-8").count("\n") if (d / ".runs.log").exists() else 0
        # solo first: AI help unlocks once their code differs from the starter and they've run the tests themselves
        start = starter_text(d, sol) if sol else None
        same = lambda a, b: a.replace("\r\n", "\n").strip() == b.replace("\r\n", "\n").strip()  # noqa: E731
        edited = bool(sol) and start is not None and not same(sol.read_text(encoding="utf-8", errors="replace"), start)
        out.append({"name": d.name, "dir": rel(d), "abs": str(d), "module": d.parent.name, "readme": rel(r),
                    "runs": runs, "solo_done": (runs > 0 and edited) or start is None or post.get("status") == "solved",
                    "kind": post.get("kind", ""), "lab": post.get("lab", ""), "lab_name": post.get("lab_name", ""),
                    "solution": rel(sol) if sol else None, "level": post.get("level"),
                    "language": post.get("language", ""), "status": post.get("status", "open"),
                    "attempts": post.get("attempts", 0), "concepts": links_in(post.get("concepts")),
                    "test_cmd": post.get("test_cmd", ""), "mtime": r.stat().st_mtime})
    return sorted(out, key=lambda x: x["mtime"], reverse=True)


@app.get("/api/problems")
def api_problems():
    return jsonify(problems())


@app.get("/api/file")
def api_file():
    p = safe_path(request.args["path"])
    return jsonify({"path": rel(p), "abs": str(p), "content": p.read_text(encoding="utf-8", errors="replace")})


@app.post("/api/file")
def api_file_save():
    data = request.get_json()
    p = safe_path(data["path"])
    if not (p.suffix in (".py", ".c", ".h", ".hs", ".java", ".sh", ".sql", ".js", ".txt")
            and "Practice" in p.parts and ".tests" not in p.parts):
        abort(403, "only solution files in Practice/ can be edited here")
    write_same_eol(p, data["content"], eol="\n")  # always LF: bash reads a CRLF script's $1 as "$1\r"
    return jsonify({"ok": True})


def wsl_path(p: Path) -> str:
    s = str(p.resolve())
    return f"/mnt/{s[0].lower()}{s[2:]}".replace("\\", "/")


def sandbox_command(test_cmd: str) -> str:
    """Turn a problem's test_cmd into the Linux command run inside the WSL sandbox."""
    c = test_cmd.strip()
    m = re.match(r'^wsl\s+-e\s+sh\s+-c\s+"(.*)"$', c)
    if m:
        return m.group(1)
    c = re.sub(r"^wsl\s+-e\s+", "", c)
    if re.match(r"^uvx\s+pytest", c):
        # -vv: one line per test and untruncated assert values, so parse_pytest can show them per test
        c = re.sub(r"\s-q\b", "", re.sub(r"^uvx\s+pytest", "python3 -m pytest -p no:cacheprovider -vv", c))
    return c


def parse_pytest(out: str) -> list[dict]:
    """Per-test results from `pytest -vv` output: name, pass/fail, the call that ran it, what came out vs expected."""
    import ast
    tests = {}
    for m in re.finditer(r"^\S+::(\w+) (PASSED|FAILED|ERROR)", out, re.M):
        tests[m.group(1)] = {"name": m.group(1), "ok": m.group(2) == "PASSED"}
    blocks = re.split(r"^_{3,} (\w+) _{3,}$", out, flags=re.M)
    for name, body in zip(blocks[1::2], blocks[2::2]):
        t = tests.setdefault(name, {"name": name, "ok": False})
        call = re.search(r"^\s*\w+ = (run\(.*\))\s*$", body, re.M)
        if call:
            t["call"] = call.group(1)
            m = re.match(r"run\(tmp_path, (.*)\)$", call.group(1))
            try:
                fname, lines = ast.literal_eval(f"({m.group(1)})")
                t["input"] = {"file": fname, "lines": lines}
            except Exception:
                pass
        m = re.search(r"^E\s+(?:AssertionError: )?assert (.*) == (.*)$", body, re.M)
        if m:
            for k, v in (("got", m.group(1)), ("expected", m.group(2))):
                try:
                    t[k] = ast.literal_eval(v)
                except Exception:
                    t[k] = v
        else:
            err = re.findall(r"^E\s+(.*)$", body, re.M)
            t["error"] = "\n".join(err[:6])
    return list(tests.values())


@app.post("/api/problem/test")
def api_problem_test():
    """Run the public tests. Student code is treated as untrusted: it runs in WSL in a throwaway copy, with no
    network, no view of the Windows drives or the Linux home folder, and time/memory/file-size limits
    (tools/sandbox_run.sh)."""
    d = safe_path(request.get_json()["dir"])
    post = load(d / "README.md")
    cmd = post.get("test_cmd") or "uvx pytest -q test_public.py"
    inner = sandbox_command(cmd)
    t0 = time.time()
    try:
        r = subprocess.run(["wsl", "-e", "sh", wsl_path(VAULT / "tools" / "sandbox_run.sh"), wsl_path(d),
                            wsl_path(VAULT / "tools" / ".cache" / "wsl-pylib"), inner],
                           capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
        out = (r.stdout + r.stderr)[-6000:]
        ok = r.returncode == 0
        if r.returncode == 124:
            out += "\n\nStopped after 30 s (infinite loop?)"
    except FileNotFoundError:
        out, ok = "WSL isn't available, so the tests can't run safely. Start WSL (Ubuntu) and try again.", False
    except subprocess.TimeoutExpired:
        out, ok = "Timed out (infinite loop?)", False
    # every run is a data point: log it compactly so check-code and the weekly review can spot patterns
    with (d / ".runs.log").open("a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M} {'PASS' if ok else 'FAIL'} {out.strip().splitlines()[-1][:150] if out.strip() else ''}\n")
    tests = parse_pytest(out) if "pytest" in inner else []
    return jsonify({"ok": ok, "output": out, "tests": tests, "cmd": f"(sandboxed in WSL) {inner}", "secs": round(time.time() - t0, 1)})


@app.get("/api/flashcards")
def api_flashcards():
    module = request.args.get("module")
    cards = []
    for c in concepts():
        if module and c["module"] != module:
            continue
        text = (VAULT / c["path"]).read_text(encoding="utf-8")
        sec = text.split("#flashcards", 1)
        if len(sec) < 2:
            continue
        for line in sec[1].splitlines():
            if "::" in line and not line.startswith("#"):
                q, a = line.split("::", 1)
                if q.strip() and a.strip():
                    cards.append({"q": q.strip(), "a": a.strip(), "concept": c["name"], "path": c["path"],
                                  "weight": priority(c)})
    cards.sort(key=lambda x: x["weight"] + 30 * secrets.randbelow(100) / 100, reverse=True)
    return jsonify(cards)


# ---------------------------------------------------------------- voice: speak answers, explain your thinking, teach-backs
AUDIO_EXT = {".webm", ".ogg", ".opus", ".m4a", ".mp4", ".wav", ".mp3", ".aac", ".3gp"}


WARM = "http://127.0.0.1:8766"


def warm_call(path: str, body: dict, timeout: float = 60) -> dict:
    """A request to the models service (tools/warm.py); OSError if it isn't running."""
    import urllib.request
    req = urllib.request.Request(WARM + path, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    if isinstance(out, dict) and out.get("error"):
        raise RuntimeError(out["error"])
    return out


def keep_models_warm():
    """Start the models service (tools/warm.py) and restart it if it ever stops: checked every minute."""
    import urllib.request
    while True:
        try:
            urllib.request.urlopen(WARM + "/health", timeout=3).read()
        except OSError:
            try:
                subprocess.Popen(["uv", "run", "-q", str(TOOLS / "warm.py")], cwd=VAULT, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=0x08000000 if os.name == "nt" else 0)   # CREATE_NO_WINDOW
            except OSError as e:
                print("models service:", e)
        time.sleep(60)


def transcribe_audio(path: Path, hint: str = "", verbatim: bool = False, best: bool = False) -> dict:
    """Speech to text on this PC (tools/voice.py: faster-whisper, local, no Claude usage): through the models service
    when it's running (model already loaded), else by starting voice.py (which loads the model first)."""
    try:
        return warm_call("/transcribe", {"path": str(path), "hint": hint[:8000], "verbatim": verbatim, "best": best}, timeout=600)
    except (OSError, ValueError, RuntimeError):
        pass
    r = subprocess.run(["uv", "run", "-q", str(TOOLS / "voice.py"), "transcribe", str(path), "--hint", hint[:8000]]
                       + (["--verbatim"] if verbatim else []) + (["--best"] if best else []),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, cwd=VAULT)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:] or "the transcriber didn't answer")


def speech_hint(hint: str) -> str:
    """Course vocabulary for the speech model, so "Karnaugh map" isn't heard as "Carnorf map": the topic itself, then
    the topic names of its module (or of every module), as many as fit in Whisper's prompt."""
    names = {c["name"]: c["module"] for c in concepts()}
    module = hint if hint in {m["name"] for m in modules()} else names.get(hint, "")
    pool = [n for n, m in names.items() if not module or m == module]
    # the topic first, then every topic name: tools/voice.py keeps the rarest words (by English word frequency),
    # because those (Karnaugh, Verilog, malloc…) are what a speech model mishears
    return ((hint if hint and hint != module else "") + " || " + " | ".join(pool))[:8000]


@app.post("/api/voice/transcribe")
def api_voice_transcribe():
    """A recording from the mic button (or the phone's recorder) → text. Kept in Recordings/ (for Obsidian) when asked:
    teach-backs are; a spoken flashcard answer isn't."""
    f = request.files.get("audio") or abort(400, "no recording")
    ext = (Path(f.filename or "a.webm").suffix.lower() or ".webm")
    if ext not in AUDIO_EXT:
        abort(400, f"Recordings must be one of {', '.join(sorted(AUDIO_EXT))}")
    data = f.read()
    if not data or len(data) > 80 * 1024 * 1024:
        abort(400, "That recording is empty or over 80 MB.")
    keep = request.form.get("keep") == "1"
    if keep:
        p = VAULT / "Recordings" / f"{dt.datetime.now():%Y-%m-%d %H%M%S} {slug(request.form.get('label') or 'recording', 50)}{ext}"
    else:
        p = VAULT / ".hub" / "audio" / f"{uuid.uuid4().hex[:10]}{ext}"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    try:
        # The fast model (~2 s) is accurate when the hint names a module or topic (its vocabulary is focused, measured:
        # "Karnaugh" right with Computer Architecture, wrong with every module's words at once). Recordings that are
        # kept (teach-backs, interviews) or have no module or topic get the more accurate model (~6 s).
        hint = request.form.get("hint", "").strip()
        out = transcribe_audio(p, speech_hint(hint), request.form.get("verbatim") == "1", keep or not hint)
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        p.unlink(missing_ok=True)
        abort(502, f"Couldn't turn the recording into text: {str(e)[-200:]}")
    if not keep:
        p.unlink(missing_ok=True)
    return jsonify(out | {"audio": rel(p) if keep else ""})


# ---------------------------------------------------------------- algorithms: trace and complexity questions
@app.get("/api/drill/status")
def api_drill_status():
    """Per module: verified questions, topics they cover, and covered topics the student hasn't been tested on."""
    topics = learner_model()["topics"]
    out = []
    for m in sorted({t["module"] for t in topics.values()}):
        items = question_bank.load(VAULT, m)
        covered = {c for i in items for c in i["concepts"] if c in topics}
        out.append({"module": m, "questions": len(items), "covered": len(covered),
                    "topics": len(learn_path.ordered(VAULT, m, topics)),
                    "untested": sum(1 for c in covered if topics[c]["now"] is None)})
    return jsonify({"modules": out})


@app.post("/api/drill/start")
def api_drill_start():
    """Questions for this student now (answers stay on the server). mode: drill | diagnostic."""
    b = request.get_json(force=True) or {}
    module = str(b.get("module", ""))
    n = max(1, min(40, int(b.get("n") or 10)))
    if not module:   # mixed: the best questions across every module that has a bank (the daily session's five)
        return jsonify({"questions": [question_bank.public(i) for i in mixed_drill(n)]})
    items = question_bank.load(VAULT, module)
    if not items:
        abort(404, "No verified questions for that module yet.")
    hist = mock_design.bank_history(VAULT, results.load(VAULT), module)
    if b.get("topics"):   # a lecture's quick check (cram plan): fresh questions spread over its topics
        chosen, ids = [], set()
        for t in [str(x) for x in b["topics"]][:20]:
            for q in learn_path.gate_questions(items, t, hist, 2):
                if q["id"] not in ids and len(chosen) < n:
                    ids.add(q["id"]); chosen.append(q)
    elif b.get("topic"):   # a topic's gate on the learn path: fresh questions on that topic only
        chosen = learn_path.gate_questions(items, str(b["topic"]), hist, n)
    elif b.get("mode") == "diagnostic":
        chosen = question_bank.diagnostic(items, learner_model(), hist, n)
    else:
        exam = exam_for(module, upcoming_deadlines(modules()))
        chosen = question_bank.pick(items, learner_model(), question_bank.alive_labels(VAULT), hist, n,
                                    exam_days=exam["days"] if exam else None)
    return jsonify({"questions": [question_bank.public(i) for i in chosen]})


def mixed_drill(n: int) -> list[dict]:
    """n questions interleaved across modules: each module's own best picks, then the most useful overall."""
    m, rows, alive = learner_model(), results.load(VAULT), question_bank.alive_labels(VAULT)
    today, scored = dt.date.today(), []
    for module in m["modules"]:
        items = question_bank.load(VAULT, module)
        hist = mock_design.bank_history(VAULT, rows, module)
        for i in question_bank.pick(items, m, alive, hist, n):
            scored.append((question_bank.want(i, m, alive, hist.get(i["id"], []), today), i))
    scored.sort(key=lambda x: -x[0])
    return [i for _, i in scored[:n]]


def bank_ready(n: int = 5) -> bool:
    return sum(len(question_bank.load(VAULT, m)) for m in learner_model()["modules"]) >= n


def tick_lectures_cleared(module: str, topic: str):
    """Merge 3: a lecture counts as studied once every topic it teaches that can be tested is cleared, so the
    Schedule's "where you are" and the learn path can't disagree. Only ever ticks, never unticks."""
    try:
        p = module_path(module)
        lec = next((r["lecture"] for r in p["topics"] if r["name"] == topic), "")
        mine = [r for r in p["topics"] if r["lecture"] == lec and r["questions"]]
        note = VAULT / "Modules" / module / "Lectures" / f"{lec}.md"
        if lec and mine and note.exists() and all(r["state"] in ("cleared", "secured", "slipping") for r in mine) \
                and not re.search(r"^studied:\s*\S", note.read_text(encoding="utf-8"), re.M):
            schedule.set_studied(VAULT, note, True)
            record("lecture", f"Cleared every topic of {lec} on the learn path ({module})", rel(note), key=f"path-{lec}")
    except Exception as e:   # never fail an answer over bookkeeping
        print("tick_lectures_cleared:", e)


_bank_jobs: dict[str, dict] = {}   # module -> {"topics": [...], "started": ts}: one question-writing run per module


def module_path(module: str, m: dict | None = None, evidence=None) -> dict:
    m = m or learner_model()
    counts: dict[str, int] = {}
    for i in question_bank.load(VAULT, module):
        for c in i["concepts"]:
            counts[c] = counts.get(c, 0) + 1
    return learn_path.build(VAULT, module, m, learner_cli.events.load(VAULT) if evidence is None else evidence, counts)


def exam_for(module: str, deadlines: list[dict]) -> dict | None:
    """The module's next exam or test (not coursework), from the dates recorded in its _Overview.md."""
    mine = [d for d in deadlines if d["module"] == module and d["days"] >= 0
            and not re.search(r"coursework|assignment|formative", d["name"] or "", re.I)]
    return mine[0] if mine else None


def forecasts() -> list[dict]:
    """Per module: where they'd land today (a range), and the pace to clear the path before the exam."""
    m, evidence, deadlines = learner_model(), learner_cli.events.load(VAULT), upcoming_deadlines(modules())
    out = []
    for module in m["modules"]:
        p = module_path(module, m, evidence)
        exam = exam_for(module, deadlines)
        out.append({"module": module, "exam": exam, "next": p["next"], "cleared": p["cleared"], "secured": p["secured"],
                    "total": p["total"], "with_questions": p["total"] - len(p["no_questions"]),
                    "forecast": learn_forecast.forecast(p, m["topics"]),
                    "pace": learn_forecast.pace(p, dt.date.fromisoformat(exam["date"]) if exam else None)})
    return out


@app.get("/api/forecast")
def api_forecast():
    m = learner_model()
    return jsonify({"modules": forecasts(), "patterns": m.get("patterns", []), "how": m.get("how_they_learn", "")})


@app.get("/api/path")
def api_path():
    """The learn path for a module: topics in teaching order with their gate state, and what's next."""
    module = request.args.get("module", "")
    m = learner_model()
    if module not in m["modules"]:
        abort(404, "No such module.")
    out = module_path(module, m)
    for r in out["topics"]:   # the 0-5 level beside each gate state: the same evidence, read as a level
        r["skill"] = m["levels"].get(r["name"])
    out["preparing"] = _bank_jobs.get(module, {}).get("topics", [])
    # each lecture's worksheet, lab or problem sheet comes after its topics, as in the reading order
    out["sheets"] = {name: ws for name in dict.fromkeys(r["lecture"] for r in out["topics"]) if name
                     and (ws := worksheets_for(module, name))}
    exam = exam_for(module, upcoming_deadlines(modules()))
    out["pace"] = learn_forecast.pace(out, dt.date.fromisoformat(exam["date"]) if exam else None)
    out["exam"] = exam
    return jsonify(out)


@app.post("/api/path/prepare")
def api_path_prepare():
    """Write and verify questions for topics that have none (tools/learner/generate.py, in the background).
    Uses Claude usage, so it only ever runs when the student asks for it."""
    b = request.get_json(force=True) or {}
    module = str(b.get("module", ""))
    topics = [str(t) for t in (b.get("topics") or [])][:8]
    if not topics or module not in learner_model()["modules"]:
        abort(400, "Name a module and up to 8 topics.")
    if module in _bank_jobs:
        return jsonify({"ok": True, "already": True, "topics": _bank_jobs[module]["topics"]})
    _bank_jobs[module] = {"topics": topics, "started": time.time()}

    def work():
        try:
            with (STATE / "bank-gen.log").open("a", encoding="utf-8") as log:
                subprocess.run([sys.executable, str(VAULT / "tools" / "learner" / "generate.py"), "--module", module,
                                "--topics", ";".join(topics)], stdout=log, stderr=subprocess.STDOUT, cwd=VAULT, timeout=3600)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            _bank_jobs.pop(module, None)

    threading.Thread(target=work, daemon=True).start()
    return jsonify({"ok": True, "topics": topics})


@app.post("/api/drill/answer")
def api_drill_answer():
    b = request.get_json(force=True) or {}
    try:
        r = question_bank.mark(VAULT, str(b["module"]), str(b["id"]), str(b.get("choice", "")), str(b.get("confidence", "")),
                               float(b["seconds"]) if b.get("seconds") else None,
                               "diagnostic" if b.get("mode") == "diagnostic" else "drill")
    except (KeyError, StopIteration):
        abort(404, "That question isn't in the bank.")
    tick_lectures_cleared(str(b["module"]), r["concepts"][0])
    t = learner_model()["topics"].get(r["concepts"][0], {})
    if t.get("now") is not None:
        r |= {"estimate": round(100 * t["now"]), "low": round(100 * t["low"]), "high": round(100 * t["high"])}
    return jsonify(r)


@app.post("/api/algo/new")
def api_algo_new():
    """A trace or complexity question with its answer computed from the lecture code (kept here, not sent)."""
    b = request.get_json(force=True) or {}
    kind = b.get("kind") if b.get("kind") in ("trace", "growth") else "trace"
    alg = b.get("alg") if b.get("alg") in algo_practice.CONCEPTS else None
    return jsonify(algo_practice.new_question(VAULT, kind, alg))


@app.post("/api/algo/check")
def api_algo_check():
    b = request.get_json(force=True) or {}
    try:
        steps = [s for s in str(b.get("steps", "")).splitlines() if s.strip()]
        r = algo_practice.mark(VAULT, str(b["id"]), steps, str(b.get("answer", "")), str(b.get("confidence", "")),
                               float(b["seconds"]) if b.get("seconds") else None)
    except (KeyError, FileNotFoundError):
        abort(404, "That question was already answered or doesn't exist: get a new one.")
    record("algorithms", f"Algorithms practice: {r['marks']}/{r['of']}", algo_practice.LOG, ("dsa",))
    return jsonify(r)


# ---------------------------------------------------------------- careers: video-interview practice, online tests
@app.get("/api/careers/questions")
def api_careers_questions():
    """The question bank, plus questions tailored to a firm/role (Careers/Tailored questions.md, by a Claude job)."""
    qs = [{"category": c, "question": q, "assessing": a} for c, q, a in careers.QUESTIONS]
    f = VAULT / careers.ROOT / "Tailored questions.md"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            m = re.match(r"- \[(.+?)\] (.+?) — (.+)$", line)
            if m:
                qs.insert(0, {"category": m[1], "question": m[2], "assessing": m[3], "tailored": True})
    return jsonify(qs)


@app.post("/api/careers/metrics")
def api_careers_metrics():
    b = request.get_json()
    return jsonify(careers.metrics(str(b.get("text", "")), float(b.get("seconds") or 0), float(b.get("limit") or 0)))


TAILOR = """Write video-interview practice questions for the student, tailored to: {target}.
Research the firm and the programme on the web (its careers pages, its stated values/competencies, what its first-round video interviews are known to ask, recent news). Then write 10 questions a candidate could realistically be asked, mixing motivation (why this firm/programme, using real facts about it), competency (teamwork, resilience, leadership…, in the firm's own competency language if it publishes one), and commercial awareness about the firm.
Append them to `Careers/Tailored questions.md` (create it with a `# Tailored interview questions` heading if missing) under a `## {target} ({date})` heading, one per line, EXACTLY in this format so the hub can read them:
- [<category>] <question> — <what the interviewer is assessing>
Reply with the questions and the 3-5 facts about the firm worth knowing before the interview, each with its source link."""

OA = """Write a practice online-assessment test for the student (spring weeks, internships): {kind_name}, {n} questions, {minutes} minutes{firm}.
Match the real test style (SHL / Cut-e / Talent Q / Cappfinity type). {style}
Write it as JSON to `{path}` with EXACTLY this shape:
{{"title": "...", "kind": "{kind}", "minutes": {minutes}, "created": "{date}", "instructions": "<one or two lines, as the real test words them>",
 "questions": [{{"question": "...", "data": "<optional: the table/passage/scenario as markdown>", "options": ["...", "..."], "answer": "<exactly one of the options>", "explanation": "<why, with the working>"}}]}}
Questions that share a table or passage repeat it in "data". Make difficulty realistic (some hard), distractors plausible, and every answer unambiguous.
Then run `python tools/careers.py check "{path}"` and fix anything it reports until it prints OK.{verify}
Reply in one line: what the test covers. Don't reveal the answers."""
OA_STYLE = {
    "numerical": "Each question gives a data table (markdown) or figures and asks a percentage, ratio, change, currency conversion or estimate; 4-5 options; a calculator is allowed.",
    "verbal": "Each question gives a short business-style passage and a statement; options are exactly [\"True\", \"False\", \"Cannot say\"], judged ONLY on the passage.",
    "logical": "Text-only inductive/deductive reasoning: number and letter sequences, rules from examples, syllogisms; 4-5 options.",
    "sjt": "Each question is a realistic workplace scenario for an intern/analyst; options are 4 possible actions; the answer is the MOST effective one, explained against typical firm values (integrity, teamwork, client focus, ownership).",
}


@app.post("/api/careers/tailor")
def api_careers_tailor():
    target = " ".join(str(request.get_json().get("target", "")).split())[:120]
    if not target:
        abort(400, "Say which firm and programme, e.g. 'Goldman Sachs Spring into Engineering'.")
    return jsonify({"job": start_job(f"Interview questions: {target[:40]}", TAILOR.format(target=target, date=dt.date.today()),
                                     kind="careers", context="careers")})


@app.post("/api/careers/oa")
def api_careers_oa():
    b = request.get_json()
    kind = str(b.get("kind", ""))
    if kind not in careers.TEST_KINDS:
        abort(400, "unknown test type")
    n, minutes = min(max(int(b.get("n") or 12), 4), 30), min(max(int(b.get("minutes") or 15), 3), 60)
    firm = " ".join(str(b.get("firm", "")).split())[:80]
    path = f"Careers/Tests/{dt.datetime.now():%Y-%m-%d %H%M} {careers.TEST_KINDS[kind]}.json"
    prompt = OA.format(kind_name=careers.TEST_KINDS[kind], kind=kind, n=n, minutes=minutes, path=path, date=dt.date.today(),
                       firm=f", in the style {firm} uses" if firm else "", style=OA_STYLE[kind],
                       verify=" For numerical questions, compute every answer with Python before writing it." if kind == "numerical" else "")
    return jsonify({"job": start_job(f"{careers.TEST_KINDS[kind]} test", prompt, kind="careers", context="careers"), "path": path})


_CV_JOB: dict = {}


@app.get("/api/cv")
def api_cv():
    """Tailored CVs made so far, whether the student's CV profile is filled in, and a CV being made."""
    import cv
    prof = cv.profile_sections(cv.profile(VAULT))
    return jsonify({"cvs": cv.listing(VAULT), "profile": cv.PROFILE.as_posix(), "profile_filled": bool(prof.get("Name")),
                    "evidence": len(cv.evidence(VAULT)), "job": _CV_JOB.get("state")})


@app.post("/api/cv/make")
def api_cv_make():
    """A CV tailored to the role, from the evidence bank only (tools/cv.py: one Opus call, then the no-invention gate)."""
    import cv
    b = _pb()
    role, title = str(b.get("role", "")).strip(), str(b.get("title", "")).strip()
    if not role:
        return jsonify({"error": "Paste the job advert or describe the role first."})
    if _CV_JOB.get("state", {}).get("running"):
        return jsonify({"error": "A CV is already being made."})

    def work():
        try:
            _CV_JOB["state"] = {"running": False, **cv.make(VAULT, role, title)}
        except Exception as e:
            _CV_JOB["state"] = {"running": False, "error": str(e)[:300]}
    _CV_JOB["state"] = {"running": True}
    threading.Thread(target=work, daemon=True, name="cv").start()
    return jsonify({"started": True})


@app.get("/api/careers/tests")
def api_careers_tests():
    return jsonify(careers.tests(VAULT))


@app.get("/api/careers/test")
def api_careers_test():
    p = safe_path(request.args["path"])
    if not (rel(p).startswith("Careers/Tests/") and p.suffix == ".json" and p.exists()):
        abort(404)
    return jsonify(careers.public(json.loads(p.read_text(encoding="utf-8"))))


@app.post("/api/careers/test/submit")
def api_careers_test_submit():
    b = request.get_json()
    p = safe_path(str(b["path"]))
    if not (rel(p).startswith("Careers/Tests/") and p.suffix == ".json" and p.exists()):
        abort(404)
    r = careers.mark(VAULT, rel(p), list(b.get("answers") or []), float(b.get("seconds") or 0))
    t = json.loads(p.read_text(encoding="utf-8"))
    record("careers", f"{careers.TEST_KINDS.get(t['kind'], t['kind'])} test: {r['score']}% ({len(r['review'])} questions)", r["note"])
    return jsonify(r)


CARD_CHECK_SCHEMA = {"type": "object", "required": ["verdict", "grade", "feedback"], "properties": {
    "verdict": {"type": "string", "enum": ["correct", "partly", "wrong"]},
    "grade": {"type": "string", "enum": ["again", "hard", "good", "easy"]},
    "missing": {"type": "string"}, "feedback": {"type": "string"}}}
CARD_CHECK_SYSTEM = ("You check a student's SPOKEN answer to a flashcard (a speech transcript: ignore filler words and small "
                     "transcription slips, but not wrong terms or numbers) against the card's answer, which is from their "
                     "lecture notes and is the standard. verdict: correct (has every key point of the card's answer, wording "
                     "may differ), partly (some key points right, some missing or vague), wrong (missing the key point or says "
                     "something false). grade (FSRS): easy = correct, complete and confident; good = correct; hard = partly; "
                     "again = wrong. missing: the exact key points they left out or got wrong, quoting the card. feedback: "
                     "one or two short sentences to the student, specific, no praise padding.")


def check_spoken(q: str, a: str, said: str) -> dict:
    """A quick, cheap check of a spoken flashcard answer: Haiku, no tools, the card's own answer as the standard."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("not run in tests")
    cmd = [CLAUDE, "-p", "--model", "haiku", "--output-format", "json", "--json-schema", json.dumps(CARD_CHECK_SCHEMA),
           "--system-prompt", CARD_CHECK_SYSTEM, "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence"]
    r = subprocess.run(cmd, input=f"Card question: {q}\nCard answer: {a}\nStudent said: {said}", capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120, cwd=tempfile.gettempdir())
    out = json.loads(r.stdout)
    if out.get("is_error"):
        raise RuntimeError(out.get("result") or "Claude error")
    return out.get("structured_output") or json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))


@app.post("/api/srs/check-spoken")
def api_srs_check_spoken():
    b = request.get_json()
    said = " ".join(str(b.get("said", "")).split())
    if not said:
        abort(400, "Nothing was said.")
    try:
        return jsonify(check_spoken(str(b["q"]), str(b["a"]), said))
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError, AttributeError) as e:
        abort(502, f"Couldn't check it just now ({str(e)[:120]}): compare with the answer and grade it yourself.")


# ---------------------------------------------------------------- spaced repetition (FSRS) over the same cards
def deck() -> "srs.Deck":
    return srs.Deck(VAULT)


@app.get("/api/srs/queue")
def api_srs_queue():
    d = deck()
    pr = {c["name"]: priority(c) for c in concepts()}
    q = d.queue(request.args.get("module", ""), pr)
    for c in q["cards"][:30]:
        c["preview"] = d.preview(c["id"])
    q["cards"] = q["cards"][:30]
    q["settings"] = d.state["settings"]
    return jsonify(q)


@app.post("/api/srs/review")
def api_srs_review():
    b = request.get_json()
    d = deck()
    card = next((c for c in d.scan() if c["id"] == b["id"]), None) or abort(404, "card no longer exists in the notes")
    r = d.review(card, b["grade"], b["review_id"])
    if b["grade"] == "again" and not r.get("duplicate"):
        mistake_log.card_miss(VAULT, card["path"], card["q"], card.get("a", ""))   # misses are mistakes (and Gaps lines)
    if r.get("leech"):
        flagged(card, "leech: forgotten 6+ times, so rewrite or split it, or revisit the source")
    try:   # today's reviews: one line in today's Obsidian journal note (which topics, how many forgotten)
        journal_cards_today()
    except Exception as e:  # noqa: BLE001  (the record must never break reviewing)
        print("journal:", e)
    return jsonify(r)


def journal_cards_today():
    """Today's flashcard reviews as one line in today's journal note (Progress/flashcards/reviews.jsonl is the data)."""
    import collections
    f = VAULT / "Progress" / "flashcards" / "reviews.jsonl"
    rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()] if f.exists() else []
    undone = {x.get("review_id") for x in rows if x.get("type") == "undo"}
    today = dt.date.today()
    mine = [x for x in rows if x.get("type") == "review" and x.get("review_id") not in undone
            and dt.datetime.fromisoformat(x["ts"]).astimezone().date() == today]
    if not mine:
        return
    topics = collections.Counter(Path(x.get("after", {}).get("path", "")).stem for x in mine if x.get("after", {}).get("path"))
    top = ", ".join(f"[[{t}]]" for t, _ in topics.most_common(4))
    again = sum(1 for x in mine if x.get("grade") == "again")
    journal.log(VAULT, "cards", f"Reviewed {len(mine)} flashcard{'s' * (len(mine) != 1)} ({again} forgotten)"
                + (f": {top}" if top else ""), key="cards-reviewed")


@app.post("/api/srs/undo")
def api_srs_undo():
    last = deck().undo()
    return jsonify({"undone": bool(last), "card": last and last["card"]})


def flagged(card: dict, reason: str):
    f = VAULT / "Progress" / "flashcards" / "Flagged cards.md"
    if not f.exists():
        f.write_text("# Flagged flashcards\n\nCards to rewrite, split or check against the source. Fix them in the linked note.\n\n", encoding="utf-8")
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"- [ ] {dt.date.today()} [[{Path(card['path']).stem}]]: “{card['q'][:100]}” ({reason})\n")


@app.post("/api/srs/flag")
def api_srs_flag():
    b = request.get_json()
    d = deck()
    card = next((c for c in d.scan() if c["id"] == b["id"]), None) or abort(404)
    if b.get("suspend") is not None:
        d.set_flag(card["id"], suspended=bool(b["suspend"]))
    if b.get("report"):
        d.set_flag(card["id"], reported=b["report"])
        flagged(card, b["report"])
    return jsonify({"ok": True})


@app.get("/api/srs/stats")
def api_srs_stats():
    return jsonify(deck().stats())


@app.post("/api/srs/settings")
def api_srs_settings():
    b = request.get_json()
    d = deck()
    for k in ("new_per_day", "reviews_per_day"):
        if k in b:
            d.state["settings"][k] = max(0, min(999, int(b[k])))
    d._save()
    return jsonify(d.state["settings"])


@app.get("/api/proposals")
def api_proposals():
    items = proposals.pending(VAULT, request.args.get("module", ""))
    return jsonify(sorted(items, key=lambda i: (i["module"], i["note"], i["created"])))


@app.post("/api/proposals/decide")
def api_proposals_decide():
    b = request.get_json()
    try:
        return jsonify(proposals.decide(VAULT, b["id"], b["action"], b.get("q"), b.get("a")))
    except KeyError:
        abort(404)


@app.post("/api/proposals/bulk")
def api_proposals_bulk():
    """Approve several at once, but only ones that passed every quality check (verdict "ok")."""
    ids = set(request.get_json()["ids"])
    done = 0
    for i in proposals.pending(VAULT):
        if i["id"] in ids and i["gate"]["verdict"] == "ok":
            proposals.decide(VAULT, i["id"], "approve")
            done += 1
    return jsonify({"approved": done})


@app.post("/api/flashcards/miss")
def api_flashcard_miss():
    """A missed flashcard is a mistake: record it on the concept so papers and the tutor can target it."""
    d = request.get_json()
    p = safe_path(d["path"])
    mistake_log.card_miss(VAULT, rel(p), d["q"], d.get("a", ""))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- API: actions
def module_or_all(m: str | None) -> str:
    return f"the {m} module" if m else "all modules"


@app.post("/api/action")
def api_action():
    d = request.get_json()
    a, m, topic = d.get("action"), d.get("module") or None, (d.get("topic") or "").strip()
    # never help with assessed coursework: check the request text, and for hints/reviews the problem's own files
    paths, text = [], f"{topic} {d.get('notes') or ''}"
    if a in ("hint", "check") and d.get("dir"):
        folder = safe_path(d["dir"])
        paths = [rel(f) for f in folder.rglob("*") if f.is_file() and ".tests" not in f.parts]
        text += " ".join(f.read_text(encoding="utf-8", errors="replace")[:20000] for f in folder.iterdir()
                         if f.is_file() and f.suffix in (".md", ".c", ".h", ".hs", ".v", ".sh", ".sql", ".py", ".java"))
    hit = guard(text, paths) if a in ("hint", "check", "problem", "teach", "paper_topic", "explainers") else None
    if hit:
        return jsonify({"job": finished_job(f"Declined: {hit['name']}", coursework_guard.decline(hit), kind=a,
                                            context=d.get("context", ""), extra={"declined": hit["name"]})})
    extra = (d.get("notes") or "").strip()
    extra = f" Extra instructions from the student: {extra}" if extra else ""
    prompts = {
        "paper_full": ("Full paper", f"Use the make-paper skill: make a FULL coverage paper for {module_or_all(m)}."),
        "paper_targeted": ("Targeted paper", f"Use the make-paper skill: make a TARGETED paper for {module_or_all(m)}."),
        "paper_topic": ("Topic paper", f"Use the make-paper skill: make a TOPIC paper on '{topic}' ({module_or_all(m)})."),
        "paper_quick": ("Quick quiz", "Use the make-paper skill: make a QUICK quiz paper (5 questions, about 15 marks, 15 minutes) on "
                                      f"{('the topic ' + repr(topic)) if topic else 'the weakest or due topics'} for {module_or_all(m)}."),
        "mark": ("Marking", f"Use the mark-paper skill to mark the paper at '{d.get('path')}'. Answers are inside the <!-- answer:ID --> blocks."),
        "problem": ("New coding problem", f"Use the code-problem skill: set a problem for {module_or_all(m)}"
                                          + (f" on '{topic}'." if topic else " on the weakest programming concept.")),
        "teach": ("Teach me", f"Use the code-problem skill in 'teach me' mode for '{topic}' ({module_or_all(m)})."),
        "check": ("Code review", f"Use the check-code skill on the problem in '{d.get('dir')}'. Also read its .runs.log "
                                 "(the student's test-run history) and log any repeated mistake in the concept's ## Gaps."),
        "hint": ("Hint", f"Using the check-code rules, give ONE next hint (no solution) for the problem in '{d.get('dir')}', "
                         "based on the student's current solution file. Only update `attempts`; change nothing else. "
                         "Your reply is shown to the student as the hint: write only the hint itself, with no notes about "
                         "files you updated, attempt counts, or what you didn't do."),
        "inbox": ("Process inbox", "Use the study-lecture skill to process ONLY these new files in '00 Inbox/': "
                  + ", ".join(f"'{n}'" for n in inbox_files()) + ". Leave anything else alone (the hub files these away "
                  "into '00 Inbox/.processed/' afterwards, so don't delete them). Photos of handwritten answers: mark them "
                  "(Mastery rules) and save the feedback; slides: notes as the skill says."),
        "explainers": ("Find explainers", f"Use the topic-explainers skill for '{topic}' ({module_or_all(m)})."),
        "weekly": ("Weekly review", "Run the weekly-review skill."),
        "notes_sheet": ("Notes sheet advice", f"The {m or 'Mathematics A'} exam allows {SHEET_SIDES.get(m or 'Mathematics A', 'one A4 sheet')} of "
                        "notes, which the student writes themselves. Advise what earns a place on it; do NOT write the sheet. Use "
                        "their evidence first: `python tools/mistakes.py list --open`, the module's results and weak topics "
                        f"(`python tools/snapshot.py --module \"{m or 'Mathematics A'}\"`), its `Exam blueprint.md`, and their "
                        f"current sheet if `{sheet_path(m or 'Mathematics A')}` exists. Then for each suggestion (rules they misapply, "
                        "definitions they confuse, notation conventions, syntax and type signatures easy to mix up) check the lecture "
                        f"wording with ONE `python tools/ask_course.py --module \"{m or 'Mathematics A'}\" --many ...` call and cite "
                        "file + page. Rank by marks at stake, say what to leave OFF (things they reliably know), and keep it to "
                        "what fits."),
        "notes_sheet_draft": ("Notes sheet draft", f"Write a ready-to-print DRAFT exam notes sheet for {m or 'Mathematics A'} "
                        f"({SHEET_SIDES.get(m or 'Mathematics A', 'one A4 sheet')} allowed) to `{sheet_draft_path(m or 'Mathematics A')}`, "
                        "replacing any earlier draft. It is a starting point the student edits into their own sheet "
                        f"(`{sheet_path(m or 'Mathematics A')}`, never touch that one). Pick the highest-yield content for a "
                        "MULTIPLE-CHOICE exam, using `Exam blueprint.md` for the question split and style: definitions and rules "
                        "that decide between options, syntax and type signatures, worked patterns, classic traps; then add the "
                        "student's own weak spots and open mistakes (`python tools/snapshot.py`, `python tools/mistakes.py list "
                        "--open`). Check every fact with `ask_course.py --many` (batches of 4) and put a short citation (file p.N) "
                        "after each line. Dense Markdown: headings per area, tables and code blocks, no prose; at most ~900 "
                        "words per A4 side. Frontmatter: `tags: [notes-sheet, draft]`, `module:`, `updated:` today. End with "
                        "`## Left off` (what they reliably know, so it doesn't need space). Reply with a 3-line summary."),
    }
    if a not in prompts:
        abort(400, "unknown action")
    title, prompt = prompts[a]
    if a.startswith("paper_") or a == "problem":   # an outline the student reviewed first (tools/outline.py)
        import outline
        rows = _approved_outline(d, m, {"paper_quick": 5, "problem": 3}.get(a)) if m else None
        if rows:
            prompt += outline.as_prompt(rows)
    if topic:
        title += f": {topic}"
    if m:
        title += f" · {m}"
    return jsonify({"job": start_job(title, vault_context_for(d, a, topic, m) + prompt + extra, kind=a,
                                     context=d.get("context", ""),
                                     extra={"inbox_files": inbox_files()} if a == "inbox" else None)})


LEVEL_MODES = ("auto", "teach", "deep", "socratic", "worked", "exam", "misconception", "revise", "teachback")


def level_context(msg: str, module: str, topic: str, mode: str) -> str:
    """The 0-5 skill map for the topics this message is about, and any topic due an unannounced re-test: computed
    from the evidence (tools/learner/level.py), so the tutor reads levels instead of deciding them."""
    if mode not in LEVEL_MODES:
        return ""
    try:
        m = learner_model()
        levels = m["levels"]
        names = [n for n in ([topic] if topic else []) + topic_history.concepts_in(msg) if n in levels]
        names = list(dict.fromkeys(names + [p for n in names for p in m["topics"][n]["prereqs"]]))[:10]
        out = ""
        if names:
            out += "(Skill levels 0-5, computed from their marked answers; never state a different one:\n" \
                + learn_level.skill_map(levels, names, topic if topic in levels else "") + ")\n"
        due = learn_level.retests(m, levels, module or (m["topics"][names[0]]["module"] if names else ""), exclude=tuple(names[:1]))
        if due and mode in ("socratic", "revise", "teach", "auto"):
            out += "(Re-tests due, to slip in unannounced when there is a natural gap: " + "; ".join(
                f"{r['topic']} (level {r['level']}, last checked {r['days']} days ago)" for r in due) + ")\n"
        return out
    except Exception:
        return ""


def topic_history_for(text: str, module: str = "") -> str:
    """Past answers, mistakes and flashcard misses on the topics this text is about, so explanations build on them."""
    try:
        names = topic_history.concepts_in(text)
        if not names:   # no topic named exactly: use the closest topic notes in the vault
            names = [h["name"] for h in vault_index.search(text, module, k=2, kinds=("topic",))]
        return topic_history.history(names)
    except Exception:
        return ""


def vault_context_for(d: dict, action: str, topic: str, module: str | None) -> str:
    """The most relevant notes from the Obsidian vault, put in front of the job so it always starts from them
    (the student's notes, past answers, chats and mistakes on these topics)."""
    if action in ("inbox", "weekly", "sync"):
        return ""
    terms = [topic, d.get("notes") or ""]
    for key, name in (("dir", "README.md"), ("path", "")):
        if d.get(key):
            try:
                f = safe_path(d[key]) / name if name else safe_path(d[key])
                meta = load(f).metadata
                terms += [" ".join(links_in(meta.get("concepts"))), f.parent.name if name else f.stem,
                          " ".join(Path(str(x)).stem for x in meta.get("topics") or [])]
            except Exception:
                pass
    q = " ".join(t for t in terms if t).strip() or (module or "")
    if not q:
        return ""
    hist = topic_history_for(q, module or "") if action in ("teach", "hint", "check", "problem", "paper_topic") else ""
    return vault_index.context(q, module or "") + hist


def checklist_for(d: dict) -> str:
    """Teach me / Deep understanding on a topic must cover every item of its concept note (student, 2026-12-07: an
    explanation skipped sort/uniq/wc -l, then Test me asked about them)."""
    topic = str(d.get("topic") or "")
    if (d.get("mode") or "") not in ("teach", "deep") or not topic.endswith(".md"):
        return ""
    try:
        c = note_items.checklist_prompt(Path(topic).stem, VAULT)
    except Exception:
        return ""
    return f"({c})\n" if c else ""


@app.post("/api/chat")
def api_chat():
    d = request.get_json()
    chat_id = d.get("chat_id") or uuid.uuid4().hex[:8]
    prev = sorted([j for j in JOBS.values() if j.get("chat_id") == chat_id], key=lambda j: j["started"])
    resume = next((j["session_id"] for j in reversed(prev) if j.get("session_id")), None)
    msg = d["message"].strip()
    focus = d.get("module")
    hit = guard(msg)
    if hit:
        jid = finished_job(msg[:60], coursework_guard.decline(hit), kind="chat", context=f"chat:{chat_id}",
                           extra={"chat_id": chat_id, "user_message": msg, "declined": hit["name"]})
        return jsonify({"job": jid, "chat_id": chat_id})
    mode = TUTOR_MODES.get(d.get("mode") or "auto", "")
    soon = [f"{d['module']}: {d['name']} in {d['days']} days" for d in upcoming_deadlines(modules())
            if not focus or d["module"] == focus]
    try:
        who = learner_profile.profile(VAULT, focus or "", soon)
    except Exception:
        who = ""
    prompt = (f"(Student profile{' for ' + focus if focus else ''}:\n{who})\n" if who else "") \
        + vault_index.context(msg, focus or "") + topic_history_for(msg, focus or "") \
        + level_context(msg, focus or "", str(d.get("topic") or ""), d.get("mode") or "auto") \
        + (f"({mode})\n" if mode else "") + (f"(Module in focus: {focus}.) " if focus else "") \
        + (f"({str(d['about'])[:6000]})\n" if d.get("about") else "") + checklist_for(d) + msg
    note = None
    if d.get("note_task"):    # a roadmap task's chat: kept in its note (created on the first message)
        note = rel(roadmap_note(str(d["note_task"]), create=True))
    elif d.get("note_teachback"):   # a teach-back: kept in Teach-backs/<Topic>.md, linked to the topic's note
        note = rel(teachback_note(str(d["note_teachback"])))
    elif d.get("note_interview"):   # an interview answer: kept in Careers/Interview practice/
        note = rel(careers.interview_note(VAULT, str(d["note_interview"])[:200]))
    elif (str(d.get("note") or "").startswith(("Projects/", "Coding/", "Library/Notes/")) or
          re.fullmatch(r"Modules/[^/]+/Annotations/[^/]+[.]md", str(d.get("note") or ""))) and str(d["note"]).endswith(".md"):
        note = rel(safe_path(str(d["note"])))
    if note and note.startswith("Coding/"):   # a practice problem: the coach starts from its Obsidian note + coding profile
        ws = safe_path(note).parent
        prompt = practice_log.context(VAULT, ws) + PRACTICE_COACH.format(dir=rel(ws)) + prompt
    jid = start_job(msg[:60], prompt, kind="chat", context=f"chat:{chat_id}", resume=resume,
                    system="tutor", chat_id=chat_id, on_done="append_chat_transcript",
                    extra={"user_message": msg, "note": note, "deep": bool(d.get("deep")), "mode": d.get("mode") or "auto",
                           # the topic it explains: given by the topic page, else kept from earlier in this chat, else named
                           "topic": topic_for(msg, str(d.get("topic") or "")) if d.get("topic") else
                           next((j["topic"] for j in reversed(prev) if j.get("topic")), "") or topic_for(msg) or
                           next((t for j in reversed(prev) if (t := topic_for(j.get("user_message", "")))), "")})
    first = prev[0] if prev else None
    JOBS[jid]["chat_file"] = first["chat_file"] if first else f"{dt.datetime.now():%Y-%m-%d %H%M} {slug(msg, 40)}"
    JOBS[jid]["user_message"] = msg
    return jsonify({"job": jid, "chat_id": chat_id})


@app.get("/api/jobs")
def api_jobs():
    ctx = request.args.get("context")
    js = sorted(JOBS.values(), key=lambda j: j["started"], reverse=True)
    if ctx:
        js = [j for j in js if j.get("context") == ctx]
    return jsonify([{k: v for k, v in j.items() if k not in ("log", "stream", "prompt")}
                    | {"last": (j["log"][-1] if j["log"] else "")} for j in js][:40])


@app.post("/api/job/<jid>/followup")
def api_job_followup(jid):
    """A follow-up question on a finished job (code review, hint, marking): it resumes that job's Claude session,
    so the answer builds on the feedback already given instead of starting cold."""
    j = JOBS.get(jid) or abort(404)
    q = (request.get_json().get("question") or "").strip()
    if not q:
        abort(400, "empty question")
    hit = guard(q)
    if hit:
        return jsonify({"job": finished_job(f"Declined: {hit['name']}", coursework_guard.decline(hit), kind="followup",
                                            context=j.get("context", ""), extra={"declined": hit["name"], "parent": jid})})
    rules = ("(Follow-up from the student on the feedback above. Answer it directly and briefly. Same rules as before: "
             "this is their practice code, so explain and give hints in increasing order; don't write the solution or "
             "edit their files unless they've attempted it and say 'show solution'. If they show they've understood or "
             "fixed something themselves, record skill evidence as before.)\n\n")
    new = start_job(f"Follow-up: {q[:50]}", rules + q, kind="followup", context=j.get("context", ""),
                    resume=j.get("session_id"), extra={"user_message": q, "parent": jid, "deep": bool(j.get("deep"))})
    return jsonify({"job": new})


@app.post("/api/job/<jid>/cancel")
def api_job_cancel(jid):
    """Stop a running job (a message sent by mistake): its Claude process and anything it started are ended, and
    nothing is saved to the chat transcript or journal. Files it already changed can still be put back with Undo."""
    j = JOBS.get(jid) or abort(404)
    if j.get("status") != "running":
        return jsonify({"ok": False, "status": j.get("status")})
    j["cancelled"] = True
    pid = j.get("pid")
    if pid:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        else:
            try:
                os.killpg(pid, 15)
            except OSError:
                pass
    save_jobs()
    return jsonify({"ok": True})


@app.post("/api/job/<jid>/retry")
def api_job_retry(jid):
    j = JOBS.get(jid) or abort(404)
    if j["kind"] == "sync":
        return api_sync()
    new = start_job(j["title"], j["prompt"], j["kind"], j.get("context", ""), resume=j.get("resume"),
                    system=j.get("system"), chat_id=j.get("chat_id"), on_done=j.get("on_done"),
                    extra={k: j[k] for k in ("user_message", "chat_file", "tools", "deep") if k in j})
    j["retried_as"] = new
    save_jobs()
    return jsonify({"job": new})


@app.post("/api/job/<jid>/undo")
def api_job_undo(jid):
    """Put back every file this job changed (files edited since are left alone and listed)."""
    j = JOBS.get(jid) or abort(404)
    if j.get("status") == "running":
        abort(409, "still running")
    if j.get("undone"):
        return jsonify({"restored": [], "skipped": [], "already": True})
    if not (j.get("before") and j.get("after")):
        abort(400, "This job ran before version history existed, so it can't be undone automatically.")
    r = HISTORY.undo(j["before"], j["after"], j["title"])
    j["undone"] = {"at": time.time(), **r}
    save_jobs()
    return jsonify(r)


@app.post("/api/job/<jid>/delete")
def api_job_delete(jid):
    """Remove an entry from Activity. Its changes stay; use Undo first if you want them gone."""
    j = JOBS.pop(jid, None) or abort(404)
    if j.get("status") == "running":
        JOBS[jid] = j
        abort(409, "still running")
    (JOB_LOGS / f"{jid}.jsonl").unlink(missing_ok=True)
    save_jobs()
    return jsonify({"ok": True})


@app.get("/api/job/<jid>")
def api_job(jid):
    if jid not in JOBS:
        abort(404)
    return jsonify({k: v for k, v in JOBS[jid].items() if k != "prompt"})


@app.post("/api/save")
def api_save():
    """Save any AI / NotebookLM answer into the vault (Saved/) with concept links, so it's recalled later."""
    d = request.get_json()
    title = slug(d.get("title") or d["content"].split("\n")[0], 70)
    f = VAULT / "Saved" / f"{dt.date.today()} {title}.md"
    f.parent.mkdir(exist_ok=True)
    i = 2
    while f.exists():
        f = f.with_name(f"{dt.date.today()} {title} ({i}).md")
        i += 1
    body = autolink(d["content"].strip())
    f.write_text(f"---\ntags: [saved]\nsource: {d.get('source', 'claude')}\nmodule: {d.get('module', '')}\n"
                 f"saved: {dt.datetime.now():%Y-%m-%d %H:%M}\n---\n# {title}\n\n{body}\n", encoding="utf-8")
    return jsonify({"path": rel(f)})


@app.get("/api/saved")
def api_saved():
    files = sorted((VAULT / "Saved").glob("*.md"), reverse=True) if (VAULT / "Saved").exists() else []
    return jsonify([{"name": p.stem, "path": rel(p)} for p in files[:50]])


@app.post("/api/sync")
def api_sync():
    ai = bool((request.get_json(silent=True) or {}).get("ai"))   # notes / deepen / re-verify call Claude: only on request
    if any(j["kind"] == "sync" and j["status"] == "running" for j in JOBS.values()):
        return jsonify({"running": True})
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "title": "Check for new course material", "kind": "sync", "context": "sync",
                 "status": "running", "started": time.time(), "finished": None, "log": [], "stream": "",
                 "result": "", "changed": []}

    def go():
        p = subprocess.Popen(["uv", "run", str(VAULT / "tools" / "sync_materials.py")] + (["--ai"] if ai else []), cwd=VAULT,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for line in p.stdout:
            if line.strip():
                JOBS[jid]["log"].append(line.strip()[:200])
        p.wait()
        JOBS[jid]["status"] = "done" if p.returncode == 0 else "error"
        JOBS[jid]["result"] = "\n".join(JOBS[jid]["log"][-8:])
        JOBS[jid]["finished"] = time.time()
        save_jobs()

    threading.Thread(target=go, daemon=True).start()
    return jsonify({"job": jid})


# ---------------------------------------------------------------- labs, doable in the Code section
# Each lab / problem sheet with programming in it becomes one Practice problem (code-problem skill, lab mode):
# the sheet's own questions, a starter, tests. Made one at a time from a queue, so the usage limit isn't hit at once.
LABS_STATE = STATE / "labs.json"
LAB_QUEUE: list[str] = []
LAB_LOCK = threading.Lock()
LAB_WORKER = {"on": False}


def labs_state() -> dict:
    try:
        return json.loads(LABS_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_lab_state(path: str, **v):
    d = labs_state()
    d[path] = {**d.get(path, {}), **v, "at": f"{dt.datetime.now():%Y-%m-%d %H:%M}"}
    STATE.mkdir(exist_ok=True)
    LABS_STATE.write_text(json.dumps(d, indent=1), encoding="utf-8")


def all_labs() -> list[dict]:
    """Every released lab and problem sheet, in the order they're done, with whether it can be done in Code yet."""
    st, probs = labs_state(), problems()
    running = {j.get("lab") for j in JOBS.values() if j.get("kind") == "lab" and j["status"] == "running"}
    langs = {m["name"]: (m.get("language") or "") for m in modules()}
    out = []
    for m in sorted(x for x in langs if langs[x].strip()):   # maths worksheets stay pen-and-paper on their own page
        for s in reading_order(m):
            if s["kind"] != "worksheet":
                continue
            mine = [{"dir": x["dir"], "name": x["name"], "status": x["status"]} for x in probs if x.get("lab") == s["path"]]
            state = ("ready" if mine else "running" if s["path"] in running else "queued" if s["path"] in LAB_QUEUE
                     else "paper" if not langs[m].strip() else st.get(s["path"], {}).get("state", "todo"))
            out.append({"module": m, "name": s["name"], "path": s["path"], "lecture": s.get("lecture", ""),
                        "solutions": s.get("solutions"), "problems": mine, "state": state,
                        "why": "maths: on paper" if not langs[m].strip() else st.get(s["path"], {}).get("why", "")})
    return out


def lab_sheet_text(path: str) -> str:
    f = safe_path(path)
    if f.suffix == ".md":
        return f.read_text(encoding="utf-8", errors="replace")[:30000]
    return problem_sheets.sheet_text(path) or ""


def start_lab_job(lab: dict) -> str | None:
    hit = guard(f"{lab['name']} {lab_sheet_text(lab['path'])[:20000]}", [lab["path"]])
    if hit:
        set_lab_state(lab["path"], state="assessed", why=f"assessed coursework ({hit['name']})")
        return None
    sol = f" Its official solutions are in '{lab['solutions']}': use them only to check your tests." if lab.get("solutions") else ""
    prompt = (f"Use the code-problem skill in LAB MODE: make the lab sheet '{lab['path']}' ({lab['name']}, done after the "
              f"lecture '{lab['lecture']}', module {lab['module']}) doable in the Code section.{sol}")
    return start_job(f"Lab for Code: {lab['name']} · {lab['module']}", vault_context_for({"path": lab["path"]}, "problem", lab["name"], lab["module"]) + prompt,
                     kind="lab", context="labs", on_done="lab_done", extra={"lab": lab["path"]})


def lab_done(job: dict):
    if any(x.get("lab") == job["lab"] for x in problems()):
        set_lab_state(job["lab"], state="ready")
    elif "NO-CODE" in job.get("result", ""):
        why = job["result"].split("NO-CODE", 1)[1].lstrip(": ").splitlines()[0][:160]
        set_lab_state(job["lab"], state="assessed" if why.lower().startswith("assessed") else "paper", why=why)


def lab_worker():
    while True:
        with LAB_LOCK:
            path = LAB_QUEUE[0] if LAB_QUEUE else None
            if not path:
                LAB_WORKER["on"] = False
                return
        lab = next((x for x in all_labs() if x["path"] == path), None)
        jid = start_lab_job(lab) if lab and lab["state"] in ("queued", "todo") else None
        while jid and JOBS[jid]["status"] == "running":
            time.sleep(4)
        with LAB_LOCK:
            if path in LAB_QUEUE:
                LAB_QUEUE.remove(path)
            if jid and JOBS[jid]["status"] == "error" and re.search(r"limit|usage", JOBS[jid].get("result", ""), re.I):
                LAB_QUEUE.clear()   # the usage limit: stop here; the rest can be set up later


@app.get("/api/labs")
def api_labs():
    return jsonify({"labs": all_labs(), "queue": list(LAB_QUEUE)})


@app.post("/api/labs/prepare")
def api_labs_prepare():
    """Queue labs to be made doable in Code: `paths`, or every one not done yet (`all`)."""
    d = request.get_json() or {}
    labs = all_labs()
    want = [x["path"] for x in labs if x["state"] == "todo" and (d.get("all") or x["path"] in (d.get("paths") or []))]
    if d.get("retry"):   # a lab marked pen-and-paper by mistake
        want += [p for p in d.get("paths") or [] if any(x["path"] == p and x["state"] == "paper" for x in labs)]
    with LAB_LOCK:
        for p in want:
            if p not in LAB_QUEUE:
                LAB_QUEUE.append(p)
        start = not LAB_WORKER["on"] and LAB_QUEUE and not os.environ.get("PYTEST_CURRENT_TEST")
        if start:
            LAB_WORKER["on"] = True
    if start:
        threading.Thread(target=lab_worker, daemon=True).start()
    return jsonify({"queued": want, "queue": list(LAB_QUEUE)})


MATERIAL_SOURCES = {
    "Computer Architecture": ("Unit site", "https://cs-uob.github.io/COMS10015/"),
    "Software Tools": ("Unit repo on GitHub", "https://github.com/cs-uob/software-tools"),
    "Imperative and Functional Programming": ("Unit site + Blackboard", "https://uob-coms10016.github.io/2026/"),
    "Mathematics A": ("Unit site + SharePoint", "https://cs-uob.github.io/COMS10014/materials.html"),
}


@app.get("/api/material-status")
def api_material_status():
    """Is each module's material current? When the sync last checked the unit sites, what came in or changed, what's
    held back until its week, and whether a Bristol sign-in is needed."""
    sync = {}
    try:
        sync = json.loads((STATE / "sync.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    notes, last = sync.get("notes", []), sync.get("last_run")
    added = sync.get("added", [])
    held_root = STATE / "held-until-released" / "Modules"
    reached = schedule.released_week()
    nxt = schedule.week_start(reached + 1) - schedule.RELEASE_LEAD
    try:   # the per-lecture pipeline's "ready" lines (flow/pipeline.py)
        from flow import pipeline
        ready = pipeline.notices(VAULT)
    except Exception:
        ready = []
    mods = []
    for m in sorted(p.parent.name for p in (VAULT / "Modules").glob("*/_Overview.md")):
        mine = [n for n in notes if n.startswith(m) or (m.split()[0] in n and "sign-in" in n)]
        signin = any("sign-in" in n or "sign in" in n for n in mine)
        lecs = lectures(m)
        held = [f for f in (held_root / m).rglob("*") if f.is_file()] if (held_root / m).exists() else []
        held_lecs = sorted(f.stem for f in held if f.parent.name == "Lectures" and f.suffix == ".md")
        src = VAULT / "Modules" / m / "Sources"
        recent = [a for a in added if a.get("module") == m
                  and (src / a["file"].replace(" (updated)", "")).exists()][-6:][::-1]   # not ones held for a later week
        label, url = MATERIAL_SOURCES.get(m, ("Unit site", ""))
        mods.append({
            "module": m, "source": label, "url": url,
            "status": "signin" if signin else ("error" if mine else ("ok" if last else "unknown")),
            "problem": mine[0] if mine else "",
            "newest": lecs[-1]["name"] if lecs else "", "lectures": len(lecs),
            "held": len(held), "held_next": held_lecs[:3],
            "ready": [r for r in ready if r["module"] == m][:4],
            "recent": [{"file": a["file"].split("/")[-1].replace(" (updated)", ""), "date": a.get("date", "")[:16],
                        "updated": "(updated)" in a["file"]} for a in recent],
        })
    running = any(j["kind"] == "sync" and j["status"] == "running" for j in JOBS.values())
    return jsonify({"last_run": last, "running": running, "week": reached, "next_release": nxt.isoformat(),
                    "every": "2 hours", "modules": mods, "notes": [n for n in notes if not any(n.startswith(x["module"]) for x in mods)],
                    "can_sign_in": sys.platform == "win32"})


@app.post("/api/sign-in")
def api_sign_in():
    """Open the Bristol sign-in window (tools/fetch_uni.py) on this PC, then re-check every module once it's done."""
    if sys.platform != "win32":
        return jsonify({"error": "Sign in from the PC the hub runs on."}), 400
    cmd = r"uv run tools\fetch_uni.py && uv run tools\sync_materials.py"
    subprocess.Popen(["cmd", "/c", f"title Bristol sign-in & {cmd} & echo. & echo All done, you can close this window. & pause"],
                     cwd=VAULT, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    return jsonify({"ok": True})


# ---------------------------------------------------------------- your own notes → a separate "My notes" notebook
MY_NOTES = STATE / "my_notes.json"   # {module: {"notebook": id, "sources": {note path: source id}}}


@app.post("/api/nlm/push")
def api_nlm_push():
    """Send one of the student's notes to NotebookLM, into a per-module "My notes" notebook. It is kept apart from
    the lecturers' notebook so course-fact checks only ever cite lecturer material. Re-sending replaces the old copy."""
    p = safe_path(request.get_json()["path"])
    if p.suffix != ".md" or not p.exists():
        abort(400, "only notes can be sent")
    parts = p.relative_to(VAULT).parts
    module = parts[1] if parts[0] == "Modules" else (load(p).get("module") or "General")
    reg = json.loads(MY_NOTES.read_text(encoding="utf-8")) if MY_NOTES.exists() else {}
    m = reg.setdefault(module, {"notebook": None, "sources": {}})
    if not m["notebook"]:
        r = subprocess.run([NOTEBOOKLM, "create", f"My notes: {module}", "--json"], capture_output=True, text=True, encoding="utf-8")
        found = re.search(r'"id":\s*"([^"]+)"', r.stdout)
        if not found:
            abort(502, "Couldn't create the notebook. Is NotebookLM signed in?")
        m["notebook"] = found.group(1)
    nb, key = m["notebook"], rel(p)
    if m["sources"].get(key):   # replace the previous copy so edits don't use up the 100-source limit
        subprocess.run([NOTEBOOKLM, "source", "delete", m["sources"][key], "-n", nb, "--yes"], capture_output=True, text=True)
    if len(m["sources"]) >= 98 and key not in m["sources"]:
        abort(409, "This module's My notes notebook is full (100 sources).")
    r = subprocess.run([NOTEBOOKLM, "source", "add", str(p), "-n", nb, "--json"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    sid = re.search(r'"(?:source_id|id)":\s*"([^"]+)"', r.stdout)
    if r.returncode != 0 or not sid:
        abort(502, "NotebookLM didn't accept it: " + (r.stdout + r.stderr).strip()[-200:])
    m["sources"][key] = sid.group(1)
    MY_NOTES.write_text(json.dumps(reg, indent=1), encoding="utf-8")
    return jsonify({"notebook": nb, "url": f"https://notebooklm.google.com/notebook/{nb}", "module": module})


@app.get("/api/nlm/status")
def api_nlm_status():
    try:
        r = subprocess.run([NOTEBOOKLM, "auth", "check", "--json"], capture_output=True, text=True, timeout=60)
        return jsonify({"ok": '"ok"' in r.stdout})
    except Exception:
        return jsonify({"ok": False})


@app.post("/api/upload")
def api_upload():
    inbox = VAULT / "00 Inbox"
    saved = []
    for f in request.files.getlist("files"):
        name = Path(f.filename).name
        if name:
            f.save(inbox / name)
            saved.append(name)
    return jsonify({"saved": saved, "waiting": len(inbox_files())})


# ---------------------------------------------------------------- Flow (the one-page learning flow; logic in tools/flow/)
def flow_modules() -> list[dict]:
    """Modules Flow can teach, most urgent exam first (dates from Progress/cram.json, then _Overview deadlines)."""
    cfg = cram.load_settings(VAULT).get("modules", {})
    today = dt.date.today().isoformat()
    out = []
    for m in modules():
        if not list((VAULT / "Modules" / m["name"] / "Concepts").glob("*.md")):
            continue
        c = cfg.get(m["name"], {})
        exam = str(c.get("real_exam") or c.get("exam") or "")[:10]
        if not exam:
            exam = min((str(d.get("date"))[:10] for d in m["deadlines"] if isinstance(d, dict) and str(d.get("date", ""))[:10] >= today),
                       default="")
        out.append({"name": m["name"], "exam": exam if exam >= today else "", "enabled": c.get("enabled", True) is not False})
    out.sort(key=lambda r: (not r["enabled"], not r["exam"], r["exam"] or "9999", r["name"]))
    return out


@app.get("/api/flow/modules")
def api_flow_modules():
    mods = flow_modules()
    return jsonify({"modules": mods, "default": mods[0]["name"] if mods else ""})


@app.get("/api/flow/overview")
def api_flow_overview():
    return jsonify(flow_session.overview(VAULT, request.args.get("module", "")))


@app.post("/api/flow/next")
def api_flow_next():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.next_card(VAULT, str(b.get("module", "")), b.get("topic") or None))


@app.post("/api/flow/taught")
def api_flow_taught():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.taught(VAULT, str(b.get("module", "")), str(b.get("card_id", ""))))


@app.post("/api/flow/testout")
def api_flow_testout():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.testout(VAULT, str(b.get("module", "")), str(b.get("topic", "")), bool(b.get("take"))))


TIMED = ("/api/flow/study/next", "/api/flow/study/advance", "/api/flow/answer", "/api/flow/study/worksheet-")


def _warm_flow():
    """At start: build the lecture plans and today's plan in the background, so the first card doesn't wait for them."""
    def run():
        try:
            from flow import planner
            planner.today(VAULT)
        except Exception as e:
            print("flow: warm-up:", e)
        try:   # Practice: the K-map templates need sympy, which takes ~15 s to import cold
            from flow import templates as _tpl
            _tpl.all_templates()
        except Exception as e:
            print("flow: templates warm-up:", e)
        try:   # Today (Flow's first tab): the learner model and review queue, ~10 s cold
            from flow import today as _today
            _today.blocks(VAULT)
        except Exception as e:
            print("flow: today warm-up:", e)
    threading.Thread(target=run, daemon=True, name="flow-warm").start()


@app.before_request
def _flow_timing_begin():
    if request.path.startswith(TIMED):
        from flow import planner, timing
        planner.STALE_S = 600   # Enter never waits for the day plan: the last one (same day, < 10 min) while a new one is built
        timing.instrument()
        timing.begin()


@app.after_request
def _flow_timing_end(resp):
    if request.path.startswith(TIMED):
        from flow import timing
        timing.end(VAULT, request.path)
    return resp


@app.post("/api/flow/study/next")
def api_flow_study_next():
    """Study mode: the next card (module 'auto' = the planner picks; a module name pins it)."""
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.next_card(VAULT, str(b.get("module", "auto") or "auto"), bool(b.get("resume")), str(b.get("topic") or ""),
                                   str(b.get("idea") or ""), bool(b.get("unpin"))))


@app.post("/api/flow/study/stop-new")
def api_flow_study_stop_new():
    """Settings: a module's stop-new time ("2026-12-16T21:00", "off", or "" for the default: the night before)."""
    import cram
    from flow import planner
    b = request.get_json(force=True) or {}
    m, v = str(b.get("module", "")), str(b.get("value", "")).strip()
    if v and v.lower() != "off":
        try:
            dt.datetime.fromisoformat(v)
        except ValueError:
            return jsonify({"error": "Use a date and time like 2026-12-16T21:00, or Off."}), 400
    cram.save_settings({"modules": {m: {"stop_new": v.lower() if v.lower() == "off" else v}}}, VAULT)
    planner._memo.clear()
    return jsonify({"ok": True, "stop_new": {k: str(x.get("stop_new", "")) for k, x in planner.settings(VAULT)["modules"].items()}})


@app.get("/api/flow/read")
def api_flow_read():
    """A topic's note in Read mode: its spans in note order, each idea's check straight after its last span."""
    from flow import reader
    return jsonify(reader.read_view(VAULT, request.args.get("module", ""), request.args.get("topic", "")))


@app.post("/api/flow/read/seen")
def api_flow_read_seen():
    from flow import reader
    b = request.get_json(force=True) or {}
    return jsonify(reader.seen(VAULT, str(b.get("module", "")), str(b.get("topic", "")), str(b.get("sid", ""))))


@app.post("/api/flow/read/check")
def api_flow_read_check():
    from flow import reader
    b = request.get_json(force=True) or {}
    return jsonify(reader.read_check(VAULT, str(b.get("module", "")), str(b.get("topic", "")), str(b.get("idea", ""))))


@app.post("/api/flow/undo")
def api_flow_undo():
    """U: take back the last answer (a misclick or a held Enter); the card can be answered again."""
    from flow import undo
    r = undo.undo(VAULT, str((request.get_json(force=True) or {}).get("card_id", "")))
    return jsonify(r), (404 if r.get("error") else 200)


@app.post("/api/flow/override")
def api_flow_override():
    """I: "I was right": the marker was wrong. Re-recorded as right and logged to Progress/flow/overrides.jsonl."""
    from flow import undo
    b = request.get_json(force=True) or {}
    r = undo.override(VAULT, str(b.get("card_id", "")), bool(b.get("correct", True)))
    return jsonify(r), (404 if r.get("error") else 200)


@app.post("/api/flow/reflect")
def api_flow_reflect():
    """The student's own words on a misconception or a confident error (optional): saved on the mistake record."""
    import mistakes
    b = request.get_json(force=True) or {}
    try:
        m = mistakes.reflect(VAULT, str(b.get("id", "")), str(b.get("thought", "")), str(b.get("because", "")),
                             str(b.get("check", "")), skip=bool(b.get("skip")))
    except StopIteration:
        return jsonify({"error": "no such mistake"}), 404
    try:
        mistakes.top_traps(VAULT, exam_at={k: (v.isoformat(timespec="minutes") if v else "") for k, v in
                                           ((mm, __import__("flow.planner", fromlist=["exam_dt"]).exam_dt(VAULT, mm))
                                            for mm in {m.get("module", "")}) if v})
    except Exception as e:
        print("top traps:", e)
    return jsonify({"ok": True, "id": m["id"]})


@app.get("/api/flow/source")
def api_flow_source():
    """The Source drawer: an idea's exact lines in the note (highlighted) and the slide pages it came from."""
    from flow import reader
    a = request.args
    return jsonify(reader.source(VAULT, a.get("module", ""), a.get("idea", ""), a.get("file", ""), int(a.get("page", "0") or 0)))


@app.get("/api/flow/slide.png")
def api_flow_slide_png():
    from flow import reader
    a = request.args
    f = reader.slide_png(VAULT, a.get("path", ""), int(a.get("page", "1") or 1), int(a.get("w", "900") or 900), a.get("crop") == "1")
    if not f:
        abort(404)
    return send_from_directory(f.parent, f.name, max_age=86400)


@app.get("/api/flow/resolve")
def api_flow_resolve():
    """Where an old Study Hub link goes now (every hit is logged, so unused old pages can be retired later)."""
    from flow import reader
    old = request.args.get("hash", "")
    new = reader.resolve(VAULT, old)
    reader.log_hit(VAULT, old, new)
    return jsonify({"href": new})


@app.post("/api/flow/fix")
def api_flow_fix():
    """One-tap fix for an audit problem: a gap becomes an idea; no_teach / no_check / changed regenerate the idea."""
    from flow import coverage
    b = request.get_json(force=True) or {}
    r = coverage.fix(VAULT, str(b.get("module", "")), str(b.get("topic", "")), str(b.get("kind", "")), str(b.get("ref", "")))
    if r.get("ok"):
        threading.Thread(target=lambda: coverage.build(VAULT, str(b.get("module", ""))), daemon=True).start()
    return jsonify(r)


@app.get("/api/flow/audit")
def api_flow_audit():
    from flow import coverage
    m = request.args.get("module", "")
    cov = coverage.build(VAULT, m)
    a = coverage.audit(VAULT, m, cov)
    pcts = [t["pct"] for t in cov["topics"].values()]
    return jsonify(a | {"pct": round(sum(pcts) / max(1, len(pcts)))})


@app.get("/api/flow/exam")
def api_flow_exam():
    """The Exam drawer: each module's personal mock (Generate once unlocked, Start when ready)."""
    out = []
    for m in MOCK_MODULES:
        s = mock_state(m)
        try:
            g = mock_design.learnt(VAULT, m)
        except Exception:
            g = {"ok": False, "studied": 0, "total": 0}
        out.append({"module": m, "state": s, "unlocked": g.get("ok", False), "studied": g.get("studied"), "total": g.get("total")})
    return jsonify(out)


@app.get("/api/flow/topics")
def api_flow_topics():
    """Every topic of each exam module in course order, with its status, why it is where it is, and links."""
    from flow import study
    return jsonify(study.topics_view(VAULT, request.args.get("module", "*")))


@app.post("/api/flow/topics/skip")
def api_flow_topics_skip():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.topic_skip(VAULT, str(b.get("module", "")), str(b.get("topic", "")), str(b.get("reason", ""))) | {"undo": "/api/flow/topics/unskip"})


@app.post("/api/flow/topics/unskip")
def api_flow_topics_unskip():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.topic_skip(VAULT, str(b.get("module", "")), str(b.get("topic", "")), undo=True))


@app.post("/api/flow/topics/catchup")
def api_flow_topics_catchup():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.catch_up(VAULT, str(b.get("module", "")), str(b.get("topic", ""))))


@app.post("/api/flow/variant")
def api_flow_variant():
    """S / E / W / D on an explain card: {card_id, kind, n} -> ready chunks or a job to poll."""
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.variant(VAULT, str(b.get("card_id", "")), str(b.get("kind", "")), int(b.get("n") or 0)))


@app.get("/api/flow/variant/job")
def api_flow_variant_job():
    from flow import explain
    return jsonify(explain.variant_job(request.args.get("job", "")))


@app.post("/api/flow/study/advance")
def api_flow_study_advance():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.advance(VAULT, str(b.get("card_id", "")), b.get("seconds")))


@app.post("/api/flow/study/worksheet-solution")
def api_flow_ws_solution():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_solution(VAULT, str(b.get("card_id", "")), str(b.get("typed", ""))))


@app.post("/api/flow/study/worksheet-markboard")
def api_flow_ws_markboard():
    """Mark my board: the worksheet whiteboard marked against the official solution (after Show answer)."""
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_markboard(VAULT, str(b.get("card_id", "")), str(b.get("png", ""))))


@app.post("/api/flow/study/worksheet-mark")
def api_flow_ws_mark():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_mark(VAULT, str(b.get("card_id", "")), str(b.get("mark", "")), str(b.get("mine", ""))))


@app.post("/api/flow/study/worksheet-open")
def api_flow_ws_open():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_open(VAULT, str(b.get("module", "")), str(b.get("sheet", "")), bool(b.get("redo"))))


@app.post("/api/flow/study/worksheet-skip")
def api_flow_ws_skip():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_skip(VAULT, str(b.get("card_id", ""))))


@app.post("/api/flow/study/worksheet-park")
def api_flow_ws_park():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.worksheet_park(VAULT, str(b.get("card_id", ""))))


@app.get("/api/flow/ws/img")
def api_flow_ws_img():
    """A crop of the worksheet page (k=q: the question; k=s: its official solution, only after Show answer)."""
    from flow import study
    png = study.worksheet_image(VAULT, request.args.get("card_id", ""), request.args.get("k", "q"), int(request.args.get("i", "0") or 0))
    if not png:
        abort(404)
    return Response(png, mimetype="image/png", headers={"Cache-Control": "no-store"})


def _xboard_file(key: str) -> Path:
    import re as _re
    return VAULT / ".hub" / "flow" / "boards" / (_re.sub(r"[^\w.-]", "_", key)[:120] + ".excalidraw")


@app.get("/api/flow/xboard")
def api_flow_xboard_get():
    f = _xboard_file(request.args.get("key", ""))
    try:
        return jsonify({"scene": json.loads(f.read_text(encoding="utf-8"))})
    except (OSError, ValueError):
        return jsonify({"scene": None})


@app.post("/api/flow/xboard")
def api_flow_xboard_save():
    """Auto-save of a worksheet question's Excalidraw scene (one file per question, .hub/flow/boards/)."""
    if (request.content_length or 0) > BOARD_MAX:
        abort(413, "Board too large")
    b = request.get_json(force=True) or {}
    scene = b.get("scene") or {}
    if not b.get("key") or not isinstance(scene.get("elements"), list):
        abort(400, "not an Excalidraw scene")
    f = _xboard_file(str(b["key"]))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"type": "excalidraw", "version": 2, "source": "study-hub-flow", "elements": scene["elements"],
                             "appState": {"viewBackgroundColor": (scene.get("appState") or {}).get("viewBackgroundColor", "#ffffff")},
                             "files": scene.get("files") or {}, "notes": str(scene.get("notes", ""))[:20000]}), encoding="utf-8")
    return jsonify({"ok": True})


@app.get("/api/flow/board")
def api_flow_board_get():
    import re as _re
    key = _re.sub(r"[^\w.-]", "_", request.args.get("key", ""))[:120]
    f = VAULT / ".hub" / "flow" / "boards" / f"{key}.json"
    try:
        return jsonify(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return jsonify({"strokes": []})


@app.post("/api/flow/board/save")
def api_flow_board_save():
    import re as _re
    b = request.get_json(force=True) or {}
    key = _re.sub(r"[^\w.-]", "_", str(b.get("key", "")))[:120]
    if not key:
        return jsonify({"ok": False})
    f = VAULT / ".hub" / "flow" / "boards" / f"{key}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"strokes": b.get("strokes") or []}), encoding="utf-8")
    return jsonify({"ok": True})


@app.post("/api/flow/study/self-mark")
def api_flow_self_mark():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.self_mark(VAULT, str(b.get("card_id", "")), bool(b.get("correct"))))


@app.get("/api/flow/grader-status")
def api_flow_grader_status():
    from flow import session as fs
    return jsonify({"paused": fs.grader_paused()})


@app.post("/api/flow/study/undefer")
def api_flow_study_undefer():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.undefer(VAULT, str(b.get("module", "")), str(b.get("topic", "")), str(b.get("iid", ""))))


@app.post("/api/flow/study/skip-card")
def api_flow_study_skip_card():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.skip_card(VAULT, str(b.get("card_id", ""))))


@app.post("/api/flow/study/explain-now")
def api_flow_study_explain_now():
    from flow import study
    return jsonify(study.explain_now(VAULT, peek=bool((request.get_json(silent=True) or {}).get("peek"))))


@app.get("/api/flow/ai/usage")
def api_flow_ai_usage():
    from flow import usage_guard
    return jsonify(usage_guard.status(VAULT))


@app.post("/api/flow/ai/pause")
def api_flow_ai_pause():
    from flow import usage_guard
    usage_guard.set_paused(VAULT, bool((request.get_json(silent=True) or {}).get("paused")))
    return jsonify(usage_guard.status(VAULT))


@app.post("/api/flow/study/skip")
def api_flow_study_skip():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.skip(VAULT, str(b.get("card_id", ""))))


@app.post("/api/flow/study/break")
def api_flow_study_break():
    from flow import study
    b = request.get_json(force=True) or {}
    return jsonify(study.take_break(VAULT, str(b.get("action", "end"))))


@app.get("/api/flow/study/plan")
def api_flow_study_plan():
    from flow import study
    return jsonify(study.plan_view(VAULT))


@app.get("/api/flow/study/overview")
def api_flow_study_overview():
    from flow import study
    return jsonify(study.overview(VAULT))


@app.post("/api/flow/answer")
def api_flow_answer():
    b = request.get_json(force=True) or {}
    secs = b.get("seconds")
    return jsonify(flow_session.answer(VAULT, str(b.get("module", "")), str(b.get("card_id", "")),
                                       b["answer"] if isinstance(b.get("answer"), (list, dict)) else str(b.get("answer", "")),
                                       float(secs) if secs not in (None, "") else None, str(b.get("confidence", "")),
                                       bool(b.get("asked")), not b.get("nowait")))


# ---------------------------------------------------------------- Flow Practice (term-time qbank)
def _pb():
    return request.get_json(force=True, silent=True) or {}


@app.get("/api/flow/practice/setup")
def api_flow_practice_setup():
    from flow import practice
    return jsonify(practice.setup(VAULT))


@app.post("/api/flow/practice/preview")
def api_flow_practice_preview():
    from flow import practice
    b = _pb()
    return jsonify(practice.preview(VAULT, str(b.get("module", "")), str(b.get("scope", "week")), b.get("topics") or None,
                                    str(b.get("filter", "unused"))))


@app.post("/api/flow/practice/start")
def api_flow_practice_start():
    from flow import practice
    b = _pb()
    return jsonify(practice.start(VAULT, str(b.get("module", "")), str(b.get("scope", "week")), int(b.get("n") or 20),
                                  str(b.get("mode", "tutor")), str(b.get("filter", "unused")), b.get("topics") or None))


@app.post("/api/flow/practice/check")
def api_flow_practice_check():
    """A lesson's check action: 3 questions on the topic as an ordinary Practice block."""
    from flow import practice
    b = _pb()
    return jsonify(practice.start_check(VAULT, str(b.get("module", "")), str(b.get("topic", "")), int(b.get("n") or 3),
                                        str(b.get("idea", ""))))


@app.get("/api/flow/lesson")
def api_flow_lesson():
    """What Watch it plays for a topic: its current AI lesson, else the note walkthrough; with the note's blocks."""
    from flow import lesson_dsl
    a = request.args
    from flow import lesson_gen
    out = lesson_dsl.for_topic(VAULT, a.get("module", ""), a.get("topic", ""))
    if not out:
        return jsonify({"error": "No lesson for that topic (is it a topic of this module?)."}), 404
    from flow import practice, lesson_voice
    vs = lesson_voice.voices(VAULT)
    voice = a.get("voice") if a.get("voice") in vs else (lesson_voice.DEFAULT if lesson_voice.DEFAULT in vs else "")
    vstate = lesson_voice.annotate(VAULT, out, voice) if voice else {}
    return jsonify(out | {"job": lesson_gen.status(VAULT, a.get("module", ""), a.get("topic", "")),
                          "can_make": practice.FINISHED_DEFAULT.get(a.get("module", "")) != "all" and a.get("module") != "Library",
                          "voices": vs, "voice": vstate})


@app.post("/api/flow/voice/ensure")
def api_flow_voice_ensure():
    """Make the lesson's narration in a custom voice (background, CPU only), nearest the given scene first."""
    from flow import lesson_dsl, lesson_voice
    b = _pb()
    les = lesson_dsl.for_topic(VAULT, str(b.get("module", "")), str(b.get("topic", "")))
    if not les:
        return jsonify({"error": "no lesson"}), 404
    return jsonify(lesson_voice.ensure(VAULT, les, str(b.get("voice") or lesson_voice.DEFAULT), int(b.get("scene") or 0)))


@app.get("/api/flow/voice/ready")
def api_flow_voice_ready():
    from flow import lesson_voice
    a = request.args
    voice = a.get("voice", "")
    if not lesson_voice.VOICE_RE.match(voice):
        abort(400)
    return jsonify(lesson_voice.ready(VAULT, voice, [i for i in a.get("ids", "").split(",") if re.fullmatch(r"[0-9a-f]{16}", i)][:200]))


@app.get("/api/flow/voice/<voice>/<lid>.ogg")
def api_flow_voice_clip(voice, lid):
    from flow import lesson_voice
    if not lesson_voice.VOICE_RE.match(voice) or not re.fullmatch(r"[0-9a-f]{16}", lid):
        abort(404)
    f = lesson_voice.clip(VAULT, voice, lid)
    if not f.exists():
        abort(404)
    resp = send_from_directory(f.parent, f.name, mimetype="audio/ogg")
    resp.headers["Cache-Control"] = "max-age=604800"   # a clip's id is a hash of its text: it never changes
    return resp


@app.post("/api/flow/lesson/build")
def api_flow_lesson_build():
    """Make the topic's AI lesson (grounded, quote-checked) in the background; the next topic follows if the budget allows."""
    from flow import lesson_gen
    b = _pb()
    plan = b.get("scenes") if isinstance(b.get("scenes"), list) else None
    return jsonify(lesson_gen.build_async(VAULT, str(b.get("module", "")), str(b.get("topic", "")), scenes_plan=plan))


@app.post("/api/flow/lesson/plan")
def api_flow_lesson_plan():
    """The lesson's proposed scenes (one Sonnet call) for review before the scenes are written."""
    from flow import lesson_gen
    b = _pb()
    try:
        return jsonify(lesson_gen.plan(VAULT, str(b.get("module", "")), str(b.get("topic", ""))))
    except lesson_gen.Refused as e:
        return jsonify({"error": str(e)})


@app.get("/api/flow/lesson/status")
def api_flow_lesson_status():
    from flow import lesson_gen
    a = request.args
    return jsonify(lesson_gen.status(VAULT, a.get("module", ""), a.get("topic", "")))


@app.post("/api/flow/practice/next")
def api_flow_practice_next():
    from flow import practice
    return jsonify(practice.next_card(VAULT))


@app.post("/api/flow/practice/answer")
def api_flow_practice_answer():
    from flow import practice
    b = _pb()
    secs = b.get("seconds")
    given = b["answer"] if isinstance(b.get("answer"), (list, dict)) else str(b.get("answer", ""))
    return jsonify(practice.answer(VAULT, str(b.get("card_id", "")), given, float(secs) if secs not in (None, "") else None,
                                   str(b.get("confidence", "")), bool(b.get("asked")), float(b.get("notes_s") or 0)))


@app.post("/api/flow/practice/stop")
def api_flow_practice_stop():
    from flow import practice
    return jsonify(practice.stop(VAULT))


@app.post("/api/flow/practice/mark")
def api_flow_practice_mark():
    from flow import practice
    b = _pb()
    return jsonify(practice.toggle_mark(VAULT, str(b.get("card_id", "")), str(b.get("key", ""))))


@app.post("/api/flow/practice/notes-time")
def api_flow_practice_notes_time():
    from flow import practice
    return jsonify(practice.notes_time(VAULT, float(_pb().get("seconds") or 0)))


@app.get("/api/flow/practice/stats")
def api_flow_practice_stats():
    from flow import practice
    return jsonify(practice.stats(VAULT, request.args.get("module", ""), int(request.args.get("days") or 7)))


@app.post("/api/flow/practice/reveal")
def api_flow_practice_reveal():
    """A worksheet question's solution, after the confidence tap (Practice self-marks worksheets)."""
    from flow import practice
    d = request.get_json(silent=True) or {}
    return jsonify(practice.reveal(VAULT, d.get("card_id", ""), d.get("confidence", "")))


@app.post("/api/flow/loop/start")
def api_flow_loop_start():
    """A lecture-loop block in Practice: closeout | relearn | prime | quiz (flow/loop.py)."""
    from flow import loop
    d = request.get_json(silent=True) or {}
    kind = d.get("kind", "")
    if kind not in ("closeout", "relearn", "prime", "quiz") or not d.get("module"):
        return jsonify({"error": "kind and module needed"}), 400
    return jsonify(loop.start(VAULT, kind, d["module"], d.get("lecture", "")))


@app.post("/api/flow/lecture/attended")
def api_flow_lecture_attended():
    """Tick a lecture Attended (one tap on Today): `attended:` in its note; Studied is separate."""
    import schedule
    from flow import loop
    d = request.get_json(silent=True) or {}
    try:
        note = schedule.find_lecture(VAULT, d.get("lecture", ""))
    except Exception as e:
        return jsonify({"error": str(e)}), 404
    when = loop.set_attended(VAULT, note, bool(d.get("done", True)))
    if when:
        record("lecture-attended", f"Attended {note.stem}", link=f"[[{note.stem}]]")
    return jsonify({"lecture": note.stem, "attended": when})


@app.get("/api/flow/loop/today")
def api_flow_loop_today():
    """What the lecture loop has on today, per active unit: prime, close-outs, relearns, quiz, mock (flow/loop.py)."""
    from flow import loop, practice
    st = loop.load(VAULT)
    out = []
    for m in practice.active_modules(VAULT):
        if m["finished"]:
            continue
        name = m["name"]
        out.append({"module": name, "prime": loop.prime_next(VAULT, name, st),
                    "closeouts": loop.closeouts_due(VAULT, name, st),
                    "relearns": len(loop.relearn_due(st, loop.today(), name)),
                    "quiz_done": loop.quiz_done_this_week(st, name), "mock_due": loop.mock_due(VAULT, name),
                    "term_week": loop.term_week(VAULT, name)})
    return jsonify({"modules": out})


@app.get("/api/flow/today")
def api_flow_today():
    """Today's blocks in order with minutes (flow/today.py): Prime, Close-outs, Relearns, Review, Practice target,
    weekend quiz, coding ladder, then the mock series and tracks."""
    from flow import today
    return jsonify(today.blocks(VAULT))


@app.post("/api/mockseries/build")
def api_mockseries_build():
    """Make the series' next mock in the background (flow/mockseries.py); Today shows its progress."""
    from flow import mockseries
    m = str(_pb().get("module", ""))
    if not (VAULT / "Modules" / m).is_dir():
        return jsonify({"error": "Unknown unit."}), 400
    return jsonify({"state": mockseries.build_async(VAULT, m)})


@app.post("/api/mockseries/real")
def api_mockseries_real():
    """The held-back real paper as a markable mock (only offered in the last days before the exam)."""
    from flow import mockseries
    try:
        return jsonify(mockseries.build_real(VAULT, str(_pb().get("module", ""))))
    except RuntimeError as e:
        return jsonify({"error": str(e)})


@app.get("/api/mockseries/status")
def api_mockseries_status():
    """The series for one unit: coverage bar, next due, held-back paper (never its answers)."""
    from flow import loop, mockseries
    m = request.args.get("module", "")
    d = mockseries.load(VAULT, m)
    return jsonify({"coverage": mockseries.coverage(VAULT, m, None, d), "due": mockseries.due(VAULT, m, loop.today(), d),
                    "series": [{k: s.get(k) for k in ("n", "paper", "date", "questions", "pct", "wrong_topics")} for s in d["series"]],
                    "held_back": {"file": Path(d["held_back"]["pdf"]).name, "sat": d["held_back"].get("sat", "")} if d.get("held_back") else None})


# ---------------------------------------------------------------- Beyond-uni tracks (flow/tracks.py)
def _tracks_call(fn):
    try:
        return jsonify(fn())
    except (ValueError, RuntimeError, KeyError) as e:   # shown as a message on the page (200: the page reads it)
        return jsonify({"error": str(e).strip("'")})


@app.get("/api/tracks")
def api_tracks():
    from flow import tracks
    return jsonify(tracks.overview(VAULT))


@app.post("/api/tracks/add")
def api_tracks_add():
    from flow import tracks
    b = _pb()
    return _tracks_call(lambda: tracks.add(VAULT, str(b.get("kind", "")), str(b.get("source", "")), str(b.get("title", "")),
                                           int(b.get("weekly_min") or 0) or None))


@app.post("/api/tracks/remove")
def api_tracks_remove():
    from flow import tracks
    return _tracks_call(lambda: tracks.remove(VAULT, str(_pb().get("track", ""))) or {"ok": True})


@app.post("/api/tracks/tick")
def api_tracks_tick():
    from flow import tracks
    b = _pb()
    return _tracks_call(lambda: tracks.tick(VAULT, str(b.get("track", "")), str(b.get("unit", "")), b.get("on", True) is not False))


@app.post("/api/tracks/lesson")
def api_tracks_lesson():
    """A book unit's lesson (Library pages), made in the background."""
    from flow import tracks
    b = _pb()
    return _tracks_call(lambda: tracks.make_lesson(VAULT, str(b.get("track", "")), str(b.get("unit", ""))))


@app.post("/api/tracks/session")
def api_tracks_session():
    """Start / stop timing a track session (minutes count toward the weekly target)."""
    from flow import tracks
    b = _pb()
    if b.get("action") == "stop":
        return _tracks_call(lambda: tracks.stop_session(VAULT))
    return _tracks_call(lambda: tracks.start_session(VAULT, str(b.get("track", "")), str(b.get("unit", ""))))


@app.post("/api/tracks/weekly")
def api_tracks_weekly():
    from flow import tracks
    d = tracks.load(VAULT)
    d["weekly_min"] = max(0, min(1200, int(_pb().get("minutes") or tracks.WEEKLY_MIN)))
    tracks.save(VAULT, d)
    return jsonify({"weekly_min": d["weekly_min"]})


@app.post("/api/tracks/exercism/get")
def api_tracks_exercism_get():
    """The official Exercism CLI downloads the exercise; it opens in the workspace (editor + sandbox + coach)."""
    from flow import tracks
    b = _pb()
    return _tracks_call(lambda: tracks.exercism_get(VAULT, str(b.get("track", "")), str(b.get("unit", ""))))


@app.post("/api/tracks/exercism/submit")
def api_tracks_exercism_submit():
    from flow import tracks
    b = _pb()
    return _tracks_call(lambda: tracks.exercism_submit(VAULT, str(b.get("track", "")), str(b.get("unit", ""))))


@app.post("/api/tracks/codeforces/suggest")
def api_tracks_cf_suggest():
    """An unsolved Codeforces problem at the unit's rating (the public problem list: names and ratings only), opened
    in a workspace. Submitting stays on codeforces.com (Copy & submit)."""
    import random
    from flow import tracks
    b = _pb()

    def go():
        t = tracks.get(tracks.load(VAULT), str(b.get("track", "")))
        u = next((x for x in (t or {}).get("units", []) if x["id"] == b.get("unit")), None)
        if not u or t["kind"] != "codeforces":
            raise ValueError("No such unit.")
        ps = coding._cached(VAULT, "cf_problems.json", "https://codeforces.com/api/problemset.problems")["result"]["problems"]
        done = tracks._solved(VAULT).get("codeforces", set())
        pool = [p for p in ps if p.get("rating") == u["rating"] and f"{p['contestId']}{p['index']}" not in done]
        if not pool:
            raise ValueError("Nothing left at that rating.")
        p = random.choice(pool[:300])
        pid = f"{p['contestId']}{p['index']}"
        d = coding.workspace(VAULT, "codeforces", pid, f"{p['name']} ({p['rating']})", coding.problem_url("codeforces", pid),
                             "python", tags=p.get("tags", [])[:12])
        return {"dir": rel(d)}
    return _tracks_call(go)


@app.get("/api/flow/ladder")
def api_flow_ladder():
    """The programming ladder for one topic: traces -> Parsons -> from scratch (flow/ladder.py)."""
    from flow import ladder
    return jsonify(ladder.status(VAULT, request.args.get("module", ""), request.args.get("topic", "")))


@app.post("/api/flow/practice/show-finished")
def api_flow_practice_show_finished():
    from flow import practice
    return jsonify(practice.set_show_finished(VAULT, bool(_pb().get("on"))))


@app.post("/api/flow/review/start")
def api_flow_review_start():
    """Review: one mixed queue (due flashcards, due ideas, mistakes due a retest, unannounced retests), interleaved."""
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.review_start(VAULT, str(b.get("module", "*")) or "*"))


@app.post("/api/flow/review/next")
def api_flow_review_next():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.review_next(VAULT, str(b.get("module", "*")) or "*"))


@app.get("/api/flow/cram/setup")
def api_flow_cram_setup():
    """What Cram needs to ask: the exam date, a default bedtime (cram settings end_of_day), and the top of the ranking."""
    from flow import cram_flow
    module = request.args.get("module", "")
    eod = float(cram.load_settings(VAULT).get("end_of_day", 23.5))
    return jsonify({"module": module, "exam": str(cram_flow.exam_date(VAULT, module) or ""),
                    "bedtime": f"{int(eod):02d}:{int(round((eod % 1) * 60)):02d}", "pace": cram_flow.pace(VAULT, module),
                    "top": cram_flow.rank(VAULT, module)[:8]})


@app.post("/api/flow/cram/start")
def api_flow_cram_start():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.cram_start(VAULT, str(b.get("module", "")), int(b.get("minutes") or 60),
                                           str(b.get("bedtime", ""))))


@app.post("/api/flow/cram/next")
def api_flow_cram_next():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.cram_next(VAULT, str(b.get("module", ""))))


def _cl_modules(v) -> list[str] | None:
    """'both' / '' = every module with an exam coming; else one module name."""
    v = str(v or "")
    return None if v in ("", "both", "*") else [v]


@app.get("/api/flow/cramlearn/status")
def api_flow_cramlearn_status():
    """The exam plan (rebuilt once per study day): next topic, today's blocks, exam-ready %, lessons ready."""
    return jsonify(flow_session.cramlearn_status(VAULT, _cl_modules(request.args.get("modules")),
                                                 rebuild=request.args.get("rebuild") == "1"))


@app.get("/api/flow/cramlearn/plan")
def api_flow_cramlearn_plan():
    """The whole plan to the exams: blocks per day, switch points, shallow and skipped topics."""
    p = flow_session.cram_learn.current(VAULT, modules=_cl_modules(request.args.get("modules")))
    return jsonify({k: p.get(k) for k in ("day", "exams", "days", "today", "summary", "warnings")})


@app.post("/api/flow/cramlearn/start")
def api_flow_cramlearn_start():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.cramlearn_start(VAULT, _cl_modules(b.get("modules")), int(b.get("minutes") or 120),
                                                str(b.get("bedtime", ""))))


@app.post("/api/flow/cramlearn/next")
def api_flow_cramlearn_next():
    return jsonify(flow_session.cramlearn_next(VAULT))


@app.post("/api/flow/cramlearn/anchor")
def api_flow_cramlearn_anchor():
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.anchor_guess(VAULT, str(b.get("module", "")), str(b.get("topic", "")),
                                             str(b.get("guess", ""))))


@app.post("/api/flow/sql")
def api_flow_sql():
    """Try a query on an SQL card's tables before answering (read-only, in memory, not recorded)."""
    b = request.get_json(force=True) or {}
    return jsonify(flow_session.sql_preview(str(b.get("card_id", "")), str(b.get("query", ""))))


@app.get("/api/flow/result/<card_id>")
def api_flow_result(card_id):
    return jsonify(flow_session.result(card_id))


@app.get("/api/flow/predict")
def api_flow_predict():
    return jsonify({"answer": flow_session.predict_answer(VAULT, request.args.get("module", ""), request.args.get("card_id", ""))})


# The tests import this module: they must never pick up (and finish writing) the student's real running jobs
if not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
    restore_jobs()


# ---------------------------------------------------------------- main
def lan_ip() -> str:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--lan", action="store_true", help="listen on the local network (phone access, token required)")
    args = ap.parse_args()
    host = "127.0.0.1"
    print(f"Study Hub: http://127.0.0.1:{args.port}", flush=True)
    if args.lan:
        tok_file = STATE / "token"
        if not tok_file.exists():
            tok_file.write_text(secrets.token_urlsafe(16))
        TOKEN = tok_file.read_text().strip()
        host = "0.0.0.0"
        print(f"On your phone (same Wi-Fi): http://{lan_ip()}:{args.port}/?token={TOKEN}", flush=True)
    seed_usage_from_logs()
    threading.Thread(target=keep_models_warm, daemon=True).start()   # speech + search models stay loaded
    try:   # Flow's AI spend is counted against cram.json study.ai_daily_cap_usd. No backfill / sweep loops (2026-12-12:
        from flow import spend as _sp   # they spent the weekly usage overnight): explanations are made only while studying
        _sp.VAULT = VAULT
        from flow import usage_guard as _ug, explain as _fx2   # every Claude call goes through the guard; background is slow + capped
        _ug.VAULT = VAULT
        threading.Thread(target=_fx2.bg_loop, args=(VAULT,), daemon=True).start()
    except Exception as e:
        print("spend:", e)
    _warm_flow()
    from waitress import serve
    serve(app, host=host, port=args.port, threads=8)
