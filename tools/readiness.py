"""Exam readiness per assessment, from unseen first attempts under exam conditions only (mocks, first attempts at
papers). Predicted mark = share of marks earned, with a Wilson 95% interval over the questions answered; below
MIN_QUESTIONS it says "not enough data" rather than faking precision. Coverage = share of the module's topics
attempted at least once under exam conditions. Also: the topics costing the most marks, and days left.
"""
from __future__ import annotations

import math
from pathlib import Path

MIN_QUESTIONS = 20
EXAM_SOURCES = ("mock", "paper")


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def readiness(module: str, rows: list[dict], topics: list[str]) -> dict:
    mine = [r for r in rows if r.get("module") == module and r.get("source") in EXAM_SOURCES and r.get("attempt", 1) == 1]
    n = len(mine)
    got = sum(r["marks"] for r in mine)
    total = sum(r["of"] for r in mine)
    out = {"module": module, "questions": n, "enough": n >= MIN_QUESTIONS, "predicted": None, "low": None, "high": None}
    if total:
        share = got / total
        out["predicted"] = round(100 * share)
        if n >= MIN_QUESTIONS:
            lo, hi = wilson(share * n, n)   # per-question proportion; papers with multi-mark parts are approximated
            out["low"], out["high"] = round(100 * lo), round(100 * hi)
    tried = {c for r in mine for c in r.get("concepts", [])}
    out["coverage"] = round(100 * len(tried & set(topics)) / len(topics)) if topics else None
    out["covered"], out["topics"] = len(tried & set(topics)), len(topics)
    lost: dict[str, float] = {}
    for r in mine:
        for c in r.get("concepts", []):
            lost[c] = lost.get(c, 0) + (r["of"] - r["marks"]) / max(1, len(r.get("concepts", [])))
    out["costing"] = [{"concept": c, "lost": round(v, 1)} for c, v in sorted(lost.items(), key=lambda kv: -kv[1]) if v > 0][:3]
    return out


def topics_of(vault: Path, module: str) -> list[str]:
    return sorted(p.stem for p in vault.glob(f"Modules/{module}/Concepts/*.md"))
