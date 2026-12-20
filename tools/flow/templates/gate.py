"""The admission gate for computed templates: nothing is served until it passes. Results in
.hub/flow/templates/status.json ({tid: {live, reasons, offline_ok, solve_ok, cite, hash, checked}}).

Offline (free, every run; 200 seeds):
  - generate/render/answer/explain run on every seed, and the same seed gives the same question (reproducible);
  - MCQ: >= 3 distractors, all different from the key and from each other, each from a named misconception;
  - no degenerate keys (empty always fails; 0 / 1 on more than 10% of seeds fails);
  - self_test() passes;
  - optional hooks: `sandbox_checks(p) -> [(lang, code, expected_out)]` run in the WSL sandbox with UBSan for C
    (5 seeds) and must print exactly the key; `sql_result(p) -> rows` must be non-empty;
  - every META["requires"] topic has a released concept note (release.py holds later weeks' notes back).
With AI (only with --ai, and only for templates whose file changed since they last passed; shares the daily cap):
  - a blind solve (generate.solve_blind, Opus) of 5 rendered variants must agree with the computed key on all 5;
  - one ask_course.py check of the method/notation must come back verified with a cited page.
A template goes live only when the offline checks pass now AND the AI checks passed for this exact file.

    python tools/flow/templates/gate.py [--module M] [--ai] [--tid <id>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
sys.path.insert(0, str(TOOLS))

from flow import templates as T  # noqa: E402

SEEDS = 200
SOLVE_N = 5
DEGENERATE = {"", "0", "1"}


def file_hash(tid: str) -> str:
    return hashlib.sha1((HERE / (tid + ".py")).read_bytes()).hexdigest()[:12]


def offline(vault: Path, tid: str, seeds: int = SEEDS, sandbox=None) -> list[str]:
    bad: list[str] = []
    try:
        m = T.load(tid)
    except Exception as e:
        return [f"does not import: {e}"]
    meta = getattr(m, "META", {})
    for k in ("id", "module", "topic", "skill", "type"):
        if not meta.get(k):
            bad.append(f"META missing {k}")
    if meta.get("id") != tid:
        bad.append(f"META id {meta.get('id')!r} is not its path {tid!r}")
    for fn in ("generate", "render", "answer", "explain", "self_test") + (("distractors",) if meta.get("type") == "mcq" else ()):
        if not callable(getattr(m, fn, None)):
            bad.append(f"no {fn}()")
    if bad:
        return bad
    from flow.templates import misconceptions
    named = {misconceptions.slug_of(n) for n in misconceptions.REGISTRY}
    degenerate = 0
    for s in range(seeds):
        try:
            q = T.variant(tid, s)
            if q != T.variant(tid, s):
                bad.append(f"seed {s}: not reproducible")
                break
        except Exception as e:
            bad.append(f"seed {s}: {type(e).__name__}: {e}")
            break
        key = str(q["key"]).strip()
        if not key:
            bad.append(f"seed {s}: empty key")
            break
        degenerate += key in DEGENERATE
        if not str(q["stem"]).strip():
            bad.append(f"seed {s}: empty stem")
            break
        if q["type"] == "mcq":
            opts = list(q["options"].values())
            if len(opts) != 4:
                bad.append(f"seed {s}: {len(opts)} options (needs 4: key + 3 distractors)")
                break
            if len({o.strip() for o in opts}) != 4:
                bad.append(f"seed {s}: two options are the same")
                break
            if sum(1 for o in opts if o.strip() == key) != 1:
                bad.append(f"seed {s}: the key is not exactly one option")
                break
            unnamed = [x for x in q["misconceptions"].values() if x not in named]
            if unnamed:
                bad.append(f"seed {s}: distractor not from a named misconception: {unnamed}")
                break
            if any(not str(w).strip() for w in q["why_wrong"].values()):
                bad.append(f"seed {s}: a distractor has no explanation")
                break
        if not str(q["explain"]).strip():
            bad.append(f"seed {s}: no worked explanation")
            break
    if degenerate > seeds * 0.1:
        bad.append(f"degenerate keys (0/1) on {degenerate}/{seeds} seeds")
    try:
        m.self_test()
    except Exception as e:
        bad.append(f"self_test failed: {type(e).__name__}: {e}")
    for t in meta.get("requires", []) + [meta.get("topic", "")]:
        if t and not list((vault / "Modules").glob(f"*/Concepts/**/{t}.md")):
            bad.append(f"topic not released / no concept note: {t}")
    if hasattr(m, "sql_result"):
        for s in range(5):
            try:
                if not m.sql_result(T.variant(tid, s)["params"]):
                    bad.append(f"seed {s}: SQL result is empty")
                    break
            except Exception as e:
                bad.append(f"seed {s}: SQL failed: {e}")
                break
    if hasattr(m, "sandbox_checks"):
        bad += _sandbox(tid, m, sandbox)
    return bad


UBSAN = "gcc -std=c11 -fsanitize=undefined -fno-sanitize-recover=undefined -w -o {b} {f} && ./{b}"


def _sandbox(tid: str, m, run_batch=None) -> list[str]:
    from flow import runner
    run_batch = run_batch or runner.run_batch
    progs, keys = [], []
    for s in range(5):
        q = T.variant(tid, s)
        for lang, code, expected in m.sandbox_checks(q["params"]):
            progs.append((lang, code))
            keys.append((s, expected))
    old = runner.BATCH_CMD.get("c")
    runner.BATCH_CMD["c"] = UBSAN
    try:
        outs = run_batch(progs)
    finally:
        runner.BATCH_CMD["c"] = old
    for (s, expected), o in zip(keys, outs):
        if o.get("unavailable"):
            return ["the sandbox (WSL) isn't available, so the code variants can't be checked"]
        if not o.get("ok"):
            return [f"seed {s}: the program failed or UBSan fired: {o.get('out', '')[:200]}"]
        if not runner.same_output(o["out"], str(expected)):
            return [f"seed {s}: it printed {o['out'][:80]!r}, the key says {str(expected)[:80]!r}"]
    return []


def blind_solve(tid: str, caller=None) -> list[str]:
    """Opus sits 5 variants blind (no key, no explanation); every answer must match the computed key."""
    from learner import generate
    qs = []
    for s in range(1000, 1000 + SOLVE_N):
        q = T.variant(tid, s)
        if q["type"] != "mcq":   # a typed template is sat as MCQ built from its own distractors
            m = T.load(tid)
            wrong = list(m.distractors(q["params"]).values())[:3] if hasattr(m, "distractors") else []
            if len(wrong) < 3:
                return ["a typed template needs distractors() for the blind solve"]
            opts = [q["key"]] + [str(w) for w in wrong]
            q = q | {"options": dict(zip("ABCD", opts)), "answer": "A"}
        qs.append({"stem": q["stem"], "options": q["options"], "answer": q["answer"]})
    meta = T.load(tid).META
    hits = generate.pages_for(meta["module"], [meta["topic"]], 2)
    generate.solve_blind(meta["module"], qs, hits, caller)
    bad = []
    for i, q in enumerate(qs):
        got = (q.get("verification", {}).get("solves") or [{}])[-1]
        if got.get("answer") != q["answer"]:
            bad.append(f"blind solve {i + 1}: said {got.get('answer')} not {q['answer']} ({got.get('problem', '')[:80]})")
    return bad


def course_check(tid: str, asker=None) -> tuple[list[str], str]:
    """One ask_course.py check that the method and notation the template uses are the lectures'."""
    m = T.load(tid)
    meta = m.META
    q = meta.get("method_question") or (
        f"In the lecture notes, how is this done and in what notation: {meta.get('skill', '')} "
        f"({meta.get('topic')})? For example: {T.variant(tid, 1)['stem'][:300]}")
    if asker is None:
        import ask_course
        asker = ask_course.answer_text
    code, text = asker(meta["module"], q)
    cite = re.search(r"([\w.\-]+\.(?:pdf|md|txt))\s*p\.?\s*(\d+)", text or "")
    if code != 0 or not cite:
        return [f"ask_course could not verify the method/notation: {(text or '')[:160]}"], ""
    return [], f"{cite.group(1)} p.{cite.group(2)}"


def run(vault: Path, module: str = "", tid: str = "", ai: bool = False, caller=None, asker=None, log=print) -> dict:
    st = T.status(vault)
    ids = [tid] if tid else [T.tid_of(p) for p in T.paths()]
    for i in ids:
        try:
            meta = T.load(i).META
        except Exception:
            meta = {}
        if module and meta.get("module") != module:
            continue
        h = file_hash(i)
        rec = st.get(i, {})
        if rec.get("hash") != h:   # the file changed: earlier AI checks don't apply to it
            rec = {"hash": h}
        bad = offline(vault, i)
        rec["offline_ok"] = not bad
        if ai and not bad and not (rec.get("solve_ok") and rec.get("cite")):
            try:
                from flow import spend
                if spend.capped(vault):
                    bad.append("AI checks skipped: today's AI cap is reached")
                else:
                    if not rec.get("solve_ok"):
                        sb = blind_solve(i, caller)
                        rec["solve_ok"] = not sb
                        bad += sb
                    if rec.get("solve_ok") and not rec.get("cite"):
                        cb, cite = course_check(i, asker)
                        rec["cite"] = cite
                        bad += cb
            except Exception as e:
                bad.append(f"AI checks failed to run: {e}")
        if rec["offline_ok"] and not rec.get("solve_ok"):
            bad.append("waiting for the blind solve (run the gate with --ai)")
        elif rec["offline_ok"] and not rec.get("cite"):
            bad.append("waiting for the ask_course method check (run the gate with --ai)")
        rec |= {"live": not bad, "reasons": bad, "checked": dt.date.today().isoformat(),
                "module": meta.get("module", ""), "topic": meta.get("topic", ""), "skill": meta.get("skill", "")}
        st[i] = rec
        _save(vault, st)   # after each template: an interrupted --ai run keeps what it already paid for
        log(f"{'LIVE' if rec['live'] else 'held'}  {i}" + ("" if rec["live"] else f"  ({'; '.join(bad)[:200]})"))
    _save(vault, st)
    return st


def _save(vault: Path, st: dict) -> None:
    f = T.status_file(vault)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default="")
    ap.add_argument("--tid", default="")
    ap.add_argument("--ai", action="store_true", help="also run the blind solve and the ask_course check (uses Claude)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run(T.VAULT, a.module, a.tid, a.ai)


if __name__ == "__main__":
    main()
