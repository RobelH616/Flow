# Study Hub: architecture, data, privacy and dependencies

## Architecture (confirmed from the code)
- **Backend:** `tools/hub/hub.py`, Flask on waitress, run with `uv run` (PEP 723 inline dependencies). Local only (127.0.0.1); `--lan` adds phone access behind a random token.
- **Frontend:** `tools/hub/static/` holds plain JS (hash routing), with no build step. CDN libraries, pinned: marked 12.0.2, KaTeX 0.16.9, vis-network 9.1.9, Monaco 0.45.0, and (loaded only on the whiteboard) React 18.2.0 + Excalidraw 0.17.6.
- **Data:** the Obsidian vault itself (markdown + frontmatter). The only database is `.hub/course_index.sqlite`, a rebuildable full-text index of the lecturers' files (delete it and run `python tools/course_index.py --build` to recreate it).
- **AI:** `claude -p --model opus` runs detached, logged to `.hub/jobs/<id>.jsonl` (so jobs survive hub restarts) and billed to the logged-in claude.ai subscription (no API key). Course facts and notes come from the local page index: the matching pages are passed to a tool-less `claude -p`, and every quote is checked word-for-word against the page text. NotebookLM (unofficial `notebooklm-py` CLI, student's Google session) is optional: a fallback and for audio overviews.

## Learning loop and where each piece lives
| Feature | Code | Data |
|---|---|---|
| Lecture page index | `tools/course_index.py` (pypdf → SQLite FTS5, one row per page) | `.hub/course_index.sqlite` |
| Notes from lectures | `tools/gen_notes.py` (indexed pages → Claude → JSON → notes; NotebookLM fallback) | `Modules/*/Lectures`, `Modules/*/Concepts` |
| New material sync (8am/6pm + "Check for new slides") | `tools/sync_materials.py` | `.hub/sync.json`, `Progress/Material log.md` |
| Course facts, always checked | `tools/ask_course.py` | `Saved/Lecture checks/` (older: `Saved/NotebookLM/`), `Progress/To verify.md` |
| Papers / marking / coding problems | `.claude/skills/*` run by the hub | `Papers/`, `Practice/` |
| Flashcard scheduling (FSRS) | `tools/hub/srs.py` | `Progress/flashcards/state.json`, `reviews.jsonl` (append-only) |
| AI card proposals + quality gates | `tools/proposals.py`, `tools/cardgate.py` | `Progress/flashcards/proposals.json` |
| Whiteboards | `pageBoard` in `app.js`, `/api/board*` | `Whiteboards/*.excalidraw` (+ `.versions/`) |
| Undo for any job | `tools/hub/history.py` (local git checkpoints before/after each job) | `.git` in the vault (notes only, no PDFs; never pushed) |
| Code test sandbox | `tools/sandbox_run.sh` (WSL) | `Practice/**/.runs.log` |

## Flashcards: what was preserved, and how to roll back
- Cards are still the `Question::Answer` lines under `#flashcards` in concept notes; `:::` makes a two-way card. The scheduler never edits notes.
- Card id = hash(note path + question). Editing a question keeps its history when the answer is unchanged.
- **Rollback:** Cards → **Simple** is the original weak-topic-first mode, and it ignores scheduling. Deleting `Progress/flashcards/state.json` resets scheduling. `reviews.jsonl` keeps the full history, undo included (undo appends an `undo` line, never deletes).
- Scheduler: py-fsrs 6.3.2 default parameters, fuzzing off (deterministic), day rollover at 04:00 local, 20 new/day (adjustable), leech after 6 lapses (auto-suspended and listed in `Progress/flashcards/Flagged cards.md`).
- AI-generated cards **never enter review until approved** (Cards → New cards). Approval appends a line to the note; rejected cards are remembered and not proposed again. Cards written into notes before 2026-10-24 (an earlier version of the generator) were left as they are.

## Privacy and data flow
- **NotebookLM (Google, optional):** receives the course files the sync uploads and any questions sent to it. Nothing else from the vault is sent. Fact checks no longer go there by default.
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
| pypdf | 6.x | BSD | PDF page text for the local index | — |
| notebooklm-py | 0.8.5 | MIT | optional NotebookLM access (unofficial API, may break) | not needed: the local index does fact checks |
| flask / waitress / python-frontmatter | latest 3.x / 3.x / 1.x | BSD / ZPL / MIT | backend | — |

## Tests
```
uvx --with fsrs==6.3.2 pytest -q tools/hub/test_srs.py
uvx pytest -q tools/test_cardgate.py tools/test_proposals.py
```
