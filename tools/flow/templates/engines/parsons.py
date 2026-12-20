"""Parsons problems from a lecture program (C or Haskell).

One function's lines are shuffled together with 1-2 broken copies of its lines (each a named misconception:
`<` written `<=`, `&&` for `||`, `foldr` for `foldl`, ...). The student's lines are spliced back into the
lecture's own program in place of the function, the program is run in the sandbox, and it is right when it
prints exactly what the lecture program prints (so any order that works is right: marked by running, not by order).

Admission (`check`) runs the original and each broken version in ONE sandbox start: the original must build and
print something, and a broken line is kept only if it changes the output or stops the build (a distractor that
still works would be marked right). Pure functions here; the sandbox is passed in (`runner.run_batch`).
"""
from __future__ import annotations

import random
import re

# (misconception slug, language or "*", pattern, replacement, why it's wrong)
MUTATIONS = [
    ("off_by_one", "c", r"(?<![<>=!])<(?![<=])", "<=", "`<=` runs the loop once too often: the bound is exclusive here."),
    ("off_by_one", "c", r"<=", "<", "`<` stops one step early: the bound is inclusive here."),
    ("off_by_one", "*", r" - 1\b", " + 1", "`+ 1` instead of `- 1`: the index or count moves the wrong way."),
    ("increment_direction", "c", r"\+\+", "--", "`--` walks the wrong way (and never reaches the bound)."),
    ("and_or_swap", "*", r"&&", "||", "`||` instead of `&&`: either condition is then enough."),
    ("and_or_swap", "*", r"\|\|", "&&", "`&&` instead of `||`: both conditions are then needed."),
    ("comparison_reversed", "*", r" > ", " < ", "The comparison is the wrong way round."),
    ("comparison_reversed", "*", r" < ", " > ", "The comparison is the wrong way round."),
    ("sign_slip", "c", r" \+= ", " -= ", "Subtracts where the lecture code adds."),
    ("sign_slip", "*", r"(?<=[\w)]) \+ (?=[\w(])", " - ", "Subtracts where the lecture code adds."),
    ("fold_direction", "haskell", r"\bfoldr\b", "foldl", "`foldl` combines from the other end (and takes its function's arguments the other way round)."),
    ("fold_direction", "haskell", r"\bfoldl\b", "foldr", "`foldr` combines from the other end."),
    ("base_case_value", "*", r"(?<=[=(] )0\b(?=\s*[;)]?\s*$)", "1", "The base case value is wrong: start from the identity of the operation."),
    ("base_case_value", "haskell", r"= \[\]\s*$", "= [[]]", "The base case gives a list containing one empty list, not the empty list."),
    ("index_from_one", "c", r"\[0\]", "[1]", "Arrays start at index 0."),
    ("return_wrong_variable", "c", r"return (\w+);", None, "Returns a different variable from the one the lecture code returns."),
]


def _blank(line: str, lang: str) -> bool:
    s = line.strip()
    return not s or s.startswith("//") or s.startswith("/*") or s.startswith("*") or s.startswith("--")


def c_functions(src: str) -> list[dict]:
    """Top-level C function definitions: {name, start, end} (line indices, end exclusive), main left out."""
    lines = src.split("\n")
    out, i = [], 0
    head = re.compile(r"^[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\([^;]*\)\s*\{?\s*$")
    while i < len(lines):
        m = head.match(lines[i])
        if m and not lines[i].startswith((" ", "\t")) and m.group(1) not in ("if", "while", "for", "switch"):
            j, depth, opened = i, 0, False
            while j < len(lines):
                depth += lines[j].count("{") - lines[j].count("}")
                opened = opened or "{" in lines[j]
                if opened and depth <= 0:
                    break
                j += 1
            if opened and j < len(lines):
                if m.group(1) != "main":
                    out.append({"name": m.group(1), "start": i, "end": j + 1})
                i = j + 1
                continue
        i += 1
    return out


def hs_functions(src: str) -> list[dict]:
    """Top-level Haskell definitions with a type signature: the signature plus every equation and its indented
    continuation lines (main left out)."""
    lines = src.split("\n")
    out, i = [], 0
    sig = re.compile(r"^([a-z_][\w']*)\s*::")
    while i < len(lines):
        m = sig.match(lines[i])
        if m and m.group(1) != "main":
            name, j = m.group(1), i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or re.match(rf"^{re.escape(name)}\b", lines[j])):
                j += 1
            if j > i + 1:
                out.append({"name": name, "start": i, "end": j})
            i = j
            continue
        i += 1
    return out


def functions(src: str, lang: str) -> list[dict]:
    return c_functions(src) if lang == "c" else hs_functions(src) if lang == "haskell" else []


def body(src: str, fn: dict, lang: str) -> list[str]:
    """The function's lines to arrange: C lines without their indentation (C doesn't need it), Haskell lines as
    written (layout matters there). Blank and comment lines are left out."""
    ls = src.split("\n")[fn["start"]:fn["end"]]
    ls = [l.rstrip() for l in ls if not _blank(l, lang)]
    return [l.strip() for l in ls] if lang == "c" else ls


def broken_lines(lines: list[str], lang: str) -> list[dict]:
    """Every single-edit broken copy of a line: {line, misconception, why, of}."""
    out, seen = [], set(lines)
    for k, line in enumerate(lines):
        for slug, L, pat, rep, why in MUTATIONS:
            if L not in ("*", lang):
                continue
            if rep is None:   # return a different local variable
                m = re.search(pat, line)
                names = {w for l in lines for w in re.findall(r"\b([a-z_]\w*)\s*=", l)} - {m.group(1) if m else ""}
                if not m or not names:
                    continue
                new = line.replace(m.group(0), f"return {sorted(names)[0]};")
            else:
                new, n = re.subn(pat, rep, line, count=1)
                if not n:
                    continue
            if new != line and new not in seen:
                seen.add(new)
                out.append({"line": new, "misconception": slug, "why": why, "of": k})
    return out


def build(src: str, lang: str, rng: random.Random, fn_name: str = "", min_lines: int = 3, max_lines: int = 12) -> dict | None:
    """A Parsons card for one function of the program (a named one, else a random one of a good size).
    Returns None when nothing fits. The card keeps the program so it can be marked by running."""
    fns = [f for f in functions(src, lang) if min_lines <= len(body(src, f, lang)) <= max_lines]
    if fn_name:
        fns = [f for f in fns if f["name"] == fn_name]
    if not fns:
        return None
    fn = rng.choice(fns)
    lines = body(src, fn, lang)
    cands = broken_lines(lines, lang)
    rng.shuffle(cands)
    picked = _choose(cands, 2)
    picked += [c for c in cands if c not in picked][:6 - len(picked)]   # spares, in case check drops some
    shown = lines + [c["line"] for c in picked[:2]]
    rng.shuffle(shown)
    return {"type": "parsons", "lang": lang, "fn": fn["name"], "program": src, "start": fn["start"], "end": fn["end"],
            "order": lines, "lines": shown, "spare": min(2, len(picked)), "broken": picked[:2], "candidates": picked}


def _choose(cands: list[dict], n: int) -> list[dict]:
    """Up to n broken lines from different lines with different misconceptions."""
    out, slugs, used = [], set(), set()
    for c in cands:
        if c["misconception"] in slugs or c["of"] in used:
            continue
        out.append(c)
        slugs.add(c["misconception"])
        used.add(c["of"])
        if len(out) == n:
            break
    return out


def assemble(card: dict, given: list[str]) -> str:
    """The lecture program with the student's lines in place of the function."""
    ls = card["program"].split("\n")
    return "\n".join(ls[:card["start"]] + list(given) + ls[card["end"]:])


def check(card: dict, run_batch) -> dict | None:
    """Admission: run the original and every candidate broken version in ONE sandbox start. Keeps up to 2 broken
    lines that change the output (or stop the build), from different lines and misconceptions; stores the
    expected output. None if the original doesn't build or print, or no broken line changes anything."""
    lang = card["lang"]
    cands = card.get("candidates") or card["broken"]
    progs = [(lang, assemble(card, card["order"]))]
    for b in cands:
        k = b["of"]
        progs.append((lang, assemble(card, card["order"][:k] + [b["line"]] + card["order"][k + 1:])))
    res = run_batch(progs)
    if not res or not res[0].get("ok") or not res[0].get("out", "").strip():
        return None
    want = res[0]["out"].strip()
    good = [b for b, r in zip(cands, res[1:]) if not r.get("ok") or r.get("out", "").strip() != want]
    keep = _choose(good, 2)
    if not keep:   # the brief: 1-2 lines that don't belong, or it's only an ordering exercise
        return None
    rng = random.Random(card["fn"] + str(len(card["order"])))
    shown = card["order"] + [b["line"] for b in keep]
    rng.shuffle(shown)
    out = {k: v for k, v in card.items() if k != "candidates"}
    return out | {"broken": keep, "spare": len(keep), "lines": shown, "output_key": want}


def mark(card: dict, given: list[str], run) -> dict:
    """{correct, used_broken: [...], out, why}: right when the reassembled program prints the lecture program's output.
    run(lang, code) -> {ok, out}. A broken line in the answer is named even when the output happens to match."""
    used = [b for b in card.get("broken", []) if b["line"] in given]
    norm = lambda s: re.sub(r"\s+", " ", s.strip())   # noqa: E731
    if [norm(x) for x in given] == [norm(x) for x in card["order"]]:
        return {"correct": True, "used_broken": [], "out": card.get("output_key", ""), "why": "Same as the lecture code."}
    r = run(card["lang"], assemble(card, given))
    same = r.get("ok") and r.get("out", "").strip() == card.get("output_key", "").strip()
    if same and not used:
        return {"correct": True, "used_broken": [], "out": r["out"], "why": "A different order, but it does exactly the same."}
    if used:
        why = " ".join(f"`{b['line'].strip()}`: {b['why']}" for b in used)
    elif not r.get("ok"):
        why = "It doesn't run: " + (r.get("out", "").strip().splitlines() or ["(no message)"])[-1][:200]
    else:
        why = "It runs, but prints something different from the lecture program."
    return {"correct": False, "used_broken": used, "out": r.get("out", ""), "why": why}


def self_test() -> None:
    src = "#include <stdio.h>\n\nint sum(int a[], int n) {\n  int s = 0;\n  for (int i = 0; i < n; i++) {\n    s += a[i];\n  }\n  return s;\n}\n\nint main(void) {\n  int a[] = {1, 2, 3};\n  printf(\"%d\\n\", sum(a, 3));\n}\n"
    fns = c_functions(src)
    assert [f["name"] for f in fns] == ["sum"], fns
    c = build(src, "c", random.Random(1))
    assert c and sorted(c["order"]) == sorted(l for l in c["lines"] if l not in {b["line"] for b in c["broken"]})
    assert c["spare"] == 2 and len({b["misconception"] for b in c["broken"]}) == 2
    hs = "module Main where\n\nsumList :: [Int] -> Int\nsumList [] = 0\nsumList (x:xs) = x + sumList xs\n\nmain :: IO ()\nmain = print (sumList [1,2,3])\n"
    f = hs_functions(hs)
    assert [x["name"] for x in f] == ["sumList"] and body(hs, f[0], "haskell")[0].startswith("sumList ::")
    assert any(b["misconception"] == "base_case_value" for b in broken_lines(body(hs, f[0], "haskell"), "haskell"))
