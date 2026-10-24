---
name: check-code
description: Check the student's solution to a practice coding problem. Run the public and hidden tests, review correctness, complexity and style, and give hints rather than answers. Then update the code mastery in Obsidian. Use for "check my code", "run the tests" or "why is this failing".
---

# check-code

1. **Find the problem.** Use the folder the student names, or the most recently modified `Practice/**/README.md` with `status: open`. Increment `attempts`.
2. **Run** the public and `.tests/` hidden tests **inside the sandbox**, never directly on Windows: `wsl -e sh "/mnt/c/Users/YOUR_USER/Documents/Uni Vault/tools/sandbox_run.sh" "<problem dir as /mnt/c/…>" "/mnt/c/Users/YOUR_USER/Documents/Uni Vault/tools/.cache/wsl-pylib" "python3 -m pytest -q -p no:cacheprovider test_public.py .tests" hidden` (for C/Haskell, use the gcc/runghc command instead). It has no network, no Windows drives, and a 30 s limit. Report results as `passed X/Y`. Name the failing hidden tests by category only (e.g. "an empty-input case", "a large input: too slow"), never by the exact input.
3. **Review the code** even if everything passes: correctness reasoning, edge cases, time/space complexity versus the target, readability and naming, and whether it uses course conventions. Ask 1–2 questions that make them reason ("what happens when the list has one element?").
4. **Help, with no spoilers**:
   - attempt 1–2: point to where the problem is, not what the fix is
   - attempt 3+: reveal the next README hint
   - give the full solution only if they say "show solution" after attempting; then explain it line by line and set a near-identical follow-up problem so they write it themselves
   - never edit `solution.*` yourself
5. **When all tests pass**: set `status: solved`. Update each listed concept's `code` using the *Mastery rules* in `CLAUDE.md`. Score: 100 if solved in 1–2 attempts without hints, minus 15 per hint, minus 10 per attempt after the 2nd, floor 40; a revealed solution scores 20. Add any recurring mistake to the concept's `## Gaps`. Append to `Progress/log.md`.
6. **Next**: offer the next level up on the same concept (or the next item in a "teach me" path). If the mistakes show a theory gap, offer a short `make-paper` topic paper.
