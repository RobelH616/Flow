"""Parametric question templates: unlimited distinct questions whose answers are COMPUTED, never written by a model.

A template is one file, tools/flow/templates/<module_slug>/<topic_slug>/<name>.py, with

    META = {
        "id": "computer_architecture/integer_representations/twos_encode",   # = its path without .py
        "module": "Computer Architecture",          # exact module folder name
        "topic": "Integer Representations",         # exact concept-note name (the idea's topic)
        "skill": "twos-complement-encode",          # >= 3 templates per skill, different framings
        "engine": "numrep",                         # which engine (templates/engines/<engine>.py) does the maths
        "type": "mcq",                              # "mcq" or "typed" (typed: the student types the value)
        "requires": ["Integer Representations"],    # concept notes that must be released/taught first
        "framing": "encode",                        # short word: how this template asks (for variety)
        "source": {"file": "...pdf", "page": 12},   # where the method/notation is taught (filled by the gate)
    }
    def generate(rng) -> dict        params (JSON-serialisable). Build answers backwards; no rejection loops.
    def render(p) -> str             the stem, markdown
    def answer(p) -> str             the key, as text
    def distractors(p) -> dict       {misconception_slug: wrong answer text}, each made by a NAMED function in
                                     templates/misconceptions.py (off_by_one, and_or_swap, ...). >= 3 for MCQ.
    def explain(p, option) -> str    option None: why the key is right (worked); else why that wrong answer is wrong
    def self_test() -> None          asserts on fixed seeds/cases; raises on failure
    optional: def check(p, given) -> bool   typed answers: is `given` right (default: engine-normalised equality)

A variant is stored as (template_id, seed): `variant()` rebuilds the exact question from them, so nothing but the
pair is ever saved. Options are shuffled by the seed, so the key's letter is reproducible too.
Only templates the gate passed (templates/gate.py -> .hub/flow/templates/status.json, live: true) are served.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
VAULT = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
LETTERS = ("A", "B", "C", "D")
SKIP_DIRS = {"engines", "__pycache__"}
_cache: dict[str, object] = {}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def status_file(vault: Path) -> Path:
    return vault / ".hub" / "flow" / "templates" / "status.json"


def status(vault: Path) -> dict:
    f = status_file(vault)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        return {}


_PATHS: dict = {}


def paths() -> list[Path]:
    """Every template file (cached 30 s: a block build asks once per topic)."""
    import time
    hit = _PATHS.get(HERE)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    out = _scan()
    _PATHS[HERE] = (time.time(), out)
    return out


def _scan() -> list[Path]:
    return sorted(p for p in HERE.rglob("*.py")
                  if p.name != "__init__.py" and not (set(p.relative_to(HERE).parts[:-1]) & SKIP_DIRS)
                  and not any(x.startswith("_") for x in p.relative_to(HERE).parts)
                  and len(p.relative_to(HERE).parts) == 3 and p.name not in ("gate.py", "misconceptions.py"))


def tid_of(path: Path) -> str:
    return path.relative_to(HERE).with_suffix("").as_posix()


def load(tid: str):
    """The template module for an id like 'computer_architecture/integer_representations/twos_encode'."""
    if tid in _cache:
        return _cache[tid]
    f = HERE / (tid + ".py")
    if not f.exists() or ".." in tid:
        raise KeyError(f"no template {tid}")
    if str(TOOLS) not in sys.path:   # templates import `flow.templates...` and tools modules (verify_math)
        sys.path.append(str(TOOLS))
    spec = importlib.util.spec_from_file_location("flowtpl_" + slug(tid), f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _cache[tid] = mod
    return mod


def all_templates(module: str = "", topic: str = "") -> list:
    out = []
    for p in paths():
        try:
            m = load(tid_of(p))
        except Exception:
            continue
        meta = getattr(m, "META", {})
        if module and meta.get("module") != module:
            continue
        if topic and meta.get("topic") != topic:
            continue
        out.append(m)
    return out


def live(vault: Path, module: str = "", topic: str = "") -> list:
    st = status(vault)
    return [m for m in all_templates(module, topic) if (st.get(m.META["id"]) or {}).get("live")]


def _rng(tid: str, seed: int) -> random.Random:
    return random.Random(int(hashlib.sha1(f"{tid}:{seed}".encode()).hexdigest()[:12], 16))


def variant(tid: str, seed: int) -> dict:
    """The full question (with its key) for (template, seed). Server-side only: use public() for the page."""
    m = load(tid)
    meta = m.META
    p = m.generate(_rng(tid, seed))
    key = str(m.answer(p))
    q = {"tid": tid, "seed": int(seed), "id": f"t:{tid}:{seed}", "module": meta["module"], "topic": meta["topic"],
         "skill": meta.get("skill", ""), "type": meta.get("type", "mcq"), "stem": m.render(p), "key": key,
         "explain": m.explain(p, None), "params": p}
    if q["type"] == "mcq":
        wrong = m.distractors(p)
        picked, seen = [], {norm(key)}   # the first 3 that differ from the key and from each other (spares allowed)
        for slug_, text in wrong.items():
            if text is not None and norm(str(text)) not in seen:
                picked.append((slug_, text))
                seen.add(norm(str(text)))
            if len(picked) == 3:
                break
        opts = [(key, "")] + [(str(v), slug_) for slug_, v in picked]
        order = _rng(tid, seed + 7919).sample(range(len(opts)), len(opts))
        q["options"], q["misconceptions"], q["why_wrong"] = {}, {}, {}
        for letter, i in zip(LETTERS, order):
            text, mis = opts[i]
            q["options"][letter] = text
            if i == 0:
                q["answer"] = letter
            else:
                q["misconceptions"][letter] = mis
                q["why_wrong"][letter] = m.explain(p, text)
    return q


def public(q: dict) -> dict:
    out = {"id": q["id"], "stem": q["stem"], "module": q["module"]}
    if q.get("options"):
        out["options"] = q["options"]
    return out


def mark(q: dict, given) -> bool:
    if q["type"] == "mcq":
        return str(given).strip().upper()[:1] == q["answer"]
    m = load(q["tid"])
    if hasattr(m, "check"):
        return bool(m.check(q["params"], given))
    return norm(given) == norm(q["key"])


def norm(s) -> str:
    return re.sub(r"\s+", "", str(s)).casefold()


def feedback(q: dict, given) -> dict:
    """Everything shown after answering: the key, why it's right, and why EACH wrong option is wrong."""
    right = mark(q, given)
    fb = {"correct": right, "answer": q.get("answer") or q["key"], "key_text": q["key"], "explain": q["explain"],
          "why_wrong": q.get("why_wrong", {}), "options": q.get("options", {})}
    choice = str(given).strip().upper()[:1]
    if not right and q["type"] == "mcq" and choice in q.get("misconceptions", {}):
        fb["misconception"] = q["misconceptions"][choice]
        fb["diagnosis"] = q["why_wrong"].get(choice, "")
    return fb
