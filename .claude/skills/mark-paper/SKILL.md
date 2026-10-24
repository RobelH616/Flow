---
name: mark-paper
description: Mark an attempted practice paper (or real past paper) against its mark scheme the way a strict examiner would. Write feedback, update concept mastery and gaps in Obsidian, and suggest what to do next. Use for "mark my paper", "mark this" or "I've finished the paper".
---

# mark-paper

0. **Attached working:** an answer block may contain `![[<paper> <Q>.png]]`, a picture of the student's whiteboard working in `Papers/<Module>/working/`. Read every attached image (it's the working for that part) and give method marks from it where the scheme allows. Whiteboards that weren't attached are private: never open `Whiteboards/` unless the student asks.
1. **Find the attempt.** Use the paper the student names, or the most recent one in `Papers/` with `status: unattempted` that has answers filled in. Typed answers sit under `**Answer:**`. Handwritten answers are photos in `00 Inbox/`; read them, and if any of the handwriting can't be read, ask about those lines.
2. **Find the scheme.** Use `.schemes/<paper> - Mark Scheme.md`. For a real past paper with no scheme, write one first from the module notes and the lecture pages (`tools/course_index.py`), and tell the student it's unofficial. **If the scheme's `verified:` is missing or `pending`, verify it first** with the batched `tools/ask_course.py` check described in make-paper step 3b. Never mark a student wrong against an unverified answer. Where verification still isn't possible, label those marks "provisional".
3. **Mark strictly**, point by point. Give no marks for vague or "nearly" answers, and treat code like an exam: it must be correct and complete. For each part record: marks awarded/available, what earned marks, what was missing, and the specific misconception (not just "wrong").
4. **Write `Papers/<Module>/<paper> - Marked.md`:**
   - total, %, and an equivalent grade band (70+ First, 60 2:1, 50 2:2, 40 Third)
   - a table: question | marks | concepts | one-line verdict
   - per part: the student's answer (quoted briefly), feedback, and a model answer
   - **Fix list**: the 3 most valuable things to learn, each linking its concept
5. **Update Obsidian** following the *Mastery rules* in `CLAUDE.md`: each concept's `mastery`, `tested`, `last_tested`, its `mastery/*` tag and `## Gaps`. If the mistakes come from a prerequisite, update that concept too. Set the paper's `status: marked` and `score: <percent>`. Append to `Progress/log.md`: `| date | paper | score | concepts up | concepts down |`.
6. **Next step** (in chat, short): the score, the biggest mastery changes, and an offer to set either a targeted paper on the weak topics or a coding problem, whichever fits the mistakes. If a definition was missed, suggest adding a flashcard.
