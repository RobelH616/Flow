"""Material from weeks we haven't reached is held back, and comes back by itself when its week arrives."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release  # noqa: E402

IMP = """var currentWeek = 7;
var activityNum = 2;
var activities = [
//WEEK 7
["0","Mon","Trees","https://x/content/imperative/COMS10016_16_OR.pdf","","0","0",],
//WEEK 8
["0","Mon","Function pointers","https://x/content/imperative/COMS10016_18.pdf","","0","0",],
];"""


def make(tmp: Path):
    ca = tmp / "Modules" / "Computer Architecture"
    for d in ("Lectures", "Concepts", "Sources/Lectures"):
        (ca / d).mkdir(parents=True)
    (ca / "_Overview.md").write_text("---\n---\n", encoding="utf-8")
    for w in (7, 8):
        (ca / "Lectures" / f"L0{w} Topic{w}.md").write_text(
            f"---\nweek: {w}\nterm: TB1\n---\n# L0{w}\n## Concepts covered\n- [[Shared]]\n- [[Only{w}]]\n", encoding="utf-8")
        (ca / "Concepts" / f"Only{w}.md").write_text(f"---\nlecture: \"[[L0{w} Topic{w}]]\"\n---\n", encoding="utf-8")
        (ca / "Sources" / "Lectures" / f"lec-0{w}-1_n.pdf").write_bytes(b"%PDF")
    (ca / "Concepts" / "Shared.md").write_text("---\nlecture: \"[[L08 Topic8]]\"\n---\n", encoding="utf-8")
    ifp = tmp / "Modules" / release.IFP
    (ifp / "Sources" / "Imperative").mkdir(parents=True)
    (ifp / "_Overview.md").write_text("---\n---\n", encoding="utf-8")
    for n in ("16_OR", "18"):
        (ifp / "Sources" / "Imperative" / f"COMS10016_{n}.pdf").write_bytes(b"%PDF")


def test_hold_then_release(tmp_path):
    make(tmp_path)
    sunday_before_7 = dt.date(2026, 11, 1)            # week 7 starts Mon 2 Nov: its material is in from Saturday
    r = release.Rules(tmp_path, today=sunday_before_7, ifp_js=(IMP, ""))
    out = release.apply(tmp_path, r)
    ca = tmp_path / "Modules" / "Computer Architecture"
    assert (ca / "Lectures" / "L07 Topic7.md").exists() and not (ca / "Lectures" / "L08 Topic8.md").exists()
    assert not (ca / "Concepts" / "Only8.md").exists()
    assert (ca / "Concepts" / "Shared.md").exists()     # also taught by a lecture we've reached: kept
    assert (ca / "Sources" / "Lectures" / "lec-07-1_n.pdf").exists() and not (ca / "Sources" / "Lectures" / "lec-08-1_n.pdf").exists()
    imp = tmp_path / "Modules" / release.IFP / "Sources" / "Imperative"
    assert (imp / "COMS10016_16_OR.pdf").exists() and not (imp / "COMS10016_18.pdf").exists()
    assert len(out["held"]) == 4
    # a week later: everything from week 8 comes back (the site's currentWeek moved on too)
    later = release.Rules(tmp_path, today=dt.date(2026, 11, 8), ifp_js=(IMP.replace("= 7", "= 8"), ""))
    back = release.apply(tmp_path, later)
    assert (ca / "Lectures" / "L08 Topic8.md").exists() and (ca / "Concepts" / "Only8.md").exists()
    assert (imp / "COMS10016_18.pdf").exists() and len(back["released"]) == 4 and not back["held"]


def test_site_current_week_limits_ifp(tmp_path):
    make(tmp_path)
    # our calendar says week 8 is reached, but the lecturer hasn't released it on the site yet
    r = release.Rules(tmp_path, today=dt.date(2026, 11, 8), ifp_js=(IMP, ""))
    assert r.file_future(release.IFP, "COMS10016_18.pdf") and not r.file_future(release.IFP, "COMS10016_16_OR.pdf")
