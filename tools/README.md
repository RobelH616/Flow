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
| Mistake log (retests, repeats, categories; since 2026-11-10 also pattern, named misconception, root concept, relapse; fixed only after correct retests on two separate days) | `tools/mistakes.py`, `tools/learner/patterns.py`, Mistakes page | `Progress/mistakes.json` + `## Gaps` lines |
| **Learner model** (per topic: estimate for today with a likely range, what was known when last tested, retention, stability, due date, fading, prerequisites to fix first; mistake patterns across topics) | `tools/learner/` (`events.py` reads the records, `model.py` estimates, `patterns.py`, `cli.py build/show/explain`); hub `learner_model()`, `/api/learner` | derived, rebuildable: `Progress/learner/model.json`, `Progress/learner/Learner model.md` |
| **Question bank + Drill** (verified MCQs picked by the learner model, marked instantly with no Claude call; placement test for untested topics) | `tools/learner/bank.py` (gate, pick, diagnostic, mark), `tools/learner/generate.py` (draft, compute, blind second solve, gate), `/api/drill/*`, `static/drill.js`, `#/drill` | `Papers/<Module>/.bank/Question bank.json` (+ `rejected.json` with reasons) |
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

## Senku: clap twice, speak, get an answer (2026-11-11) — RETIRED
**Retired 2026-11-11 (the student found it unnecessary).** Its scripts are no longer loaded (commented out in `static/index.html`), so nothing listens to the microphone, the small mic buttons are back, and its voice server (port 8767) only starts if `/api/senku/*` is called. The code, tests and the 63 MB voice in `tools/.cache/piper/` are kept; restore the two script lines to bring it back.

- `static/senku.js` + `static/clap_logic.js` (double-clap detector, tested on level traces: `node tools/hub/clap_cases_run.js`). While "Senku" at the foot of the menu shows "clap twice", the hub listens to the microphone ONLY to spot two claps (sharp, brief, broadband, 150-700 ms apart; speech, doors, typing, beeps and applause are rejected). Nothing is recorded until the panel is open and listening.
- On a double clap the panel opens and listens until you stop talking; with the panel already open, two claps mean "listen again" (and cut the voice off if it is speaking). The speech becomes text on this PC (`/api/voice/transcribe`, faster-whisper) and goes to `/api/senku/ask`: one tool-less Haiku call with the three best-matching vault notes and the last few turns (measured 5 s; the full tutor took 25-40 s and far more usage). It is the quick voice, NOT lecture-checked: it says so when a question turns on the lecturers' own definitions and points to the Tutor. Coursework is declined before any model is called. Each exchange is appended to `Chats/Senku <date>.md`.
- **Voice and manner:** Senku answers as a calm, Jarvis-like assistant with a light London turn of phrase (set in the `about` text in `senku.js`: at most a touch or two per reply, none in precise technical explanation). The reply is spoken by `/api/senku/speak` → `tools/senku_voice.py`: Piper (piper-tts 1.8.0, GPL-3.0, run as its own local program) with the British "Alan" voice (rhasspy/piper-voices `en_GB-alan-medium`, 63 MB in `tools/.cache/piper/`), kept loaded by a small server on port 8767 that starts when the panel first opens (about 8-12 s to load, then about 1-2 s a reply, roughly 300 MB of memory; `PACE` in `senku_voice.py` sets how fast it talks). If it isn't ready the page falls back to a voice installed on this PC. Online voices are never used: they would send the text to another company. To change the voice, swap `VOICE`/`BASE` in `senku_voice.py` for another Piper voice.
- While clap listening is on, the small mic buttons beside text boxes are hidden (the big record buttons for teach-backs and interviews stay). The ◉ beside Senku turns listening off and brings them back.
- Limits: tuned on synthetic traces, not on real claps in your room; it only listens while the hub is open and in front.

## Study Mode (2026-11-11)
Start it from **Today**. You commit to a time or a checklist; the hub goes full screen, breaks come round on a timer (50/10 by default), and an alarm (sound + flashing screen) starts after a grace period if you leave the window, leave full screen, leave your desk, look away, or a phone is in view. Three emergency exits a calendar month (hold the button three seconds and say why); with none left you can still leave and it is logged as over the limit.
| Part | Where |
|---|---|
| Sessions, exits, month reset, force-quit detection, stats, settings | `tools/focus.py`; data in `.hub/focus/` (`sessions.jsonl`, `current.json`, `settings.json`, `lock.json`): the hub's own data, not vault notes |
| Decisions (what counts as writing vs a phone, grace period, smoothing, head pose) | `tools/hub/static/focus_logic.js`, tested against recorded readings in `tools/hub/focus_cases.json` (`node tools/hub/focus_cases_run.js`) |
| Page: start dialog, calibration, session bar, breaks, leave detection, alarm, exit, cards on Today and Progress | `tools/hub/static/focus.js`, `/api/focus*` |
| Camera check | MediaPipe Tasks Vision 0.10.14 (Apache-2.0): face landmarker + EfficientDet-Lite0 phone detector, 29 MB in `tools/hub/static/vendor/mediapipe/` (not in git; `python tools/hub/fetch_vendor.py` re-downloads the pinned files). Runs in the page; frames are analysed and dropped; only counts, durations and the numeric readings (see "Retuned 2026-11-16") are sent to the hub on this PC |
| Window held on top, Alt+Tab / Windows key / Alt+F4 blocked during focus | `tools/hub/StudyHub.ahk` reads `.hub/focus/lock.json`; honoured only while under 15 s old, so it fails open. Ctrl+Alt+Shift+Q releases it for two minutes. Turn it off with "Keep the window on top…" in the start dialog |
- **Not prevented, only recorded:** closing the window mid-session (next time the hub opens it costs an exit, or is logged over the limit); Ctrl+Alt+Del; unplugging the camera (the check then says "no face").
- **Camera check, as tightened on 2026-11-11** (the first version let looking away and phone scrolling through): eyes count as well as the head (MediaPipe blendshapes), 20° sideways or 12° up/down from your screen pose is off the screen, looking down is a lapse unless you tick "I'll be writing by hand" for the session, a phone at 0.3 confidence counts, lapses of 1.5 s or more that end inside the grace period are counted as glances (no alarm), and the session bar shows what it is reading. Checked on real photographs (frontal, profiles, people looking down, a man on his phone) and with a real face as a live feed.
- **Fixed 2026-11-15 (the check saw nothing during a session):** the video the check reads was the calibration preview, and closing that dialog took it out of the page, which pauses it, so every reading was the same frozen frame of you looking at the screen. The read video now stays in the page (invisible) and the preview is a separate copy. If no new picture arrives for 3 s, the track ends or the check keeps failing, the state is `camera_lost` and the alarm says so, instead of repeating the last good reading. Checked with Edge's fake camera (old: paused on removal; new: keeps playing, and reports a stopped camera); not yet with your face in a real session.
- **Retuned 2026-11-16 (the student: it called reading the far side of the screen "phone", and missed a real phone; a 60-minute session logged 28 phone alarms and 106 glances):** (1) calibration now captures the screen's top-left and bottom-right corners (`FocusLogic.boxFromCorners`), and anywhere between them is the screen; "looking away" is measured from the screen's edge (`edge_deg`, 6°), not 20° from one centre pose. (2) The camera is sampled 4 times a second on its own timer, and a phone has to show in 3 of the last 8 frames (was 2 of 5), in a box of plausible size (0.3-35% of the picture). (3) A lapse that began as looking away is only renamed "phone" after two phone readings. (4) The calibration dialog shows the live phone reading, so the student can see what their phone scores. (5) What the check reads is kept as numbers only (seconds, state, degrees past the edge, phone score; never a picture) in `.hub/focus/traces/<session>.jsonl` for the last 10 sessions (`focus.trace`), so thresholds can be set from real sessions instead of photographs. Checked with made-up readings through the real dialog in Edge and the recorded cases; **not yet confirmed at the student's desk**, and nothing here makes the detector better at seeing a phone it missed: read the traces first, then consider a larger detector model (needs a download).
- **Known limits:** in a writing session a phone held below the camera's view looks like writing (the "glance" setting requires a look at the screen every N minutes while writing); thresholds were set from photographs, not from you at your desk, so use the readings in the bar to tune them; the key block itself was validated but not exercised key by key; PC only.
- Focus time shows in stats and on Today, and ticking a task that came from Today's plan ticks the plan. It does **not** change mastery: that still comes only from marked answers.
- **Rollback:** delete `.hub/focus/` (history), `tools/hub/static/vendor/` (library), and the Study Mode block at the end of `StudyHub.ahk`.

## Forecast and pace (2026-11-10)
- `tools/learner/forecast.py`, `/api/forecast`, top of the Progress page. Per module, "if the exam were today" is a range: the low end puts untested topics at chance (25%) and tested ones at the bottom of their range; the high end assumes untested topics go as well as tested ones at the top of theirs. Under 50% of topics tested it says the number can't be trusted yet.
- Pace = topics left on the learn path / days until the module's next exam or test, keeping the last 7 days for mocks. It is recomputed from what is left each day, and appears on the Learn path page and as a "Learn path" session in Today's plan. Exam dates come only from `deadlines:` in each `_Overview.md` (coursework and formatives are ignored for pace).

## Learner model: how the numbers are made (2026-11-10)
- **Evidence** is read from the records the hub already keeps (`results.jsonl`, the flashcard review log, mistakes with a `root_concept`). Weights: exam-condition first attempt 1.0, bank drill 0.8, tutor chat 0.5, repeat attempt 0.3, one flashcard 0.2; more marks count more, a question spanning several topics counts less for each.
- **Known** = weighted share of marks with a weak 50% prior, each further item on the same topic in one day counting 0.7x the one before, and evidence halving in weight every 60 days. **Retention** follows FSRS's power curve with a stability that grows only on good days that are apart from each other and is cut by a bad day. **Today** = known x retention, shown with an 80% range. Under 0.5 units of evidence there is no estimate ("untested").
- Constants are at the top of `tools/learner/model.py`. They are sensible defaults, not fitted: re-tune them once there are a few hundred marked answers.
- The `mastery:` number in a concept note is still written by the marking skills and mocks (old 60/40 rule); answers given through Drill write the model's estimate instead. Planner, tutor profile and Drill read the model wherever a topic has evidence. Known gap: `code:` mastery and coding lessons are not in the model yet.
- **Question bank rule (enforced in code, `bank.gate`):** a question is admitted only if it is well formed, its source quote is on the cited lecture page, and its answer was confirmed by a blind second solve or a `verify_math.py` computation, with nothing disagreeing (an unsure solve counts as disagreeing). Rejected candidates are kept with reasons in `rejected.json`.
- **Rollback:** delete `Progress/learner/` (derived). The mistake-log change is in git (`mistakes.py recheck` re-applied the fixed rule to old records on 2026-11-10). No new packages were installed for any of this.
- **DeepTutor** (HKUDS/DeepTutor v1.7.2, Apache-2.0) was read for design ideas on 2026-11-10. No code was copied. Ideas already reflected here: an evidence log the model can be rebuilt from, repeated practice in one sitting not multiplying retention, and not re-asking a question recently answered correctly.

## Built from DeepTutor's designs (2026-11-10; HKUDS/DeepTutor v1.7.2, Apache-2.0, commit 60fb3bd)
Designs only, rewritten for this hub; **no DeepTutor code is in this repository**, it is not a dependency and nothing runs it. Each piece reads and writes the learner model, not a memory of its own.
| Here | DeepTutor design it follows | Files |
|---|---|---|
| Learn path (`#/path`): topics in teaching order, gate decided in code, next step computed from what's cleared, only unaided answers count | mastery path (`deeptutor/learning/policy.py`, `mastery.py`) | `tools/learner/path.py`, `/api/path`, `static/drill.js` |
| Importing lecturer / own questions, through the same blind solve and gate | question-bank import (`docs-for-dev/PRACTICE.md`) | `generate.py --import-paper / --import-file` |
| Evidence-cited observations about how the student learns | memory consolidation rules (`deeptutor/services/memory/prompts`) | `tools/learner/notes.py`, `Progress/learner/How I learn.md` |
| Diagrams in answers | visualize capability (Mermaid only here) | `drawDiagrams` in `app.js`; mermaid 10.9.1 (MIT) from jsDelivr, loaded only when an answer has a diagram; remove the function to roll back |
Not taken: its retrieval stack (ours cites exact pages and checks quotes), deep-solve (hands over full solutions), Manim/video/audio, chat-app companions.

## Built from other projects' designs (2026-11-15)
Designs only, rewritten for this hub; **no code from these projects is in this repository** and none is a dependency. Each piece reads and writes the learner model and the existing records, not a store of its own.
| Here | Design it follows | Files |
|---|---|---|
| Socratic tutor mode: placement before teaching, one question per message, narrower follow-ups (explain after 2-3 misses, then re-test), unannounced re-tests, final mixed test. Skill levels 0-5 computed from the evidence; level 4 needs 2 good days with one unprompted recall; a failed re-test lowers it | Jane Street `socratic-tutor` skill (janestreet/agent_skills, MIT, © 2026 Jane Street Group, LLC), `socratic-tutor/SKILL.md` | `tools/learner/level.py`, `cli.py levels / retests / final`, `results.py --recall --check`, `TUTOR_MODES["socratic"]` and `level_context` in `hub.py`, the level bar on Topics → path (`drill.js`) |
| Source tags on every point (from your materials with file + page / AI-added / AI-generated), and refusing to present what isn't in the materials as course content. Here the hub also verifies each cited page and relabels invented ones | Exam Cram Coach (ZeKaiNie/universal-examprep-skill, MIT, © 2026 ZeKaiNie), `skills/universal-exam-cram-coach/SKILL.md` §3, §5 | `tools/source_tags.py`, `check_source_tags` in `hub.py`, `sourceChips` in `app.js` |
| Past-exam questions first in a drill (a share of each set, larger near the exam) | Exam Cram Coach's quiz order | `bank.pick(..., exam_days)` |
| Last two days before an exam: mistake log and notes sheet in Today's plan; the notes-sheet page also lists fading topics and repeated mistake patterns | Exam Cram Coach's planner ("the last day is kept for mistakes and the cheat sheet") and cheat sheet | `planner.build(sheet_modules=…)`, `/api/notes-sheet` |
| Maths answers marked by symbolic equivalence, model only when unparseable | the student's idea (no repo) | `tools/math_equiv.py` (SymPy, already a dependency) |
| Vault health: read-only lint for broken links, orphan and stale notes | the "LLM Wiki" lint idea (no code) | `tools/vault_lint.py`, `/api/vault-health`, More → Vault health |

Not taken from Exam Cram Coach: its miss log (ours records the misconception and pattern and needs correct retests on two separate days), its days-until-exam planner (ours plans from the forecast and pace), and an auto-written cheat sheet (the student writes the sheet; the hub advises). Its single `study_state.json` was not taken either: here state is always derived from the logs.
`tools/vault_lint.py` and the first draft of `tools/math_equiv.py` were written by Codex (delegated); the lint's link resolution was corrected and `math_equiv.py` rewritten after review (the draft could report unproven answers as equivalent).
- **Rollback:** levels are computed, so removing `level.py`'s callers removes them; the extra `recall`/`check` fields in `results.jsonl` rows are ignored by everything else. Source tags: remove the `2c.` rule from `TUTOR_PROMPT` and the `check_source_tags` call in `finish`. Past-paper share: `PAST_SHARE = 0` in `bank.py`.
- **Tested on Opus 5.5 (2026-11-15):** the tutor prompt with the tag rule, and the Socratic mode's first message, were run exactly as the hub sends them (`claude -p --model claude-opus-5-5`, same system prompt, context blocks and tools). Teach mode, "explain K-maps with your own example; what do my notes say about Quine-McCluskey": 13 tagged points, 7 course tags all on real pages and all quote-checked, its own example tagged generated, the part the notes don't cover said plainly and filled in as added. Socratic mode, "tutor me on sets": scoped to the 11 topic notes, read the levels from the tool, announced placement, taught nothing and ended on one question. Not yet run: a wrong answer (narrower follow-up), a re-test, and a final test.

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

## Study mode (2026-12-11)
One mode replaces Learn and Cram: `tools/flow/planner.py` (what to learn next, by exam marks per minute; no state) and `tools/flow/study.py` (the next-card engine; state in `Progress/flow/study.json`, migrated once from `learn.json`, which is left untouched as a backup). Routes `/api/flow/study/next|advance|skip|break|plan|overview`; answers go through `/api/flow/answer` (cards carry `engine: "study"`) and `record.py`'s existing modes only (pretest = testout without a mistake row, check = learn, relearn/review = review, timed = cram). `FLOW_NOW=2026-12-11T14:00` fakes the clock (dev and tests). The old Learn/Cram routes still work.
- **Rollback:** `git revert -m 1 <the Study merge commit>`, then delete `Progress/flow/study.json` (Learn's `learn.json` was never changed, so Learn resumes where it was).
