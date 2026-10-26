---
name: code-problem
description: Set a programming problem with a starter file and automated tests, pitched at the student's level for a concept, or run a "teach me X" learning path of increasingly hard problems. Problems are in the module's course language and grounded in what the course teaches. Use for "give me a coding problem", "test me on programming", "teach me recursion" or "practice X in C".
---

# code-problem

**Obsidian first:** the job prompt starts with the most relevant notes from the student's vault (their notes, past mistakes, saved answers, chats, marked feedback). Use them: retest what they got wrong before, use their wording, and link what you build on as `[[Note]]`. `python tools/vault_index.py "<terms>" --module "<Module>"` finds more in one call.

## Pick the target
- Concept: as named. Otherwise pick the weakest or due concept using `code` (falling back to `mastery`), preferring programmable topics such as data structures, algorithms, recursion, pointers, OOP and higher-order functions.
- Language: the module's `language:` (ask once if it's empty, then save it). Check the toolchain: Python uses `uvx pytest`. **C and Haskell run inside WSL**: `test_cmd: wsl -e sh -c "gcc -Wall -std=c11 -o t solution.c test_public.c && ./t"` and `test_cmd: wsl -e runghc TestPublic.hs` (assert-style tests that print PASS/FAIL per case and exit non-zero on failure). Java uses `javac`. **SQL** (Software Tools): the student writes queries in `solution.sql`, and tests run them against a small SQLite fixture with pytest + Python's built-in `sqlite3`. **Shell/regex/git** (Software Tools): the student writes `solution.sh` (or a regex in `solution.txt`), and pytest runs it with Git Bash on fixture files in a temp dir. **Verilog** (Computer Architecture): `solution.v` plus a testbench `tb.v` that prints PASS/FAIL and calls `$fatal` on failure; `test_cmd: wsl -e sh -c "iverilog -g2012 -Wall -o t solution.v tb.v && vvp -n t"`. **Haskell property tests**: QuickCheck is installed (`import Test.QuickCheck`); use properties (e.g. `prop_reverse xs = reverse (reverse xs) == xs`) alongside example checks, since the course covers property-based testing. **SQL** can also use the `sqlite3` CLI in WSL. Installed in WSL: gcc, clang, ghc, cabal, QuickCheck, HLint, Valgrind, cppcheck, iverilog, sqlite3. If anything else is needed, ask before installing it.
- **Level** from `code`: untested → 2, <40 → 1–2, 40–69 → 3, 70–84 → 4, 85+ → 5.
  1. **Predict**: what does this code print / return? (they explain why)
  2. **Fix**: buggy code with failing tests; find and fix the bug(s)
  3. **Implement**: one well-specified function (e.g. `insert` for a BST)
  4. **Apply**: an unfamiliar problem where they must choose the technique/data structure
  5. **Optimise**: working slow solution, so make it meet a complexity/time bound
  - **Reorder (Faded Parsons)**, a variant of level 2–3 for a technique the student hasn't written yet: the starter holds every line of a correct solution in **shuffled order**, with 2–4 key expressions blanked as `___` (a condition, a recursive call, a pointer update). They put the lines in order (fix the indentation) and fill the blanks, and the tests check it. Add one decoy line only at level 3. Evidence: Weinman et al., CHI 2021 (237 students) found these teach programming patterns better than writing or tracing exercises, and improve code writing as much as writing practice. Frontmatter: `kind: parsons`.
- **"teach me X"**: write a short lesson in the concept note (`## Lesson`: idea, a minimal example, common mistakes), then set level 1 (predict) → Reorder → level 3 (write it from scratch), one at a time, moving on only after `check-code` passes.
- **Skill problems**: when the request names a skill from `Progress/Skills.md` (e.g. "a debugging problem", "practise git"), pitch it at that skill's level there and add `skills: [<skill id>]` to the frontmatter. These can go beyond the syllabus, but must stay in the course languages and tools.

Check the lecture pages (`python tools/course_index.py "<terms>" --module "<Module>"`) or the concept note so the problem uses the course's terminology, conventions and allowed features. For example, if the course hasn't taught classes yet, don't require them.

## Create `Practice/<Module>/<NNN>-<slug>/`
- `README.md`. Its frontmatter is `concepts: [...]`, `level`, `language`, `status: open`, `attempts: 0`, `tags: [problem]`, and `test_cmd:`, the shell command (run from the problem folder) that runs the **public** tests. Examples: `uvx pytest -q test_public.py`, `gcc -Wall -std=c11 solution.c tests.c -o t && ./t`, `runghc TestPublic.hs`. The Study Hub's "Run public tests" button uses it. The body has: the problem statement, input/output spec, 2–3 worked examples, constraints, the target complexity (levels 4–5), and three progressive hints in collapsed callouts (`> [!hint]- Hint 1`, nudge → approach → near-pseudocode).
- **Starter file** (`solution.py` / `solution.c` / `Solution.hs` / `Solution.java`): signatures and docstrings only. For level 1 it's the code to predict; for level 2 it's the buggy code.
- **Public tests** (`test_public.*`): the worked examples plus 2–3 more.
- **Hidden tests** (`.tests/`): edge cases (empty, single, duplicates, negative, large n for complexity, invalid input if specified). Don't mention what they test.
- Python uses pytest. C uses a small `tests.c` with assert-style checks plus a one-line build command in the README. Haskell uses `main` with checks. Java uses a plain `main` test runner (no frameworks unless the course uses them).
- Verify before handing over: write a reference solution in a temporary file in the scratchpad (not the vault), run every test against it, then delete it. All tests must pass with the reference and fail with the starter.

## Tell the student
Give the folder, a one-line description of the task, the level, and how to run the public tests (e.g. `uvx pytest test_public.py`). Tell them to say "check my code" when ready.
