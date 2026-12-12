"""Add a new unit to the vault in one command (then the student signs in, if its files are on Blackboard/SharePoint).

    python tools/new_module.py "Object-Oriented Programming and Algorithms" --code COMS10018 \
        --site https://cs-uob.github.io/COMS10018/ --year 1 --tb 2 [--credits 20] [--language java] \
        [--week-pattern "week(\\d+)"] [--alias oop --alias algorithms] [--skill testing] [--sync]
    python tools/new_module.py --restyle "<Name>"     # re-measure Style guide.md from the lecture code

It:
- scaffolds Modules/<Name>/ (_Overview.md with code/site/year/tb/credits/language/test_runner, Lectures/, Concepts/,
  Sources/, Style guide.md);
- registers the unit in tools/config/modules.json, which sync_materials.py (download, index, notes) and
  lecture_order.py (weeks) read, so no new code is needed per unit;
- measures Style guide.md from the lecturers' code (a placeholder until code arrives; the sync re-measures it);
- picks the language's test runner and checks the WSL toolchain for it (missing tools are reported, never installed).
Never invents dates: `exam:` and `deadlines:` start empty and are filled from the unit site.
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).parent))
import modules  # noqa: E402

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])


def overview(name: str, a, runner: str) -> str:
    fm = [f"code: {a.code}", "tags: [module]", "notebooklm:", f"language: {a.language or ''}".rstrip(),
          f"site: {a.site}", f"year: {a.year}", f"tb: {a.tb}", f"credits: {a.credits}" if a.credits else "credits:",
          f"test_runner: '{runner}'" if runner else "test_runner:", 'exam: ""', "deadlines: []"]
    return ("---\n" + "\n".join(fm) + "\n---\n" +
            f"# {name} ({a.code})\n\n"
            f"Unit site: {a.site}\n\n## Lectures\n- \n\n## Concepts\n- \n\n"
            "## Exam format\n<!-- From the unit site / past papers only. Record dates with "
            "`python tools/timetable.py deadline add` once the unit publishes them. -->\n\n"
            "## Weak spots\n- \n\n## Past papers\n- \n\n## Style\n- [[Style guide]]\n")


def set_fm(path: Path, key: str, value: str):
    text = path.read_text(encoding="utf-8")
    end = text.index("\n---", 4)
    fm = text[4:end]
    line = f"{key}: {value}".rstrip()
    fm = re.sub(rf"^{key}:.*$", line, fm, flags=re.M) if re.search(rf"^{key}:", fm, re.M) else fm + "\n" + line
    path.write_text("---\n" + fm + text[end:], encoding="utf-8")


def restyle(name: str, vault: Path = VAULT) -> bool:
    """Write Style guide.md from the lecture code; fill `language:`/`test_runner:` if still empty. True if measured."""
    mdir = vault / "Modules" / name
    guide = mdir / "Style guide.md"
    if guide.exists() and "status: pending" not in guide.read_text(encoding="utf-8") and "status: measured" not in guide.read_text(encoding="utf-8"):
        return False   # written or refined by hand: never overwritten
    md, measured = modules.style_guide(name, mdir, f"{dt.date.today()}")
    guide.write_text(md, encoding="utf-8")
    if measured:
        ov = mdir / "_Overview.md"
        found = modules.code_files(mdir)
        lang = max(found, key=lambda k: len(found[k]))
        text = ov.read_text(encoding="utf-8")
        if re.search(r"^language:\s*$", text, re.M):
            set_fm(ov, "language", lang)
            if re.search(r"^test_runner:\s*$", text, re.M) and modules.TEST_RUNNERS.get(lang):
                set_fm(ov, "test_runner", f"'{modules.TEST_RUNNERS[lang]}'")
            reg = modules.load(vault)
            if name in reg and not reg[name].get("language"):
                reg[name]["language"] = lang
                reg[name]["test_runner"] = modules.TEST_RUNNERS.get(lang, "")
                modules.save(reg, vault)
    return measured


def create(a, vault: Path = VAULT, check_tools=True) -> list[str]:
    name = a.name.strip()
    if not re.fullmatch(r"COMS\d{5}|[A-Z]{3,5}\d{5}", a.code):
        raise SystemExit(f"--code looks wrong: {a.code!r} (expected e.g. COMS10018)")
    mdir = vault / "Modules" / name
    if (mdir / "_Overview.md").exists():
        raise SystemExit(f"{name} already exists (Modules/{name}/_Overview.md); edit it instead.")
    if a.week_pattern:
        re.compile(a.week_pattern)
    lang = (a.language or "").lower()
    runner = modules.TEST_RUNNERS.get(lang, "")
    for sub in ("Lectures", "Concepts", "Sources"):
        (mdir / sub).mkdir(parents=True, exist_ok=True)
    (mdir / "_Overview.md").write_text(overview(name, a, runner), encoding="utf-8")
    reg = modules.load(vault)
    reg[name] = {"code": a.code, "site": a.site, "year": a.year, "tb": a.tb, "credits": a.credits,
                 "language": lang, "test_runner": runner, "week_pattern": a.week_pattern or "",
                 "aliases": sorted({x.lower() for x in a.alias} | {a.code.lower()}), "skills": a.skill,
                 "added": f"{dt.date.today()}"}
    modules.save(reg, vault)
    measured = restyle(name, vault)
    report = [f"Made Modules/{name}/ and registered it in tools/config/modules.json.",
              "Style guide.md measured from the lecture code." if measured else
              "Style guide.md: no lecture code yet; the sync measures it when code arrives."]
    if modules.github_repo(a.site):
        report.append("Site is a GitHub repo: the sync clones it.")
    else:
        report.append("Site is crawled for file links (2 levels, same path); Blackboard/SharePoint links use the saved sign-in.")
    if runner:
        report.append(f"Test runner ({lang}): {runner}")
        miss = modules.missing_tools(lang) if check_tools else []
        if miss:
            report.append(f"NOT INSTALLED in WSL: {', '.join(miss)}. Ask the student before installing anything.")
    elif lang:
        report.append(f"No standard test runner for {lang!r}: set test_runner: in _Overview.md by hand.")
    else:
        report.append("Language unknown: set from the lecture code once it arrives (or pass --language).")
    report.append("Next: fill exam:/deadlines: from the unit site only (timetable.py deadline add), never guessed.")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", nargs="?")
    p.add_argument("--code")
    p.add_argument("--site")
    p.add_argument("--year", type=int)
    p.add_argument("--tb", type=int, choices=(1, 2))
    p.add_argument("--credits", type=int)
    p.add_argument("--language")
    p.add_argument("--week-pattern", help="regex; the first number group is the teaching week")
    p.add_argument("--alias", action="append", default=[], help="a word that names the unit in chat (repeatable)")
    p.add_argument("--skill", action="append", default=[], help="a Progress/Skills.md id the unit builds (repeatable)")
    p.add_argument("--sync", action="store_true", help="download its material now (sync_materials.py --only)")
    p.add_argument("--restyle", metavar="NAME")
    a = p.parse_args()
    if a.restyle:
        print("measured" if restyle(a.restyle) else "no lecture code yet (or the guide was edited by hand: left alone)")
        return
    if not (a.name and a.code and a.site and a.year and a.tb):
        p.error("name, --code, --site, --year and --tb are needed")
    for line in create(a):
        print(line)
    if a.sync:
        subprocess.run(["uv", "run", str(VAULT / "tools" / "sync_materials.py"), "--only", a.name], cwd=VAULT)


if __name__ == "__main__":
    main()
