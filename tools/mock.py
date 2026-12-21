"""Instant marking for multiple-choice mocks, done by the hub itself (no Claude, no usage, no marking drift).

A mock paper `Papers/<M>/<paper>.md` comes with a machine-readable key `Papers/<M>/.schemes/<paper> - key.json`:

    {"scoring": {"correct": 1, "abstain": 0, "wrong": 0, "abstain_letter": "E", "penalty_if_confirmed": 1},
     "questions": {"Q1": {"answer": "B", "concepts": ["Truth Tables"], "marks": 1, "explain": "one line, cited",
                          "traps": {"A": {"misconception": "implication-false-when-antecedent-false",
                                          "why": "treats F -> T as false", "pattern": "confused-terms"}}},
                   "Q8": {"answer": "A,C,F", ...}}}          # "select each": all and only those letters

`mark()` scores the answers saved in the paper, logs every question to results.jsonl (source "mock": unseen first
attempts), applies the mastery rules per concept, records each wrong answer in the mistake log, writes
`<paper> - Marked.md`, and works out whether choosing "I do not want any marks" would have paid off, from the
confidence the student gave before submitting (expected-value coaching).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import mastery
import mistakes
import results

ANSWER = re.compile(r"<!-- answer:(?P<id>[\w.-]+) -->\n(?P<body>.*?)<!-- /answer -->", re.S)


def key_path(paper: Path) -> Path:
    return paper.parent / ".schemes" / f"{paper.stem} - key.json"


def letters(text: str) -> set[str]:
    """The option letters in an answer box ('B', 'b', 'A, C' …); working text after them is ignored."""
    first = text.strip().splitlines()[0].replace(",", " ") if text.strip() else ""
    found = re.findall(r"\b([A-F])\b", first)
    if not found and len(first) <= 12:   # a short lower-case answer like "b" or "a c"
        found = re.findall(r"\b([a-f])\b", first)
    return {x.upper() for x in found}


def answers_in(paper_text: str) -> dict[str, str]:
    return {m["id"]: re.sub(r"!\[\[[^\]]+\]\]", "", m["body"]).strip() for m in ANSWER.finditer(paper_text)}


def mark(vault: Path, paper: Path, today: dt.date | None = None) -> dict:
    key = json.loads(key_path(paper).read_text(encoding="utf-8"))
    sc = {"correct": 1, "abstain": 0, "wrong": 0, "abstain_letter": "", "penalty_if_confirmed": 0} | key.get("scoring", {})
    given = answers_in(paper.read_text(encoding="utf-8"))
    side_f = paper.parent / ".attempts" / f"{paper.stem}.json"
    side = json.loads(side_f.read_text(encoding="utf-8")).get("parts", {}) if side_f.exists() else {}
    rel = paper.relative_to(vault).as_posix()
    module = paper.parent.name
    rows, per_concept = [], {}
    for qid, q in key["questions"].items():
        mine = letters(given.get(qid, ""))
        right = {x.strip().upper() for x in str(q["answer"]).split(",") if x.strip()}
        if not mine or (sc["abstain_letter"] and mine == {sc["abstain_letter"]}):
            status = "abstain"
        else:
            status = "correct" if mine == right else "wrong"
        of = q.get("marks", 1)
        got = of if status == "correct" else 0
        conf = side.get(qid, {}).get("confidence", "")
        rows.append({"q": qid, "mine": ",".join(sorted(mine)) or "-", "answer": ",".join(sorted(right)), "status": status,
                     "marks": got, "of": of, "confidence": conf, "concepts": q.get("concepts", []), "explain": q.get("explain", "")})
        results.add(vault, qid, q.get("concepts", []), "mcq", got, of, paper=rel, module=module, source="mock",
                    confidence=conf, seconds=side.get(qid, {}).get("seconds"))
        for c in q.get("concepts", []):
            a, b = per_concept.get(c, (0, 0))
            per_concept[c] = (a + got, b + of)
        if status == "wrong":
            for c in q.get("concepts", [])[:1]:
                # a distractor written to catch a known misconception diagnoses the mistake without any marking job
                trap = next((q.get("traps", {})[x] for x in sorted(mine) if x in q.get("traps", {})), {})
                try:
                    mistakes.add(vault, c, q.get("question") or f"{paper.stem} {qid}", ",".join(sorted(mine)),
                                 ",".join(sorted(right)), trap.get("category", "concept"), why=trap.get("why", ""),
                                 source=f"[[{paper.stem}]]", module=module, confidence=conf,
                                 pattern=trap.get("pattern", ""), misconception=trap.get("misconception", ""),
                                 root_concept=trap.get("root_concept", ""),
                                 summary=f"{paper.stem} {qid}: chose {','.join(sorted(mine))}, answer {','.join(sorted(right))}"
                                         + (f" ({trap['why']})" if trap.get("why") else ""))
                except Exception:
                    pass
    changes = [x for c, (a, b) in per_concept.items() if b and (x := mastery.update(vault, c, 100 * a / b, today=today))]
    total = sum(r["of"] for r in rows)
    got = sum(r["marks"] for r in rows)
    wrong = sum(1 for r in rows if r["status"] == "wrong")
    out = {"paper": rel, "got": got, "total": total, "pct": round(100 * got / total) if total else 0,
           "wrong": wrong, "abstained": sum(1 for r in rows if r["status"] == "abstain"),
           "penalised": got - wrong * sc["penalty_if_confirmed"] if sc["penalty_if_confirmed"] else None,
           "coaching": coaching(rows, sc), "rows": rows, "mastery": changes}
    write_marked(paper, out, sc)
    try:   # a personal mock (tools/mock_design.py): what each question was for, and how that went
        import mock_design
        mock_design.append_report(paper, out, key)
    except Exception as e:  # noqa: BLE001  (the marks are already saved)
        print("mock report:", e)
    try:   # the adaptive mock series (flow/mockseries.py): ledger, honest score, Not yet covered
        from flow import mockseries
        mockseries.after_marking(vault, paper, out, key)
    except Exception as e:  # noqa: BLE001
        print("mock series:", e)
    set_status(paper, out["pct"])
    return out


def coaching(rows: list[dict], sc: dict) -> list[str]:
    """When would "I do not want any marks" have scored more? Uses the student's own confidence vs results."""
    p = sc.get("penalty_if_confirmed") or 0
    if not sc.get("abstain_letter") or not p:
        return []
    tips = []
    for level in ("guess", "unsure", "sure"):
        ans = [r for r in rows if r["confidence"] == level and r["status"] != "abstain"]
        if len(ans) < 3:
            continue
        rate = sum(r["status"] == "correct" for r in ans) / len(ans)
        ev = rate * 1 - (1 - rate) * p
        tips.append(f"'{level}' answers: {round(100 * rate)}% right over {len(ans)} → if a wrong answer costs {p} mark, each one "
                    f"was worth {ev:+.2f} on average vs 0 for E. " + ("**Answering paid off.**" if ev > 0 else "**E would have scored more.**"))
    return tips


def write_marked(paper: Path, out: dict, sc: dict):
    lines = ["---", "tags: [marked, mock]", f"score: {out['pct']}", "---",
             f"# {paper.stem}: marked (by the hub, instantly)", "",
             f"**{out['got']}/{out['total']} ({out['pct']}%)**, {out['wrong']} wrong, {out['abstained']} left / E."]
    if out["penalised"] is not None:
        lines.append(f"If wrong answers lose {sc['penalty_if_confirmed']} mark each (the rule isn't confirmed yet): **{out['penalised']}/{out['total']}**.")
    if out["coaching"]:
        lines += ["", "## When to choose E", *[f"- {t}" for t in out["coaching"]]]
    lines += ["", "## Question by question", "| Q | You | Answer | | Sure? | Topic | Why |", "|---|---|---|---|---|---|---|"]
    mark_ = {"correct": "✓", "wrong": "✗", "abstain": "–"}
    for r in out["rows"]:
        lines.append(f"| {r['q']} | {r['mine']} | {r['answer']} | {mark_[r['status']]} | {r['confidence'] or ''} | "
                     f"{', '.join(f'[[{c}]]' for c in r['concepts'])} | {r['explain'].replace('|', '/')} |")
    if out["mastery"]:
        lines += ["", "## Mastery", *[f"- [[{m['concept']}]]: {m['old'] if m['old'] is not None else 'untested'} → {m['new']} ({m['band']})" for m in out["mastery"]]]
    (paper.parent / f"{paper.stem} - Marked.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_status(paper: Path, pct: int):
    raw = paper.read_bytes()
    crlf = b"\r\n" in raw
    t = raw.decode("utf-8").replace("\r\n", "\n")
    for k, v in (("status", "marked"), ("score", str(pct))):
        t = re.sub(rf"^{k}:.*$", f"{k}: {v}", t, count=1, flags=re.M) if re.search(rf"^{k}:", t, re.M) else t.replace("\n---", f"\n{k}: {v}\n---", 1)
    paper.write_bytes((t.replace("\n", "\r\n") if crlf else t).encode("utf-8"))
