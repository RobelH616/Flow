"""Ask the course material (NotebookLM) a question: the ONLY way Claude answers course-content questions.

Always calls NotebookLM, even when the same question was answered before, and cross-references the cached
answer in the vault. Every verified answer is stored in Obsidian (Saved/NotebookLM/) with the lecturers'
quoted text, so it can be recalled later. If NotebookLM is unavailable (e.g. rate-limited) it returns the
cached answer marked UNVERIFIED and queues the question in Progress/To verify.md; the material sync
re-asks queued questions once NotebookLM is back.

    python tools/ask_course.py "What is the minimal SoP for f = Σm(0,1,2,3,6)?" --module "Computer Architecture"
    python tools/ask_course.py --verify-pending
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(__file__).resolve().parents[1]
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
QA_DIR = VAULT / "Saved" / "NotebookLM"
PENDING = VAULT / "Progress" / "To verify.md"


def norm(q: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()


def key(module: str, q: str) -> str:
    return hashlib.sha1(f"{module}|{norm(q)}".encode()).hexdigest()[:10]


def notebook(module: str) -> str:
    ov = (VAULT / "Modules" / module / "_Overview.md").read_text(encoding="utf-8")
    return re.search(r"^notebooklm:\s*(\S+)", ov, re.M).group(1)


def source_titles(module: str, nb: str) -> dict[str, str]:
    cache = VAULT / ".hub" / f"sources-{key(module, 'x')}.json"
    if cache.exists() and cache.stat().st_mtime > dt.datetime.now().timestamp() - 86400:
        return json.loads(cache.read_text(encoding="utf-8"))
    r = subprocess.run([NLM, "source", "list", "-n", nb, "--json"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        d = json.loads(r.stdout[r.stdout.find("{") if r.stdout.lstrip().startswith("{") else r.stdout.find("["):])
        items = d.get("sources", d) if isinstance(d, dict) else d
        m = {s["id"]: s.get("title", "") for s in items}
        cache.write_text(json.dumps(m), encoding="utf-8")
        return m
    except Exception:
        return {}


def find_cached(module: str, q: str) -> Path | None:
    k = key(module, q)
    hits = sorted(QA_DIR.glob(f"*{k}*.md")) if QA_DIR.exists() else []
    return hits[-1] if hits else None


def ask_nlm(module: str, q: str) -> tuple[bool, str, list[dict]]:
    nb = notebook(module)
    r = subprocess.run([NLM, "ask", q, "-n", nb, "--json"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except json.JSONDecodeError:
        return False, (r.stdout + r.stderr).strip()[-300:] or "no response", []
    if d.get("error") or not d.get("answer"):
        return False, d.get("message", "NotebookLM error"), []
    titles = source_titles(module, nb)
    refs = []
    for ref in d.get("references", []):
        refs.append({"n": ref.get("citation_number"), "source": titles.get(ref.get("source_id"), ref.get("source_id", "")),
                     "quote": re.sub(r"\s+", " ", ref.get("cited_text") or "")[:400]})
    return True, d["answer"].strip(), refs


def store(module: str, q: str, answer: str, refs: list[dict], previous: Path | None) -> Path:
    QA_DIR.mkdir(parents=True, exist_ok=True)
    k = key(module, q)
    title = re.sub(r'[\\/:*?"<>|#^\[\]\n]', "", q)[:60].strip()
    f = QA_DIR / f"{dt.date.today()} {title} {k}.md"
    seen, ref_lines = set(), []
    for r in refs:
        if (r["n"], r["source"]) in seen:
            continue
        seen.add((r["n"], r["source"]))
        ref_lines.append(f"- [{r['n']}] **{r['source']}**: “{r['quote']}”")
    prev = f"\nPrevious answer to the same question: [[{previous.stem}]]\n" if previous and previous != f else ""
    f.write_text(f"""---
tags: [saved, notebooklm, verified]
module: {module}
question: "{q.replace('"', "'")}"
asked: {dt.datetime.now():%Y-%m-%d %H:%M}
key: {k}
---
# {title}

**Q ({module}):** {q}

## NotebookLM answer (from the lecturers' material)
{answer}

## Sources quoted
{chr(10).join(ref_lines) or '- (no citations returned)'}
{prev}""", encoding="utf-8")
    return f


def queue(module: str, q: str, reason: str):
    PENDING.parent.mkdir(exist_ok=True)
    if not PENDING.exists():
        PENDING.write_text("# To verify against NotebookLM\n\nQuestions answered while NotebookLM was unavailable. The sync re-asks them and ticks them off.\n\n", encoding="utf-8")
    t = PENDING.read_text(encoding="utf-8")
    line = f"- [ ] {module} | {q}"
    if line not in t:
        PENDING.write_text(t + f"{line}  <!-- {dt.datetime.now():%Y-%m-%d %H:%M}: {reason[:80]} -->\n", encoding="utf-8")


def answer(module: str, q: str) -> int:
    cached = find_cached(module, q)
    ok, text, refs = ask_nlm(module, q)
    if ok:
        f = store(module, q, text, refs, cached)
        print(f"VERIFIED (NotebookLM, {dt.datetime.now():%Y-%m-%d %H:%M}) · saved to [[{f.stem}]]")
        if cached:
            print(f"Cross-reference: an earlier answer to this question is in [[{cached.stem}]]. Compare them and point out any difference.")
        print("\n" + text + "\n\nSOURCES:")
        for r in refs[:12]:
            print(f"[{r['n']}] {r['source']}: {r['quote'][:200]}")
        return 0
    queue(module, q, text)
    print(f"UNVERIFIED: NotebookLM unavailable ({text[:120]}). The question is queued in Progress/To verify.md.")
    if cached:
        print(f"Cached answer from [[{cached.stem}]] (verified when it was saved, but not re-checked now):\n")
        print(cached.read_text(encoding="utf-8").split("## NotebookLM answer", 1)[-1][:4000])
    else:
        print("No cached NotebookLM answer. Fall back to Modules/<module>/Lectures/.nlm/ (earlier NotebookLM extracts) "
              "and the concept notes, and tell the student clearly that the answer is NOT yet verified against the lecture notes.")
    return 2


def verify_pending() -> None:
    if not PENDING.exists():
        return
    t = PENDING.read_text(encoding="utf-8")
    for line in re.findall(r"^- \[ \] (.+?) \| (.+?)  <!--.*$", t, re.M):
        module, q = line
        ok, text, refs = ask_nlm(module, q)
        if not ok:
            print(f"still unavailable: {text[:80]}")
            return
        f = store(module, q, text, refs, find_cached(module, q))
        t = t.replace(f"- [ ] {module} | {q}", f"- [x] {module} | {q} → [[{f.stem}]]", 1)
        PENDING.write_text(t, encoding="utf-8")
        print(f"verified: {q[:60]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--module", default="")
    ap.add_argument("--verify-pending", action="store_true")
    a = ap.parse_args()
    if a.verify_pending:
        verify_pending()
    else:
        sys.exit(answer(a.module, a.question))
