---
name: weekly-review
description: Weekly study dispatch (runs on a schedule). Process the inbox, then build a weekly sheet, a targeted practice paper and coding problems on the weakest or due topics. Then improve CLAUDE.md based on what's been working. Use for "weekly review" or when run headless by the scheduled task.
---

# weekly-review

May run unattended (`claude -p`), so don't ask questions. Make sensible choices and log them.

1. **Index.** Run `python tools/course_index.py --build` so any new files are searchable. (NotebookLM is optional now; don't stop if its login has expired.)
2. **Inbox.** Run `study-lecture` for anything in `00 Inbox/` whose module is obvious. List unclear items. Leave photos of paper answers for `mark-paper`.
3. **Read the state.** Find concepts created or changed this week, all `mastery`/`code` values, due topics, `## Gaps`, `Progress/log.md` for the last 4 weeks, and unmarked papers or open problems.
4. **Set the week's work**, per active module:
   - a **targeted** paper with `make-paper` (about 30–40 marks)
   - 2 problems with `code-problem` on the weakest `code` concepts (skip if the module has no programming)
   - every 4th week, or within 3 weeks of an `exam:` date: a **full** paper instead of a targeted one
   - **one skills problem** (`code-problem`, Skill problems rule) for the weakest skill in `python tools/skills.py list` that has no evidence in the last 2 weeks. Skip this in a week with an assessment.
5. **Write `Weekly/<YYYY-MM-DD>.md`:**
   - **This week**: lectures, with a 5-line summary per module (read this week's lecture pages from `Modules/<Module>/Sources/` via `tools/course_index.py`)
   - **Progress**: concepts whose mastery moved (from the log), the current weakest 5, and still-unmarked papers or open problems
   - **Skills**: level changes this week (from `Progress/skills.json`), the skill with no recent practice, and the current project milestone if a Project mentor chat exists in `Chats/`
   - **Study vs build**: `python -c "import sys; sys.path.insert(0,'tools'); import timelog; from pathlib import Path; print(timelog.week(Path('.')))"` gives this week's study minutes (hub heartbeats) and hub-building minutes (commits to tools/ and .claude/). If building outweighs studying, say so plainly at the top of the sheet.
   - **Last week's plans**: the "what I'll change" answers from `Progress/wrappers.jsonl`, and whether this week's results show they did it
   - **To do**: links to the new paper and problems, plus "review flashcards daily"
6. **Self-improve.** Review this week's notes, the student's edits to them, marked papers, and how many hints and attempts coding problems took. Then rewrite only `## Learned preferences` in `CLAUDE.md`: explanation style, question types they handle well or badly, which difficulty level keeps them challenged but not stuck, note length and format, and topics they keep returning to. Keep it under 25 bullets, replacing stale ones. Never edit other sections.
7. Append to `Weekly/log.md`: date, notes processed, lecture files read, papers/problems set, failures.
