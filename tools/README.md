# Study Hub: architecture, data, privacy and dependencies

## Architecture (confirmed from the code)
- **Backend:** `tools/hub/hub.py`, Flask on waitress, run with `uv run` (PEP 723 inline dependencies). Local only (127.0.0.1); `--lan` adds phone access behind a random token.
- **Frontend:** `tools/hub/static/` holds plain JS (hash routing), with no build step. CDN libraries, pinned: marked 12.0.2, KaTeX 0.16.9, vis-network 9.1.9, Monaco 0.45.0, and (loaded only on the whiteboard) React 18.2.0 + Excalidraw 0.17.6.
- **Data:** the Obsidian vault itself (markdown + frontmatter). Databases are rebuildable indexes only: `.hub/course_index.sqlite` (the lecturers' files; `python tools/course_index.py --build`) and `.hub/vault_index.sqlite` (the vault's own notes; rebuilt automatically). Delete either to recreate it.
- **AI:** `claude -p --model opus` runs detached, logged to `.hub/jobs/<id>.jsonl` (so jobs survive hub restarts) and billed to the logged-in claude.ai subscription (no API key). Course facts and notes come from the local page index: the matching pages are passed to a tool-less `claude -p`, and every quote is checked word-for-word against the page text. NotebookLM (unofficial `notebooklm-py` CLI, student's Google session) is optional: a fallback and for audio overviews.

## Learning loop and where each piece lives
| Feature | Code | Data |
|---|---|---|
| Lecture page index | `tools/course_index.py` (pypdf → SQLite FTS5, one row per page), fused with meaning-based search from `tools/embed.py` (fastembed, local) | `.hub/course_index.sqlite` |
| Lecture release order + Previous/Next | `tools/lecture_order.py` (unit-site schedules) → `week:`/`released:`/`order:` frontmatter; `/api/sequence` | lecture notes |
| Notes from lectures | `tools/gen_notes.py` (indexed pages → Claude → JSON → notes; NotebookLM fallback) | `Modules/*/Lectures`, `Modules/*/Concepts` |
| In-depth topic notes | `tools/deepen_notes.py` (rewrites short concept notes from the lecture pages) | `Modules/*/Concepts` |
| New material sync (8am/6pm + "Check for new slides") | `tools/sync_materials.py` | `.hub/sync.json`, `Progress/Material log.md` |
| Course facts, always checked | `tools/ask_course.py` | `Saved/Lecture checks/` (older: `Saved/NotebookLM/`), `Progress/To verify.md` |
| Papers / marking / coding problems | `.claude/skills/*` run by the hub | `Papers/`, `Practice/` |
| Answer keys checked by computation | `tools/verify_math.py` (SymPy) | — |
| Deeper code checks | `tools/code_quality.py` (Valgrind, cppcheck, UBSan, HLint, iverilog in the WSL sandbox) | — |
| Mistake log (retests, repeats, categories) | `tools/mistakes.py`, Mistakes page | `Progress/mistakes.json` + `## Gaps` lines |
| Per-question results, confidence, time | `tools/results.py`, Progress page; paper page saves confidence/time | `Progress/results.jsonl`, `Papers/*/.attempts/*.json` |
| Today's plan | `tools/hub/planner.py`, Home | `Progress/planner.json` |
| Tutor modes | `TUTOR_MODES` in `hub.py` | — |
| Anki export | `tools/anki_export.py` (genanki), Flashcards → Anki deck | `Progress/flashcards/Uni Vault.apkg` (not in git) |
| Flashcard scheduling (FSRS) | `tools/hub/srs.py` | `Progress/flashcards/state.json`, `reviews.jsonl` (append-only) |
| AI card proposals + quality gates | `tools/proposals.py`, `tools/cardgate.py` | `Progress/flashcards/proposals.json` |
| Whiteboards | `pageBoard` in `app.js`, `/api/board*` | `Whiteboards/*.excalidraw` (+ `.versions/`) |
| Undo for any job | `tools/hub/history.py` (local git checkpoints before/after each job) | `.git` in the vault (notes only, no PDFs; never pushed) |
| Code test sandbox | `tools/sandbox_run.sh` (WSL) | `Practice/**/.runs.log` |
| Exam blueprints (format, topic shares, traps from the real papers) | written per module; make-paper follows them | `Modules/*/Exam blueprint.md`, `Past Papers/*/README.md` |
| Mock exams (real format, timed, locked after submit; MCQ marked instantly, no Claude) | `tools/mock.py` + `tools/mastery.py`, `/api/mock*`, Home → Mock exam | `Papers/*/<date> Mock N.md`, `.schemes/<paper> - key.json`, `results.jsonl` (source `mock`) |
| Readiness per assessment (predicted mark + Wilson range from unseen first attempts, coverage, costliest topics) | `tools/readiness.py`, Home → Exams and deadlines | `results.jsonl` |
| Daily session (cards → 5 interleaved MCQ → 1 problem) | `/api/session`, `#/session` | `Papers/Mixed/<date> Session.md` |
| Coursework guard (assessed work declined without Claude) | `tools/coursework_guard.py`, `guard()` in `hub.py` | `assessed:` in `Modules/*/_Overview.md` |
| Maths A notes-sheet advice (student writes the sheet) | `/api/notes-sheet`, `#/notes-sheet` | `Modules/Mathematics A/Notes sheet.md` |
| Study vs build time | `tools/timelog.py`, `/api/activity` heartbeat, Home | `.hub/activity.jsonl`, git history |
| Obsidian context for every job; Find (Ctrl+K) | `tools/vault_index.py` (FTS5 + backlinks), `/api/find` | `.hub/vault_index.sqlite` |
| Explanations built on past attempts | `tools/topic_history.py` | `results.jsonl`, `mistakes.json`, `reviews.jsonl` |
| One-call context for skills | `tools/snapshot.py`; `ask_course.py --many` (parallel fact checks) | — |
| Skills track (evidence-levelled) | `tools/skills.py`, `#/skills` | `Progress/skills.json`, `Progress/Skills.md` |
| Master's roadmap (AI/ML master's plan: terms, projects, reading; ticks save to the note) | `tools/roadmap.py`, `/api/roadmap*`, `#/roadmap` | `Progress/Roadmap.md` (`terms:` frontmatter sets the term dates) |
| Lecture style guides | measured from the lecturers' code | `Modules/*/Style guide.md` |
| Roadmap workspace (tasks → chat / notes / projects) | `tools/roadmap.py`, `pageRoadmap`, `/api/roadmap*` | `Progress/Roadmap.md`, `Roadmap notes/` |
| Projects (editor, sandboxed run with NumPy/Matplotlib, milestones, mentor chat) | `tools/projects.py`, `pageProject`, `/api/project*` | `Projects/<slug>/` |
| Claude usage meter | `note_usage()` in `hub.py`, `/api/usage` | `.hub/usage.jsonl` |

## Flashcards: what was preserved, and how to roll back
- Cards are still the `Question::Answer` lines under `#flashcards` in concept notes; `:::` makes a two-way card. The scheduler never edits notes.
- Card id = hash(note path + question). Editing a question keeps its history when the answer is unchanged.
- **Rollback:** Cards → **Simple** is the original weak-topic-first mode, and it ignores scheduling. Deleting `Progress/flashcards/state.json` resets scheduling. `reviews.jsonl` keeps the full history, undo included (undo appends an `undo` line, never deletes).
- Scheduler: py-fsrs 6.3.2 default parameters, fuzzing off (deterministic), day rollover at 04:00 local, 20 new/day (adjustable), leech after 6 lapses (auto-suspended and listed in `Progress/flashcards/Flagged cards.md`).
- AI-generated cards **never enter review until approved** (Cards → New cards). Approval appends a line to the note; rejected cards are remembered and not proposed again. Cards written into notes before 2026-10-24 (an earlier version of the generator) were left as they are.

## Privacy and data flow
- **NotebookLM (Google, optional):** off by default (the sync only uploads course files once `.hub/notebooklm-on` exists); receives any questions sent to it. Nothing else from the vault is sent. Fact checks no longer go there by default.
- **Claude (Anthropic):** hub jobs can read the vault (they need notes, mistakes and papers). Whiteboards are only included if the student presses "Attach to my answer". Chats are saved to `Chats/`.
- **Bristol sign-in:** a browser profile in `~/.uni-browser-profile` holds session cookies (same risk as a signed-in browser). Delete that folder to revoke it.
- **Phone access:** `--lan` only, protected by a random token in `.hub/token`.
- **Student code** runs only via `tools/sandbox_run.sh`: WSL, a throwaway copy, no network, Windows drives and `/home` hidden, CPU/memory/file/process limits. Claude's own test runs (check-code) still run directly, as before.

## Dependencies and licences
| Package | Version | Licence | Why | Removal |
|---|---|---|---|---|
| fsrs (py-fsrs) | 6.3.2 | MIT | flashcard scheduling | Simple mode needs no scheduler |
| @excalidraw/excalidraw | 0.17.6 | MIT | whiteboard | type-instead box on the board page |
| react / react-dom | 18.2.0 | MIT | required by Excalidraw (loaded only on the board page) | as above |
| monaco-editor | 0.45.0 | MIT | code editor | — |
| pytest (for WSL sandbox, in `tools/.cache/wsl-pylib`) | 8.3.3 | MIT | running Python tests inside WSL | — |
| pypdf | 6.x | BSD | PDF page text for the local index (also a hub dependency since 2026-10-27, so new Library books index) | — |
| WSL apt: ocrmypdf 16, tesseract-ocr 5 + English data, qpdf 12 (installed 2026-10-27) | Ubuntu repo | MPL-2.0 / Apache-2.0 / Apache-2.0 | text layer for scanned PDFs, so they can be searched and explained (originals kept in .hub/originals/) | wsl -u root apt remove ocrmypdf tesseract-ocr qpdf |
| pdf.js (cdnjs) | 3.11.174 | Apache-2.0 | the hub book reader | PDFs open in the browser viewer instead |
| faster-whisper + Whisper small.en model (via `uv run tools/voice.py`; model ~460 MB in the Hugging Face cache) | 1.2 / small.en | MIT / MIT | speech to text on this PC (spoken answers, teach-backs) | delete the cache folder; typing still works |
| PyAV, wordfreq (same environment) | 16+ / 3.x | BSD / Apache-2.0 (data CC-BY-SA) | decoding recordings; picking the course words to prime the model with | — |
| kepano/obsidian-skills (in `.claude/skills/`, commit 3ccff53, 2026-09-15) | 1.0.1 | MIT | Claude writes valid Obsidian Markdown, Bases and Canvas; Obsidian CLI | delete the six skill folders |
| fastembed + BAAI/bge-small-en-v1.5 | 0.4+ / v1.5 | Apache-2.0 / MIT | meaning-based page search (local, CPU) | keyword search alone still works |
| sympy | 1.13+ | BSD | computing exact answers (logic, K-maps, numbers, relations, sets) | — |
| genanki | 0.13+ | MIT | Anki export | — |
| WSL apt: valgrind, cppcheck, hlint, iverilog, sqlite3, libghc-quickcheck2-dev | Ubuntu repo | GPL / GPL / BSD / GPL / public domain / BSD | deeper code checks, Verilog and SQL problems, property tests | `wsl -u root apt remove ...` |
| WSL apt: shellcheck 0.11, clang-tidy 21, verilator 5.032 (installed 2026-10-26) | Ubuntu repo | GPL-3 / Apache-2.0 (LLVM) / LGPL-3 | shell, C and Verilog lint in `code_quality.py` (lecture-style warnings switched off) | `wsl -u root apt remove shellcheck clang-tidy verilator` |
| numpy 2.5, matplotlib, pytest 9 (Linux wheels in `tools/.cache/wsl-mllib`, via `uv pip install --target`) | 2026-10 | BSD / PSF-like / MIT | project runs in the sandbox (mounted read-only) | delete the folder |
| sqlfluff (via `uvx`, Windows) | latest 3.x | MIT | SQL lint (layout/capitalisation rules off); reads SQL only | nothing installed permanently |
| Playwright (via `uv run --with playwright`, already used by the sync) | 1.45+ | Apache-2.0 | screenshots while building; smoke tests later (Phase 4) | — |
| notebooklm-py | 0.8.5 | MIT | optional NotebookLM access (unofficial API, may break) | not needed: the local index does fact checks |
| flask / waitress / python-frontmatter | latest 3.x / 3.x / 1.x | BSD / ZPL / MIT | backend | — |

## Tests
Everything, in one command (87 tests on 2026-10-26; Git Bash):
```
uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 --with sympy pytest -q -p no:cacheprovider $(ls tools/test_*.py tools/hub/test_*.py)
```
