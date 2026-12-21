# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.45", "pypdf>=4.0"]
# ///
"""Check every unit website for new course material and add it everywhere.

For each new file: download into Modules/<Module>/Sources → add it to the local page index (tools/course_index.py,
which every fact check and note uses) → (only if switched on: .hub/notebooklm-on exists) add it to the module's NotebookLM
notebook, for audio overviews; nothing depends on it → generate lecture + concept notes in Obsidian (tools/gen_notes.py) → log it in Progress/Material log.md and
.hub/sync.json (the Study Hub's "New material" feed). Runs daily via Task Scheduler and from the hub.

    uv run tools/sync_materials.py
"""
from __future__ import annotations
import os

import datetime as dt
import html
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import unquote

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
STATE_F = VAULT / ".hub" / "sync.json"
NLM = str(Path.home() / ".local" / "bin" / "notebooklm")
# NotebookLM is opt-in: off unless this file exists, so the sync neither uploads nor talks about it
NLM_ON = (VAULT / ".hub" / "notebooklm-on").exists()
CACHE = VAULT / "tools" / ".cache"
PROFILE = Path.home() / ".uni-browser-profile"
LOG_MD = VAULT / "Progress" / "Material log.md"

sys.path.insert(0, str(VAULT / "tools"))
import release  # noqa: E402  (only material from teaching weeks we've reached; later weeks are held back)

RULES = release.Rules(VAULT)
state = json.loads(STATE_F.read_text(encoding="utf-8")) if STATE_F.exists() else {}
state.setdefault("added", [])
state.setdefault("pending_units", [])
state["notes"] = []
baseline = "baseline_done" not in state


def say(msg):
    print(msg, flush=True)


def changed_online(url: str, have: Path) -> bool:
    """Does the site's copy differ in size from ours? (HEAD only, so checking every file each run stays cheap.)"""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 (study-hub)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            n = r.headers.get("Content-Length")
        return bool(n) and int(n) != have.stat().st_size
    except Exception:
        return False


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (study-hub sync)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def notebook(module: str) -> str:
    ov = (VAULT / "Modules" / module / "_Overview.md").read_text(encoding="utf-8")
    m = re.search(r"^notebooklm:[ 	]*(\S+)", ov, re.M)
    return m.group(1) if m else ""   # units added with new_module.py have no notebook (it's optional)


NLM_LIMIT = 100          # NotebookLM's hard cap on sources per notebook
_counts: dict[str, int] = {}


def source_count(module: str) -> int:
    if module not in _counts:
        r = subprocess.run([NLM, "source", "list", "-n", notebook(module), "--json"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        try:
            d = json.loads(r.stdout[r.stdout.find("{"):])
            _counts[module] = len(d.get("sources", []))
        except Exception:
            _counts[module] = 0
    return _counts[module]


_dups = VAULT / "tools" / "duplicates.json"   # files a more detailed file already contains (tools/dedupe_sources.py)
DUPLICATES = set(json.loads(_dups.read_text(encoding="utf-8"))["duplicates"]) if _dups.exists() else set()


def nlm_add(module: str, src: str) -> bool:
    if not NLM_ON or not notebook(module):
        return False
    p = Path(src)
    rel = p.resolve().relative_to(VAULT).as_posix() if p.resolve().is_relative_to(VAULT) else ""
    if rel in DUPLICATES or "Dyslexic" in p.name or re.fullmatch(r"lec-\d\d-\d_s\.pdf", p.name):
        return True   # covered by the detailed version (lecture notes contain the slides), so it isn't uploaded
    if source_count(module) >= NLM_LIMIT - 2:
        note = (f"{module}'s NotebookLM notebook is full ({NLM_LIMIT} sources max). That's fine: fact checks and notes use the "
                f"local index, which has every file. Only NotebookLM extras (audio overviews) won't see the newest files.")
        if note not in state["notes"]:
            state["notes"].append(note)
        return False
    r = subprocess.run([NLM, "source", "add", src, "-n", notebook(module)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode == 0:
        _counts[module] = source_count(module) + 1
    return r.returncode == 0


def bundle_pair(a: Path, b: Path, out: Path) -> Path:
    """Merge two PDFs (lecture slides+notes, or lab question+solution) into one NotebookLM source."""
    from pypdf import PdfWriter
    w = PdfWriter()
    for x in (a, b):
        w.append(str(x))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("wb") as f:
        w.write(f)
    return out


def record(module: str, name: str, nlm_ok: bool, unit: str | None = None):
    item = {"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "module": module, "file": name,
            "notebooklm": nlm_ok, "obsidian": True, "unit": unit or ""}
    state["added"].append(item)
    if not LOG_MD.exists():
        LOG_MD.write_text("# Material log\n\nEverything the sync added, newest last.\n\n| date | module | file | NotebookLM | notes |\n|---|---|---|---|---|\n",
                          encoding="utf-8")
    with LOG_MD.open("a", encoding="utf-8") as f:
        f.write(f"| {item['date']} | {module} | {name} | {('✅' if nlm_ok else '❌') if NLM_ON else 'off'} | {('[[' + unit + ']]') if unit else 'pending'} |\n")
    say(f"  + {module}: {name}" + (f" (NotebookLM {'✓' if nlm_ok else '✗'})" if NLM_ON else ""))


def queue_unit(module: str, title: str, scope: str, files: list[Path] | None = None):
    u = {"module": module, "title": title, "scope": scope,
         "files": sorted({f.relative_to(VAULT).as_posix() for f in files or []})}
    if not any(x["module"] == module and x["title"] == title and x["scope"] == scope for x in state["pending_units"]):
        state["pending_units"].append(u)


# ---------------------------------------------------------------- Computer Architecture (public)
def sync_ca():
    module = "Computer Architecture"
    src = VAULT / "Modules" / module / "Sources"
    sys.path.insert(0, str(VAULT / "tools"))
    import schedule as term
    # the TB2 page holds last year's material until this year's is up (schedule.TB2_MATERIAL_FROM)
    for page in ("material-TB1", "material-TB2") if term.tb2_material_ok() else ("material-TB1",):
        try:
            t = get(f"https://cs-uob.github.io/COMS10015/{page}").decode("utf-8", "replace")
        except Exception as e:
            state["notes"].append(f"{module}: couldn't reach {page} ({e})")
            continue
        new_weeks, new_files = set(), []
        for u in sorted(set(re.findall(r"https://assets\.phoo\.org[^\"' >]+\.pdf", t))):
            name = u.rsplit("/", 1)[-1]
            sub = ("Lectures" if "/slide/" in u else "Labs" if "/sheet/lab-" in u else
                   "Book" if "/book/" in u else "Coursework" if "/cw/" in u else "Misc")
            if sub == "Coursework":
                name = f"{u.split('/cw/')[1].split('/')[0]}-{name}"
            dest = src / sub / name
            if RULES.file_future(module, name):
                continue   # a week we haven't reached: comes in by itself when it does (tools/release.py)
            have = dest if dest.exists() else next((p for p in src.rglob("*.pdf") if p.name == name and ".bundles" not in p.parts), None)
            if have:
                if changed_online(u, have):   # the lecturer re-uploaded it: keep ours current (notes are kept)
                    have.write_bytes(get(u))
                    record(module, f"{have.parent.name}/{name} (updated)", False)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(get(u))
            new_files.append((sub, dest))
            m = re.match(r"lec-(\d\d)-\d_[sn]", name)
            if m:
                new_weeks.add(m.group(1))
        # NotebookLM holds 100 sources, so pairs become one source: lecture slides+notes, lab question+solution
        handled = set()
        new_paths = {d for _, d in new_files}
        for _, dest in new_files:
            if dest in handled:
                continue
            group, upload = [dest], dest
            m = re.match(r"(lec-\d\d-\d)_[sn]\.pdf$|(lab-\d\d)_[qs]\.pdf$", dest.name)
            if m and m.group(1):
                # lecture notes (_n) contain every slide (_s) plus the explanation: only the notes go to NotebookLM
                notes = dest.parent / f"{m.group(1)}_n.pdf"
                group = [x for x in (dest.parent / f"{m.group(1)}_s.pdf", notes) if x in new_paths]
                if not notes.exists():
                    for f in group:
                        record(module, f"{f.parent.name}/{f.name}", False)   # slides only so far: notes will follow
                        handled.add(f)
                    continue
                upload = notes
            elif m:
                stem = m.group(2)
                a, b = dest.parent / f"{stem}_q.pdf", dest.parent / f"{stem}_s.pdf"
                if a.exists() and b.exists():
                    upload = bundle_pair(a, b, src / ".bundles" / f"{stem} question+solution.pdf")
                    group = [x for x in (a, b) if x in new_paths]   # the partner may have arrived in an earlier sync
            ok = nlm_add(module, str(upload))
            for f in group:
                record(module, f"{f.parent.name}/{f.name}", ok)
                handled.add(f)
        for wk in sorted(new_weeks):
            queue_unit(module, f"L{wk} {{auto}}",
                       f"week {int(wk)} lectures: the sources named 'lec-{wk}-* slides+notes' (or lec-{wk}-*_s / _n), plus 'lab-{wk} question+solution' if present",
                       # the _n lecture notes hold the slide text plus the explanation, so they're enough on their own
                       sorted((src / "Lectures").glob(f"lec-{wk}-*_n.pdf")) + sorted((src / "Labs").glob(f"lab-{wk}_*.pdf")))


# ---------------------------------------------------------------- Software Tools (public GitHub repo)
def lab_sections(text: str) -> dict:
    """{file: content} of a combined lab file, so a change in file order alone doesn't count as an update."""
    return dict(part.partition("\n\n")[::2] for part in text.split("\n---\n## File: ")[1:])


def sync_st():
    module = "Software Tools"
    repo = CACHE / "software-tools"
    if not repo.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                        "https://github.com/cs-uob/software-tools.git", str(repo)], check=False)
        subprocess.run(["git", "-C", str(repo), "sparse-checkout", "set", "--no-cone", "/*", "!/covid-era-videos/"], check=False)
        subprocess.run(["git", "-C", str(repo), "checkout", "-q"], check=False)
    else:
        # a shallow `pull` fails with "refusing to merge unrelated histories" once upstream moves on;
        # this is a read-only cache, so jump straight to the latest commit instead
        subprocess.run(["git", "-C", str(repo), "fetch", "-q", "--depth", "1", "origin", "HEAD"], check=False)
        subprocess.run(["git", "-C", str(repo), "reset", "-q", "--hard", "FETCH_HEAD"], check=False)
    src = VAULT / "Modules" / module / "Sources"
    sys.path.insert(0, str(VAULT / "tools"))
    import schedule as term
    weeks = term.st_weeks(repo / "README.md")
    for d in sorted(repo.glob("[0-9][0-9]-*/")):
        w = d.name
        if weeks.get(int(w[:2]), ("",))[0] == "TB2" and not term.tb2_material_ok():
            continue   # last year's TB2 lectures/labs until this year's are up (schedule.TB2_MATERIAL_FROM)
        if RULES.file_future(module, w + " "):
            continue   # a week we haven't reached yet (tools/release.py)
        new = False
        for p in d.rglob("*.pdf"):
            if "old" in p.parts:
                continue
            name = f"{w} {p.name if p.name != 'slides.pdf' else 'slides.pdf'}"
            dest = src / "Slides" / name
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(p.read_bytes())
            record(module, f"Slides/{name}", nlm_add(module, str(dest)))
            new = True
        mds = sorted(m for m in d.rglob("*.md") if "old" not in m.parts)
        if mds:
            dest = src / "Labs" / f"{w} lab.md"
            body = f"# Software Tools {w}: lab and reading material\n" + "".join(
                f"\n---\n## File: {m.relative_to(repo).as_posix()}\n\n{m.read_text(encoding='utf-8', errors='replace')}" for m in mds)
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(body, encoding="utf-8")
                record(module, f"Labs/{w} lab.md", nlm_add(module, str(dest)))
                new = True
            elif lab_sections(dest.read_text(encoding="utf-8", errors="replace")) != lab_sections(body):
                # the lecturers revise labs during term: keep the local copy current (the index rebuild re-reads it)
                dest.write_text(body, encoding="utf-8")
                record(module, f"Labs/{w} lab.md (updated)", nlm_add(module, str(dest)))
        if new and not baseline:
            queue_unit(module, f"W{w[:2]} {{auto}}", f"sources whose names start with '{w}'",
                       sorted((src / "Slides").glob(f"{w} *.pdf")) + sorted((src / "Labs").glob(f"{w} lab.md")))
    for p in (repo / "exams").glob("*.pdf"):
        dest = src / "Exams" / p.name
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(p.read_bytes())
            record(module, f"Exams/{p.name}", nlm_add(module, str(dest)))


# ---------------------------------------------------------------- COMS10016 + COMS10014 (need Bristol sign-in)
def refresh_uni_urls() -> dict:
    urls = {"Imperative and Functional Programming": [], "Mathematics A": []}
    base16 = "https://uob-coms10016.github.io/2026/"
    for js in ("imperative.js", "functional.js"):
        try:
            t = get(base16 + js).decode("utf-8", "replace")
        except Exception:
            continue
        urls["Imperative and Functional Programming"] += re.findall(
            r"https://www\.ole\.bris\.ac\.uk/bbcswebdav/courses/COMS10016_2026_TB-1/[^\"' )<>]+", t)
    try:
        t = html.unescape(get("https://cs-uob.github.io/COMS10014/materials.html").decode("utf-8", "replace"))
        urls["Mathematics A"] = [u.replace("/:b:/r/", "/") for u in re.findall(r"https://uob\.sharepoint\.com/:b:/r/[^\"'<> ?]+\.pdf", t)]
    except Exception:
        pass
    # Keep every URL seen before: a failed fetch (offline, site down) must not wipe the download list.
    f = VAULT / "tools" / "uni_urls.json"
    try:
        old = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        old = {}
    urls = {k: sorted(set(v) | set(old.get(k, []))) for k, v in urls.items()}
    f.write_text(json.dumps(urls, indent=1), encoding="utf-8")
    return urls


def module_changed(ctx, url: str, have: Path) -> bool:
    """Blackboard/SharePoint copy differs in size from ours (HEAD with the saved sign-in)."""
    try:
        r = ctx.request.fetch(url, method="HEAD", timeout=20000)
        n = r.headers.get("content-length")
        return r.ok and "html" not in r.headers.get("content-type", "") and bool(n) and int(n) != have.stat().st_size
    except Exception:
        return False


def sync_uni():
    """Blackboard (IFP) and SharePoint (Maths A) files, with the sign-in saved by 'Download Uni Files.bat'.
    The session handling is tools/uni_session.py (shared with the downloader): SharePoint's session cookie is renewed
    silently from Microsoft's 'stay signed in' cookie, and a module is only reported signed out when a file we
    already have from that service is refused too, naming the service and the reason."""
    urls = refresh_uni_urls()
    sys.path.insert(0, str(VAULT / "tools"))
    import uni_session as us
    from uni_session import subfolder  # same folder layout as the downloader
    if not us.PROFILE.exists():
        state["notes"].append("Imperative & Functional Programming and Maths A need a one-time Bristol sign-in: double-click 'Download Uni Files.bat'.")
        return
    from playwright.sync_api import sync_playwright
    probes = us.known_good(urls, us.dest_for)
    with sync_playwright() as p:
        ctx = us.open_context(p, headless=True)
        signed: dict[str, tuple[bool, str]] = {}
        for module, lst in urls.items():
            svc = us.MODULE_SERVICE.get(module) or next((us.service_of(u) for u in lst if us.service_of(u)), None)
            if svc and svc not in signed:
                signed[svc] = us.check(ctx, probes.get(svc, []), svc)
                say(f"  {svc}: {signed[svc][1]}" if signed[svc][0] else f"  {svc}: NOT signed in ({signed[svc][1]})")
            ok, why = signed.get(svc, (True, ""))
            if not ok:
                state["notes"].append(f"{module}: Bristol sign-in for {svc} has expired ({why}), so double-click "
                                      "'Download Uni Files.bat' to sign in again.")
                continue
            src = VAULT / "Modules" / module / "Sources"
            refused = []
            for u in lst:
                if us.skip_reason(module, u, lst):
                    continue   # a web page, a staff-only link, or a file we already have from another link
                name = unquote(u.rsplit("/", 1)[-1])
                dest = src / subfolder(module, u) / name
                if RULES.file_future(module, name):
                    continue   # the unit site hasn't released that week yet (tools/release.py)
                if dest.exists():
                    if dest.suffix == ".pdf" and module_changed(ctx, u, dest):
                        r = us.get(ctx, u)
                        if r["ok"]:
                            dest.write_bytes(r["body"])
                            record(module, f"{subfolder(module, u)}/{name} (updated)", False)
                    continue
                r = us.get(ctx, u)
                if not r["ok"]:
                    refused.append(f"{name}: " + ("not released to students yet (401 while signed in)" if r.get("status") in (401, 403) else r["reason"]))
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(r["body"])
                if "Dyslexic" in name:  # same content in a different layout: keep the file, don't duplicate it in NotebookLM
                    continue
                ok = nlm_add(module, str(dest)) if dest.suffix == ".pdf" else False
                record(module, f"{subfolder(module, u)}/{name}", ok)
                if dest.suffix == ".pdf" and not baseline and re.search(r"(COMS10016_\d+|^\d\d-)", name) and "_slides" not in name:
                    queue_unit(module, f"{dest.stem[:20]} {{auto}}", f"the source named '{dest.name}'", [dest])
            if refused:   # signed in, so these are unreleased (401) or moved files: listed, not a sign-in problem
                say(f"  {module}: {len(refused)} linked file(s) not available yet: " + "; ".join(refused[:12]))
        us.save(ctx)   # keep the renewed session for next time
        ctx.close()


# ---------------------------------------------------------------- units added with tools/new_module.py (registry)
def sync_registered(only: str | None = None):
    """Every unit in tools/config/modules.json: clone its GitHub repo or crawl its site, download new files into
    Sources/, queue notes for each new lecture PDF, and measure its Style guide once lecture code arrives."""
    sys.path.insert(0, str(VAULT / "tools"))
    import modules
    import new_module
    reg = modules.load()
    for name, m in reg.items():
        if only and name != only:
            continue
        src = VAULT / "Modules" / name / "Sources"
        fresh = not any(src.rglob("*.pdf"))   # first sync of a new unit: notes for everything, not just what's new
        new: list[Path] = []
        repo = modules.github_repo(m["site"])
        if repo:
            cache = CACHE / m["code"].lower()
            modules.clone_or_update(repo, cache)
            for f in cache.rglob("*"):
                if f.is_file() and ".git" not in f.parts and f.suffix.lower() in modules.FILE_EXT:
                    dest = src / f.relative_to(cache)
                    if not dest.exists() or dest.read_bytes() != f.read_bytes():
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(f.read_bytes())
                        new.append(dest)
            login = []
        else:
            found = modules.crawl(m["site"])
            for u in found["public"]:
                dest = src / modules.dest_for(m["site"], u)
                if dest.exists():
                    continue
                try:
                    data = get(u)
                except Exception as e:
                    say(f"  ! {u}: {e}")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                new.append(dest)
            login = [u for u in found["login"] if not (src / modules.dest_for(m["site"], u)).exists()]
        if login:
            if not PROFILE.exists():
                state["notes"].append(f"{name}: some files need a one-time Bristol sign-in: double-click 'Download Uni Files.bat'.")
            else:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=True)
                    refused = 0
                    for u in login:
                        r = ctx.request.get(u, timeout=60000)
                        if not r.ok or "html" in r.headers.get("content-type", ""):
                            refused += 1   # not released yet, or the sign-in expired
                            continue
                        dest = src / modules.dest_for(m["site"], u)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(r.body())
                        new.append(dest)
                    ctx.close()
                if refused == len(login):
                    state["notes"].append(f"{name}: Blackboard/SharePoint refused every file, so the sign-in may have "
                                          "expired: double-click 'Download Uni Files.bat'.")
        for dest in new:
            rel = dest.relative_to(src).as_posix()
            record(name, rel, nlm_add(name, str(dest)) if dest.suffix == ".pdf" else False)
            if dest.suffix == ".pdf" and (fresh or not baseline) and "Dyslexic" not in dest.name and                     not re.search(r"solution|answers|_s\.pdf$|_slides", dest.name, re.I):
                queue_unit(name, f"{dest.stem[:20]} {{auto}}", f"the source named '{dest.name}'", [dest])
        guide = VAULT / "Modules" / name / "Style guide.md"
        if any(d.suffix.lower() in modules.CODE_EXT for d in new) and                 (not guide.exists() or "status: pending" in guide.read_text(encoding="utf-8")):
            if new_module.restyle(name):
                say(f"  {name}: Style guide measured from the lecture code")


# ---------------------------------------------------------------- notes for new material
# Lecture PDFs per module (main notes file, not the slide copy). Files that arrive any other way than through this
# sync (e.g. 'Download Uni Files.bat') never got notes queued: Maths A 11-19 had PDFs but no lecture notes until
# 2026-12-05 (student: "it still goes from 11 to 20"). queue_missing_notes catches every such lecture up.
LECTURE_PDFS = {"Mathematics A": r"^\d\d-[^_]*\.pdf$", "Imperative and Functional Programming": r"^COMS10016_\d+\.pdf$"}


def queue_missing_notes() -> int:
    n = 0
    for module, pat in LECTURE_PDFS.items():
        mdir = VAULT / "Modules" / module
        named = " ".join(f.read_text(encoding="utf-8", errors="replace")[:2000] for f in (mdir / "Lectures").glob("*.md"))
        for pdf in sorted((mdir / "Sources").rglob("*.pdf")):
            if not re.match(pat, pdf.name) or "slides" in pdf.name or pdf.name in named or RULES.file_future(module, pdf.name):
                continue
            num = pdf.name.split("-")[0] + "-" if module == "Mathematics A" else None
            files = [pdf] + ([s for s in pdf.parent.glob(f"{num}*slides*.pdf")] if num else [])
            scope = f"the source{'s' if len(files) > 1 else ''} named " + " and ".join(f"'{f.name}'" for f in files)
            queue_unit(module, f"{pdf.stem[:20]} {{auto}}", scope, files)
            say(f"  {module}: {pdf.name} has no lecture notes yet: queued")
            n += 1
    return n


def run_pending_units():
    still = []
    for u in state["pending_units"]:
        files = ["--files", *u["files"]] if u.get("files") else []
        r = subprocess.run([sys.executable, str(VAULT / "tools" / "gen_notes.py"), u["module"], u["title"], u["scope"], *files],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=VAULT)
        line = (r.stdout.strip().splitlines() or ["?"])[-1]
        say("  notes: " + line)
        if r.returncode != 0:
            still.append(u)
            if "rate limited" in line or "usage" in line.lower():
                state["notes"].append("The usage limit is used up; notes for new material will be made on the next sync.")
                still += state["pending_units"][state["pending_units"].index(u) + 1:]
                break
        else:
            m = re.search(r"OK .*? / (.+?):", line)
            for a in state["added"]:
                if a["module"] == u["module"] and not a["unit"]:
                    a["unit"] = m.group(1) if m else ""
    state["pending_units"] = still


def retry_failed_uploads():
    """Files that downloaded fine but didn't reach NotebookLM (signed out, rate-limited…) get another go."""
    state["added"] = [a for a in state["added"] if "Dyslexic" not in a["file"]]
    failed = [a for a in state["added"] if not a.get("notebooklm")]
    if not failed or not NLM_ON:
        return
    say(f"Retrying {len(failed)} NotebookLM upload(s) that failed before…")
    sent = 0
    for a in failed:
        f = VAULT / "Modules" / a["module"] / "Sources" / a["file"]
        if f.suffix not in (".pdf", ".md", ".txt") or not f.exists():
            a["notebooklm"] = f.suffix in (".c", ".hs")  # code files are bundled into a .md source instead
            continue
        if nlm_add(a["module"], str(f)):
            a["notebooklm"] = True
            sent += 1
        else:
            # NotebookLM is optional (audio overviews only), so this goes in the sync log, not on the Today page
            say("  NotebookLM refused the upload (signed out or rate-limited); run 'notebooklm login' only if you want audio overviews.")
            break
    if sent:   # only what actually reached NotebookLM
        with LOG_MD.open("a", encoding="utf-8") as fh:
            fh.write(f"| {dt.datetime.now():%Y-%m-%d %H:%M} | (retry) | {sent} earlier uploads re-sent to NotebookLM | ✅ | |\n")


def bundle_code():
    """NotebookLM can't take .c/.hs files: bundle each code folder into one markdown source."""
    for module in ("Imperative and Functional Programming",):
        src = VAULT / "Modules" / module / "Sources"
        for folder in {f.parent for f in src.rglob("*") if f.suffix in (".c", ".hs")}:
            files = sorted(f for f in folder.iterdir() if f.suffix in (".c", ".hs"))
            out = folder.parent / f"{folder.parent.name} code examples.md"
            body = f"# {module}: lecture code examples ({folder.parent.name})\n" + "".join(
                f"\n## {f.name}\n\n```{'c' if f.suffix == '.c' else 'haskell'}\n{f.read_text(encoding='utf-8', errors='replace')}\n```\n" for f in files)
            if not out.exists() or out.read_text(encoding="utf-8") != body:
                out.write_text(body, encoding="utf-8")
                record(module, out.relative_to(src).as_posix(), nlm_add(module, str(out)))


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    say(f"Sync started {dt.datetime.now():%Y-%m-%d %H:%M}" + (" (first run: recording what's already here)" if baseline else ""))
    retry_failed_uploads()
    moved = release.apply(VAULT, RULES)   # a week that's just arrived: its held notes and files come back first
    if moved["released"]:
        say(f"  This week's material is in: {len(moved['released'])} held file(s)/note(s) back")
        for r in moved["released"]:
            if "/Lectures/" in r and r.endswith(".md"):
                record(r.split("/")[1], "Released: " + Path(r).stem, False)
    jobs = [("Computer Architecture", sync_ca), ("Software Tools", sync_st), ("Blackboard/SharePoint modules", sync_uni),
            ("units added with new_module.py", lambda: sync_registered(only))]
    for name, fn in jobs[-1:] if only else jobs:   # --only "<unit>": just that registered unit (new_module.py --sync)
        say(f"Checking {name}…")
        try:
            fn()
        except Exception as e:
            state["notes"].append(f"{name}: sync error: {e}")
            say(f"  ! {e}")
    bundle_code()
    later = release.apply(VAULT, RULES)["held"]   # anything from a later week (e.g. a note written early) waits for it
    if later:
        say(f"  Held until their week: {len(later)}")
    say("Updating the local page index…")
    sys.path.insert(0, str(VAULT / "tools"))
    import course_index
    s = course_index.build(quiet=True)
    say(f"  {s['indexed']} new/changed file(s), {s['pages']} pages")
    for u in s["unreadable"]:
        state["notes"].append("Couldn't read " + u)
    if s["indexed"]:   # meaning-based search vectors for the new pages (keyword search works without them)
        subprocess.run(["uv", "run", "-q", str(VAULT / "tools" / "embed.py"), "build"], capture_output=True, cwd=VAULT)
    queue_missing_notes()
    if state["pending_units"] and "--ai" not in sys.argv:   # notes are written by Claude: only when asked (hub button)
        say(f"{len(state['pending_units'])} new teaching unit(s) need notes: press 'Write notes + re-verify (uses AI)' to make them.")
    elif state["pending_units"]:
        say(f"Writing notes for {len(state['pending_units'])} new teaching unit(s)…")
        run_pending_units()
        say("Writing the new topics up as full in-depth notes…")
        subprocess.run([sys.executable, str(VAULT / "tools" / "deepen_notes.py")], capture_output=True, cwd=VAULT)
    # keep lectures in release order (week / date from the unit sites) so the hub's Previous / Next follow it
    subprocess.run([sys.executable, str(VAULT / "tools" / "lecture_order.py")], capture_output=True, cwd=VAULT)
    if "--ai" in sys.argv:   # re-verifying calls Claude: only when asked
        say("Re-checking answers that couldn't be verified earlier…")
        r = subprocess.run([sys.executable, str(VAULT / "tools" / "ask_course.py"), "--verify-pending"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", cwd=VAULT)
        for line in r.stdout.strip().splitlines():
            say("  " + line)
    say("Checking that every line of every note and slide page maps to a Flow idea…")   # §8c coverage audit
    r = subprocess.run([sys.executable, str(VAULT / "tools" / "flow" / "ideas.py"), "--audit", "--all"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", cwd=VAULT, timeout=900)
    for line in r.stdout.strip().splitlines()[:12]:
        say("  " + line)
    # §Phase 4: each new lecture of a current unit made practice-ready (packs, verified bank questions, templates,
    # worksheets, lecturer papers kept for mocks, next lecture's Prime) within the daily AI cap; the rest waits
    if "--ai" in sys.argv or (VAULT / ".hub" / "pipeline-auto").exists():
        say("Getting new lectures practice-ready…")
        r = subprocess.run(["uv", "run", "-q", str(VAULT / "tools" / "flow" / "pipeline.py")], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", cwd=VAULT, timeout=6 * 3600)
        for line in [x for x in r.stdout.strip().splitlines() if not x.startswith("    ")][-20:]:
            say("  " + line)
    state["baseline_done"] = True
    state["last_run"] = f"{dt.datetime.now():%Y-%m-%d %H:%M}"
    state["added"] = state["added"][-300:]
    STATE_F.write_text(json.dumps(state, indent=1), encoding="utf-8")
    for n in state["notes"]:
        say("NOTE: " + n)
    signin = [n.split(":")[0] for n in state["notes"] if "sign-in" in n]
    if signin and state.get("signin_notified") != f"{dt.date.today()}":
        state["signin_notified"] = f"{dt.date.today()}"   # once a day, so it isn't every 2 hours
        STATE_F.write_text(json.dumps(state, indent=1), encoding="utf-8")
        windows_notify("Sign in to Bristol", f"Your sign-in expired, so {' and '.join(signin)} can't get new lectures. "
                       "Click to open the Study Hub, then press Sign in again.")
    # labs released this week: the Study Hub sets them up in Code (one at a time) if it's running
    try:
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:8765/api/labs/prepare", data=b'{"all": true}',
                                     headers={"Content-Type": "application/json"})
        got = json.loads(urllib.request.urlopen(req, timeout=20).read())
        if got.get("queued"):
            say(f"Setting up {len(got['queued'])} new lab(s) in the hub's Code section.")
    except Exception:
        pass
    say("Sync finished.")


def windows_notify(title: str, body: str, url: str = "http://127.0.0.1:8765/#/home"):
    """A Windows notification (works even when the hub isn't open); clicking it opens the hub."""
    if sys.platform != "win32":
        return
    esc = lambda x: x.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;").replace("'", "''")  # noqa: E731
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
          "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
          f"$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml('<toast activationType=\"protocol\" launch=\"{esc(url)}\">"
          f"<visual><binding template=\"ToastGeneric\"><text>{esc(title)}</text><text>{esc(body)}</text></binding></visual></toast>');"
          "$t = New-Object Windows.UI.Notifications.ToastNotification $x;"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
          r"'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe').Show($t)")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=30, capture_output=True)
    except Exception:
        pass


def locked_main():
    """One sync at a time (the schedule, the hub's button and logon can overlap); a lock older than 3 hours is stale."""
    import os
    import time
    lock = VAULT / ".hub" / "sync.lock"
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime < 3 * 3600:
            say(f"Another sync is already running (since {dt.datetime.fromtimestamp(lock.stat().st_mtime):%H:%M}); not starting a second.")
            return
        lock.write_text(str(os.getpid()), encoding="utf-8")
        main()
    finally:
        if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            lock.unlink()


if __name__ == "__main__":
    locked_main()
