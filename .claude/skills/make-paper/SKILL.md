---
name: make-paper
description: Generate an exam-style practice paper and a hidden mark scheme from the Obsidian topic graph and mastery scores. Modes are full (every topic in a module covered), targeted (weak or due topics and their prerequisites) and topic (one area). Use for "make me a paper", "full paper for X", "targeted paper", "paper on graphs" or "mock exam".
---

# make-paper

**Obsidian first:** the job prompt starts with the most relevant notes from the student's vault (their notes, past mistakes, saved answers, chats, marked feedback). Use them: retest what they got wrong before, use their wording, and link what you build on as `[[Note]]`. `python tools/vault_index.py "<terms>" --module "<Module>"` finds more in one call.

## 1. Build the topic graph (one command, not one file at a time)
Run `python tools/snapshot.py --module "<Module>"` (no `--module` for "everything"). In under a second it prints the whole topic graph (prereqs, band, mastery, code, tests, days since, open Gaps), the student profile, lectures in release order and open work. **Don't open concept notes one by one to build this**: that used to be 20–50 tool calls and most of a paper's run time. Open a concept note only for the topics you actually write questions on.
- **Centrality**: count how often each concept appears as a prerequisite in the snapshot; central topics get more marks.
- Read `_Overview.md` for the exam format, and `Past Papers/<Module>/` (or search them: `python tools/course_index.py "<topic>" --module "<Module>"` also finds past-paper pages) for the question style, command words (state / explain / compare / trace / prove / write code) and mark allocation. With no past papers, default to a mix: 30% recall, 40% apply/trace, 30% analyse/design.

## 1b. Follow the exam blueprint
Read `Modules/<Module>/Exam blueprint.md` (built from the real papers) before planning: question count, format, options (e.g. Software Tools' "E. I do not want any marks"), marks, time, topic shares and traps. Full papers and mocks match it; targeted and topic papers keep its question *style* even when the topics are narrower. Never set questions from the real formative before its deadline.

## 2. Choose the topics (write the plan down before writing questions)
- **full**: every concept gets at least 1 question part. Use graph edges to write **synoptic** questions that combine two or three linked concepts (e.g. [[Heaps]] + [[Priority Queues]] + [[Dijkstra's Algorithm]]), so the paper stays exam-length. Weight marks by centrality. Even though the paper covers everything, make roughly half the marks fall on topics that are weak, shaky or due.
- **targeted**: rank concepts by `(100 − mastery)` (untested = 60), +20 if due, +10 per Gaps entry. Take the top 4–6. For each weak one, add one short question on its weakest prerequisite, to find the root cause. Re-test the exact mistakes in `## Gaps` using new numbers or a new context, never the same question.
- **topic**: the named concept plus everything one link away.
- Include programming questions (trace this code, find the bug, write a function, state the complexity) in the module's `language:`.

## 3. Ground the questions in the course (read the lecturers' pages)
For each topic in the plan, pull the matching pages: `python tools/course_index.py "<topic terms>" --module "<Module>" -k 6`. Read them for the precise definitions, algorithms, notation and worked examples an exam question may rely on.

Write what you used to `Papers/<Module>/.schemes/<paper> - sources.md`, listing file and page for each topic. Drop or rework any topic the pages don't cover. Don't fill gaps from general knowledge.

## 3b. Verify the answer key (anti-hallucination, required)
**Compute what can be computed** with `uv run tools/verify_math.py` (see its `--help`): K-map/minimal SoP or PoS (`minimise`, `check-min`, which also catches correct-but-not-minimal answers), equivalence and truth tables (`equiv`, `table`), argument validity (`entails`), number representations and n-bit addition with carry/overflow (`num`, `bits`, `add`), relation properties and closures (`relation`), and set expressions (`sets`). The computed result overrides anything else; if it disagrees with the lecture's worked answer, say so and check the question's wording. Do this for every such question before the lecture check below. **Algorithms:** trace answers (selection/insertion/quick/merge sort as in `sort.c`, binary/linear search as in `search.c`, BFS/DFS) come from `python tools/algo_check.py trace <alg> --input ...` and a student's trace is marked with `check-trace` (the first wrong step is the misconception); complexity answers from `growth`/`check-growth` (step counts at several sizes; quicksort's worst case uses an adversarial input), or `growth --dir <folder> --cmd "./a.out {n}"` for code that prints its step count (runs in the sandbox).
After drafting the mark scheme, check the answers **in parallel, one focused question each**, in ONE command:
`python tools/ask_course.py --module "<Module>" --many "Q1: <question> Is the answer <answer>? Say CORRECT or WRONG with the source." --many "Q2: …" …`
(up to ~8 per call; they run 4 at a time, each verified word-for-word, so 8 checks take about as long as 2). Fix every WRONG answer, or drop the question. In the scheme's frontmatter, add `verified: "[[<the Saved/Lecture checks note it printed>]]"`. If the lookup returns UNVERIFIED, set `verified: pending` and put **"⚠️ answer key not yet verified against the lecture notes"** at the top of the paper.

## 3c. Quality bar for every question (check before writing the files)
- **Unambiguous**: one reading, one correct answer, every number/term defined. Would two examiners mark it the same way?
- **MCQ distractors** come from real misconceptions: the student's `## Gaps`, the "common mistakes" in the concept notes, and classic slips (off-by-one, sign, wrong axis order). No joke or obviously wrong options; exactly one defensible answer.
- **Mark points match the command word**: "state" = the fact, "explain" = cause + effect, "compare" = both sides on the same criterion.
- **Mix of demand**: about 30% recall, 40% apply, 30% the harder questions that separate a high First (unfamiliar context, combining two topics, justify/prove). Include at least one **transfer** question that uses a concept in a setting the lectures didn't show.
- **Interleave**: don't put all questions on one topic next to each other unless it's a multi-part question.

## 4. Write the files
- **Paper**: `Papers/<Module>/<YYYY-MM-DD> <Type> <n>.md`, from `Templates/Paper.md`. Each question heading names its marks and links its concepts: `## Q2 (9 marks): [[Hash Tables]] [[Big-O Notation]]`. Number the parts and show marks per part. Under **every** part, put an answer block exactly like this, with a unique id (the Study Hub web app turns these into answer boxes):
  ```
  **Answer:**
  <!-- answer:Q2b -->

  <!-- /answer -->
  ```
  For multiple-choice questions (e.g. Maths A, whose real exam is all MCQ), list the options as `A)` to `E)` and the answer block still holds the chosen letter(s). Set the frontmatter: `concepts` (all linked), `time_limit` (about 1.2 min per mark, or the real exam's ratio), `total_marks`, `scheme: "[[<paper> - Mark Scheme]]"`.
- **Mark scheme**: `Papers/<Module>/.schemes/<paper> - Mark Scheme.md`. Give point-by-point marking for each part (as in real schemes: "1 mark for…, max 3"), with acceptable alternatives, common wrong answers, and the concepts each mark tests. End with a **coverage table**: concept → questions → marks.
- Never show the scheme or answers in chat.

## 5. Tell the student
In one short message: the paper's link, time limit, and which topics it focuses on and why (e.g. "Heaps is 38% and was last tested 16 days ago"). Tell them to say "mark my paper" when they've finished.
