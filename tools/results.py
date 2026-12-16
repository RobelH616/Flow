"""Per-question results, the raw data for exam analytics. One row per marked question part, append-only.

mark-paper (and the tutor's exam mode) call `add` for every part it marks. Confidence and time come from the
attempt sidecar the Study Hub saves while the student answers (Papers/<Module>/.attempts/<paper>.json).

    python tools/results.py add --paper "Papers/Computer Architecture/2026-10-24 Quiz 1.md" --q Q1a \
        --concepts "Two's Complement;Overflow" --type calculation --marks 2 --of 3
    python tools/results.py add --source tutor --module "Mathematics A" --q "quantifier negation" \
        --concepts "Universal and Existential Quantifiers" --type short --marks 1 --of 2 --confidence sure
    (tutor checks also say how the answer was earned, which the 0-5 skill levels need, tools/learner/level.py:
        --recall unprompted|prompted   asked cold, or straight after an explanation or hint
        --check placement|check|retest|edge|teach|final)
    python tools/results.py summary [--module NAME]

Question types: mcq, short, define, explain, calculation, trace, proof, code, compare, long, truefalse.
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
TYPES = ["mcq", "short", "define", "explain", "calculation", "trace", "proof", "code", "compare", "long", "truefalse"]
CONFIDENCE = ["guess", "unsure", "sure"]
RECALL = ["unprompted", "prompted"]
CHECKS = ["placement", "check", "retest", "edge", "teach", "final"]


def _file(vault: Path) -> Path:
    return vault / "Progress" / "results.jsonl"


def load(vault: Path = VAULT) -> list[dict]:
    f = _file(vault)
    if not f.exists():
        return []
    rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r.get("amended") not in VOID]   # voided marks (a bad card, not the student) never count


VOID = {"reset-fallback", "untaught"}


def attempt_sidecar(vault: Path, paper: str) -> dict:
    p = vault / paper
    f = p.parent / ".attempts" / (p.stem + ".json")
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def add(vault: Path, q: str, concepts: list[str], qtype: str, marks: float, of: float, paper: str = "", module: str = "",
        source: str = "paper", confidence: str = "", seconds: float | None = None, recall: str = "", check: str = "",
        self_marked: bool = False) -> dict:
    if qtype not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    if recall not in ("", *RECALL) or check not in ("", *CHECKS):
        raise ValueError(f"recall must be one of {', '.join(RECALL)}; check one of {', '.join(CHECKS)}")
    side = attempt_sidecar(vault, paper) if paper else {}
    part = side.get("parts", {}).get(q, {})
    module = module or (Path(paper).parent.name if paper else "")
    prior = [r for r in load(vault) if r["paper"] == paper and r["q"] == q] if paper else []
    row = {"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "source": source, "paper": paper, "module": module, "q": q,
           "concepts": concepts, "type": qtype, "marks": marks, "of": of,
           "confidence": confidence or part.get("confidence", ""),
           "seconds": seconds if seconds is not None else part.get("seconds"),
           "attempt": len(prior) + 1} | ({"recall": recall} if recall else {}) | ({"check": check} if check else {}) | ({"self_marked": True} if self_marked else {})
    f = _file(vault)
    f.parent.mkdir(exist_ok=True)
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    try:   # one line per paper (or source) per day in the student's journal, with the running total
        sys.path.insert(0, str(Path(__file__).parent))
        import journal
        same = [r for r in load(vault) if r["date"][:10] == row["date"][:10] and r["paper"] == paper and r["source"] == source]
        what = Path(paper).stem if paper else source
        journal.log(vault, "paper", f"Marked {what}: {sum(r['marks'] for r in same):g}/{sum(r['of'] for r in same):g} "
                    f"over {len(same)} part{'s' if len(same) != 1 else ''} ({module})", paper if paper.endswith(".md") else "",
                    key=f"marked-{what.lower().replace(' ', '-')}")
    except Exception:
        pass
    return row


def pct(rows: list[dict]) -> float | None:
    of = sum(r["of"] for r in rows)
    return round(100 * sum(r["marks"] for r in rows) / of) if of else None


def summary(rows: list[dict]) -> dict:
    """Aggregates for the analytics page. Each figure carries its sample size so small numbers aren't over-read."""
    def group(key):
        g = defaultdict(list)
        for r in rows:
            for k in (key(r) if isinstance(key(r), list) else [key(r)]):
                if k:
                    g[k].append(r)
        return {k: {"pct": pct(v), "n": len(v), "marks": sum(x["marks"] for x in v), "of": sum(x["of"] for x in v)}
                for k, v in sorted(g.items())}
    first = [r for r in rows if r["attempt"] == 1]
    retry = [r for r in rows if r["attempt"] > 1]
    timed = [r for r in rows if r.get("seconds") and r["of"]]
    by_day = defaultdict(list)
    for r in rows:
        by_day[(r["module"], r["date"][:10])].append(r)
    return {
        "n": len(rows), "overall": pct(rows),
        "by_module": group(lambda r: r["module"]),
        "by_concept": group(lambda r: r["concepts"]),
        "by_type": group(lambda r: r["type"]),
        "first_attempt": {"pct": pct(first), "n": len(first)}, "retry": {"pct": pct(retry), "n": len(retry)},
        "calibration": {c: {"pct": pct(v), "n": len(v)} for c in CONFIDENCE if (v := [r for r in rows if r.get("confidence") == c])},
        "seconds_per_mark": round(sum(r["seconds"] for r in timed) / sum(r["of"] for r in timed)) if timed else None,
        "trend": [{"module": m, "date": d, "pct": pct(v), "n": len(v)} for (m, d), v in sorted(by_day.items(), key=lambda x: x[0][1])],
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add")
    p.add_argument("--q", required=True); p.add_argument("--concepts", required=True); p.add_argument("--type", required=True)
    p.add_argument("--marks", type=float, required=True); p.add_argument("--of", type=float, required=True)
    p.add_argument("--paper", default=""); p.add_argument("--module", default=""); p.add_argument("--source", default="paper")
    p.add_argument("--confidence", default="", choices=["", *CONFIDENCE]); p.add_argument("--seconds", type=float)
    p.add_argument("--recall", default="", choices=["", *RECALL]); p.add_argument("--check", default="", choices=["", *CHECKS])
    p = sub.add_parser("summary"); p.add_argument("--module", default="")
    a = ap.parse_args()
    if a.cmd == "add":
        r = add(VAULT, a.q, [c.strip() for c in a.concepts.split(";") if c.strip()], a.type, a.marks, a.of, a.paper,
                a.module, a.source, a.confidence, a.seconds, a.recall, a.check)
        print(f"logged {r['q']}: {r['marks']}/{r['of']} (attempt {r['attempt']})")
        if a.check or a.recall:   # the levels after this answer, straight from the evidence (the tutor shows these, never its own)
            try:
                from learner import cli as _cli, level as _level
                m = _cli.current(VAULT)
                print(_level.skill_map(m["levels"], [c for c in r["concepts"] if c in m["levels"]]))
            except Exception as e:
                print(f"(levels unavailable: {e})")
    else:
        rows = [r for r in load(VAULT) if not a.module or r["module"] == a.module]
        print(json.dumps(summary(rows), indent=1, ensure_ascii=False))
