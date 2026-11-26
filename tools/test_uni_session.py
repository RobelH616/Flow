"""Run: uvx pytest -q tools/test_uni_session.py

The Bristol sign-in checks (tools/uni_session.py), with a fake browser: a Microsoft login redirect is "not signed in"
(and renewed once), a 401 on a file we already have means signed out, a 401 on a new file while signed in is just
"not released", web pages are never counted as files, network errors are retried."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import uni_session as us  # noqa: E402

BB = "https://www.ole.bris.ac.uk/bbcswebdav/courses/X/content/imperative/"
SP = "https://uob.sharepoint.com/teams/T/Class%20Materials/Notes/"
LOGIN = "https://login.microsoftonline.com/tenant/oauth2/authorize?x=1"


class Resp:
    def __init__(self, status, ctype, url, body=b"%PDF"):
        self.status, self.url, self._body = status, url, body
        self.headers = {"content-type": ctype}
        self.ok = 200 <= status < 300

    def body(self):
        return self._body


class Ctx:
    """routes: url -> list of responses (or exceptions), consumed in order; the last one repeats."""
    def __init__(self, routes, renew_fixes=()):
        self.routes, self.calls, self.renew_fixes, self._cookies = routes, [], set(renew_fixes), []
        self.request = self

    def get(self, url, **kw):
        self.calls.append(url)
        seq = self.routes[url]
        r = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(r, Exception):
            raise r
        return r

    def new_page(self):
        ctx = self

        class Page:
            url = LOGIN

            def goto(self, u, **kw):
                if u in ctx.renew_fixes:   # silent SSO succeeds: the file now downloads, the page lands back on the service
                    ctx.routes[u] = [Resp(200, "application/pdf", u)]
                    self.url = u

            def wait_for_timeout(self, ms):
                pass

            def close(self):
                pass
        return Page()

    def cookies(self):
        return self._cookies

    def add_cookies(self, cs):
        self._cookies += cs


def test_service_and_web_pages():
    assert us.service_of(BB + "a.pdf") == "Blackboard" and us.service_of(SP + "a.pdf") == "SharePoint"
    assert us.service_of("https://example.com/a.pdf") is None
    assert us.is_web_page(BB + "week02/index.html") and us.is_web_page(BB + "week02/") and not us.is_web_page(BB + "a.pdf")


def test_answer_classifies_login_401_html_and_ok():
    ctx = Ctx({SP + "a.pdf": [Resp(200, "text/html", LOGIN)], BB + "b.pdf": [Resp(401, "text/html", BB + "b.pdf")],
               BB + "c.pdf": [Resp(200, "text/html", BB + "c.pdf")], BB + "d.pdf": [Resp(200, "application/pdf", BB + "d.pdf")]})
    a = us.answer(ctx, SP + "a.pdf")
    assert not a["ok"] and a.get("login") and "Microsoft sign-in" in a["reason"]
    assert "401" in us.answer(ctx, BB + "b.pdf")["reason"]
    assert "web page" in us.answer(ctx, BB + "c.pdf")["reason"]
    assert us.answer(ctx, BB + "d.pdf")["ok"]


def test_get_renews_a_login_redirect_once(monkeypatch):
    monkeypatch.setattr(us.time, "sleep", lambda s: None)
    u = SP + "w20.pdf"
    ctx = Ctx({u: [Resp(200, "text/html", LOGIN)]}, renew_fixes={u})
    r = us.get(ctx, u)
    assert r["ok"] and r["body"] == b"%PDF"


def test_get_retries_network_errors(monkeypatch):
    monkeypatch.setattr(us.time, "sleep", lambda s: None)
    u = BB + "x.pdf"
    ctx = Ctx({u: [TimeoutError("slow"), Resp(503, "text/plain", u), Resp(200, "application/pdf", u)]})
    assert us.get(ctx, u, tries=3)["ok"] and len(ctx.calls) == 3


def test_check_uses_files_we_have_not_a_fixed_url(monkeypatch):
    monkeypatch.setattr(us.time, "sleep", lambda s: None)
    have, new = BB + "have.hs", BB + "answerBonus1.pdf"
    ctx = Ctx({have: [Resp(200, "application/octet-stream", "https://xythos/file")], new: [Resp(401, "text/html", new)]})
    assert us.check(ctx, [have], "Blackboard") == (True, "signed in")
    ok, why = us.check(Ctx({have: [Resp(401, "text/html", have)]}), [have], "Blackboard")
    assert not ok and "401" in why
    ok, why = us.check(ctx, [], "Blackboard")
    assert not ok and "no file" in why


def test_check_renews_sharepoint_silently_or_says_why(monkeypatch):
    monkeypatch.setattr(us.time, "sleep", lambda s: None)
    u = SP + "01-booleans.pdf"
    ok, why = us.check(Ctx({u: [Resp(200, "text/html", LOGIN)]}, renew_fixes={u}), [u], "SharePoint")
    assert ok and "renewed" in why
    ok, why = us.check(Ctx({u: [Resp(200, "text/html", LOGIN)]}), [u], "SharePoint")
    assert not ok and "MFA" in why


def test_cookie_snapshot_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(us, "STATE", tmp_path / "s.json")
    ctx = Ctx({})
    ctx._cookies = [{"name": "FedAuth", "domain": "uob.sharepoint.com", "path": "/", "expires": -1, "value": "x"}]
    assert us.save(ctx) == 1
    assert json.loads((tmp_path / "s.json").read_text())["cookies"][0]["name"] == "FedAuth"


def test_known_good_only_counts_files_we_have(tmp_path, monkeypatch):
    urls = {"Mathematics A": [SP + "01-booleans.pdf", SP + "w20.pdf"], "Imperative and Functional Programming": [BB + "a.c", BB + "week02/index.html"]}
    monkeypatch.setattr(us, "VAULT", tmp_path)
    for m, u in (("Mathematics A", SP + "01-booleans.pdf"), ("Imperative and Functional Programming", BB + "a.c")):
        d = us.dest_for(m, u)
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_bytes(b"x")
    k = us.known_good(urls, us.dest_for)
    assert k == {"Blackboard": [BB + "a.c"], "SharePoint": [SP + "01-booleans.pdf"]}


def test_staff_only_and_duplicate_links_are_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(us, "VAULT", tmp_path)
    cm = SP.replace("Notes/", "Worksheets/") + "w20-continuous_questions.pdf"
    staff = "https://uob.sharepoint.com/teams/Unit2026-Staff/Shared%20Documents/w20-continuous_questions.pdf"
    d = us.dest_for("Mathematics A", cm)
    d.parent.mkdir(parents=True, exist_ok=True)
    d.write_bytes(b"x")
    assert us.staff_only(staff) and not us.staff_only(cm)
    assert us.skip_reason("Mathematics A", staff, [cm, staff]) == "same file already downloaded from another link"
    assert us.skip_reason("Mathematics A", cm, [cm, staff]) is None
    d.unlink()
    assert "staff-only" in us.skip_reason("Mathematics A", staff, [cm, staff])
