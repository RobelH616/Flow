"""Everything a paper, problem or review needs to know about the student, in ONE call.

Skills used to rebuild this by opening concept notes one at a time (20-50 tool calls, most of a 7-14 minute
paper). This prints the same facts in under a second: the topic graph with mastery, code, due dates and
open mistakes; lectures in release order; recent results; open papers/problems; skills. Read the notes
themselves only for the few topics you actually write questions on.

    python tools/snapshot.py --module "Computer Architecture"
    python tools/snapshot.py              # every module
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
import learner_profile  # noqa: E402
import skills  # noqa: E402

LINK = re.compile(r"\[\[([^\]|#]+)")


def front(text: str) -> dict:
    """The simple `key: value` frontmatter these notes use (no YAML library needed)."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    out = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def concept_rows(module: str) -> list[dict]:
    rows = []
    for p in sorted(VAULT.glob(f"Modules/{module or '*'}/Concepts/*.md")):
        t = p.read_text(encoding="utf-8", errors="replace")
        fm = front(t)
        m, c = num(fm.get("mastery")), num(fm.get("code"))
        vals = [v for v in (m, c) if v is not None]
        band = "untested" if not vals else "weak" if min(vals) < 50 else "shaky" if min(vals) < 80 else "strong"
        last = fm.get("last_tested") or ""
        since = (dt.date.today() - dt.date.fromisoformat(last[:10])).days if re.match(r"\d{4}-\d\d-\d\d", last) else None
        gaps = re.search(r"## Gaps\n(.*?)(\n## |\Z)", t, re.S)
        rows.append({"name": p.stem, "module": p.parent.parent.name, "mastery": m, "code": c, "band": band,
                     "tested": int(num(fm.get("tested")) or 0), "since": since,
                     "due": since is not None and since > (14 if band == "strong" else 5),
                     "lecture": (LINK.findall(fm.get("lecture", "")) or [""])[0],
                     "prereqs": LINK.findall(fm.get("prereqs", "")),
                     "gaps": [g.strip()[2:] for g in (gaps.group(1).splitlines() if gaps else []) if g.strip() not in ("", "-")],
                     "path": p.relative_to(VAULT).as_posix()})
    return rows


def lectures(module: str) -> list[str]:
    out = []
    for p in VAULT.glob(f"Modules/{module or '*'}/Lectures/*.md"):
        fm = front(p.read_text(encoding="utf-8", errors="replace"))
        out.append((fm.get("order") or "99-" + p.stem, f"{p.parent.parent.name}: {p.stem} (week {fm.get('week') or '?'})"))
    return [x for _, x in sorted(out)]


def open_work(module: str) -> list[str]:
    out = []
    for p in sorted(VAULT.glob(f"Papers/{module or '*'}/*.md")):
        fm = front(p.read_text(encoding="utf-8", errors="replace"))
        if not p.stem.endswith(" - Marked") and fm.get("status") != "marked":
            out.append(f"paper [[{p.stem}]] ({fm.get('status') or 'to do'})")
    for p in sorted(VAULT.glob(f"Practice/{module or '*'}/*/README.md")):
        fm = front(p.read_text(encoding="utf-8", errors="replace"))
        if fm.get("status") != "solved":
            out.append(f"problem {p.parent.name} (level {fm.get('level')}, attempts {fm.get('attempts') or 0})")
    return out


def render(module: str = "") -> str:
    rows = concept_rows(module)
    fmt = lambda v: "-" if v is None else f"{v:.0f}"  # noqa: E731
    lines = [f"# Snapshot{': ' + module if module else ' (all modules)'}, {dt.date.today()}", "",
             "## Student profile", learner_profile.profile(VAULT, module), "",
             f"## Topic graph ({len(rows)} topics; prereqs → topic). Columns: band, mastery, code, tested, days since, lecture",
             ]
    order = {name: i for i, name in enumerate(l.split(": ", 1)[1].split(" (week")[0] for l in lectures(module))}
    for r in sorted(rows, key=lambda r: (r["module"], order.get(r["lecture"], 999), r["name"])):
        flags = (" DUE" if r["due"] else "") + (f" GAPS×{len(r['gaps'])}" if r["gaps"] else "")
        pre = f" ← {', '.join(r['prereqs'])}" if r["prereqs"] else ""
        mod = "" if module else f"{r['module']} | "
        lines.append(f"- {mod}{r['name']}: {r['band']} m={fmt(r['mastery'])} c={fmt(r['code'])} t={r['tested']} "
                     f"d={'-' if r['since'] is None else r['since']} [{r['lecture']}]{flags}{pre}")
        lines += [f"    gap: {g}" for g in r["gaps"][:3]]
    lines += ["", "## Lectures in release order", *[f"- {l}" for l in lectures(module)]]
    lines += ["", "## Open work", *([f"- {w}" for w in open_work(module)] or ["- none"])]
    sk = skills.summary(VAULT)
    lines += ["", "## Skills (level 0-4)", "- " + "; ".join(f"{s['id']} {s['level']}" for s in sk)]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", default="")
    print(render(ap.parse_args().module))
