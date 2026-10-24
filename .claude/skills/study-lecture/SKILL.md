---
name: study-lecture
description: Process a lecture end to end. Push its slides/sources to the module's NotebookLM notebook, have NotebookLM do the heavy reading, then write the Lecture note, Concept notes and flashcards into this Obsidian vault. Use when the student says "process lecture", "process inbox", "study L03" or drops new slides in a module's Sources folder.
---

# study-lecture

NotebookLM does the reading (saves Claude tokens); Claude writes the notes. Use the `notebooklm` CLI (see the `notebooklm` skill for details). Run `notebooklm auth check --json` first. If it's not ok, tell the student to run `! notebooklm login` and stop.

## Inputs
Module name + lecture number/title. Source files are in `Modules/<Module>/Sources/` or `00 Inbox/`. If unclear, list new files and ask.

## Steps
1. **Notebook.** Read `notebooklm:` in `Modules/<Module>/_Overview.md` frontmatter. If it's empty: `notebooklm create "<Module>"`, then save the id there. Then run `notebooklm use <id>`.
2. **Sources.** `notebooklm source add "<file>"` for each new slide/PDF/transcript, then `notebooklm source wait`. Move inbox files into `Modules/<Module>/Sources/`.
3. **Heavy reading in NotebookLM.** Use `notebooklm ask --prompt-file` with this prompt, scoped to the new sources:
   > For lecture <N> "<title>": (1) the 5–10 key points; (2) every distinct concept, with a one-sentence definition, how it works, complexity/trade-offs if relevant, and a worked example from the slides; (3) how each concept relates to earlier lectures in this notebook; (4) likely exam questions; (5) anything ambiguous or under-explained in the slides. Cite sources.
   Save the raw answer to `Modules/<Module>/Lectures/.nlm/L<N>.md` so it's never re-asked.
4. **Write notes** (Claude). Follow `Templates/`:
   - `Lectures/L<N> <Title>.md`: key points, links to concepts, the student's open questions.
   - `Concepts/<Concept>.md`: create the note, or update an existing one (concept notes are shared across modules, so search the whole vault first). Add `[[links]]` to related concepts, and 3–6 `Question::Answer` flashcards under `#flashcards`. Fill `prereqs:` with the concepts this one builds on, as `"[[Concept]]"` (from NotebookLM's part 3). This is the topic graph `make-paper` relies on, so be accurate. Leave `mastery`/`code` alone on existing notes, and use `mastery/untested` on new ones.
   - Merge the student's own rough notes, keeping their wording where it's correct.
5. **Update** `_Overview.md` (lecture + concept links) and append to `Modules/<Module>/Lectures/.nlm/log.md`.
6. **Report**: short list of notes created/updated, plus the "ambiguous in slides" items as questions for the student to check.

Optional, if the student asks: `notebooklm generate audio` / `generate quiz --difficulty hard`, then `notebooklm download ... ` into `Modules/<Module>/Generated/`.
