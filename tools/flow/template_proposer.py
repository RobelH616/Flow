"""Template proposals for a new lecture's computable topics (pipeline step 3).

Claude (Opus, no tools) is given the template contract, the engines' real function signatures, the named
misconceptions, an example template and the topic's lecture pages, and returns >= 3 template files per skill (different
framings). They are written to tools/flow/templates/<module>/<topic>/ (never over an existing file) and go straight
through the gate (offline 200 seeds, then the blind solve and the cited ask_course check). A file that fails the
offline checks is deleted (it can't be fixed by waiting); one held only for the AI checks stays and is retried.
Nothing is served until the gate marks it live.
"""
from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from flow import templates as T  # noqa: E402

# topic name words -> the engine that can compute its answers
COMPUTABLE = [
    (r"two.?s complement|integer representation|binary|hexadecimal|number base|bases|overflow|carry|sign.magnitude|"
     r"ones.? complement|fixed.point|bit pattern", "numrep"),
    (r"boolean|logic(al)? (connective|gate|operator)|truth table|de morgan|karnaugh|k.map|normal form|minimi[sz]", "logic"),
    (r"circuit|gate|multiplexer|demultiplexer|decoder|encoder|adder|half.adder|full.adder", "circuit"),
    (r"set\b|sets\b|union|intersection|relation|function|power ?set|cartesian", "sets"),
    (r"permutation|combination|counting|binomial|pigeonhole|probabilit", "counting"),
]

EXAMPLE = '''"""Encode a negative value in n-bit two's complement (example: write yours in this shape)."""
from flow.templates.engines import numrep
from flow.templates import misconceptions as mc

META = {"id": "<module_slug>/<topic_slug>/twos_encode", "module": "<Module>", "topic": "<Topic>",
        "skill": "twos-complement", "engine": "numrep", "type": "mcq", "requires": ["<Topic>"], "framing": "encode"}


def generate(rng):
    n = rng.choice([4, 6, 8])
    v = -rng.randint(1, 2 ** (n - 1) - 1)          # built so it always fits: no rejection loop
    return {"n": n, "v": v}


def render(p):
    return f"Write **{p['v']}** as a {p['n']}-bit two's complement bit pattern (most significant bit first)."


def answer(p):
    return numrep.to_twos(p["v"], p["n"])


def distractors(p):
    """Keys are misconception slugs (function name with - for _); spares are fine, equal-to-key ones are skipped."""
    key, mag = answer(p), format(-p["v"], f"0{p['n']}b")
    return {"ones-complement-for-twos": mc.ones_complement_for_twos(p["v"], p["n"]),
            "read-as-unsigned": mag,
            "bit-order-reversed": key[::-1],
            "inverted-output": mc.inverted_output(key)}


def explain(p, option):
    if option is None:
        return f"Magnitude {-p['v']}, invert every bit, add 1: **{answer(p)}**."
    return {"ones-complement-for-twos": "Inverting gives ones' complement; two's complement then adds 1.",
            "read-as-unsigned": "That is the magnitude with no sign.",
            "bit-order-reversed": "Right bits, wrong order.",
            "inverted-output": "Every bit inverted."}.get(option, "Not the two's complement pattern.")


def self_test():
    import random
    for s in range(50):
        p = generate(random.Random(s))
        assert numrep.from_twos(answer(p)) == p["v"]       # recompute independently
        assert len(set(distractors(p).values()) - {answer(p)}) >= 3
'''

SYSTEM = """You write parametric question templates (Python files) for one university student's practice tool. Every answer is COMPUTED by the engines, never stated by you. Follow the contract exactly, use only the engine functions and misconception names you are given, build parameters backwards so no rejection loops are needed, keep every distractor a named misconception (function names from the list, exact spelling) that really produces a different wrong answer, and make self_test re-check answers independently. Use the lecture's own notation and method (from the excerpts). Write at least 3 templates for each skill, each a different framing (e.g. encode / decode / spot the error), so the student learns the topic, not the template. Return JSON only."""

SCHEMA = {"type": "object", "required": ["templates"], "properties": {"templates": {"type": "array", "items": {
    "type": "object", "required": ["name", "code"], "properties": {"name": {"type": "string"}, "code": {"type": "string"}}}}}}


def computable(topic: str) -> str:
    """The engine for a topic, or "" when its answers can't be computed."""
    for pat, eng in COMPUTABLE:
        if re.search(pat, topic, re.I):
            return eng
    return ""


def engine_api() -> str:
    import importlib
    out = []
    for eng in sorted({e for _, e in COMPUTABLE}):
        try:
            m = importlib.import_module(f"flow.templates.engines.{eng}")
        except Exception:
            continue
        fns = [f"  {name}{inspect.signature(f)}  # {(inspect.getdoc(f) or '').splitlines()[0][:90] if inspect.getdoc(f) else ''}"
               for name, f in inspect.getmembers(m, inspect.isfunction) if f.__module__ == m.__name__ and not name.startswith("_")]
        out.append(f"engines.{eng}:\n" + "\n".join(fns))
    return "\n\n".join(out)


def prompt_for(vault: Path, module: str, topic: str, excerpts: str) -> str:
    from flow.templates import misconceptions as mc
    ms = ", ".join(sorted(mc.REGISTRY))
    ms_sig = "\n".join(f"  {n}{inspect.signature(f)}" for n, f in sorted(mc.REGISTRY.items()))
    return (f"Unit: {module}\nTopic: {topic}\nmodule_slug: {T.slug(module)}\ntopic_slug: {T.slug(topic)}\n"
            f"Engine for this topic: {computable(topic)}\n\nThe contract:\n{T.__doc__}\n\nEngines:\n{engine_api()}\n\n"
            f"Misconception functions (templates.misconceptions):\n{ms_sig}\n(names: {ms})\n\n"
            f"Example template:\n```python\n{EXAMPLE}\n```\n\nLecture excerpts (notation and method):\n{excerpts}\n\n"
            "Return {\"templates\": [{\"name\": \"<file name, snake_case, no .py>\", \"code\": \"<the whole file>\"}]} "
            "with at least 3 templates per skill this topic teaches (at most 9 in all). META.id must be "
            "<module_slug>/<topic_slug>/<name>.")


def _safe(name: str) -> str:
    return re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")[:40] or "t"


def propose(vault: Path, module: str, topics: list[str], log=print, caller=None, gate_run=None) -> dict:
    from learner import generate
    from flow.templates import gate
    from . import spend
    caller = caller or (lambda system, prompt, schema: generate.call(system, prompt, schema, model="opus"))
    gate_run = gate_run or (lambda tid: gate.run(vault, module=module, tid=tid, ai=True, log=log))
    written = live = 0
    for t in topics:
        if not computable(t) or spend.capped(vault):
            continue
        folder = T.HERE / T.slug(module) / T.slug(t)
        try:
            hits = generate.pages_for(module, [t], 4)
            data = caller(SYSTEM, prompt_for(vault, module, t, generate.excerpts(hits)), SCHEMA)
        except Exception as e:
            log(f"  templates for {t}: {e}")
            continue
        for tpl in data.get("templates", [])[:9]:
            name = _safe(tpl.get("name", ""))
            f = folder / f"{name}.py"
            if f.exists():
                continue
            code = tpl.get("code", "")
            tid = f"{T.slug(module)}/{T.slug(t)}/{name}"
            code = re.sub(r'("id"\s*:\s*")[^"]*(")', rf"\g<1>{tid}\g<2>", code, count=1)   # the id is its path
            folder.mkdir(parents=True, exist_ok=True)
            f.write_text(code, encoding="utf-8")
            T._PATHS.clear()
            T._cache.pop(tid, None)
            written += 1
            rec = gate_run(tid).get(tid, {})
            if rec.get("live"):
                live += 1
            elif not rec.get("offline_ok"):   # broken code or bad questions: waiting won't fix it
                f.unlink(missing_ok=True)
                T._PATHS.clear()
                log(f"  {tid}: dropped ({'; '.join(rec.get('reasons', []))[:160]})")
    return {"written": written, "live": live}
