"""Algorithm trace and complexity questions for the hub's Algorithms page, marked by running the lecture code.

A question is made with its answer computed by tools/algo_check.py and kept server-side in .hub/algo/ (the page
never sees it before submitting). Marking records everything where the rest of the system reads it:
- Progress/results.jsonl (type trace / mcq, linked concepts): analytics, readiness, topic history for the tutor;
- the mistake log (+ the concept note's ## Gaps) for a wrong trace step or complexity class, with the first
  wrong step as the misconception to retest;
- Practice/Algorithms/Trace log.md in Obsidian: every attempt, the trace given vs expected.
"""
from __future__ import annotations
import os

import datetime as dt
import json
import random
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import algo_check as ac  # noqa: E402

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
MODULE = "Imperative and Functional Programming"
CONCEPTS = {"selection": ["Selection Sort"], "insertion": ["Insertion Sort"], "quick": ["Quick Sort", "Divide and Conquer Sorting"],
            "merge": ["Merge Sort", "Divide and Conquer Sorting"], "binary": ["Binary Search"], "linear": ["Linear Search"]}
NAMES = {"selection": "selection sort", "insertion": "insertion sort", "quick": "quick sort", "merge": "merge sort",
         "binary": "binary search", "linear": "linear search"}
# what one step of the trace is, in the words the page shows (each matches algo_check's step records)
STEP_HELP = {
    "selection": "the whole array after each pass of the outer loop (m = n-1 down to 1)",
    "insertion": "the whole array after each pass of the outer loop (m = 1 up to n-1)",
    "quick": "the whole array after each call to partition, in the order quickSort makes them",
    "merge": "the merged segment (just its values) after each call to merge, in order",
    "binary": "start, end, mid for each time round the loop",
    "linear": "the index i checked at each step",
}
CASES = {"worst": "worst case", "best": "best case"}
LOG = "Practice/Algorithms/Trace log.md"


def _store(vault: Path) -> Path:
    d = vault / ".hub" / "algo"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_question(vault: Path, kind: str = "trace", alg: str | None = None, rng: random.Random | None = None) -> dict:
    rng = rng or random.Random()
    if kind == "trace":
        alg = alg or rng.choice(["selection", "insertion", "quick", "merge", "binary"])
        if alg == "binary":
            letters = sorted(rng.sample("abcdefghijklmnopqrstuvwxyz", rng.randrange(9, 16)))
            target = rng.choice(letters + [chr(ord(letters[-1]) + 1)] if letters[-1] < "z" else letters)
            data, variant = letters, rng.choice(["code", "slides"])
            how = ("search.c's binarySearch: start = 0, end = n, mid = start + (end - start) / 2, end = mid or start = mid + 1"
                   if variant == "code" else
                   "the slides' walk-through: start = 0, end = n - 1, mid = start + (end - start) / 2, end = mid - 1 or start = mid + 1")
            text = f"Trace binary search for '{target}' in {', '.join(data)} using {how}. Integer division."
        else:
            data, target, variant = rng.sample(range(1, 30), rng.randrange(5, 8)), None, "code"
            text = f"Trace the lecture's {NAMES[alg]} (sort.c) on [{', '.join(map(str, data))}]."
        answer = ac.trace(alg, data, target, variant)
        q = {"kind": "trace", "alg": alg, "data": data, "target": target, "variant": variant, "text": text,
             "step_help": STEP_HELP[alg], "steps_expected": len(answer["steps"]), "source": answer["source"]}
    else:
        alg = alg or rng.choice(["selection", "insertion", "quick", "merge", "binary", "linear"])
        case = rng.choice(list(CASES))
        g = ac.growth_builtin(alg, case, sizes=[2 ** k for k in range(3, 12)])
        q = {"kind": "growth", "alg": alg, "case": case, "answer": g["class"], "points": g["points"],
             "text": f"What is the {CASES[case]} runtime complexity of the lecture's {NAMES[alg]}, in big O notation?",
             "options": [c for c, _ in ac.CLASSES], "source": g["source"]}
    q["id"] = secrets.token_hex(6)
    q["concepts"] = CONCEPTS[alg] + (["Big O Notation", "Runtime Complexity"] if kind == "growth" else [])
    (_store(vault) / f"{q['id']}.json").write_text(json.dumps(q), encoding="utf-8")
    shown = {k: v for k, v in q.items() if k not in ("answer", "points", "steps_expected")}
    if kind == "trace":
        shown["steps_expected"] = q["steps_expected"]   # how many lines to write is part of the question
    return shown


def _log(vault: Path, line: str):
    f = vault / LOG
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("---\ntags: [practice, algorithms]\n---\n# Algorithm traces and complexity\n\n"
                     "Every attempt from the hub's Algorithms page, marked by running the lecture's own code "
                     "(`tools/algo_check.py`). Wrong steps also go to the concept's `## Gaps`.\n\n", encoding="utf-8")
    with f.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def mark(vault: Path, qid: str, steps: list[str] | None = None, answer: str = "", confidence: str = "",
         seconds: float | None = None) -> dict:
    f = _store(vault) / f"{qid}.json"
    q = json.loads(f.read_text(encoding="utf-8"))
    import mistakes
    import results
    links = ", ".join(f"[[{c}]]" for c in q["concepts"])
    when = f"{dt.datetime.now():%Y-%m-%d %H:%M}"
    if q["kind"] == "trace":
        r = ac.check_trace(q["alg"], q["data"], steps or [], q["target"], q["variant"])
        marks, of = r["correct_steps"], r["total_steps"]
        results.add(vault, f"trace {q['alg']} {qid}", q["concepts"], "trace", marks, of, module=MODULE,
                    source="algorithms", confidence=confidence, seconds=seconds)
        if not r["all_correct"]:
            i = r["first_wrong"] - 1
            row = r["rows"][i]
            mistakes.add(vault, q["concepts"][0], f"{q['text']} Step {i + 1}: {q['step_help']}.",
                         ", ".join(row["given"] or ["(missing)"]), ", ".join(row["expected"] or ["(no such step)"]),
                         "method", why=f"first wrong step of the {NAMES[q['alg']]} trace is step {i + 1}",
                         followup=f"Trace {NAMES[q['alg']]} on a new input, checking step {i + 1} against the code.",
                         source=LOG, module=MODULE, confidence=confidence)
        _log(vault, f"- {when} · {links} · trace {NAMES[q['alg']]} on `{q['data']}`"
                    f"{' for ' + repr(q['target']) if q['target'] else ''}: **{marks}/{of}**"
                    + (f", first wrong at step {r['first_wrong']} (gave `{r['rows'][r['first_wrong'] - 1]['given']}`, "
                       f"expected `{r['rows'][r['first_wrong'] - 1]['expected']}`)" if r["first_wrong"] else "")
                    + (f" · confidence {confidence}" if confidence else ""))
        out = {**r, "marks": marks, "of": of}
    else:
        given = ac.norm_class(answer)
        ok = given == q["answer"]
        results.add(vault, f"complexity {q['alg']} {q['case']} {qid}", q["concepts"], "mcq", int(ok), 1, module=MODULE,
                    source="algorithms", confidence=confidence, seconds=seconds)
        if not ok:
            mistakes.add(vault, q["concepts"][0], q["text"], given, q["answer"], "concept",
                         why=f"{CASES[q['case']]} of {NAMES[q['alg']]} is {q['answer']}, not {given}",
                         followup=f"Count the steps of {NAMES[q['alg']]} at n = 8, 16, 32 in its {CASES[q['case']]}.",
                         source=LOG, module=MODULE, confidence=confidence)
        _log(vault, f"- {when} · {links} · {CASES[q['case']]} of {NAMES[q['alg']]}: answered {given}, "
                    f"{'right' if ok else 'expected ' + q['answer']} · steps counted {q['points'][:4]}…"
                    + (f" · confidence {confidence}" if confidence else ""))
        out = {"correct": ok, "answer": q["answer"], "given": given, "points": q["points"], "marks": int(ok), "of": 1}
    out["source"] = q["source"]
    f.unlink()   # answered once: a retry is a new question, so first attempts stay honest
    return out
