# /// script
# requires-python = ">=3.11"
# dependencies = ["fastembed>=0.4", "numpy>=1.26"]
# ///
"""Meaning-based search over the lecture pages, to back up keyword search when a question uses different words
import os
from the slides ("adding signed numbers gives a wrong answer" → the overflow pages).

Runs locally on the CPU with fastembed (Apache-2.0, ONNX) and BAAI/bge-small-en-v1.5 (MIT, 384 dimensions); no API.
Vectors are stored next to the page index in .hub/course_index.sqlite. tools/course_index.py calls `query` and
merges the result with keyword ranking; if this script can't run, keyword search still works on its own.

    uv run tools/embed.py build                       # embed new/changed pages (first run: a few minutes)
    uv run tools/embed.py query "<question>" --module "<Module>" -k 30     # JSON: [[path, page, score], ...]
    uv run tools/embed.py search "<question>" --module "<Module>" -k 8 < keyword_hits.json   # fused + reranked

`search` is what course_index.py uses: keyword hits (stdin, best first) and meaning-based hits are fused by
reciprocal rank, then a cross-encoder (Xenova/ms-marco-MiniLM-L-6-v2, Apache-2.0) reads the question against each
of the top candidates and puts them in final order. That last step is what fixes pages that merely share words.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
DB = VAULT / ".hub" / "course_index.sqlite"
MODEL = "BAAI/bge-small-en-v1.5"
CACHE = VAULT / "tools" / ".cache" / "fastembed"
MAX_CHARS = 2000   # the model reads ~512 tokens; the start of a page carries its title and main point


_loaded: dict = {}   # models load once per process (tools/warm.py keeps one process, and so the models, running)


def model():
    if "embed" not in _loaded:
        from fastembed import TextEmbedding
        _loaded["embed"] = TextEmbedding(MODEL, cache_dir=str(CACHE))
    return _loaded["embed"]


def reranker():
    if "rerank" not in _loaded:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        _loaded["rerank"] = TextCrossEncoder(RERANKER, cache_dir=str(CACHE))
    return _loaded["rerank"]


def connect():
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS vectors(path TEXT, page INT, module TEXT, mtime REAL, vec BLOB, "
              "PRIMARY KEY(path, page))")
    return c


def build():
    c = connect()
    have = {(p, n): m for p, n, m in c.execute("SELECT path, page, mtime FROM vectors")}
    files = {p: m for p, m in c.execute("SELECT path, mtime FROM files")}
    todo = [(p, int(n), mod, t) for p, n, mod, t in c.execute("SELECT path, page, module, text FROM pages")
            if have.get((p, int(n))) != files.get(p)]
    # pages of files that no longer exist
    c.execute("DELETE FROM vectors WHERE path NOT IN (SELECT path FROM files)")
    if not todo:
        c.commit()
        print("vectors up to date")
        return
    m = model()
    for i in range(0, len(todo), 256):
        chunk = todo[i:i + 256]
        vecs = list(m.embed([t[:MAX_CHARS] for _, _, _, t in chunk], batch_size=32))
        c.executemany("INSERT OR REPLACE INTO vectors VALUES (?,?,?,?,?)",
                      [(p, n, mod, files[p], np.asarray(v, dtype=np.float32).tobytes())
                       for (p, n, mod, _), v in zip(chunk, vecs)])
        c.commit()
        print(f"  {min(i + 256, len(todo))}/{len(todo)} pages", flush=True)


RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"
RERANK_POOL = 12      # 24 → 12 candidates, 1000 chars each: 2.5 s → 1.6 s a search, same top pages in tests
RERANK_CHARS = 1000


def semantic(c, q: str, module: str, k: int) -> list[tuple[str, int, float]]:
    rows = c.execute("SELECT path, page, vec FROM vectors" + (" WHERE module=?" if module else ""),
                     (module,) if module else ()).fetchall()
    if not rows:
        return []
    # bge models expect a prefix on queries (not on passages): query_embed adds it
    qv = np.asarray(next(iter(model().query_embed([q]))), dtype=np.float32)
    mat = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    scores = mat @ qv / (np.linalg.norm(mat, axis=1) * np.linalg.norm(qv) + 1e-9)
    return [(rows[i][0], int(rows[i][1]), float(scores[i])) for i in np.argsort(-scores)[:k]]


def rank(q: str, module: str, k: int, keyword: list[list]) -> list[list]:
    """Keyword hits fused with meaning-based hits, reranked by the cross-encoder: [[path, page, score], ...]."""
    c = connect()
    fused: dict[tuple[str, int], float] = {}
    for ranked in ([(p, int(n)) for p, n, *_ in keyword], [(p, n) for p, n, _ in semantic(c, q, module, RERANK_POOL * 2)]):
        for rank, key in enumerate(ranked):
            fused[key] = fused.get(key, 0) + 1 / (60 + rank)
    pool = [key for key, _ in sorted(fused.items(), key=lambda kv: -kv[1])[:RERANK_POOL]]
    texts = {(p, int(n)): t for p, n, t in c.execute(
        "SELECT path, page, text FROM pages WHERE " + " OR ".join(["(path=? AND page=?)"] * len(pool)),
        [x for key in pool for x in key])} if pool else {}
    pool = [key for key in pool if texts.get(key)]
    if not pool:
        return []
    scores = list(reranker().rerank(q, [texts[key][:RERANK_CHARS] for key in pool]))
    order = sorted(range(len(pool)), key=lambda i: -scores[i])[:k * 3]
    return [[pool[i][0], pool[i][1], round(float(scores[i]), 3)] for i in order]


def search(q: str, module: str, k: int, keyword: list[list]):
    print(json.dumps(rank(q, module, k, keyword)))


def query(q: str, module: str, k: int):
    print(json.dumps([[p, n, round(sc, 4)] for p, n, sc in semantic(connect(), q, module, k)]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    for name in ("query", "search"):
        p = sub.add_parser(name); p.add_argument("q"); p.add_argument("--module", default=""); p.add_argument("-k", type=int, default=30)
    a = ap.parse_args()
    if a.cmd == "build":
        build()
    elif a.cmd == "search":
        search(a.q, a.module, a.k, json.loads(sys.stdin.read() or "[]"))
    else:
        query(a.q, a.module, a.k)
