"""Run: uvx pytest -q tools/test_learner_profile.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import learner_profile  # noqa: E402
import mistakes  # noqa: E402
import results  # noqa: E402


def note(vault, module, name, mastery=None):
    d = vault / "Modules" / module / "Concepts"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"---\nmodule: {module}\nmastery: {'' if mastery is None else mastery}\ncode:\n---\n# {name}\n\n## Gaps\n-\n",
                                  encoding="utf-8")


def test_empty_vault_says_there_is_no_data(tmp_path):
    note(tmp_path, "Maths", "Sets")
    p = learner_profile.profile(tmp_path)
    assert "none of the 1 topics tested" in p and "No marked exam answers" in p


def test_profile_picks_out_weak_spots(tmp_path):
    note(tmp_path, "Maths", "Sets", 90)
    note(tmp_path, "Maths", "Relations", 35)
    note(tmp_path, "CA", "Overflow", 60)
    mistakes.add(tmp_path, "Relations", "Is R transitive?", "yes", "no: (1,2),(2,3) but not (1,3)", "method", "checked only one pair")
    mistakes.add(tmp_path, "Relations", "Is R transitive?", "yes", "no", "method", "checked only one pair")
    for i in range(3):
        results.add(tmp_path, f"q{i}", ["Overflow"], "calculation", 0, 2, module="CA", confidence="sure")
    results.add(tmp_path, "q9", ["Sets"], "define", 2, 2, module="Maths", confidence="sure")
    log = tmp_path / "Progress" / "flashcards" / "reviews.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps({"type": "review", "grade": g, "after": {"path": "Modules/CA/Concepts/Overflow.md"}}) + "\n"
                           for g in ["again", "again", "good", "again"]), encoding="utf-8")

    p = learner_profile.profile(tmp_path, deadlines=["Maths exam in 30 days"])
    assert "3/3 topics tested" in p and "Relations 35%" in p.split("Weakest topics:")[1].split(";")[0]
    assert "Sets" not in p.split("Weakest topics:")[1].split("\n")[0]       # strong topics aren't listed as weak
    assert "wrong method or a step missing ×2" in p and "(REPEATED)" in p
    assert "Over-confident" in p and "Confidently wrong about: Overflow" in p
    assert "Flashcards they keep forgetting (recall rate): Overflow 25%" in p
    assert "Coming up: Maths exam in 30 days" in p

    only = learner_profile.profile(tmp_path, "Maths")
    assert "Overflow" not in only and "Relations" in only
