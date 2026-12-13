"""A short picture of where the student stands, given to the tutor with every message so it teaches to them:
weakest topics, open mistakes and the kinds of error they repeat, topics they're confidently wrong about, how they
score by question type, and what's due soon. Built from the vault's own records (concept mastery, Progress/
mistakes.json, Progress/results.jsonl); says plainly when there isn't enough data yet.

    python tools/learner_profile.py [--module "<Module>"]
"""
from __future__ import annotations
import os

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mistakes  # noqa: E402
import results  # noqa: E402

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])


def _num(fm: str, key: str) -> float | None:
    m = re.search(rf"^{key}:\s*([\d.]+)\s*$", fm, re.M)
    return float(m.group(1)) if m else None


def concepts(vault: Path, module: str = "") -> list[dict]:
    out = []
    for p in vault.glob(f"Modules/{module or '*'}/Concepts/*.md"):
        t = p.read_text(encoding="utf-8", errors="replace")
        fm = t[4:t.find("\n---", 4)] if t.startswith("---\n") else ""
        vals = [v for v in (_num(fm, "mastery"), _num(fm, "code")) if v is not None]
        out.append({"name": p.stem, "module": p.parent.parent.name, "score": min(vals) if vals else None,
                    "tested": int(_num(fm, "tested") or 0)})
    return out


def profile(vault: Path = VAULT, module: str = "", deadlines: list[str] = ()) -> str:
    lines = []
    cs = concepts(vault, module)
    tested = [c for c in cs if c["score"] is not None]
    if tested:
        band = Counter("weak" if c["score"] < 50 else "shaky" if c["score"] < 80 else "strong" for c in tested)
        lines.append(f"Mastery: {len(tested)}/{len(cs)} topics tested ({band['strong']} strong, {band['shaky']} shaky, "
                     f"{band['weak']} weak).")
        weakest = sorted((c for c in tested if c["score"] < 80), key=lambda c: c["score"])[:8]
        if weakest:
            lines.append("Weakest topics: " + "; ".join(f"{c['name']} {c['score']:.0f}%" for c in weakest) + ".")
    else:
        lines.append(f"Mastery: none of the {len(cs)} topics tested yet. Find their level with quick questions first.")

    try:   # the learner model: today's estimates with ranges, what's fading, prerequisites to fix first, patterns
        from learner import cli as learner_cli
        lines += learner_cli.text(learner_cli.current(vault), module).splitlines()[1:]
    except Exception as e:   # the profile must never fail a tutor message
        lines.append(f"(learner model unavailable: {e})")

    log = vault / "Progress" / "flashcards" / "reviews.jsonl"
    if log.exists():
        # flashcard recall per topic: the share of reviews that weren't "again"
        seen: dict[str, list[bool]] = {}
        for l in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(l) if l.strip() else {}
            path = (e.get("after") or {}).get("path", "")
            if e.get("type") == "review" and path and (not module or path.startswith(f"Modules/{module}/")):
                seen.setdefault(Path(path).stem, []).append(e["grade"] != "again")
        poor = sorted(((n, sum(v) / len(v)) for n, v in seen.items() if len(v) >= 4 and sum(v) / len(v) < 0.8),
                      key=lambda x: x[1])
        if poor:
            lines.append("Flashcards they keep forgetting (recall rate): " + "; ".join(f"{n} {r:.0%}" for n, r in poor[:6]) + ".")

    ms = [m for m in mistakes.load(vault) if m["status"] == "open" and (not module or m["module"] == module)]
    if ms:
        cats = Counter()
        for m in ms:   # a reopened record counts each time it happened
            if m.get("class") != "fragile":
                cats[m["category"]] += 1 + m.get("repeats", 0) * (m.get("schema") == 2)
        lines.append("Kinds of mistake they keep making: " + ", ".join(f"{mistakes.CATEGORIES[c]} ×{n}" for c, n in cats.most_common(4)) + ".")
        rep = [m for m in ms if m.get("repeats")]
        lines.append("Open mistakes (retest these when relevant): " + "; ".join(
            f"[{m['id']}] {m['concept']}: {m['summary'][:90]}" + (" (REPEATED)" if m.get("repeats") else "")
            for m in sorted(ms, key=lambda m: (-m.get("repeats", 0), m["date"]))[:8]) + ".")
        if rep:
            lines.append(f"{len(rep)} mistake(s) have come back after being seen before: go deeper than last time.")

    rows = [r for r in results.load(vault) if not module or r["module"] == module]
    if rows:
        s = results.summary(rows)
        lines.append(f"Exam results: {s['overall']}% over {s['n']} questions; unseen first attempts "
                     f"{s['first_attempt']['pct']}% (n={s['first_attempt']['n']}).")
        types = sorted(((t, v) for t, v in s["by_type"].items() if v["n"] >= 2), key=lambda tv: tv[1]["pct"])
        if types:
            lines.append("By question type, weakest first: " + ", ".join(f"{t} {v['pct']}%" for t, v in types[:4]) + ".")
        cal = s["calibration"]
        if cal.get("sure", {}).get("n", 0) >= 3 and cal["sure"]["pct"] < 75:
            lines.append(f"Over-confident: answers marked 'sure' score only {cal['sure']['pct']}%. Make them justify each step.")
        over = sorted({c for r in rows if r.get("confidence") == "sure" and r["of"] and r["marks"] / r["of"] < 0.5
                       for c in r["concepts"]})
        if over:
            lines.append("Confidently wrong about: " + ", ".join(over[:6]) + ".")
        if s["seconds_per_mark"]:
            lines.append(f"Pace: {s['seconds_per_mark']}s per mark.")
    else:
        lines.append("No marked exam answers yet.")
    wf = vault / "Progress" / "wrappers.jsonl"
    if wf.exists():
        ws = [json.loads(l) for l in wf.read_text(encoding="utf-8").splitlines() if l.strip()]
        ws = [w for w in ws if w.get("change") and (not module or w.get("module") in (module, "Mixed"))][-3:]
        if ws:
            lines.append("Their own plans after recent papers (hold them to these): " + "; ".join(
                f"{Path(w['paper']).stem} ({w.get('score')}%): {w['change'][:160]}" for w in ws) + ".")
    if deadlines:
        lines.append("Coming up: " + "; ".join(deadlines[:4]) + ".")
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="")
    print(profile(VAULT, ap.parse_args().module))
