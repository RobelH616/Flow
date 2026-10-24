# /// script
# requires-python = ">=3.11"
# dependencies = ["fastembed>=0.4", "numpy>=1.26"]
# ///
"""Meaning-based search over the lecture pages, to back up keyword search when a question uses different words
from the slides ("adding signed numbers gives a wrong answer" → the overflow pages).

Runs locally on the CPU with fastembed (Apache-2.0, ONNX) and BAAI/bge-small-en-v1.5 (MIT, 384 dimensions); no API.
Vectors are stored next to the page index in .hub/course_index.sqlite. tools/course_index.py calls `query` and
merges the result with keyword ranking; if this script can't run, keyword search still works on its own.

    uv run tools/embed.py build                       # embed new/changed pages (first run: a few minutes)
    uv run tools/embed.py query "<question>" --module "<Module>" -k 30     # JSON: [[path, page, score], ...]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(__file__).resolve().parents[1]
DB = VAULT / ".hub" / "course_index.sqlite"
MODEL = "BAAI/bge-small-en-v1.5"
CACHE = VAULT / "tools" / ".cache" / "fastembed"
MAX_CHARS = 2000   # the model reads ~512 tokens; the start of a page carries its title and main point


def model():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL, cache_dir=str(CACHE))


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


def query(q: str, module: str, k: int):
    c = connect()
    rows = c.execute("SELECT path, page, vec FROM vectors" + (" WHERE module=?" if module else ""),
                     (module,) if module else ()).fetchall()
    if not rows:
        print("[]")
        return
    # bge models expect this prefix on queries (not on passages)
    qv = np.asarray(next(iter(model().query_embed([q]))), dtype=np.float32)
    mat = np.frombuffer(b"".join(r[2] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    scores = mat @ qv / (np.linalg.norm(mat, axis=1) * np.linalg.norm(qv) + 1e-9)
    top = np.argsort(-scores)[:k]
    print(json.dumps([[rows[i][0], rows[i][1], round(float(scores[i]), 4)] for i in top]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    p = sub.add_parser("query"); p.add_argument("q"); p.add_argument("--module", default=""); p.add_argument("-k", type=int, default=30)
    a = ap.parse_args()
    build() if a.cmd == "build" else query(a.q, a.module, a.k)
