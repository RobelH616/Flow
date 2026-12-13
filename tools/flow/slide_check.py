"""The AI check of slide pages the coverage map couldn't match to any idea (so no content is missed).

Word matching (coverage.anchor_slides) can't see that a diagram, a code listing or a worked example is about an idea
already taught. For each lecture, its unmatched pages (up to BATCH per call) go to Claude with every idea of that
lecture, and each page comes back as one of:
  covered   it teaches nothing beyond the ideas listed (which ones)        -> anchored to them, no longer a gap
  trivial   title / outline / admin / a picture with no examinable content -> not counted
  nonexam   marked not examinable, or clearly beyond the course            -> shown greyed, not counted
  gap       examinable content no idea covers                              -> a new idea of its own (label = the
                                                                              model's one-sentence summary), taught
                                                                              and checked like any other
Verdicts are kept in .hub/flow/coverage/<module>.slidecheck.json (keyed by page and the page text's hash, so a
changed page is checked again) and coverage.build applies them. Explanations for new ideas are written when you
reach them (or overnight), not all at once.

    cd tools; python -m flow.slide_check --module "Mathematics A" [--dry-run] [--limit N]
    cd tools; python -m flow.slide_check --all
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
VAULT = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)

BATCH = 10
MODEL = os.environ.get("FLOW_SLIDECHECK_MODEL", "sonnet")
SYSTEM = (
    "You check a university lecture's slide pages against the list of ideas a student will be taught from that "
    "lecture, so nothing examinable is missed. For EACH page decide:\n"
    "  covered: everything examinable on it is already in the listed ideas (give their numbers);\n"
    "  trivial: a title, outline, admin, a recap with nothing new, or a picture/diagram whose point is already "
    "listed with no new fact;\n"
    "  nonexam: marked not examinable, or clearly optional background;\n"
    "  gap: it states, defines, shows or works through something examinable that NO listed idea covers. Then give "
    "summary: ONE plain sentence (max 30 words) stating that content itself, in the lecture's notation, as a fact "
    "to learn (not 'this slide shows...').\n"
    "Be strict about gap: a new definition, rule, edge case, notation, worked-example method or code behaviour "
    "counts; rewording of a listed idea does not.\n"
    "Output NDJSON ONLY, one line per page, in the order given:\n"
    "{\"page\":<n>,\"verdict\":\"covered|trivial|nonexam|gap\",\"ideas\":[<idea numbers>],\"summary\":\"...\"}")


def _h(s: str) -> str:
    return hashlib.sha1(" ".join((s or "").split()).encode()).hexdigest()[:10]


def check_file(vault: Path, module: str) -> Path:
    from . import coverage
    return coverage.cov_dir(vault) / f"{module}.slidecheck.json"


def load(vault: Path, module: str) -> dict:
    try:
        return json.loads(check_file(vault, module).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(vault: Path, module: str, d: dict):
    f = check_file(vault, module)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def pending(vault: Path, module: str) -> list[dict]:
    """The unmatched pages not yet checked (or whose text changed), grouped by lecture: [{lecture, pages, ideas}]."""
    from . import coverage, ideas as ideas_mod
    cov = coverage.build(vault, module)
    done = load(vault, module)
    entries = ideas_mod.module_ideas(vault, module)
    by_topic = {e["topic"]: e for e in entries}
    texts = {}
    c = coverage._db(vault)
    out: dict[str, dict] = {}
    try:
        for topic, t in cov["topics"].items():
            for g in t.get("gaps", []):
                if "#p=" not in g:
                    continue
                path, page = g.split("#p=")
                row = c.execute("SELECT text FROM pages WHERE path=? AND page=?", (path, int(page))).fetchone() if c else None
                text = (row or [""])[0] or ""
                texts[g] = text
                prev = done.get(g)
                if prev and prev.get("hash") == _h(text):
                    continue
                e = by_topic.get(topic) or {}
                lec = e.get("lecture", "") or topic
                grp = out.setdefault(lec, {"lecture": lec, "pages": [], "topics": []})
                grp["pages"].append({"ref": g, "path": path, "page": int(page), "text": text, "topic": topic})
                if topic not in grp["topics"]:
                    grp["topics"].append(topic)
    finally:
        if c:
            c.close()
    for grp in out.values():   # every idea of the lecture (its topics), so "covered" can point at any of them
        lec_topics = [e for e in entries if (e.get("lecture") or e["topic"]) == grp["lecture"]] or [by_topic[t] for t in grp["topics"] if t in by_topic]
        grp["ideas"] = [(i["id"], e["topic"], i["label"]) for e in lec_topics for i in e["ideas"]][:160]
    return list(out.values())


def _prompt(grp: dict, pages: list[dict]) -> str:
    ideas = "\n".join(f"{k}. [{t}] {lab[:140]}" for k, (_, t, lab) in enumerate(grp["ideas"], 1))
    pg = "\n\n".join(f"<page n={k} file=\"{Path(p['path']).name}\" p={p['page']}>\n{p['text'][:1800]}\n</page>"
                     for k, p in enumerate(pages, 1))
    return f"Lecture: {grp['lecture']}\n\nIdeas the student will be taught:\n{ideas}\n\nPages to check:\n{pg}"


def run(vault: Path, module: str, limit: int = 0, dry: bool = False, runner=None, log=print) -> dict:
    """Check the pending pages. Returns counts. `runner(system, prompt)` yields text and a final result dict."""
    from . import coverage, explain, ideas as ideas_mod
    groups = pending(vault, module)
    todo = sum(len(g["pages"]) for g in groups)
    calls = sum((len(g["pages"]) + BATCH - 1) // BATCH for g in groups)
    stats = {"module": module, "pages": todo, "calls": calls, "covered": 0, "trivial": 0, "nonexam": 0, "gap": 0,
             "unanswered": 0, "cost": 0.0}
    if dry or not todo:
        return stats
    done = load(vault, module)
    made = 0
    run_ = runner or (lambda s, p: explain.stream_claude(s, p, timeout=600, model=MODEL, effort="low"))
    for grp in groups:
        for k in range(0, len(grp["pages"]), BATCH):
            if limit and made >= limit:
                return stats
            pages = grp["pages"][k:k + BATCH]
            made += 1
            text = ""
            try:
                for piece in run_(SYSTEM, _prompt(grp, pages)):
                    if isinstance(piece, dict):
                        stats["cost"] += piece.get("total_cost_usd") or 0.0
                        text = text or piece.get("result", "")
                        continue
                    text += piece
            except Exception as e:
                log(f"  {grp['lecture']}: failed ({str(e)[:120]}); those pages stay listed as gaps")
                stats["unanswered"] += len(pages)
                continue
            got = {}
            for line in text.splitlines():
                line = line.strip().strip("`")
                if not line.startswith("{"):
                    continue
                try:
                    o = json.loads(line)
                    got[int(o.get("page"))] = o
                except (ValueError, TypeError):
                    continue
            for n, p in enumerate(pages, 1):
                o = got.get(n)
                if not o or o.get("verdict") not in ("covered", "trivial", "nonexam", "gap"):
                    stats["unanswered"] += 1
                    continue
                v = o["verdict"]
                ids = [grp["ideas"][int(i) - 1][0] for i in (o.get("ideas") or []) if str(i).isdigit() and 1 <= int(i) <= len(grp["ideas"])]
                if v == "covered" and not ids:
                    v = "trivial"
                rec = {"verdict": v, "ideas": ids, "summary": str(o.get("summary") or "")[:300], "hash": _h(p["text"]),
                       "topic": p["topic"], "checked": dt.date.today().isoformat(), "model": MODEL}
                if v == "gap" and rec["summary"]:
                    rec["idea"] = _add_gap_idea(vault, module, p, rec["summary"])
                done[p["ref"]] = rec
                stats[v] += 1
            _save(vault, module, done)
            log(f"  {grp['lecture']}: {len(pages)} page(s) checked")
    ideas_mod._memo.clear()
    coverage.build(vault, module)
    return stats


def _add_gap_idea(vault: Path, module: str, p: dict, summary: str) -> str:
    """A real gap becomes an idea of the topic the page sits under (label = the summary, the page as its source)."""
    from . import coverage
    extra = coverage.load_extra(vault, module)
    lst = extra.setdefault(p["topic"], [])
    note = ""
    try:
        from . import ideas as ideas_mod
        note = (ideas_mod.topic_entry(vault, module, p["topic"]) or {}).get("note", "")
    except Exception:
        pass
    iid = "i" + hashlib.sha1(f"{note}|{p['ref']}".encode()).hexdigest()[:10]
    if iid not in [i["id"] for i in lst]:
        lst.append({"id": iid, "topic": p["topic"], "label": summary, "where": "slide", "terms": [],
                    "words": sorted(coverage.words(summary))[:6], "line": 0, "spans": [], "origin": "slide",
                    "slide_refs": [{"path": p["path"], "page": p["page"]}], "hash": _h(summary), "nonexam": False,
                    "from_check": True})
        f = coverage.extra_file(vault, module)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(extra, ensure_ascii=False, indent=1), encoding="utf-8")
    return iid


def apply(vault: Path, module: str, topics: dict):
    """Called by coverage.build: the stored verdicts update each topic's slides, gaps and %."""
    done = load(vault, module)
    if not done:
        return
    for t in topics.values():
        for s in t.get("slides", []):
            ref = f"{s['path']}#p={s['page']}"
            v = done.get(ref)
            if not v or s.get("ideas"):
                continue
            if v["verdict"] == "covered":
                s["ideas"] = v["ideas"] or ["ai"]
            elif v["verdict"] == "trivial":
                s["trivial"] = True
            elif v["verdict"] == "nonexam":
                s["nonexam"] = True
            elif v["verdict"] == "gap" and v.get("idea"):
                s["ideas"] = [v["idea"]]
            s["ai"] = v["verdict"]
        t["gaps"] = [g for g in t.get("gaps", []) if "#p=" not in g or not done.get(g) or done[g]["verdict"] not in ("covered", "trivial", "nonexam")
                     and not (done[g]["verdict"] == "gap" and done[g].get("idea"))]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="at most this many calls")
    a = ap.parse_args()
    from flow import planner   # noqa: E402
    mods = [a.module] if a.module else (planner.exam_modules(VAULT, planner.now()) if a.all else [])
    for m in mods:
        print(f"{m}:")
        s = run(VAULT, m, limit=a.limit, dry=a.dry_run)
        print(("  would check" if a.dry_run else "  checked"), f"{s['pages']} page(s) in {s['calls']} call(s)"
              + ("" if a.dry_run else f": {s['covered']} covered, {s['trivial']} trivial, {s['nonexam']} not examinable, "
                 f"{s['gap']} real gaps -> new ideas, {s['unanswered']} unanswered · ${s['cost']:.3f}"))
