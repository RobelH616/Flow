---
name: study-lecture
description: Process a lecture end to end. Index its slides/sources locally, read the lecturers' pages, then write the Lecture note, Concept notes and flashcard proposals into this Obsidian vault. Use when the student says "process lecture", "process inbox", "study L03" or drops new slides in a module's Sources folder.
---

# study-lecture

The lecture files are read straight from the local page index (`tools/course_index.py`), so there are no rate limits and every fact has a file + page. NotebookLM is optional (audio overviews only).

## Inputs
Module name + lecture number/title. Source files are in `Modules/<Module>/Sources/` or `00 Inbox/`. If unclear, list new files and ask.

## Steps
1. **Sources.** Move inbox files into `Modules/<Module>/Sources/<Lectures|Labs|Slides|...>/`, then run `python tools/course_index.py --build --module "<Module>"`.
2. **Notes, the usual way:** `python tools/gen_notes.py "<Module>" "L<N> <Title>" "<one-line scope>" --files "<vault-relative path>" ...`
   It reads every page of those files, has Claude write the lecture + concept notes in the template format, links concepts that already exist, and queues the flashcards as proposals (with evidence checked against the pages). The raw answer is cached in `Lectures/.nlm/` so it's never redone. Use `"L<N> {auto}"` as the title to name it after the content.
3. **By hand, if the student wants more** (or gen_notes fails): read the pages (`course_index.py "<terms>"` or open the file), then follow `Templates/`:
   - `Lectures/L<N> <Title>.md`: key points, links to concepts, the student's open questions.
   - `Concepts/<Concept>.md`: create the note, or update an existing one (concept notes are shared across modules, so search the whole vault first). Add `[[links]]` to related concepts. Fill `prereqs:` with the concepts this one builds on, as `"[[Concept]]"`. This is the topic graph `make-paper` relies on, so be accurate. Leave `mastery`/`code` alone on existing notes, and use `mastery/untested` on new ones.
   - Flashcards go through `tools/proposals.py`, never straight into notes, each with a verbatim evidence quote.
   - Merge the student's own rough notes, keeping their wording where it's correct.
4. **Update** `_Overview.md` (lecture + concept links) and append to `Modules/<Module>/Lectures/.nlm/log.md`.
5. **Report**: short list of notes created/updated, plus anything ambiguous or under-explained in the slides, as questions for the student to check.

Optional, if the student asks: add the file to NotebookLM (`notebooklm source add`) and `notebooklm generate audio`, then `notebooklm download ...` into `Modules/<Module>/Generated/`.
