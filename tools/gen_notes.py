"""Generate Obsidian lecture + concept notes, one teaching unit at a time.

Default: the unit's pages are read from the local page index (tools/course_index.py) and Claude writes the notes from
them, so card evidence is checked against the real page text. NotebookLM is the fallback when no files are given or
the local run fails. Either way the structured answer becomes notes that follow Templates/Concept.md.

    python tools/gen_notes.py "<Module>" "<lecture note title>" "<which sources / scope>" [--files a.pdf b.pdf ...]
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_index  # noqa: E402
import proposals  # noqa: E402  (AI cards wait for approval)

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
CLAUDE = shutil.which("claude") or "claude"
MODEL = os.environ.get("STUDY_NOTES_MODEL", "opus")
MAX_CHARS = 180_000   # about 45k tokens of lecture text per unit
LOCAL_MARK = "<!-- written from the local page index -->"
_STR = {"type": "string"}
SCHEMA = {"type": "object", "required": ["lecture_title", "key_points", "exam_questions", "concepts"], "properties": {
    "lecture_title": _STR, "key_points": {"type": "array", "items": _STR}, "exam_questions": {"type": "array", "items": _STR},
    "concepts": {"type": "array", "items": {"type": "object", "required": ["name", "one_sentence", "explanation", "flashcards"],
        "properties": {"name": _STR, "one_sentence": _STR, "explanation": _STR, "example": _STR, "common_mistakes": _STR,
                       "prereqs": {"type": "array", "items": _STR}, "related": {"type": "array", "items": _STR},
                       "flashcards": {"type": "array", "items": {"type": "object", "required": ["q", "a", "evidence"],
                           "properties": {"q": _STR, "a": _STR, "type": {"enum": ["basic", "reverse", "trace"]},
                                          "evidence": _STR, "source": _STR}}}}}}}}

PROMPT = """You are building revision notes for a first-year Computer Science student.
Scope: {scope}
Use ONLY that material (cite it). Return ONE fenced ```json block and nothing else, shaped exactly:
{{
 "lecture_title": "short title for this teaching unit",
 "key_points": ["5-10 key points, markdown allowed"],
 "exam_questions": ["5 likely exam questions in the unit's style: recall, apply/trace, analyse"],
 "concepts": [
  {{
   "name": "Concept Name in Title Case (no module code)",
   "one_sentence": "...",
   "explanation": "markdown; use the sources' exact notation; LaTeX in $...$; tables allowed",
   "example": "a worked example from the sources (markdown, code blocks allowed)",
   "common_mistakes": "...",
   "prereqs": ["names of concepts this builds on"],
   "related": ["names of closely related concepts"],
   "flashcards": [{{"q": "...", "a": "...", "type": "basic | reverse | trace", "evidence": "VERBATIM quote, max 25 words, from the source that supports the answer", "source": "source file name"}}]
  }}
 ]
}}
Rules: 4-12 distinct, exam-relevant concepts (skip admin/motivation fluff).
Flashcards: 3-6 per concept, each testing ONE fact or idea with a clear, answerable question and a short answer grounded ONLY in the sources.
Prefer active recall: "What happens if…?", "Trace/predict the output of…", "Why does this design choice matter?", "Compare X and Y".
Use "reverse" only when both directions are worth recalling (e.g. term ↔ definition), and "trace" for code/circuit prediction.
No yes/no questions, no answers hidden in the question, no "and why" double questions.
Existing concept notes (from all modules): {existing}
If a concept here is the same idea as an existing one, give it EXACTLY the existing name (it will be linked, not duplicated).
For prereqs/related, also use these exact names when they fit.
Write maths as $...$ (inline) or $$...$$ (display), never \\( \\) or \\[ \\].
JSON strings must escape backslashes (write \\\\ in LaTeX) and newlines (\\n)."""


def existing_concepts(module: str = "") -> list[str]:
    # same-module names keep the prompt small; NotebookLM rejects over-long requests
    return sorted(p.stem for p in VAULT.glob(f"Modules/{module or '*'}/Concepts/*.md"))


def archive_and_reset(nb: str):
    """The notebook's chat has grown too long for NotebookLM. Save every turn as a note inside the notebook
    (so nothing is lost), then the next ask starts a fresh conversation."""
    subprocess.run([NLM, "history", "-n", nb, "--save", "-t", f"Study Hub chat archive {dt.datetime.now():%Y-%m-%d %H%M}"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def ask(nb: str, prompt: str, fresh: bool = False) -> tuple[str, list[str]]:
    """Returns (answer, cited_texts): the lecturers' text NotebookLM quoted, used to check card evidence."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(prompt)
    cmd = [NLM, "ask", "--prompt-file", f.name, "-n", nb, "--json"] + (["--new", "--yes"] if fresh else [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        return '{"error": true, "message": "NotebookLM took over 10 minutes; try a narrower scope"}', []
    finally:
        Path(f.name).unlink(missing_ok=True)
    try:
        out = json.loads(r.stdout[r.stdout.find("{"):])
    except json.JSONDecodeError:
        return r.stdout, []
    if out.get("error") and "status 3" in out.get("message", "") and not fresh:
        archive_and_reset(nb)
        return ask(nb, prompt, fresh=True)
    cited = [x.get("cited_text", "") for x in out.get("references", []) if x.get("cited_text")]
    return (out.get("answer") or out.get("message") or r.stdout), cited


def ask_local(module: str, files: list[str], prompt: str) -> tuple[str, list[str]]:
    """Claude reads the unit's pages straight from the index. Returns (answer, page_texts) like ask()."""
    course_index.build(module, quiet=True)
    pages, size = [], 0
    for f in files:
        rel = Path(f).resolve().relative_to(VAULT).as_posix() if Path(f).is_absolute() else f
        for n, text in course_index.connect().execute(
                "SELECT page, text FROM pages WHERE path=? ORDER BY CAST(page AS INT)", (rel,)).fetchall():
            if size + len(text) > MAX_CHARS:
                break
            pages.append((Path(rel).name, n, text))
            size += len(text)
    if not pages:
        return '{"error": true, "message": "none of the files are in the local index"}', []
    material = "\n\n".join(f"<page file=\"{f}\" n={n}>\n{t}\n</page>" for f, n, t in pages)
    full = prompt.replace("Use ONLY that material (cite it).",
                          "Use ONLY the pages below (the lecturers' files). Flashcard evidence must be copied word-for-word "
                          "from a page, and \"source\" is that page's file name.") + "\n\nMATERIAL:\n" + material
    try:
        r = subprocess.run([CLAUDE, "-p", "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(SCHEMA), "--tools", "",
                            "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"],
                           input=full, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=900, cwd=tempfile.gettempdir())
        out = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
        return '{"error": true, "message": "local note run failed: ' + str(e)[:80].replace('"', "'") + '"}', []
    if out.get("is_error"):
        return '{"error": true, "message": "' + (out.get("result") or "Claude error")[:120].replace('"', "'") + '"}', []
    data = out.get("structured_output")
    body = json.dumps(data, ensure_ascii=False, indent=1) if data else out.get("result", "")
    return LOCAL_MARK + "\n" + body, [t for _, _, t in pages]


def parse(raw: str) -> dict:
    body = raw[raw.find("{"): raw.rfind("}") + 1]  # not a fence regex: values may contain ``` code blocks
    if LOCAL_MARK not in raw:   # NotebookLM adds citation markers like [3] [4-6]; local output has none (and may hold [1,2,3])
        body = re.sub(r"\s*\[\d+(?:[-,]\s*\d+)*\]", "", body)
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        # NotebookLM sometimes leaves single backslashes in LaTeX: double any that aren't valid escapes
        # walk escape pairs left to right so an existing "\\" is never split
        def fix(m):
            nxt = m.group(1)
            if nxt in '"\\/bfnrt' or re.fullmatch(r"u[0-9a-fA-F]{4}", nxt):
                return m.group(0)
            return "\\\\" + nxt
        return json.loads(re.sub(r'\\(u[0-9a-fA-F]{4}|.)', fix, body, flags=re.S), strict=False)


def obsidian_math(x):
    """Obsidian only renders $…$ / $$…$$ maths."""
    if isinstance(x, str):
        x = re.sub(r"\\\((.+?)\\\)", lambda m: "$" + m.group(1).strip() + "$", x, flags=re.S)
        return re.sub(r"\\\[(.+?)\\\]", lambda m: "$$" + m.group(1).strip() + "$$", x, flags=re.S)
    if isinstance(x, list):
        return [obsidian_math(v) for v in x]
    if isinstance(x, dict):
        return {k: obsidian_math(v) for k, v in x.items()}
    return x


def safe_name(n: str) -> str:
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "", n).strip()


def yaml_list(names: list[str]) -> str:
    return "[" + ", ".join(f'"[[{safe_name(n)}]]"' for n in names if n.strip()) + "]"


def write_concept(module: str, lecture: str, c: dict, path: Path):
    related = "\n".join(f"- [[{safe_name(r)}]]" for r in c.get("related", [])) or "- "
    path.write_text(f"""---
module: {module}
lecture: "[[{lecture}]]"
prereqs: {yaml_list(c.get('prereqs', []))}
mastery:
code:
tested: 0
last_tested:
tags: [concept, mastery/untested]
---
# {safe_name(c['name'])}

## In one sentence
{c.get('one_sentence', '').strip()}

## Explanation
{c.get('explanation', '').strip()}

## Example
{c.get('example', '').strip()}

## Common mistakes
{c.get('common_mistakes', '').strip()}

## Related
{related}

## Gaps
-

## Flashcards
#flashcards
""", encoding="utf-8")  # AI cards are proposals until approved in the Study Hub (Cards → New cards)


def already_written(mdir: Path, scope: str, files: list[str]) -> str:
    """The lecture note already made from this scope or from one of these files, if any."""
    names = {x for f in files for x in (Path(f).name, Path(f).stem) if len(x) >= 6 and x not in ("slides", "slides.pdf", "notes.pdf")}
    for p in (mdir / "Lectures").glob("*.md"):
        m = re.search(r'^source:\s*"?(.*?)"?\s*$', p.read_text(encoding="utf-8"), re.M)
        src = m.group(1) if m else ""
        src = re.sub(r"([\w-]+)_s/_n", r"\1_s \1_n", src)   # Computer Architecture shorthand: lec-11-2_s/_n
        if src and (src == scope.replace('"', "'") or
                    any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", src) for n in names)):
            return p.stem
    return ""


def keep_from_old(path: Path, text: str, names: list[str]) -> str:
    """Rewriting a lecture note (--force): keep its place in the order, Studied tick, earlier topics and own questions."""
    if not path.exists():
        return text
    old = path.read_text(encoding="utf-8")
    for k in ("week", "term", "order", "released", "studied"):
        m = re.search(rf"^{k}:.*$", old, re.M)
        if m:
            text = text.replace("tags: [lecture]\n", f"tags: [lecture]\n{m.group(0)}\n", 1)
    prev = re.findall(r"\[\[([^\]|#]+)", (re.search(r"## Concepts covered\n(.*?)(\n## |\Z)", old, re.S) or [None, ""])[1])
    allc = prev + [n for n in names if n not in prev]
    text = re.sub(r"(## Concepts covered\n)(?:- .*\n)*", lambda _: "## Concepts covered\n" + "".join(f"- [[{n}]]\n" for n in allc), text, count=1)
    q = re.search(r"## Questions I still have\n.*\Z", old, re.S)
    if q:
        text = re.sub(r"## Questions I still have\n.*\Z", lambda _: q.group(0), text, flags=re.S)
    return text


def main():
    module, lecture, scope = sys.argv[1], sys.argv[2], sys.argv[3]
    files = sys.argv[sys.argv.index("--files") + 1:] if "--files" in sys.argv else []
    mdir = VAULT / "Modules" / module
    ov = (mdir / "_Overview.md").read_text(encoding="utf-8")
    nbm = re.search(r"^notebooklm:\s*(\S+)", ov, re.M)
    nb = nbm.group(1) if nbm else None
    done = already_written(mdir, scope, files)
    if done and "--force" not in sys.argv:
        # a second write-up renames the topics, orphaning the first set (and their cards): never redo a lecture by itself
        print(f"SKIP {module} / {done}: already has notes from these files (--force to rewrite; topics and your fields are kept)")
        return
    cache = mdir / "Lectures" / ".nlm" / f"{safe_name(lecture)}.md"
    cache.parent.mkdir(parents=True, exist_ok=True)

    refs = cache.with_suffix(".refs.json")
    raw = cache.read_text(encoding="utf-8") if cache.exists() else ""
    cited = json.loads(refs.read_text(encoding="utf-8")) if refs.exists() else []
    if "```json" not in raw and '"concepts"' not in raw:
        prompt = PROMPT.format(scope=scope, existing=", ".join(existing_concepts(module)) or "(none yet)")
        raw, cited = ask_local(module, files, prompt) if files else ("", [])
        if '"concepts"' not in raw and nb:
            raw, cited = ask(nb, prompt)
        cache.write_text(raw, encoding="utf-8")
        refs.write_text(json.dumps(cited), encoding="utf-8")
    try:
        data = obsidian_math(parse(raw))
        if not data.get("concepts"):
            raise ValueError(data.get("message") or "no concepts in the reply")
    except Exception as e:
        print(f"PARSE-FAIL {module} / {lecture}: {e} (raw saved to {cache})")
        sys.exit(2)

    if "{auto}" in lecture:  # e.g. "L12 {auto}": name the lecture after what NotebookLM says it covers
        short = re.sub(r"^(Software Tools|COMS\d+)\s*:\s*", "", data.get("lecture_title", "")).split(",")[0]
        lecture = safe_name(lecture.replace("{auto}", short or "Lecture"))[:80]

    made, kept, proposed = [], [], {"ok": 0, "warn": 0, "reject": 0, "skipped": 0}
    for c in data.get("concepts", []):
        name = safe_name(c.get("name", ""))
        if not name:
            continue
        clash = list(VAULT.glob(f"Modules/*/Concepts/{name}.md"))
        if clash:
            # concept already exists (maybe from another module): link this lecture to it instead of overwriting
            p = clash[0]
            t = p.read_text(encoding="utf-8")
            if f"[[{lecture}]]" not in t:
                t = t.replace("## Related\n", f"## Related\n- [[{lecture}]] ({module})\n", 1)
                p.write_text(t, encoding="utf-8")
            kept.append(name)
        else:
            p = mdir / "Concepts" / f"{name}.md"
            write_concept(module, lecture, c, p)
            made.append(name)
        n = proposals.propose(VAULT, p, module, lecture, c.get("flashcards", []), cited, scope)
        for k in proposed:
            proposed[k] += n[k]

    names = made + kept
    kp = "\n".join(f"- {k}" for k in data.get("key_points", []))
    eq = "\n".join(f"{i}. {q}" for i, q in enumerate(data.get("exam_questions", []), 1))
    lec_path = mdir / "Lectures" / f"{safe_name(lecture)}.md"
    lec_path.write_text(keep_from_old(lec_path, f"""---
module: {module}
title: "{data.get('lecture_title', lecture).replace('"', "'")}"
source: "{scope.replace('"', "'")}"
tags: [lecture]
---
# {lecture}

**Topic:** {data.get('lecture_title', '')}

## Key points
{kp}

## Concepts covered
{chr(10).join(f"- [[{n}]]" for n in names)}

## Likely exam questions
{eq}

## Questions I still have
-
""", names), encoding="utf-8")

    ovp = mdir / "_Overview.md"
    t = ovp.read_text(encoding="utf-8")
    if f"[[{lecture}]]" not in t:
        t = re.sub(r"(## Lectures\n)((?:- .*\n)*)", lambda m: m.group(1) + m.group(2).replace("- \n", "") + f"- [[{lecture}]]\n", t, 1)
    for n in names:
        if f"[[{n}]]" not in t:
            t = re.sub(r"(## Concepts\n)((?:- .*\n)*)", lambda m: m.group(1) + m.group(2).replace("- \n", "") + f"- [[{n}]]\n", t, 1)
    if "## Concepts" not in t:
        t = t.replace("## Exam format", "## Concepts\n" + "".join(f"- [[{n}]]\n" for n in names) + "\n## Exam format", 1)
    ovp.write_text(t, encoding="utf-8")
    print(f"OK {module} / {lecture}: {len(made)} new, {len(kept)} linked existing; "
          f"cards proposed: {proposed['ok']} ok, {proposed['warn']} to check, {proposed['reject']} rejected")


if __name__ == "__main__":
    main()
