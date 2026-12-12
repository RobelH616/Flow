"""The Bristol sign-in shared by the downloader (fetch_uni.py) and the sync (sync_materials.py).

Diagnosed 2026-12-05 ("Download Uni Files.bat keeps telling me to sign in again"):
  * SharePoint's own sign-in cookies (FedAuth, rtFa) are SESSION cookies: gone once the browser closes. Plain HTTP
    requests (`ctx.request.get`) can't follow Microsoft's sign-in redirect (it needs a page that runs a form post),
    so every later run looked signed out, although Microsoft's 90-day "stay signed in" cookie (ESTSAUTHPERSISTENT)
    was still valid. A real (headless) page visit renews FedAuth silently: `renew()` does that.
  * The old Blackboard check used one fixed file (COMS10016_01.pdf), which Blackboard now answers 401 even when
    signed in, so Blackboard never showed ✓. The check now probes files we already downloaded from that service.
  * Blackboard answers 401 both when signed out and for files not released to students, so a refused file only
    means "signed out" if a file we already have is refused too (`check`).

Everything uses ONE browser profile (PROFILE) and, as a backup for the session cookies, a cookie snapshot saved
straight after sign-in (STATE, outside the vault: it holds sign-in cookies; never commit or upload it).
"""
from __future__ import annotations
import os

import json
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
PROFILE = Path.home() / ".uni-browser-profile"
STATE = Path.home() / ".uni-browser-session.json"
SERVICES = {"Blackboard": "www.ole.bris.ac.uk", "SharePoint": "uob.sharepoint.com"}
MODULE_SERVICE = {"Imperative and Functional Programming": "Blackboard", "Mathematics A": "SharePoint"}
LOGIN_HOSTS = ("login.microsoftonline.com", "login.live.com", "autologon.microsoftazuread-sso.com", "sso.bris.ac.uk")
WEB_PAGE = (".html", ".htm", "/")


def service_of(url: str) -> str | None:
    h = urlparse(url).netloc
    return next((s for s, d in SERVICES.items() if h == d or h.endswith("." + d)), None)


def is_web_page(url: str) -> bool:
    return urlparse(url).path.lower().endswith(WEB_PAGE)


def open_context(p, headless: bool = True, **kw):
    """The shared profile, plus any session cookies from the snapshot that the profile lost."""
    ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=headless, **kw)
    try:
        saved = json.loads(STATE.read_text(encoding="utf-8")).get("cookies", [])
        have = {(c["name"], c["domain"], c["path"]) for c in ctx.cookies()}
        now = time.time()
        add = [c for c in saved if (c["name"], c["domain"], c["path"]) not in have and (c.get("expires", -1) <= 0 or c["expires"] > now)]
        if add:
            ctx.add_cookies(add)
    except (OSError, ValueError, KeyError):
        pass
    except Exception as e:   # noqa: BLE001  (a bad snapshot must never stop a download)
        print("  (cookie snapshot not loaded:", str(e)[:80], ")")
    return ctx


def save(ctx) -> int:
    """Snapshot every cookie (session ones included) straight after sign-in, before the browser closes."""
    cookies = ctx.cookies()
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"saved": time.strftime("%Y-%m-%d %H:%M"), "cookies": cookies}), encoding="utf-8")
    tmp.replace(STATE)
    return len(cookies)


def answer(ctx, url: str, timeout: int = 30000) -> dict:
    """GET a file: {ok, status, type, final, reason, body}. Never raises."""
    try:
        r = ctx.request.get(url, max_redirects=10, timeout=timeout)
    except Exception as e:   # noqa: BLE001
        return {"ok": False, "status": None, "type": "", "final": url, "reason": f"network error: {str(e)[:120]}", "body": None, "retry": True}
    ctype = r.headers.get("content-type", "")
    final = r.url
    host = urlparse(final).netloc
    if any(host.endswith(h) for h in LOGIN_HOSTS):
        why = "redirected to the Microsoft sign-in page (no valid session cookie for this service)"
        return {"ok": False, "status": r.status, "type": ctype, "final": final, "reason": why, "body": None, "login": True}
    if r.status == 401 or r.status == 403:
        return {"ok": False, "status": r.status, "type": ctype, "final": final, "body": None,
                "reason": f"{r.status} {'Unauthorized' if r.status == 401 else 'Forbidden'} (signed out, or not released to students)"}
    if r.status == 404:
        return {"ok": False, "status": 404, "type": ctype, "final": final, "reason": "404 Not Found (moved or deleted on the site)", "body": None}
    if r.status >= 500 or r.status == 429:
        return {"ok": False, "status": r.status, "type": ctype, "final": final, "reason": f"{r.status} server error", "body": None, "retry": True}
    if not r.ok:
        return {"ok": False, "status": r.status, "type": ctype, "final": final, "reason": f"HTTP {r.status}", "body": None}
    if "html" in ctype:
        # SharePoint sometimes answers a fresh session with an HTML interstitial before the file: worth a retry
        return {"ok": False, "status": r.status, "type": ctype, "final": final, "reason": "the server sent a web page, not the file",
                "body": None, "retry": service_of(final) == "SharePoint"}
    return {"ok": True, "status": r.status, "type": ctype, "final": final, "reason": "", "body": r.body()}


def renew(ctx, url: str, wait_s: int = 40) -> bool:
    """Open the file in a real (headless) page so Microsoft's silent sign-in can finish and set the service's own
    session cookies again (FedAuth for SharePoint). True once the page lands back on the service."""
    svc = service_of(url)
    pg = ctx.new_page()
    try:
        try:
            pg.goto(url, timeout=wait_s * 1000, wait_until="load")
        except Exception:   # noqa: BLE001  (PDFs abort navigation into a download; that's fine)
            pass
        end = time.time() + wait_s
        while time.time() < end:
            if svc and service_of(pg.url) == svc:
                break
            pg.wait_for_timeout(1000)
        time.sleep(1)
        return bool(svc and service_of(pg.url) == svc) or answer(ctx, url)["ok"]
    finally:
        pg.close()


def get(ctx, url: str, tries: int = 3) -> dict:
    """answer(), retried on network/server errors with backoff, and once after renewing a sign-in redirect."""
    renewed = False
    res: dict = {}
    for k in range(tries):
        res = answer(ctx, url)
        if res["ok"]:
            return res
        if res.get("login") and not renewed:
            renewed = True
            renew(ctx, url)
            continue
        if not res.get("retry"):
            return res
        time.sleep(2 * (k + 1))
    return res


def known_good(urls: dict[str, list[str]], dest_of) -> dict[str, list[str]]:
    """Per service, URLs of files we already downloaded (so they exist and are released): the honest sign-in probe."""
    out: dict[str, list[str]] = {s: [] for s in SERVICES}
    for module, lst in urls.items():
        for u in lst:
            s = service_of(u)
            if s and not is_web_page(u) and dest_of(module, u).exists():
                out[s].append(u)
    return out


def check(ctx, probes: list[str], service: str, try_renew: bool = True) -> tuple[bool, str]:
    """Is the session for this service good? Probes up to 3 files we already have; renews once on a login redirect."""
    if not probes:
        return False, f"no file from {service} downloaded yet to test the sign-in with"
    last = ""
    for u in probes[:3]:
        r = answer(ctx, u)
        if r["ok"]:
            return True, "signed in"
        if r.get("login") and try_renew:
            if renew(ctx, u) and answer(ctx, u)["ok"]:
                return True, "signed in (session renewed silently)"
            last = "Microsoft sign-in did not complete (not signed in yet, MFA still pending, or 'Stay signed in' was not accepted)"
            break
        last = f"{unquote(u.rsplit('/', 1)[-1])}: {r['reason']}"
    return False, last


def staff_only(url: str) -> bool:
    """A link into the lecturers' own SharePoint team site (e.g. .../MathematicsforComputerScienceA2026-Staff/...):
    students can't open it, so SharePoint answers with an access-denied web page. Not a sign-in problem."""
    return "-staff/" in urlparse(url).path.lower()


def duplicate_of(module: str, url: str, urls: list[str]) -> str | None:
    """Another link to a file with the same name that we already downloaded (e.g. the same worksheet linked from
    Class Materials and from the staff site): returns that link."""
    name = unquote(url.split("?")[0].rsplit("/", 1)[-1])
    for other in urls:
        if other != url and unquote(other.split("?")[0].rsplit("/", 1)[-1]) == name and dest_for(module, other).exists():
            return other
    return None


def skip_reason(module: str, url: str, urls: list[str]) -> str | None:
    """Why a linked URL is not a file to download (or None): web pages, files we already have under another link,
    and the staff-only site."""
    if is_web_page(url):
        return "a web page on the unit site, not a file"
    if not dest_for(module, url).exists() and duplicate_of(module, url, urls):
        return "same file already downloaded from another link"
    if staff_only(url):
        return "on the lecturers' staff-only SharePoint site (students can't open it)"
    return None


def subfolder(module: str, url: str) -> str:
    """Where a downloaded file goes under Modules/<module>/Sources (the downloader and the sync agree on it)."""
    if module == "Mathematics A":
        return "Worksheets" if "/Worksheets/" in url else "Notes"
    if "/functional/coursework/" in url:
        return "Functional/Coursework"
    if "/functional/" in url:
        return "Functional/Code"
    return "Imperative/Code" if url.endswith(".c") else "Imperative"


def dest_for(module: str, url: str) -> Path:
    name = unquote(url.split("?")[0].rsplit("/", 1)[-1])
    return VAULT / "Modules" / module / "Sources" / subfolder(module, url) / name
