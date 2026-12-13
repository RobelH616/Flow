"""Which old Study Hub links are still used (.hub/flow/legacy_hits.jsonl): a legacy page may be deleted only after
30 days with no hits. Nothing is deleted automatically.

    python tools/flow/legacy_hits.py
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]


def report(vault: Path) -> dict:
    f = vault / ".hub" / "flow" / "legacy_hits.jsonl"
    last: dict[str, str] = {}
    n: collections.Counter = collections.Counter()
    for line in f.read_text(encoding="utf-8").splitlines() if f.exists() else []:
        try:
            h = json.loads(line)
        except ValueError:
            continue
        page = h["old"].lstrip("#/").split("?")[0] or "home"
        n[page] += 1
        last[page] = max(last.get(page, ""), h["at"])
    cut = (dt.datetime.now() - dt.timedelta(days=30)).isoformat()
    return {p: {"hits": n[p], "last": last[p], "quiet_30_days": last[p] < cut} for p in n}


if __name__ == "__main__":
    v = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
    r = report(v)
    for p, x in sorted(r.items(), key=lambda kv: -kv[1]["hits"]):
        print(f"{p:<16} {x['hits']:>5} hits · last {x['last'][:16]}{' · no hits for 30 days' if x['quiet_30_days'] else ''}")
    if not r:
        print("No old links used yet.")
    sys.exit(0)
