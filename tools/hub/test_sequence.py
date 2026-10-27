"""Run: uv run --with pytest --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_sequence.py

Reading order over the real vault: lectures in release order, each followed by its topics, prev/next links consistent."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hub  # noqa: E402

client = hub.app.test_client()


def test_lectures_follow_release_weeks():
    for m in hub.modules():
        weeks = [(l["term"], l["week"]) for l in hub.lectures(m["name"]) if l["week"] is not None]   # TB2 restarts at week 1
        assert weeks == sorted(weeks), m["name"]


def test_prev_next_walk_the_whole_module():
    module = "Software Tools"
    seq = hub.reading_order(module)
    assert seq and seq[0]["kind"] == "lecture"
    s = client.get("/api/sequence", query_string={"path": seq[0]["path"], "module": module}).get_json()
    seen = [s["item"]["path"]]
    while s["next"]:
        s = client.get("/api/sequence", query_string={"path": s["next"]["path"], "module": module}).get_json()
        assert s["prev"]["path"] == seen[-1]
        seen.append(s["item"]["path"])
    assert seen == [x["path"] for x in seq]


def test_topic_page_knows_its_lecture():
    seq = hub.reading_order("Computer Architecture")
    topic = next(x for x in seq if x["kind"] == "topic")
    s = client.get("/api/sequence", query_string={"path": topic["path"], "module": "Computer Architecture"}).get_json()
    assert s["lecture"]["name"] == topic["lecture"] and s["lecture_no"] >= 1
