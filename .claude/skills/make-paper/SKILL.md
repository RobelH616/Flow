---
name: make-paper
description: Generate an exam-style practice paper and a hidden mark scheme from the Obsidian topic graph and mastery scores. Modes are full (every topic in a module covered), targeted (weak or due topics and their prerequisites) and topic (one area). Use for "make me a paper", "full paper for X", "targeted paper", "paper on graphs" or "mock exam".
---

# make-paper

## 1. Build the topic graph
For the module (or every module, if the student says "everything"):
- Read every `Modules/<Module>/Concepts/*.md`: frontmatter (`prereqs`, `mastery`, `code`, `tested`, `last_tested`, tags) plus the body `[[links]]`.
- Count each concept's in-module links in both directions (its **centrality**): central topics get more marks.
- Read `_Overview.md` for the exam format, and `Past Papers/<Module>/` (or search them: `python tools/course_index.py "<topic>" --module "<Module>"` also finds past-paper pages) for the question style, command words (state / explain / compare / trace / prove / write code) and mark allocation. With no past papers, default to a mix: 30% recall, 40% apply/trace, 30% analyse/design.

## 2. Choose the topics (write the plan down before writing questions)
- **full**: every concept gets at least 1 question part. Use graph edges to write **synoptic** questions that combine two or three linked concepts (e.g. [[Heaps]] + [[Priority Queues]] + [[Dijkstra's Algorithm]]), so the paper stays exam-length. Weight marks by centrality. Even though the paper covers everything, make roughly half the marks fall on topics that are weak, shaky or due.
- **targeted**: rank concepts by `(100 − mastery)` (untested = 60), +20 if due, +10 per Gaps entry. Take the top 4–6. For each weak one, add one short question on its weakest prerequisite, to find the root cause. Re-test the exact mistakes in `## Gaps` using new numbers or a new context, never the same question.
- **topic**: the named concept plus everything one link away.
- Include programming questions (trace this code, find the bug, write a function, state the complexity) in the module's `language:`.

## 3. Ground the questions in the course (read the lecturers' pages)
For each topic in the plan, pull the matching pages: `python tools/course_index.py "<topic terms>" --module "<Module>" -k 6`. Read them for the precise definitions, algorithms, notation and worked examples an exam question may rely on.

Write what you used to `Papers/<Module>/.schemes/<paper> - sources.md`, listing file and page for each topic. Drop or rework any topic the pages don't cover. Don't fill gaps from general knowledge.

## 3b. Verify the answer key (anti-hallucination, required)
**Compute what can be computed** with `uv run tools/verify_math.py` (see its `--help`): K-map/minimal SoP or PoS (`minimise`, `check-min`, which also catches correct-but-not-minimal answers), equivalence and truth tables (`equiv`, `table`), argument validity (`entails`), number representations and n-bit addition with carry/overflow (`num`, `bits`, `add`), relation properties and closures (`relation`), and set expressions (`sets`). The computed result overrides anything else; if it disagrees with the lecture's worked answer, say so and check the question's wording. Do this for every such question before the lecture check below.
After drafting the mark scheme, check every answer in ONE batched lookup:
`python tools/ask_course.py "Using only the lecture material, check each of these question/answer pairs and say CORRECT or WRONG (with the correct answer and the source) for each: <Q1: … → …; Q2: …>" --module "<Module>"`
Fix every WRONG answer, or drop the question. In the scheme's frontmatter, add `verified: "[[<the Saved/Lecture checks note it printed>]]"`. If the lookup returns UNVERIFIED, set `verified: pending` and put **"⚠️ answer key not yet verified against the lecture notes"** at the top of the paper.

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
