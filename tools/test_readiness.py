import readiness as rd


def row(q, marks, of=1, concepts=("A",), source="mock", attempt=1, module="M"):
    return {"q": q, "marks": marks, "of": of, "concepts": list(concepts), "source": source, "attempt": attempt, "module": module}


def test_not_enough_data_below_minimum_and_no_fake_range():
    r = rd.readiness("M", [row(1, 1), row(2, 0)], ["A", "B"])
    assert not r["enough"] and r["predicted"] == 50 and r["low"] is None and r["coverage"] == 50


def test_prediction_with_range_from_unseen_only():
    rows = [row(i, 1 if i % 4 else 0, concepts=("A" if i % 2 else "B",)) for i in range(40)]
    rows += [row(99, 1, source="mock", attempt=2), row(98, 0, source="tutor"), row(97, 0, module="Other")]   # ignored
    r = rd.readiness("M", rows, ["A", "B", "C"])
    assert r["questions"] == 40 and r["enough"] and r["predicted"] == 75
    assert r["low"] < 75 < r["high"] and r["high"] - r["low"] < 35
    assert r["coverage"] == 67 and r["costing"][0]["concept"] == "B"
