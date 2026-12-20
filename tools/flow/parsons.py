"""Parsons cards from the lecture's own code, admitted by running them (templates/engines/parsons.py).

Store: `.hub/flow/parsons/<module slug>.json` {id: card}. A card is added only by `admit` (the per-lecture job or
`python tools/flow/parsons.py --module M --topic T --file <code file>`): the lecture program must build and print,
and every broken line must change what it prints. Finished units get none (practice.FINISHED_DEFAULT), and only
released files are read (the sync holds later weeks' files back). Practice serves them as the ladder's middle rung;
answers are recorded as `flow-parsons` (help, not proof: mastery counts only from-scratch code and unassisted traces).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from flow.templates.engines import parsons as P  # noqa: E402

LANG = {".c": "c", ".h": "c", ".hs": "haskell", ".lhs": "haskell"}


def store_file(vault: Path, module: str) -> Path:
    from flow import templates
    return vault / ".hub" / "flow" / "parsons" / f"{templates.slug(module)}.json"


def load(vault: Path, module: str) -> dict:
    f = store_file(vault, module)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(vault: Path, module: str, d: dict) -> None:
    f = store_file(vault, module)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def finished(module: str) -> bool:
    from flow import practice
    return practice.FINISHED_DEFAULT.get(module) == "all"


def admit(vault: Path, module: str, topic: str, code_file: Path, n: int = 3, run_batch=None, seed: int = 0) -> list[str]:
    """Build up to n cards (different functions) from one lecture code file; keep those that pass. Returns ids."""
    if finished(module):
        return []
    lang = LANG.get(code_file.suffix.lower())
    if not lang:
        return []
    if run_batch is None:
        from flow import runner
        run_batch = runner.run_batch
    src = code_file.read_text(encoding="utf-8", errors="replace")
    try:
        rel = code_file.resolve().relative_to(vault.resolve()).as_posix()
    except ValueError:
        rel = code_file.name
    d = load(vault, module)
    names = [f["name"] for f in P.functions(src, lang)]
    rng = random.Random(f"{rel}:{seed}")
    rng.shuffle(names)
    out = []
    for name in names:
        if len(out) >= n:
            break
        cid = hashlib.sha1(f"{rel}:{name}".encode()).hexdigest()[:10]
        if cid in d:
            out.append(cid)
            continue
        c = P.build(src, lang, rng, fn_name=name)
        c = c and P.check(c, run_batch)   # up to 6 candidate broken lines, tried in one sandbox start
        if not c:
            continue
        d[cid] = c | {"id": cid, "module": module, "topic": topic, "file": rel}
        out.append(cid)
    _save(vault, module, d)
    return out


def for_topic(vault: Path, module: str, topic: str) -> list[dict]:
    return [c for c in load(vault, module).values() if c.get("topic") == topic]


def get(vault: Path, module: str, cid: str) -> dict | None:
    return load(vault, module).get(cid)


def public(c: dict) -> dict:
    """What the page sees: shuffled lines, how many don't belong. Never the order, the program or the broken list."""
    spare = c.get("spare", 0)
    where = Path(c.get("file", "")).name
    prompt = (f"Put the lines of `{c['fn']}` (from the lecture's `{where}`) in order. "
              + (("2 lines don't belong: drag them" if spare != 1 else "1 line doesn't belong: drag it") + " below the divider. "
                 if spare else "")
              + "It's marked by running the lecture program with your version.")
    return {"type": "parsons", "prompt": prompt, "lines": c["lines"], "spare": spare, "lang": c["lang"],
            "divider": True}


def mark(c: dict, given: list[str], run=None) -> dict:
    if run is None:
        from flow import runner
        run = lambda lang, code: runner.run_batch([(lang, code)])[0]   # noqa: E731
    return P.mark(c, [g for g in given if g.strip()], run)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--module", required=True)
    ap.add_argument("--topic", required=True)
    ap.add_argument("--file", required=True, action="append")
    ap.add_argument("-n", type=int, default=3)
    a = ap.parse_args(argv)
    import os
    vault = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    if finished(a.module):
        print(f"{a.module} is finished: no Parsons cards are made for it.")
        return 0
    for f in a.file:
        ids = admit(vault, a.module, a.topic, Path(f), a.n)
        print(f"{Path(f).name}: {len(ids)} card(s) {' '.join(ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
