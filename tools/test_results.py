"""Run: uvx pytest -q tools/test_results.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import results  # noqa: E402


def test_rows_pick_up_confidence_and_time_and_count_attempts(tmp_path):
    paper = "Papers/CA/Quiz.md"
    side = tmp_path / "Papers" / "CA" / ".attempts" / "Quiz.json"
    side.parent.mkdir(parents=True)
    side.write_text(json.dumps({"parts": {"Q1": {"confidence": "sure", "seconds": 90}}}), encoding="utf-8")
    r1 = results.add(tmp_path, "Q1", ["Overflow"], "calculation", 1, 3, paper=paper)
    assert r1["confidence"] == "sure" and r1["seconds"] == 90 and r1["module"] == "CA" and r1["attempt"] == 1
    assert results.add(tmp_path, "Q1", ["Overflow"], "calculation", 3, 3, paper=paper)["attempt"] == 2


def test_summary_splits_first_attempts_types_and_calibration(tmp_path):
    results.add(tmp_path, "Q1", ["A"], "mcq", 1, 1, module="M", source="tutor", confidence="sure")
    results.add(tmp_path, "Q2", ["A", "B"], "proof", 0, 4, module="M", source="tutor", confidence="sure")
    s = results.summary(results.load(tmp_path))
    assert s["overall"] == 20 and s["by_type"]["proof"]["pct"] == 0 and s["by_concept"]["A"]["n"] == 2
    assert s["calibration"]["sure"]["pct"] == 20 and s["first_attempt"]["n"] == 2
