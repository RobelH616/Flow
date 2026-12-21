"""A CV tailored to one role, built ONLY from the evidence bank (Phase 8). Nothing is invented or inflated.

Evidence = things the student did, as the vault already records them:
  skills evidence (Progress/skills.json), the journal (papers marked, lectures studied, books read, roadmap ticks,
  project milestones, careers practice; never tutor chats, which are Claude's), projects and their ticked milestones
  (Projects/*/README.md), problems solved on coding sites (Progress/coding.json, from public profiles and Accepted),
  and the units they take (tools/config/modules.json).
Personal details, education and work history come only from Careers/CV profile.md, which the student writes (made
blank here if missing; never filled in by Claude).

Claude (one call, no tools) picks and phrases bullets for the role, citing evidence ids. Then a deterministic gate:
a bullet with no valid citation, a number that isn't in its cited evidence, or a strong claim word (led, expert,
award, ...) its evidence doesn't contain is dropped and listed at the end, never softened into the CV. Skills listed
must be named in their evidence. Output: Careers/CV/<date> <role>.md with an "Evidence behind each line" appendix
(delete it before sending).

    python tools/cv.py evidence                 # what the CV may draw on
    python tools/cv.py make "<role / job advert text>" [--title "Role at Firm"]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
TOOLS = Path(__file__).resolve().parent
VAULT = Path(os.environ.get("STUDY_VAULT") or TOOLS.parent)
OUT = Path("Careers/CV")
PROFILE = Path("Careers/CV profile.md")
JOURNAL_KINDS = {"paper", "study", "book", "reading", "roadmap", "project", "careers", "skills", "teachback", "github",
                 "problem", "solved", "milestone"}
PLAN_EDIT = r"(Added|Add|Remove|Removed|Move|Moved|Rename|Renamed|Started|Untick|Unticked)\b"   # plans, not things done
STRONG = ["led", "lead", "managed", "manager", "expert", "advanced", "senior", "award", "won", "winner", "published",
          "professional", "industry", "commercial", "mentored", "founded", "first-class", "first class", "top"]
PROFILE_TEMPLATE = """---
tags: [careers, cv]
---
# CV profile

_Written by you. The CV generator copies these exactly and never fills them in or adds to them._

## Name

## Contact
<!-- email, phone, city, LinkedIn, GitHub: whatever you want on the CV -->

## Education
<!-- e.g. University of Bristol, BSc Computer Science, 2026-2029 (expected grade only if you have one officially) -->

## Experience
<!-- jobs, volunteering, societies: one line each, in your words -->

## Other
<!-- languages, interests, anything else true you want considered -->
"""


def _id(*parts) -> str:
    return "e" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:7]


def evidence(vault: Path = VAULT) -> list[dict]:
    """Every piece of evidence: {id, kind, date, text, link, skills}."""
    out: list[dict] = []
    try:
        for e in json.loads((vault / "Progress" / "skills.json").read_text(encoding="utf-8")).get("evidence", []):
            out.append({"id": _id("skill", e.get("skill"), e.get("what"), e.get("date")), "kind": "skill",
                        "date": str(e.get("date", ""))[:10], "text": f"{e.get('skill', '')}: {e.get('what', '')}",
                        "link": e.get("source", ""), "skills": [e.get("skill", "")]})
    except (OSError, ValueError):
        pass
    f = vault / "Progress" / "journal.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("kind") in JOURNAL_KINDS and not re.match(PLAN_EDIT, r.get("text", "")):
                out.append({"id": _id("j", r.get("at"), r.get("text")), "kind": r["kind"], "date": str(r.get("at", ""))[:10],
                            "text": r.get("text", ""), "link": r.get("link", ""), "skills": r.get("skills", [])})
    for rd in sorted((vault / "Projects").glob("*/README.md")):
        t = rd.read_text(encoding="utf-8", errors="replace")
        title = (re.search(r"^# (.+)$", t, re.M) or [None, rd.parent.name])[1]
        done = re.findall(r"^\s*- \[[xX]\] (.+)$", t, re.M)
        lang = (re.search(r"^language:\s*(\S+)", t, re.M) or [None, ""])[1]
        if done:
            out.append({"id": _id("p", rd.parent.name), "kind": "project", "date": "", "link": f"Projects/{rd.parent.name}/README.md",
                        "text": f"Project '{title}' ({lang or 'code'}): {len(done)} milestone{'s' if len(done) != 1 else ''} done: "
                                + "; ".join(done[:6]), "skills": [lang] if lang else []})
    try:
        d = json.loads((vault / "Progress" / "coding.json").read_text(encoding="utf-8"))
        for site, solved in (d.get("solved") or {}).items():
            if solved:
                out.append({"id": _id("c", site), "kind": "coding", "date": "", "link": "Progress/Coding practice.md",
                            "text": f"{len(solved)} problems solved on {site}", "skills": ["problem solving"]})
    except (OSError, ValueError):
        pass
    for ov in sorted((vault / "Modules").glob("*/_Overview.md")):   # the units they take (code from the overview)
        code = (re.search(r"^code:\s*(\S+)", ov.read_text(encoding="utf-8", errors="replace")[:2000], re.M) or [None, ""])[1]
        name = ov.parent.name
        out.append({"id": _id("m", name), "kind": "unit", "date": "", "link": f"Modules/{name}/_Overview.md",
                    "text": f"University unit taken: {name}" + (f" ({code})" if code else ""), "skills": []})
    return out


def profile(vault: Path = VAULT) -> str:
    f = vault / PROFILE
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(PROFILE_TEMPLATE, encoding="utf-8")
    return f.read_text(encoding="utf-8")


def profile_sections(text: str) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", text, re.S | re.M):
        body = re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S).strip()
        if body:
            out[m.group(1).strip()] = body
    return out


# ---------------------------------------------------------------- the gate (no invention, no inflation)
def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", s))


def check_bullet(b: dict, ev: dict[str, dict], prof: str) -> list[str]:
    cites = [ev[i] for i in b.get("evidence", []) if i in ev]
    if not cites:
        return ["cites no evidence"]
    base = " ".join(c["text"] for c in cites) + " " + prof
    probs = []
    extra = _numbers(b["text"]) - _numbers(base)
    if extra:
        probs.append(f"numbers not in its evidence: {', '.join(sorted(extra))}")
    low, blow = b["text"].lower(), base.lower()
    for w in STRONG:
        if re.search(rf"\b{re.escape(w)}\b", low) and not re.search(rf"\b{re.escape(w)}\b", blow):
            probs.append(f"claims '{w}', which its evidence doesn't say")
    return probs


def gate(draft: dict, ev_list: list[dict], prof: str) -> dict:
    ev = {e["id"]: e for e in ev_list}
    sections, dropped = [], []
    for s in draft.get("sections", []):
        keep = []
        for b in s.get("bullets", []):
            why = check_bullet(b, ev, prof)
            (dropped.append({**b, "why": why}) if why else keep.append(b))
        if keep:
            sections.append({"title": s["title"], "bullets": keep})
    skills = []
    for k in draft.get("skills", []):
        cites = [ev[i] for i in k.get("evidence", []) if i in ev]
        named = any(k["name"].lower() in (c["text"] + " " + " ".join(c.get("skills", []))).lower() for c in cites)
        (skills.append(k) if named else dropped.append({"text": f"Skill: {k['name']}", "evidence": k.get("evidence", []),
                                                         "why": ["not named in its evidence"]}))
    summary = draft.get("summary", {})
    if summary and check_bullet(summary, ev, prof):
        dropped.append({**summary, "why": check_bullet(summary, ev, prof)})
        summary = {}
    return {"summary": summary, "sections": sections, "skills": skills, "dropped": dropped}


# ---------------------------------------------------------------- Claude picks and phrases (one call)
SYSTEM = """You tailor a student's CV to one role using ONLY the evidence list you are given. Rules:
- Every bullet cites the evidence ids it rests on. No evidence, no bullet.
- Never invent or inflate: no numbers, employers, titles, grades, awards or results that aren't in the cited evidence; don't upgrade practice into experience (a practice paper is practice, a personal project is a personal project), no "led", "expert", "advanced", "professional" unless the evidence says it.
- Choose and order what is most relevant to the role; leave out the rest. Plain, specific, active wording (UK English). Concise: 3-5 bullets per section.
- Sections to use where there is evidence: "Projects", "Technical practice", "Learning beyond the degree", "Relevant study". Experience and education come from the student's profile text, which is copied as written: don't rewrite it into bullets.
- The summary is 1-2 sentences, also citing evidence.
Return JSON only."""
SCHEMA = {"type": "object", "required": ["sections"], "properties": {
    "summary": {"type": "object", "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}},
    "sections": {"type": "array", "items": {"type": "object", "required": ["title", "bullets"], "properties": {
        "title": {"type": "string"}, "bullets": {"type": "array", "items": {"type": "object", "required": ["text", "evidence"], "properties": {
            "text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}}}}},
    "skills": {"type": "array", "items": {"type": "object", "required": ["name", "evidence"], "properties": {
        "name": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}}}}


def draft(role: str, ev: list[dict], prof: str, caller=None) -> dict:
    if caller is None:
        sys.path.insert(0, str(TOOLS))
        from learner import generate
        caller = lambda system, prompt, schema: generate.call(system, prompt, schema, model="opus")  # noqa: E731
    lines = "\n".join(f"{e['id']} [{e['kind']}{' ' + e['date'] if e['date'] else ''}] {e['text']}" for e in ev)
    return caller(SYSTEM, f"The role:\n{role.strip()[:6000]}\n\nThe student's own profile (copied as written):\n{prof}\n\n"
                          f"Evidence (id [kind date] what they did):\n{lines}", SCHEMA)


def render(title: str, role: str, g: dict, prof_sec: dict[str, str], ev: list[dict], today: dt.date) -> str:
    evd = {e["id"]: e for e in ev}
    name = prof_sec.get("Name", "").splitlines()[0] if prof_sec.get("Name") else "(your name: add it in Careers/CV profile.md)"
    out = ["---", "tags: [careers, cv]", f"role: \"{title}\"", f"made: {today}", "---", f"# {name}", ""]
    if prof_sec.get("Contact"):
        out += [prof_sec["Contact"], ""]
    if g["summary"].get("text"):
        out += [g["summary"]["text"], ""]
    if prof_sec.get("Education"):
        out += ["## Education", "", prof_sec["Education"], ""]
    for s in g["sections"]:
        out += [f"## {s['title']}", ""] + [f"- {b['text']}" for b in s["bullets"]] + [""]
    if g["skills"]:
        out += ["## Skills", "", ", ".join(k["name"] for k in g["skills"]), ""]
    if prof_sec.get("Experience"):
        out += ["## Experience", "", prof_sec["Experience"], ""]
    if prof_sec.get("Other"):
        out += ["## Other", "", prof_sec["Other"], ""]
    out += ["---", "", "## Evidence behind each line", "",
            "_For you to check; delete this part before sending. Every line above rests on these records._", ""]
    for s in g["sections"]:
        for b in s["bullets"]:
            srcs = "; ".join(f"{evd[i]['text'][:90]}" + (f" ([[{evd[i]['link'].removesuffix('.md')}]])" if evd[i]["link"] else "")
                             for i in b["evidence"] if i in evd)
            out.append(f"- **{b['text'][:60]}…** ← {srcs}")
    if g["dropped"]:
        out += ["", "## Left out (couldn't be backed by your records)", ""]
        out += [f"- {d['text']} ({'; '.join(d['why'])})" for d in g["dropped"]]
    out += ["", f"_Tailored to: {role.strip()[:200]}{'…' if len(role.strip()) > 200 else ''}_", ""]
    return "\n".join(out)


def make(vault: Path, role: str, title: str = "", caller=None, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    if not role.strip():
        raise ValueError("Paste the job advert or describe the role first.")
    ev = evidence(vault)
    if not ev:
        raise ValueError("There's no evidence in the vault yet to build a CV from.")
    prof = profile(vault)
    psec = profile_sections(prof)
    g = gate(draft(role, ev, "\n".join(f"{k}: {v}" for k, v in psec.items()), caller), ev, "\n".join(psec.values()))
    title = (title or role.strip().splitlines()[0])[:70]
    f = vault / OUT / f"{today} {re.sub(r'[^A-Za-z0-9 &-]+', '', title).strip()[:60] or 'CV'}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(render(title, role, g, psec, ev, today), encoding="utf-8")
    try:
        import journal
        journal.log(vault, "careers", f"Made a CV tailored to {title}", link=f.relative_to(vault).as_posix())
    except Exception:
        pass
    return {"path": f.relative_to(vault).as_posix(), "bullets": sum(len(s["bullets"]) for s in g["sections"]),
            "dropped": len(g["dropped"]), "profile_filled": bool(psec.get("Name"))}


def listing(vault: Path) -> list[dict]:
    d = vault / OUT
    return [{"path": f.relative_to(vault).as_posix(), "name": f.stem} for f in sorted(d.glob("*.md"), reverse=True)] if d.exists() else []


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("evidence")
    mk = sub.add_parser("make")
    mk.add_argument("role")
    mk.add_argument("--title", default="")
    a = ap.parse_args()
    if a.cmd == "evidence":
        for e in evidence(VAULT):
            print(e["id"], e["kind"], e["date"], e["text"][:110])
    else:
        print(json.dumps(make(VAULT, a.role, a.title), indent=1))


if __name__ == "__main__":
    main()
