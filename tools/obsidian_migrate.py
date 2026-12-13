"""One-off setup of the Obsidian layer (Study mode §8e.5). Dry run by default: lists every file it would change.

    python tools/obsidian_migrate.py            dry run
    python tools/obsidian_migrate.py --apply    zips every file it will touch to .hub/backups/obsidian-migrate-<ts>.zip,
                                                then writes (Learning/, properties, blocks, lecture concepts, types.json)

Running it twice changes nothing the second time. `## Gaps` lines are left where they are (mistakes.py keeps writing
them; the misconception links are in the My misconceptions block instead).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import zipfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(VAULT / "tools"))
import obsidian_sync  # noqa: E402


def run(vault: Path, apply: bool = False) -> dict:
    plan = obsidian_sync.sync(vault, dry=True)
    files = plan["written"]
    if not apply:
        return {"would_write": files, "backup": ""}
    backup = ""
    existing = [f for f in files if (vault / f).exists()]
    if existing:
        bdir = vault / ".hub" / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        backup = str(bdir / f"obsidian-migrate-{dt.datetime.now():%Y%m%d-%H%M%S}.zip")
        with zipfile.ZipFile(backup, "w", zipfile.ZIP_DEFLATED) as z:
            for f in existing:
                z.write(vault / f, f)
    done = obsidian_sync.sync(vault)
    return {"written": done["written"], "backup": backup}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    r = run(VAULT, a.apply)
    if a.apply:
        print(f"wrote {len(r['written'])} file(s); backup {r['backup'] or '(nothing existing was changed)'}")
    else:
        print(f"dry run: {len(r['would_write'])} file(s) would change")
        for f in r["would_write"][:80]:
            print("  ", f)
