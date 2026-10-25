import pytest

import skills


def test_level_is_highest_evidenced(tmp_path):
    (tmp_path / "Progress").mkdir()
    skills.add_evidence(tmp_path, "git", "made a branch", 1)
    skills.add_evidence(tmp_path, "git", "resolved a merge conflict alone", 2)
    skills.add_evidence(tmp_path, "git", "wrote a commit message", None)
    git = next(s for s in skills.summary(tmp_path) if s["id"] == "git")
    assert git["level"] == 2 and git["count"] == 3 and git["level_name"] == "Independent"
    assert "resolved a merge conflict" in (tmp_path / "Progress" / "Skills.md").read_text(encoding="utf-8")


def test_unknown_skill_rejected(tmp_path):
    (tmp_path / "Progress").mkdir()
    with pytest.raises(SystemExit):
        skills.add_evidence(tmp_path, "juggling", "x")


def test_untouched_skills_start_at_zero(tmp_path):
    assert all(s["level"] == 0 for s in skills.summary(tmp_path))
