"""Only material from teaching weeks we've reached: the unit sites publish the whole term in advance, but the student
asked (2026-11-01) that the vault and hub only carry what's been released, straight from each module's site.

A week counts as reached from the Saturday before it (`schedule.week_reached`); for Imperative & Functional Programming
it must also be within the lecturer's own `currentWeek` on uob-coms10016.github.io. Anything from a later week is held
in `.hub/held-until-released/` (same relative paths; hidden from Obsidian and the hub) and moved back by the sync as
soon as its week arrives, so notes are never regenerated or lost.

    python tools/release.py            # hold / release now and print what moved
    python tools/release.py --dry-run
"""
from __future__ import annotations
import os

import datetime as dt
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import schedule as term  # noqa: E402

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
IFP = "Imperative and Functional Programming"
WIKI = re.compile(r"\[\[([^\]|#]+)")


def held_dir(vault: Path) -> Path:
    return vault / ".hub" / "held-until-released"


class Rules:
    """Which teaching week a file or note belongs to, per module, and whether it's been released."""

    def __init__(self, vault: Path = VAULT, today: dt.date | None = None, ifp_js: tuple[str, str] | None = None):
        self.vault, self.today = vault, today or dt.date.today()
        self.reached = term.released_week(self.today)
        self._ifp = ifp_js
        self._ifp_future: set[str] | None = None
        self.ifp_week = self.reached

    # ------------------------------------------------------------ IFP: the unit site's own release
    def ifp(self) -> set[str]:
        """File names the COMS10016 site lists ONLY in weeks after the released one."""
        if self._ifp_future is None:
            import lecture_order
            imp, fun = self._ifp or (lecture_order.fetch("imperative.js"), lecture_order.fetch("functional.js"))
            future, now = set(), set()
            weeks = [w for w in (lecture_order.site_current_week(imp), lecture_order.site_current_week(fun)) if w]
            self.ifp_week = min([self.reached] + weeks)
            for js in (imp, fun):
                for r in lecture_order.schedule(js):
                    (future if r["week"] > self.ifp_week else now).update(r["files"])
            self._ifp_future = future - now
        return self._ifp_future

    def ifp_url_released(self, url: str) -> bool:
        from urllib.parse import unquote
        return unquote(url.rsplit("/", 1)[-1]) not in self.ifp()

    # ------------------------------------------------------------ per file
    def file_week(self, module: str, name: str) -> int | None:
        if module == "Computer Architecture":
            m = re.match(r"(?:lec|lab)-(\d\d)", name)
            return int(m.group(1)) if m else None
        if module == "Software Tools":
            m = re.match(r"(\d\d)-", name)
            if m:
                tw = term.st_weeks().get(int(m.group(1)))
                return tw[1] if tw and tw[0] != "TB2" else None   # TB2 has its own rule (schedule.TB2_MATERIAL_FROM)
            return None
        if module == "Mathematics A":
            m = re.match(r"w?(\d\d)-", name)
            return term.maths_session(int(m.group(1)))[0] if m else None
        return None

    def file_future(self, module: str, name: str) -> bool:
        if module == IFP:
            return name in self.ifp()
        return not term.week_reached(self.file_week(module, name), self.today)

    # ------------------------------------------------------------ per lecture note
    def note_future(self, module: str, note: Path) -> bool:
        try:
            head = note.read_text(encoding="utf-8").split("\n---", 1)[0]
        except OSError:
            return False
        w = re.search(r"^week:\s*(\d+)", head, re.M)
        if not w or re.search(r"^term:\s*TB2", head, re.M):
            return False
        week = int(w.group(1))
        if module == IFP:
            self.ifp()
            return week > self.ifp_week
        return not term.week_reached(week, self.today)


def lecture_of(concept: Path) -> str:
    try:
        m = re.search(r"^lecture:\s*\"?\[\[([^\]|#]+)", concept.read_text(encoding="utf-8").split("\n---", 1)[0], re.M)
    except OSError:
        return ""
    return m.group(1).strip() if m else ""


def covered(lecture: Path) -> set[str]:
    t = lecture.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"## Concepts covered\n(.*?)(\n## |\Z)", t, re.S)
    return {x.strip() for x in WIKI.findall(m.group(1))} if m else set()


def _move(src: Path, dst: Path, dry: bool) -> bool:
    if dst.exists():
        return False
    if not dry:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)
    return True


def apply(vault: Path = VAULT, rules: Rules | None = None, dry: bool = False) -> dict:
    """Hold everything from weeks not reached yet; release what's been held once its week arrives."""
    rules = rules or Rules(vault)
    held = held_dir(vault)
    out = {"held": [], "released": []}
    modules = [p.parent for p in (vault / "Modules").glob("*/_Overview.md")]
    # 1. release first (a week that has just started), so its lectures count as covering their topics below
    for f in sorted(held.rglob("*")) if held.exists() else []:
        if not f.is_file():
            continue
        r = f.relative_to(held)
        parts = r.parts
        if len(parts) < 4 or parts[0] != "Modules":
            continue
        module, kind = parts[1], parts[2]
        if kind == "Lectures":
            future = rules.note_future(module, f)
        elif kind == "Concepts":
            lec = lecture_of(f)
            future = bool(lec) and any((held / "Modules" / m / "Lectures" / f"{lec}.md").exists()
                                       and rules.note_future(m, held / "Modules" / m / "Lectures" / f"{lec}.md")
                                       for m in (p.name for p in modules))
        else:
            future = rules.file_future(module, f.name)
        if not future and _move(f, vault / r, dry):
            out["released"].append(r.as_posix())
    # 2. hold lecture notes, then the topics only they teach, then the files
    for mdir in modules:
        module = mdir.name
        lecs = sorted((mdir / "Lectures").glob("*.md"))
        later = [l for l in lecs if rules.note_future(module, l)]
        later_names = {l.stem for l in later}
        keep_topics = set().union(*(covered(l) for l in lecs if l not in later)) if lecs else set()
        for l in later:
            if _move(l, held / l.relative_to(vault), dry):
                out["held"].append(l.relative_to(vault).as_posix())
        for c in sorted((mdir / "Concepts").glob("*.md")):
            if lecture_of(c) in later_names and c.stem not in keep_topics:
                if _move(c, held / c.relative_to(vault), dry):
                    out["held"].append(c.relative_to(vault).as_posix())
        src = mdir / "Sources"
        for f in sorted(src.rglob("*")) if src.exists() else []:
            name = f.name
            if ".bundles" in f.parts:   # merged NotebookLM copies: "lab-08 question+solution.pdf"
                name = name.replace(" question+solution", "_q")
            if f.is_file() and rules.file_future(module, name):
                if _move(f, held / f.relative_to(vault), dry):
                    out["held"].append(f.relative_to(vault).as_posix())
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    dry = "--dry-run" in sys.argv
    r = Rules()
    res = apply(VAULT, r, dry)
    print(f"Material released up to week {r.reached}; IFP released to week {r.ifp_week}." + (" (dry run)" if dry else ""))
    for k in ("released", "held"):
        print(f"{k}: {len(res[k])}")
        for x in res[k]:
            print("   ", x)
