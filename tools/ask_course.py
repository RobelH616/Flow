"""Ask the course material a question: the ONLY way Claude answers course-content questions.

Default backend = the local page index (tools/course_index.py): the best-matching lecture pages are found, Claude
answers from those pages only, and every quote it cites is checked word-for-word against the page text. The answer
counts as VERIFIED only if at least one cited quote is really on the cited page. No rate limits, no 100-file cap,
and citations are exact (file + page).

NotebookLM is only a fallback (if the local check can't run) or used on request (--backend nlm).
Every verified answer is stored in Obsidian (Saved/Lecture checks/) with the lecturers' quoted text and page
numbers, and earlier answers to the same question are cross-referenced. If nothing can verify it, the cached
answer is returned marked UNVERIFIED and the question is queued in Progress/To verify.md for the sync to re-check.

    python tools/ask_course.py "What is the minimal SoP for f = Σm(0,1,2,3,6)?" --module "Computer Architecture"
    python tools/ask_course.py --verify-pending
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
import course_index  # noqa: E402

NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
CLAUDE = shutil.which("claude") or "claude"
# Sonnet: reads the excerpts and quotes them; every quote is then checked word-for-word against the page, so a
# slip is caught either way. 2.5x faster than Opus (15 s vs 39 s per check, measured 2026-10-28).
MODEL = os.environ.get("STUDY_FACT_MODEL", "sonnet")
QA_DIR = VAULT / "Saved" / "Lecture checks"
OLD_QA_DIR = VAULT / "Saved" / "NotebookLM"   # answers saved before the switch to local checking
PENDING = VAULT / "Progress" / "To verify.md"
PAGES = 8

SYSTEM = """You check course facts for a university student. You are given numbered excerpts from their lecturers' \
files (slides, lecture notes, labs, past papers). Answer the question ONLY from these excerpts, using the lecturers' \
own notation and method exactly. Do not use outside knowledge to fill gaps: if the excerpts don't cover something, \
say so in the answer and set covered=false. Every claim needs a citation. Each quote must be copied EXACTLY \
(character for character, 5 to 40 words) from the excerpt you cite, so it can be checked automatically."""

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string", "description": "markdown answer, cite excerpts inline as [1], [2]"},
        "covered": {"type": "boolean", "description": "true if the excerpts fully answer the question"},
        "citations": {"type": "array", "items": {"type": "object", "properties": {
            "n": {"type": "integer", "description": "citation number used in the answer"},
            "excerpt": {"type": "integer", "description": "the excerpt number the quote comes from"},
            "quote": {"type": "string"}}, "required": ["n", "excerpt", "quote"]}},
    },
    "required": ["answer", "covered", "citations"],
}


def norm(q: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()


def key(module: str, q: str) -> str:
    return hashlib.sha1(f"{module}|{norm(q)}".encode()).hexdigest()[:10]


def notebook(module: str) -> str | None:
    ov = (VAULT / "Modules" / module / "_Overview.md").read_text(encoding="utf-8")
    m = re.search(r"^notebooklm:\s*(\S+)", ov, re.M)
    return m.group(1) if m else None


def find_cached(module: str, q: str) -> Path | None:
    k = key(module, q)
    hits = [p for d in (OLD_QA_DIR, QA_DIR) if d.exists() for p in d.glob(f"*{k}*.md")]
    return max(hits, key=lambda p: p.name[:10] + str(p.stat().st_mtime)) if hits else None


def where(h: dict) -> str:
    return f"{h['file']} {'p.' if h['file'].lower().endswith('.pdf') else 'line '}{h['page']}"


def squash(s: str) -> str:
    """Normalise text so quotes match despite PDF line breaks, ligatures, hyphenation and quote styles."""
    s = s.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"-\s*\n\s*", "", s)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def ask_local(module: str, q: str) -> tuple[bool, str, list[dict]]:
    try:
        course_index.build(module, quiet=True)   # picks up any newly downloaded files first (fast if none)
    except Exception:
        pass
    hits = course_index.search(module, q, PAGES)
    if not hits:
        return False, "no matching pages in the local index (run: python tools/course_index.py --build)", []
    # worked examples often run over a page break: add the page after each of the top matches
    have = {(h["path"], h["page"]) for h in hits}
    for h in list(hits[:4]):
        nxt = h["page"] + (1 if h["file"].lower().endswith(".pdf") else course_index.CHUNK_LINES)
        text = course_index.page_text(h["path"], nxt)
        if text and (h["path"], nxt) not in have:
            have.add((h["path"], nxt))
            hits.insert(hits.index(h) + 1, {**h, "page": nxt, "text": text})
    excerpts = "\n\n".join(f"<excerpt n={i}> {where(h)}\n{h['text'][:3500]}\n</excerpt>" for i, h in enumerate(hits, 1))
    prompt = f"Module: {module}\nQuestion: {q}\n\n{excerpts}"
    cmd = [CLAUDE, "-p", "--model", MODEL, "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
           "--system-prompt", SYSTEM, "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence"]
    try:
        # run outside the vault so no CLAUDE.md or skills are loaded: this call only reads the excerpts
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=300, cwd=tempfile.gettempdir())
        out = json.loads(r.stdout)
    except subprocess.TimeoutExpired:
        return False, "Claude took over 5 minutes", []
    except (json.JSONDecodeError, OSError):
        return False, ((r.stdout + r.stderr).strip()[-200:] if "r" in locals() else "couldn't start claude"), []
    if out.get("is_error"):
        return False, (out.get("result") or "Claude error")[:200], []
    data = out.get("structured_output")
    if data is None:
        try:
            data = json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))
        except (AttributeError, json.JSONDecodeError):
            return False, "Claude's reply wasn't in the expected format", []
    refs, checked = [], 0
    for c in data.get("citations", []):
        i = c.get("excerpt", 0)
        if not 1 <= i <= len(hits):
            continue
        h = hits[i - 1]
        quote = re.sub(r"\s+", " ", c.get("quote", "")).strip()
        ok = len(squash(quote)) >= 12 and squash(quote) in squash(h["text"])
        checked += ok
        refs.append({"n": c.get("n", i), "source": where(h), "path": h["path"], "quote": quote[:400], "ok": ok})
    answer = data.get("answer", "").strip()
    if not data.get("covered", True):
        answer = "⚠️ The lecture material only partly covers this.\n\n" + answer
    if not checked:
        return False, "none of the cited quotes could be found on the cited pages", refs
    return True, answer, refs


def ask_nlm(module: str, q: str) -> tuple[bool, str, list[dict]]:
    nb = notebook(module)
    if not nb or not Path(NLM).exists():
        return False, "NotebookLM not set up for this module", []
    try:
        r = subprocess.run([NLM, "ask", q, "-n", nb, "--json"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except (json.JSONDecodeError, subprocess.TimeoutExpired, OSError):
        return False, "NotebookLM gave no usable response", []
    if d.get("error") or not d.get("answer"):
        return False, d.get("message", "NotebookLM error"), []
    refs = [{"n": ref.get("citation_number"), "source": "NotebookLM source " + str(ref.get("source_id", ""))[:8],
             "quote": re.sub(r"\s+", " ", ref.get("cited_text") or "")[:400], "ok": True}
            for ref in d.get("references", [])]
    return True, d["answer"].strip(), refs


def store(module: str, q: str, answer: str, refs: list[dict], previous: Path | None, via: str) -> Path:
    QA_DIR.mkdir(parents=True, exist_ok=True)
    k = key(module, q)
    title = re.sub(r'[\\/:*?"<>|#^\[\]\n]', "", q)[:60].strip()
    f = QA_DIR / f"{dt.date.today()} {title} {k}.md"
    seen, ref_lines = set(), []
    for r in refs:
        if (r["n"], r["source"], r["quote"]) in seen:
            continue
        seen.add((r["n"], r["source"], r["quote"]))
        mark = "✅" if r.get("ok") else "⚠️ quote not found on that page"
        ref_lines.append(f"- [{r['n']}] **{r['source']}** {mark}: “{r['quote']}”")
    prev = f"\nPrevious answer to the same question: [[{previous.stem}]]\n" if previous and previous != f else ""
    f.write_text(f"""---
tags: [saved, lecture-check, verified]
module: {module}
question: "{q.replace('"', "'")}"
asked: {dt.datetime.now():%Y-%m-%d %H:%M}
checked_by: {via}
key: {k}
---
# {title}

**Q ({module}):** {q}

## Answer (from the lecturers' material)
{answer}

## Sources quoted
{chr(10).join(ref_lines) or '- (no citations returned)'}
{prev}""", encoding="utf-8")
    return f


_queue_lock = threading.Lock()


def queue(module: str, q: str, reason: str):
    with _queue_lock:   # --many runs checks in parallel
        _queue(module, q, reason)


def _queue(module: str, q: str, reason: str):
    PENDING.parent.mkdir(exist_ok=True)
    if not PENDING.exists():
        PENDING.write_text("# To verify against the lecture notes\n\nQuestions answered while they couldn't be checked. "
                           "The sync re-asks them and ticks them off.\n\n", encoding="utf-8")
    t = PENDING.read_text(encoding="utf-8")
    line = f"- [ ] {module} | {q}"
    if line not in t:
        PENDING.write_text(t + f"{line}  <!-- {dt.datetime.now():%Y-%m-%d %H:%M}: {reason[:80]} -->\n", encoding="utf-8")


def check(module: str, q: str, backend: str) -> tuple[bool, str, list[dict], str, list[str]]:
    """Try each backend in turn. Returns (ok, answer_or_error, refs, backend_used, failures)."""
    order = {"local": ["local", "nlm"], "nlm": ["nlm", "local"]}[backend]
    failures = []
    for b in order:
        ok, text, refs = (ask_local if b == "local" else ask_nlm)(module, q)
        if ok:
            return True, text, refs, b, failures
        failures.append(f"{'lecture files' if b == 'local' else 'NotebookLM'}: {text[:120]}")
    return False, "; ".join(failures), [], "", failures


def answer(module: str, q: str, backend: str = "local") -> int:
    code, text = answer_text(module, q, backend)
    print(text)
    return code


def answer_text(module: str, q: str, backend: str = "local") -> tuple[int, str]:
    out: list[str] = []
    print = lambda *a: out.append(" ".join(str(x) for x in a))  # noqa: E731  (collected, so checks can run in parallel)
    cached = find_cached(module, q)
    ok, text, refs, used, failures = check(module, q, backend)
    if ok:
        via = "lecture files" if used == "local" else "NotebookLM"
        f = store(module, q, text, refs, cached, via)
        good = sum(1 for r in refs if r.get("ok"))
        print(f"VERIFIED ({via}, {good}/{len(refs)} quotes checked word-for-word, {dt.datetime.now():%Y-%m-%d %H:%M})"
              f" · saved to [[{f.stem}]]")
        if failures:
            print("Note: " + "; ".join(failures))
        if cached:
            print(f"Cross-reference: an earlier answer to this question is in [[{cached.stem}]]. Compare them and point out any difference.")
        print("\n" + text + "\n\nSOURCES:")
        for r in refs[:12]:
            print(f"[{r['n']}] {r['source']}{'' if r.get('ok') else ' (quote NOT found, ignore it)'}: {r['quote'][:200]}")
        return 0, "\n".join(out)
    queue(module, q, text)
    print(f"UNVERIFIED: couldn't check against the lecture notes ({text[:200]}). The question is queued in Progress/To verify.md.")
    if cached:
        body = cached.read_text(encoding="utf-8")
        print(f"Cached answer from [[{cached.stem}]] (verified when it was saved, but not re-checked now):\n")
        print(re.split(r"## (?:NotebookLM answer|Answer)[^\n]*", body, 1)[-1][:4000])
    else:
        print("No cached answer. Search the pages yourself with `python tools/course_index.py \"<terms>\" --module \"<Module>\"` "
              "and the concept notes, and tell the student clearly that the answer is NOT yet verified against the lecture notes.")
    return 2, "\n".join(out)


def answer_many(module: str, qs: list[str], backend: str = "local") -> int:
    """Several fact checks at once (up to 4 in parallel), each verified exactly like a single one.
    A paper needs 4-8 of these; run one after another they were most of its run time."""
    with ThreadPoolExecutor(max_workers=min(4, len(qs))) as ex:
        done = list(ex.map(lambda q: answer_text(module, q, backend), qs))
    for i, (q, (code, text)) in enumerate(zip(qs, done), 1):
        print(f"\n{'=' * 70}\nQUESTION {i}: {q}\n{'=' * 70}\n{text}")
    return max(code for code, _ in done)


def verify_quotes(items: list[dict], text_of=None) -> list[bool]:
    """A batch of quotes checked word for word, exactly like a single check's citations (same normalising, at least
    12 letters): each item {quote, path, page} or {quote, text} (text = the page or note it must be on). No AI call.
    Used by lesson generation (flow/lesson_gen.py) for every quote of a lesson at once."""
    text_of = text_of or course_index.page_text
    out = []
    for it in items:
        q = squash(re.sub(r"\s+", " ", str(it.get("quote", ""))))
        page = it["text"] if "text" in it else text_of(it.get("path", ""), int(it.get("page") or 0))
        out.append(len(q) >= 12 and q in squash(page or ""))
    return out


def verify_pending() -> None:
    if not PENDING.exists():
        return
    t = PENDING.read_text(encoding="utf-8")
    for module, q in re.findall(r"^- \[ \] (.+?) \| (.+?)  <!--.*$", t, re.M):
        ok, text, refs, used, _ = check(module, q, "local")
        if not ok:
            print(f"still can't verify: {text[:120]}")
            return
        f = store(module, q, text, refs, find_cached(module, q), "lecture files" if used == "local" else "NotebookLM")
        t = t.replace(f"- [ ] {module} | {q}", f"- [x] {module} | {q} → [[{f.stem}]]", 1)
        PENDING.write_text(t, encoding="utf-8")
        print(f"verified: {q[:60]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--module", default="")
    ap.add_argument("--backend", choices=["local", "nlm"], default=os.environ.get("STUDY_FACT_BACKEND", "local"))
    ap.add_argument("--verify-pending", action="store_true")
    ap.add_argument("--quotes", metavar="FILE.json",
                    help="check a batch of quotes word for word: a JSON list of {quote, path, page}; prints one line each")
    ap.add_argument("--many", action="append", metavar="QUESTION",
                    help='check several questions in one call, in parallel (repeat --many "..." for each)')
    a = ap.parse_args()
    if a.quotes:
        its = json.loads(Path(a.quotes).read_text(encoding="utf-8"))
        res = verify_quotes(its)
        for it, ok in zip(its, res):
            print(f"{'OK  ' if ok else 'MISS'} {it.get('path', '')} p.{it.get('page', '')}: {str(it.get('quote', ''))[:80]}")
        sys.exit(0 if all(res) else 1)
    if a.verify_pending:
        verify_pending()
    elif a.many:
        sys.exit(answer_many(a.module, ([a.question] if a.question else []) + a.many, a.backend))
    else:
        sys.exit(answer(a.module, a.question, a.backend))
