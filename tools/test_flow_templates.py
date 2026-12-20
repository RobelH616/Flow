"""Every live template passes its own independent self-test, and its variants are well formed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flow import templates as T  # noqa: E402
from flow.templates import misconceptions as mc  # noqa: E402
from flow.templates.engines import circuit, counting, logic, numrep, sets  # noqa: E402


def test_engines():
    for engine in (numrep, logic, counting, sets, circuit):
        engine.self_test()


def test_every_template():
    paths = T.paths()
    assert len(paths) >= 25
    for p in paths:
        tid = T.tid_of(p)
        mod = T.load(tid)
        mod.self_test()
        for seed in range(30):
            q = T.variant(tid, seed)
            opts = list(q["options"].values())
            assert len(opts) == 4 and len(set(opts)) == 4, tid
            assert q["options"][q["answer"]] in opts
            for letter in q["options"]:
                if letter == q["answer"]:
                    continue
                assert q["misconceptions"][letter], (tid, seed)
                assert q["why_wrong"][letter], (tid, seed)
            assert "answer" not in T.public(q)


def test_misconceptions_are_named():
    assert len(mc.REGISTRY) >= 40
