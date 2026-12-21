# Study Hub

A local-first study system for a Computer Science degree. It turns lecture slides into linked notes, schedules review with spaced repetition, writes and marks exam-style practice, and checks code in a sandbox. Every course fact is traced back to an exact page of the lecturers' own material.

It runs on one laptop: a Flask server, a plain-JavaScript front end with no build step, and an [Obsidian](https://obsidian.md) vault (markdown + front matter) as the database. AI work goes through the Claude Code CLI. Everything else is deterministic code with tests.

> This repository is the application only. My notes, answers and progress live in a separate private vault.

## What it does

**Learn**: a topic's note is split into individual ideas. Each idea is taught, then checked straight away. An idea counts as cleared after two right answers in a row. A miss brings a re-teach and a *different* question a few cards later. A boss round clears the topic.

**Review**: one interleaved queue of due flashcards, due ideas and past mistakes, each item scheduled with **FSRS** (the Free Spaced Repetition Scheduler). A mistake only counts as fixed after correct retests on two separate days.

**Practice and mocks**: question blocks drawn from a verified bank, plus parameterised question *templates* whose wrong options come from named misconceptions. A personal mock exam every few days, steered by open mistakes and coverage gaps, gives a predicted mark with a confidence range.

**Cram**: topics ranked by marks gained per minute before the exam (exam weight × gap to target ÷ time needed), timed at exam pace.

**Lessons**: "Watch it" plays a narrated lesson over the student's own note or the lecture pages, using a spotlight, a laser pointer, a KaTeX/code/chart board and captions. AI-written lessons are planned first, the student reviews the outline, and every quoted line is checked against the source.

**Coding**: problems with public and hidden tests, run in a WSL sandbox. Parsons puzzles are made from lecture code with deliberately broken lines and marked by running the reassembled program. Deeper checks use Valgrind, cppcheck, UBSan and HLint.

## Engineering highlights

- **Grounded, not made up.** Course facts come from a local page index of the lecture PDFs: pypdf → SQLite FTS5, fused with local embedding search. Every quote an AI step produces is verified word for word against the page text in one batch. Anything unverified is dropped or visibly labelled `[generated]`.
- **Gated question generation.** A bank question is admitted only after a draft, three blind solves that must agree, stem-only and distractor checks, and a final gate. Rejections are kept with reasons. Question templates must pass a 200-seed offline self-test before going live.
- **Answers marked by computation where possible.** SQL runs read-only in memory, maths is checked symbolically with SymPy, Boolean algebra is compared by truth table, traces and output are checked by execution. Only free-text answers need a model, and they get two independent votes.
- **A learner model.** Each topic gets a current estimate with a likely range, plus retention, stability and a due date. It also tracks which prerequisites to fix first and recurring mistake patterns. All of this is derived from an append-only results log and can be rebuilt.
- **Safe by default.** The server binds to localhost only, with optional token-protected LAN access. Student code runs only in the sandbox. Assessed coursework is detected and declined. A daily cap limits AI spend. Every AI job is checkpointed in git so it can be undone.
- **Local voice narration (optional).** Piper text-to-speech plus RVC voice conversion run on the CPU in an isolated environment, with a background worker that voices the nearest scene first.
- **Tested.** 670+ pytest tests across about 100 test files, a headless-browser smoke test that clicks every button on every page, and render checks.

## Tech stack

Python 3 (Flask, waitress, SQLite FTS5, SymPy, fsrs, pypdf, fastembed) · vanilla JavaScript (hash routing, Web Animations API) · KaTeX · Monaco · Excalidraw · Playwright (smoke tests) · WSL (sandbox) · Claude Code CLI (`claude -p`) · Obsidian

About 50k lines of Python and 9k lines of JavaScript.

## Layout

```
tools/
  hub/          Flask server (hub.py), static front end, FSRS scheduler, smoke tests
  flow/         Learn / Review / Cram / Practice, lessons, templates, grading, planner
  learner/      learner model, question bank, generation gate, mistake patterns
  course_index.py, ask_course.py   page index + quote verification
  mock.py, readiness.py, mistakes.py, verify_math.py, ...
  test_*.py     tests
.claude/skills/ Claude Code skills: make-paper, mark-paper, code-problem, check-code, study-lecture, ...
```

## Running it

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and (for AI features) the Claude Code CLI.

```bash
STUDY_VAULT=/path/to/your/vault uv run tools/hub/hub.py --port 8765
# then open http://127.0.0.1:8765
```

Dependencies are declared inline in each script (PEP 723), so `uv run` installs them. To run the tests:

```bash
uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with sympy --with pyyaml pytest -q tools
```

## Licence

MIT, see [LICENSE](LICENSE).

## Credits

Design tokens and motion are adapted from [OpenMAIC](https://github.com/THU-MAIC/OpenMAIC) (MIT, see `THIRD_PARTY/`). The Obsidian markdown skills are from obsidian-skills (licence included). Built with Claude Code as a pair programmer.
