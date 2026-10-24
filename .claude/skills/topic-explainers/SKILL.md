---
name: topic-explainers
description: Find the best YouTube explainer videos for a CS topic the student is stuck on, with a link to the exact moment to start watching, and compare them with the lecture (checked via NotebookLM). Results go into the concept note. Use for "I don't get X", "find videos on X" or "explainers for X".
---

# topic-explainers

## Steps
1. **Search.** Run this, trying 2–3 phrasings (e.g. "X explained", "X visualised", "X example"):
   `yt-dlp "ytsearch15:<query>" --flat-playlist --print "%(view_count)s|%(duration)s|%(channel)s|%(title)s|%(url)s"`
2. **Rank.** Prefer, in order: well-known teaching channels (e.g. Computerphile, Abdul Bari, MIT OpenCourseWare, 3Blue1Brown, Spanning Tree, Michael Sambol, NeetCode); videos of 3–20 minutes; high views. Skip shorts, clickbait and anything off-topic. Pick the top 3.
3. **Read the videos yourself, not via NotebookLM.** Each notebook holds only 100 sources, so videos are **not** added to it. Fetch each video's captions (step 5) and use them directly.
4. **Check the lecture side** with `python tools/ask_course.py "How do the lecture slides explain <topic>: notation, method and a worked example?" --module "<Module>"`. Then write: a step-by-step explanation for a first-year CS student, where the videos differ from or improve on the slides (the slides win for exams), one worked example, and common mistakes.
5. **Find where to start watching.** Fetch each video's captions (`yt-dlp --skip-download --write-auto-subs --sub-langs en --sub-format vtt -o "<scratch>/%(id)s" <url>`) and find the segment that actually covers the topic. If captions aren't available, leave the start at 0:00 and say so. Don't guess a time.
6. **Save** to the concept note under `## Explainers`: a table of the 3 videos with columns **Video | Channel | Length | Watch | Best for**. In **Watch**, link straight to the segment with a `t=` parameter, e.g. `[▶ from 3:20](https://www.youtube.com/watch?v=ID&t=200s)`. The Study Hub opens these in its player at that moment. Then add a condensed version of NotebookLM's answer. Proposed flashcards for anything new go through `tools/proposals.py`, never straight into the note.
7. Tell the student which video to watch first, and from when, and why (one line).
