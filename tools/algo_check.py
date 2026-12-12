"""Algorithms practice, checked by running code (never trusted from memory).

Trace questions: the canonical trace of an algorithm on an input, and marking a student's trace step by step.
The sorting and searching tracers are line-for-line ports of the lecturers' own code (IFP lecture 17 `sort.c`,
lectures 8-9 `search.c`), so a trace matches what the lecture code does. Note the lecture's selectionSort is NOT
the textbook one (it swaps whenever xs[i] > xs[m]), and its mergeSort alternates two arrays; both are copied exactly.

Complexity questions: count steps (the lectures define runtime as "number of steps", not time: lectures 8-9 p.10)
at several input sizes and fit the growth class. Works on the built-in algorithms or on any program that prints
its step count, run in the sandbox.

    python tools/algo_check.py trace insertion --input "5,7,3,1,4"
    python tools/algo_check.py trace binary --input "a,b,c,d,e,f,g,h,i,j,k,l,m,n,o" --target f [--variant slides]
    python tools/algo_check.py check-trace selection --input "5,7,3,1,4" --steps "5,7,3,1,4 | 4,5,3,1,7 | ..."
    python tools/algo_check.py growth binary --case worst          # O(log n), with the counts
    python tools/algo_check.py growth --dir "Practice/X/001-y" --cmd "./a.out {n}" [--build "gcc -O0 -o a.out s.c"]
    python tools/algo_check.py check-growth insertion "O(n^2)" --case worst   # is this complexity answer right?

Add --json for machine-readable output (the hub and make-paper use it).
"""
from __future__ import annotations
import os

import argparse
import json
import math
import random
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
SOURCES = {
    "selection": "IFP COMS10016_17_OR.pdf p.5-6; sort.c selectionSort",
    "insertion": "IFP COMS10016_17_OR.pdf p.7; sort.c insertionSort",
    "quick": "IFP COMS10016_17_OR.pdf p.10-12 (Hoare partition, middle pivot); sort.c quickSort/partition",
    "merge": "IFP COMS10016_17_OR.pdf p.15; sort.c mergeSort/merge",
    "binary": "IFP COMS10016_08-09_Searching_and_Complexity_OB.pdf p.17; search.c binarySearch (end = n, exclusive)",
    "binary-slides": "IFP COMS10016_08-09_Searching_and_Complexity_OB.pdf p.15-16 (end = 14 inclusive, end = mid - 1)",
    "linear": "IFP COMS10016_08-09_Searching_and_Complexity_OB.pdf; search.c linearSearch2 (first index, early return)",
    "bfs": "queue; neighbours in the order the question lists them",
    "dfs": "recursive; neighbours in the order the question lists them",
}


class Counter:
    def __init__(self):
        self.steps = 0


# ---------------------------------------------------------------- the lecturers' algorithms (sort.c / search.c)
def selection(xs: list, c: Counter, steps: list):
    """sort.c: for m = n-1..1: for i < m: if xs[i] > xs[m] swap(i, m). One step = the array after each outer pass."""
    xs = list(xs)
    for m in range(len(xs) - 1, 0, -1):
        for i in range(m):
            c.steps += 1
            if xs[i] > xs[m]:
                xs[i], xs[m] = xs[m], xs[i]
        steps.append({"m": m, "array": list(xs)})
    return xs


def insertion(xs: list, c: Counter, steps: list):
    """sort.c: for m = 1..n-1: x = xs[m]; shift larger items right; xs[i] = x. One step per outer pass."""
    xs = list(xs)
    for m in range(1, len(xs)):
        x, i = xs[m], m
        while True:
            if i > 0:
                c.steps += 1
            if not (i > 0 and xs[i - 1] > x):
                break
            xs[i] = xs[i - 1]
            i -= 1
        xs[i] = x
        steps.append({"m": m, "array": list(xs)})
    return xs


def _partition(lo: int, hi: int, xs: list, c: Counter) -> int:
    """sort.c partition (Hoare): swap the middle item to lo, pivot p = xs[lo], scan in from both ends."""
    mid = lo + (hi - lo) // 2
    xs[mid], xs[lo] = xs[lo], xs[mid]
    p = xs[lo]
    while True:
        while True:
            c.steps += 1
            if not xs[lo] < p:
                break
            lo += 1
        while True:
            c.steps += 1
            if not xs[hi - 1] > p:
                break
            hi -= 1
        if hi - lo <= 1:
            return hi
        xs[lo], xs[hi - 1] = xs[hi - 1], xs[lo]
        lo += 1
        hi -= 1


def quick(xs: list, c: Counter, steps: list):
    """sort.c quickSort(lo, hi): one step = each partition call: segment, pivot, split index, array after."""
    xs = list(xs)

    def qs(lo, hi):
        if hi - lo <= 1:
            return
        pivot = xs[lo + (hi - lo) // 2]
        split = _partition(lo, hi, xs, c)
        steps.append({"lo": lo, "hi": hi, "pivot": pivot, "split": split, "array": list(xs)})
        qs(lo, split)
        qs(split, hi)
    qs(0, len(xs))
    return xs


def merge(xs: list, c: Counter, steps: list):
    """sort.c mergeSort(lo, hi, xs, other) with merge(lo, mid, hi, xs, other): the two arrays swap roles at each
    level of recursion; called as mergeSort(0, n, a, b) where b starts as a copy of a (the test() in sort.c).
    One step = each merge: segment [lo, hi) and the merged values written."""
    a, b = list(xs), list(xs)

    def mg(lo, mid, hi, src, dst):
        i, j = lo, mid
        for k in range(lo, hi):
            if i < mid and j < hi:
                c.steps += 1
            if i < mid and (j >= hi or src[i] <= src[j]):
                dst[k] = src[i]
                i += 1
            else:
                dst[k] = src[j]
                j += 1
        steps.append({"lo": lo, "mid": mid, "hi": hi, "merged": dst[lo:hi]})

    def ms(lo, hi, src, dst):
        if hi - lo <= 1:
            return
        mid = lo + (hi - lo) // 2
        ms(lo, mid, dst, src)
        ms(mid, hi, dst, src)
        mg(lo, mid, hi, src, dst)
    ms(0, len(a), a, b)
    return b


def binary(xs: list, c: Counter, steps: list, target=None, variant: str = "code"):
    """search.c binarySearch: start = 0, end = n; mid = start + (end - start) / 2; end = mid or start = mid + 1.
    variant "slides": the walk-through on p.15-16, end = n - 1 inclusive and end = mid - 1."""
    start, end = 0, (len(xs) - 1 if variant == "slides" else len(xs))
    while (end >= start) if variant == "slides" else (end > start):
        mid = start + (end - start) // 2
        c.steps += 1
        steps.append({"start": start, "end": end, "mid": mid, "item": xs[mid]})
        if target == xs[mid]:
            return mid
        if target < xs[mid]:
            end = mid - 1 if variant == "slides" else mid
        else:
            start = mid + 1
    return -1


def linear(xs: list, c: Counter, steps: list, target=None):
    """search.c linearSearch2: first index, early return."""
    for i, x in enumerate(xs):
        c.steps += 1
        steps.append({"i": i, "item": x})
        if x == target:
            return i
    return -1


def parse_graph(text: str) -> dict:
    """"A:B,C; B:D; C:; D:" → adjacency in the listed order."""
    g = {}
    for part in filter(None, (p.strip() for p in text.split(";"))):
        k, _, v = part.partition(":")
        g[k.strip()] = [x.strip() for x in v.split(",") if x.strip()]
        for x in g[k.strip()]:
            g.setdefault(x, [])
    return g


def bfs(g: dict, c: Counter, steps: list, start=None):
    seen, queue = {start}, [start]
    while queue:
        v = queue.pop(0)
        c.steps += 1
        for w in g[v]:
            if w not in seen:
                seen.add(w)
                queue.append(w)
        steps.append({"visit": v, "queue": list(queue)})
    return [s["visit"] for s in steps]


def dfs(g: dict, c: Counter, steps: list, start=None):
    seen = set()

    def go(v):
        seen.add(v)
        c.steps += 1
        steps.append({"visit": v})
        for w in g[v]:
            if w not in seen:
                go(w)
    go(start)
    return [s["visit"] for s in steps]


ALGOS = {"selection": selection, "insertion": insertion, "quick": quick, "merge": merge, "binary": binary,
         "linear": linear, "bfs": bfs, "dfs": dfs}


def parse_items(text: str) -> list:
    items = [x.strip().strip("'\"") for x in re.split(r"[,\s]+", text.strip().strip("[]{}")) if x.strip()]
    return [int(x) for x in items] if all(re.fullmatch(r"-?\d+", x) for x in items) else items


def trace(alg: str, data, target=None, variant: str = "code") -> dict:
    c, steps = Counter(), []
    if alg in ("binary", "linear"):
        t = parse_items(str(target))[0] if target is not None else None
        res = binary(data, c, steps, t, variant) if alg == "binary" else linear(data, c, steps, t)
    elif alg in ("bfs", "dfs"):
        res = ALGOS[alg](data, c, steps, target)
    else:
        res = ALGOS[alg](data, c, steps)
    src = SOURCES["binary-slides" if alg == "binary" and variant == "slides" else alg]
    return {"algorithm": alg, "result": res, "steps": steps, "step_count": c.steps, "source": src}


# ---------------------------------------------------------------- marking a student's trace
def _key(step: dict) -> list:
    """What a student writes for a step: the array (sorts), merged run (merge), start/end/mid (binary), visit order."""
    for k in ("array", "merged"):
        if k in step:
            return [str(x) for x in step[k]]
    if "mid" in step:
        return [str(step["start"]), str(step["end"]), str(step["mid"])]
    if "visit" in step:
        return [str(step["visit"])]
    return [str(step.get("i"))]


def check_trace(alg: str, data, student: list[str], target=None, variant: str = "code") -> dict:
    """Compare a trace line by line; the first wrong step is what to teach from (later steps follow from it)."""
    t = trace(alg, data, target, variant)
    want = [_key(s) for s in t["steps"]]
    if alg in ("bfs", "dfs") and len(student) == 1:   # a visit order written on one line
        student = re.split(r"[,\s]+", student[0].strip())
    got = [[x.strip().strip("'\"") for x in re.split(r"[,\s]+", s.strip().strip("[]")) if x.strip()] for s in student]
    rows, first_wrong = [], None
    for i in range(max(len(want), len(got))):
        w = want[i] if i < len(want) else None
        g = got[i] if i < len(got) else None
        ok = w == g
        if not ok and first_wrong is None:
            first_wrong = i + 1
        rows.append({"step": i + 1, "expected": w, "given": g, "ok": ok})
    right = sum(r["ok"] for r in rows if r["expected"] is not None)
    return {"algorithm": alg, "correct_steps": right, "total_steps": len(want), "first_wrong": first_wrong,
            "all_correct": first_wrong is None, "rows": rows, "expected_detail": t["steps"], "source": t["source"]}


# ---------------------------------------------------------------- empirical growth
CLASSES = [("O(1)", lambda n: 1), ("O(log n)", lambda n: math.log2(n)), ("O(n)", lambda n: n),
           ("O(n log n)", lambda n: n * math.log2(n)), ("O(n^2)", lambda n: n * n), ("O(n^3)", lambda n: n ** 3),
           ("O(2^n)", lambda n: 2.0 ** n)]


def fit(points: list[tuple[int, float]]) -> dict:
    """The class whose ratio steps/f(n) is flattest over the larger sizes (relative spread of the ratios)."""
    pts = [(n, s) for n, s in points if n > 1 and s > 0]
    if len(pts) < 4:
        return {"class": "?", "reason": "need at least 4 sizes with a non-zero step count"}
    top = pts[len(pts) // 2 - 1:]
    scores = []
    for name, f in CLASSES:
        try:
            r = [s / f(n) for n, s in top]
        except OverflowError:
            continue
        mean = sum(r) / len(r)
        spread = (max(r) - min(r)) / mean if mean else math.inf
        trend = r[-1] / r[0] if r[0] else math.inf   # >1: f grows too slowly, <1: too fast
        scores.append((spread + abs(math.log(trend)) if trend > 0 else math.inf, name, round(spread, 3)))
    scores.sort()
    best, runner = scores[0], scores[1] if len(scores) > 1 else None
    return {"class": best[1], "spread": best[2], "runner_up": runner[1] if runner else None,
            "confident": runner is None or runner[0] > 2 * best[0] + 0.05}


def quick_killer(n: int) -> list[int]:
    """An input that drives the lecture's quickSort (middle pivot, Hoare partition) to its O(n^2) worst case:
    McIlroy's adversary ("A Killer Adversary for Quicksort", 1999). Items start as "gas" (bigger than anything);
    whenever two gas items are compared, one is frozen to the next smallest value, so each pivot is a minimum."""
    val, state = {}, {"solid": 0, "cand": None}

    def freeze(i):
        val[i] = state["solid"]
        state["solid"] += 1

    class Item:
        def __init__(self, i):
            self.i = i
            val[i] = n          # gas

        def cmp(self, other):
            a, b = self.i, other.i
            if val[a] == n and val[b] == n:
                freeze(a if a == state["cand"] else b)
            if val[a] == n:
                state["cand"] = a
            elif val[b] == n:
                state["cand"] = b
            return val[a] - val[b]

        def __lt__(self, o):
            return self.cmp(o) < 0

        def __gt__(self, o):
            return self.cmp(o) > 0

    sys.setrecursionlimit(max(sys.getrecursionlimit(), 4 * n + 100))   # the degenerate split recurses n deep
    quick([Item(i) for i in range(n)], Counter(), [])
    for i in range(n):
        if val[i] == n:
            freeze(i)
    return [val[i] for i in range(n)]


def inputs_for(alg: str, n: int, case: str) -> tuple:
    if alg == "quick" and case == "worst":
        return quick_killer(n), None
    if alg in ("binary", "linear"):
        xs = list(range(n))
        return xs, {"worst": n, "best": (xs[n // 2 - (0 if n % 2 else 0)] if alg == "binary" else 0)}.get(case, random.randrange(n))
    if alg in ("bfs", "dfs"):
        g = {str(i): [str(j) for j in (i + 1, i + 2) if j < n] for i in range(n)}
        return g, "0"
    xs = {"worst": list(range(n, 0, -1)), "best": list(range(n)), "sorted": list(range(n)),
          "reversed": list(range(n, 0, -1))}.get(case) or random.Random(n).sample(range(10 * n), n)
    return xs, None


def growth_builtin(alg: str, case: str = "worst", sizes=None) -> dict:
    sizes = sizes or [2 ** k for k in range(3, 13)]
    pts = []
    for n in sizes:
        data, target = inputs_for(alg, n, case)
        c = Counter()
        if alg in ("binary", "linear"):
            ALGOS[alg](data, c, [], target)
        elif alg in ("bfs", "dfs"):
            sys.setrecursionlimit(max(10000, 3 * n))
            ALGOS[alg](data, c, [], target)
        else:
            sys.setrecursionlimit(max(sys.getrecursionlimit(), 4 * n + 100))
            ALGOS[alg](data, c, [])
        pts.append((n, c.steps))
    return {"algorithm": alg, "case": case, "points": pts, **fit(pts), "source": SOURCES.get(alg, "")}


def growth_program(folder: Path, cmd: str, build: str = "", sizes=None) -> dict:
    """Run a program at each size in the sandbox; it must print its step count (the last integer it prints)."""
    sys.path.insert(0, str(VAULT / "tools"))
    import code_quality
    sizes = sizes or [2 ** k for k in range(4, 12)]
    script = (build + " && " if build else "") + " && ".join(f"echo N={n} && {cmd.format(n=n)}" for n in sizes)
    rc, out = code_quality.sandbox(folder, script)
    pts = []
    for n, chunk in zip(sizes, re.split(r"^N=\d+$", out, flags=re.M)[1:]):
        nums = re.findall(r"-?\d+", chunk)
        if nums:
            pts.append((n, float(nums[-1])))
    if rc != 0 and len(pts) < 4:
        return {"class": "?", "error": out[-1500:], "points": pts}
    return {"points": pts, **fit(pts)}


def norm_class(s: str) -> str:
    t = re.sub(r"\s+|\*", "", s.lower()).replace("big", "").replace("o(", "(").replace("²", "^2").replace("³", "^3")
    t = t.replace("lg", "log").replace("log2", "log").replace("log(n)", "logn").replace("nlog", "nlog")
    table = {"(1)": "O(1)", "(logn)": "O(log n)", "(n)": "O(n)", "(nlogn)": "O(n log n)", "(n^2)": "O(n^2)",
             "(n^3)": "O(n^3)", "(2^n)": "O(2^n)"}
    return table.get(t, s)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="action", required=True)
    for name in ("trace", "check-trace"):
        s = sub.add_parser(name)
        s.add_argument("alg", choices=sorted(ALGOS))
        s.add_argument("--input", required=True, help='items "5,7,3", or a graph "A:B,C; B:D"')
        s.add_argument("--target", help="search target, or the start vertex for bfs/dfs")
        s.add_argument("--variant", choices=("code", "slides"), default="code")
        if name == "check-trace":
            s.add_argument("--steps", required=True, help='one step per "|" or line: "5,7,3 | 3,5,7"')
    g = sub.add_parser("growth")
    g.add_argument("alg", nargs="?", choices=sorted(ALGOS))
    g.add_argument("--case", default="worst", choices=("worst", "best", "random", "sorted", "reversed"))
    g.add_argument("--dir")
    g.add_argument("--cmd", help="command with {n}; prints the step count")
    g.add_argument("--build", default="")
    cg = sub.add_parser("check-growth")
    cg.add_argument("alg", choices=sorted(ALGOS))
    cg.add_argument("answer")
    cg.add_argument("--case", default="worst", choices=("worst", "best", "random", "sorted", "reversed"))
    for s in (sub.choices.values()):
        s.add_argument("--json", action="store_true")
    a = p.parse_args()
    data = None
    if getattr(a, "input", None):
        data = parse_graph(a.input) if a.alg in ("bfs", "dfs") else parse_items(a.input)
    if a.action == "trace":
        out = trace(a.alg, data, a.target, a.variant)
        text = "\n".join(f"step {i}: {json.dumps(s)}" for i, s in enumerate(out["steps"], 1)) + \
            f"\nresult: {out['result']}  ({out['step_count']} steps counted)\nsource: {out['source']}"
    elif a.action == "check-trace":
        steps = [s for s in re.split(r"\||\n", a.steps) if s.strip()]
        out = check_trace(a.alg, data, steps, a.target, a.variant)
        text = "\n".join(f"{'✓' if r['ok'] else '✗'} step {r['step']}: given {r['given']}, expected {r['expected']}"
                         for r in out["rows"]) + f"\n{out['correct_steps']}/{out['total_steps']} steps right" + \
            (f"; first wrong at step {out['first_wrong']}" if out["first_wrong"] else "") + f"\nsource: {out['source']}"
    elif a.action == "growth":
        if a.dir:
            out = growth_program(VAULT / a.dir, a.cmd, a.build)
        elif a.alg:
            out = growth_builtin(a.alg, a.case)
        else:
            p.error("growth needs an algorithm or --dir and --cmd")
        text = "\n".join(f"n={n:>6}  steps={s:g}" for n, s in out["points"]) + \
            f"\nfits {out['class']}" + ("" if out.get("confident", True) else f" (close to {out.get('runner_up')})")
    else:
        out = growth_builtin(a.alg, a.case)
        out["answer"] = norm_class(a.answer)
        out["correct"] = out["answer"] == out["class"]
        text = f"{a.answer} → {out['answer']}: {'CORRECT' if out['correct'] else 'WRONG'} (measured {out['class']}, {a.case} case)"
    print(json.dumps(out, default=str) if a.json else text)


if __name__ == "__main__":
    main()
