"""Run: uvx --with flask --with waitress --with python-frontmatter --with fsrs==6.3.2 pytest -q tools/hub/test_flow_hub.py

Flow's routes: the urgent module first, cards without answers, an MCQ marked instantly and logged by the server,
a written answer graded (fake grader here) and logged, and the next card always returned with the mark."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub  # noqa: E402
import test_flow as tf  # noqa: E402
from flow import session  # noqa: E402

client = hub.app.test_client()


def test_flow_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    hub._model_cache.clear()
    tf.make_vault(tmp_path)
    session.PENDING.clear()
    session.RESULTS.clear()
    session.GRADER = tf.fake_grader(2)

    mods = client.get("/api/flow/modules").get_json()
    assert mods["default"] == tf.M
    ov = client.get("/api/flow/overview", query_string={"module": tf.M}).get_json()
    assert ov["topic"] == "Character Classes and Anchors" and ov["coverage"]

    card = client.post("/api/flow/next", json={"module": tf.M}).get_json()
    assert card["kind"] == "offer-testout"
    card = client.post("/api/flow/testout", json={"module": tf.M, "topic": card["topic"], "take": False}).get_json()
    assert card["kind"] == "teach" and card["lines"]
    card = client.post("/api/flow/taught", json={"module": tf.M, "card_id": card["card_id"]}).get_json()
    assert card["kind"] == "check"
    blob = json.dumps(card)
    assert '"expected"' not in blob and '"answer"' not in blob            # nothing to peek at
    given = "B" if card["type"] == "mcq" else "an answer"
    out = client.post("/api/flow/answer", json={"module": tf.M, "card_id": card["card_id"], "answer": given,
                                                "seconds": 6, "confidence": "sure"}).get_json()
    assert out["feedback"]["correct"] is True and out["next"]["kind"] in ("teach", "check")
    rows = [json.loads(x) for x in (tmp_path / "Progress" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["source"] == "flow-learn" and rows[-1]["confidence"] == "sure"
    assert client.get("/api/flow/result/none").get_json()["status"] == "unknown"


def test_review_routes_with_nothing_due(tmp_path, monkeypatch):
    from flow import review
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    tf.make_vault(tmp_path)
    review.QUEUES.clear()
    s = client.post("/api/flow/review/start", json={"module": "*"}).get_json()
    assert s["total"] == 0
    assert client.post("/api/flow/review/next", json={"module": "*"}).get_json()["kind"] == "review-done"


def test_vendor_files_local_else_the_pinned_cdn(tmp_path, monkeypatch):
    monkeypatch.setattr(hub, "STATIC", tmp_path)
    (tmp_path / "vendor" / "web").mkdir(parents=True)
    (tmp_path / "vendor" / "web" / "marked.min.js").write_text("// local", encoding="utf-8")
    r = client.get("/vendor/web/marked.min.js")
    assert r.status_code == 200 and b"local" in r.data
    r = client.get("/vendor/web/katex/katex.min.js")
    assert r.status_code == 302 and "katex@0.16.9" in r.headers["Location"]
    assert client.get("/vendor/web/katex/fonts/KaTeX_Main-Regular.woff2").headers["Location"].endswith("KaTeX_Main-Regular.woff2")
    assert client.get("/vendor/web/nothing.js").status_code == 404


def test_flow_notes_routes_find_and_links(tmp_path, monkeypatch):
    """§8c: Read / Source / resolve routes, Find inside Flow links into Flow, and tutor links are rewritten."""
    monkeypatch.setattr(hub, "VAULT", tmp_path)
    hub._model_cache.clear()
    tf.make_vault(tmp_path)
    from flow import ideas
    ideas.STAMP_TTL = 0
    ideas._memo.clear()
    A = "Character Classes and Anchors"
    r = client.get("/api/flow/read", query_string={"module": tf.M, "topic": A}).get_json()
    assert r["spans"] and any(s["checks"] for s in r["spans"])
    assert client.post("/api/flow/read/seen", json={"module": tf.M, "topic": A, "sid": r["spans"][2]["sid"]}).get_json()["ok"]
    iid = ideas.topic_entry(tmp_path, tf.M, A)["ideas"][0]["id"]
    s = client.get("/api/flow/source", query_string={"module": tf.M, "idea": iid}).get_json()
    assert s["note"]["spans"] and any(x["highlight"] for x in s["note"]["spans"])
    note = f"Modules/{tf.M}/Concepts/{A}.md".replace(" ", "%20")
    h = client.get("/api/flow/resolve", query_string={"hash": f"#/topic?path={note}"}).get_json()["href"]
    assert h.startswith("#/flow?") and "view=read" in h
    assert (tmp_path / ".hub" / "flow" / "legacy_hits.jsonl").exists()   # every old link is logged
    monkeypatch.setattr(hub.vault_index, "search", lambda q, k=12: [{"kind": "topic", "path": f"Modules/{tf.M}/Concepts/{A}.md", "title": A}])
    f = client.get("/api/find", query_string={"q": "bracket", "flow": "1"}).get_json()
    hrefs = [x["href"] for x in f["notes"]] + [x["href"] for x in f.get("ideas", [])] + [x["href"] for x in f["pages"] if "href" in x]
    assert hrefs and all(x.startswith("#/flow?") for x in hrefs)
    out = hub.fix_links(f"see [it](#/topic?path={note}) and [p.3](/file/Modules/{tf.M.replace(' ', '%20')}/Sources/w03.pdf#page=3)")
    assert "#/topic?" not in out and "view=read" in out and "view=source&file=" in out
