"""Careers practice: video-interview answers (HireVue-style, spoken and timed) and online-assessment tests
(numerical, verbal, logical, situational judgement), for spring weeks, internships and graduate schemes.

Interview attempts are saved in Careers/Interview practice/ (question, transcript, recording, delivery numbers,
feedback); tests in Careers/Tests/<name>.json (questions + answers, written by a Claude job and never sent to the page
before marking) with a readable Careers/Tests/<name>.md (score, every question with its explanation). Everything also
goes in the journal, so the portfolio shows the preparation.

    python tools/careers.py metrics "<transcript>" --seconds 95      # delivery numbers for an answer
    python tools/careers.py check "Careers/Tests/<name>.json"         # validate a test file a job wrote
"""
from __future__ import annotations
import os

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[1])
ROOT = Path("Careers")
TEST_KINDS = {"numerical": "Numerical reasoning", "verbal": "Verbal reasoning", "logical": "Logical reasoning",
              "sjt": "Situational judgement"}

# Questions asked in first-round video interviews for spring weeks, internships and graduate schemes (general forms,
# not any one firm's). Each says what the interviewer is assessing, which the feedback holds the answer to.
QUESTIONS = [
    ("motivation", "Tell me about yourself.", "a concise, relevant story: studies, what drives you, why this role, in about a minute"),
    ("motivation", "Why do you want to work in technology?", "genuine, specific motivation backed by things you've done"),
    ("motivation", "Why this firm?", "research: what the firm does, its culture or projects, and why that fits you"),
    ("motivation", "Why this programme (spring week / internship)?", "what you want to learn and how it fits your plan"),
    ("motivation", "Where do you see yourself in five years?", "ambition that fits the role; realistic and specific"),
    ("motivation", "What do you know about our business and how it makes money?", "commercial understanding"),
    ("teamwork", "Tell me about a time you worked in a team to achieve something.", "your own contribution, collaboration, the outcome"),
    ("teamwork", "Describe a time you disagreed with a teammate. What did you do?", "handling conflict respectfully, listening, resolution"),
    ("teamwork", "Tell me about a time you helped someone who was struggling.", "empathy and initiative, a concrete result"),
    ("leadership", "Give an example of when you took the lead.", "initiative, organising others, decisions, the outcome"),
    ("leadership", "Tell me about a time you persuaded someone to change their mind.", "influence: evidence, listening, outcome"),
    ("resilience", "Tell me about a time you failed. What did you learn?", "honest ownership, reflection, what you changed after"),
    ("resilience", "Describe a time you faced a setback and how you handled it.", "resilience, problem solving, perseverance"),
    ("resilience", "Tell me about a time you were under pressure with a tight deadline.", "prioritising, staying calm, delivering"),
    ("problem solving", "Describe a difficult problem you solved. How did you approach it?", "structured thinking, analysis, the result"),
    ("problem solving", "Tell me about a time you had to learn something new quickly.", "learning strategy, speed, applying it"),
    ("problem solving", "Tell me about a time you used data or evidence to make a decision.", "analytical judgement, the impact"),
    ("initiative", "Tell me about something you built or started on your own.", "initiative, ownership, technical depth, the impact"),
    ("initiative", "Describe a time you improved how something was done.", "spotting a problem, acting on it, measurable improvement"),
    ("communication", "Explain a technical concept to someone without a technical background.", "clarity, analogies, checking understanding"),
    ("communication", "Tell me about a time you had to explain something complicated.", "adapting to the audience"),
    ("ethics", "Tell me about a time you had to make a difficult decision.", "weighing options, values, owning the result"),
    ("ethics", "What would you do if you noticed a colleague cutting corners?", "integrity, judgement, professional handling"),
    ("strengths", "What is your greatest strength? Give an example.", "self-awareness with evidence"),
    ("strengths", "What is a weakness of yours and what are you doing about it?", "honesty and a real plan to improve"),
    ("technical", "Talk me through a project you're proud of. What would you do differently?", "technical depth, decisions, reflection"),
    ("technical", "How would you explain how the internet works to a friend?", "structured technical explanation"),
    ("technical", "What is a technology trend you find interesting and why does it matter to businesses?", "curiosity and commercial awareness"),
    ("commercial", "Tell me about a recent news story that interested you and why.", "following the news, analysis, opinion"),
    ("commercial", "If you were our CEO, what would you focus on next year?", "strategic thinking, informed by research"),
]
FILLERS = ["um", "uh", "erm", "er", "hmm", "like", "you know", "basically", "sort of", "kind of", "i mean", "actually", "literally"]


def metrics(text: str, seconds: float, limit: float = 0) -> dict:
    """Delivery numbers for a spoken answer: length, pace and filler words."""
    words = re.findall(r"[A-Za-z0-9']+", text)
    low = " " + " ".join(w.lower() for w in words) + " "
    fillers = {f: len(re.findall(rf"(?<= ){re.escape(f)}(?= )", low)) for f in FILLERS}
    fillers = {k: v for k, v in fillers.items() if v}
    wpm = round(len(words) / (seconds / 60)) if seconds else 0
    pace = "too slow" if wpm and wpm < 110 else "fast" if wpm > 175 else "good" if wpm else ""
    return {"words": len(words), "seconds": round(seconds, 1), "wpm": wpm, "pace": pace, "fillers": fillers,
            "filler_count": sum(fillers.values()), "filler_rate": round(100 * sum(fillers.values()) / max(len(words), 1), 1),
            "used_time": round(100 * seconds / limit) if limit else None}


def slug(s: str, n: int = 60) -> str:
    return re.sub(r"[^\w\s-]", "", s).strip()[:n].strip() or "untitled"


def interview_note(vault: Path, question: str) -> Path:
    n = vault / ROOT / "Interview practice" / f"{dt.datetime.now():%Y-%m-%d %H%M} {slug(question, 70)}.md"
    n.parent.mkdir(parents=True, exist_ok=True)
    if not n.exists():
        n.write_text(f"---\ntags: [careers, interview-practice]\ndate: {dt.date.today()}\n---\n# {question}\n\n", encoding="utf-8")
    return n


# ---------------------------------------------------------------- online tests
def check(test: dict) -> list[str]:
    """What's wrong with a test file (empty list = fine)."""
    bad = []
    if test.get("kind") not in TEST_KINDS:
        bad.append(f"kind must be one of {', '.join(TEST_KINDS)}")
    qs = test.get("questions") or []
    if not qs:
        bad.append("no questions")
    for i, q in enumerate(qs, 1):
        if not q.get("question") or len(q.get("options") or []) < 2:
            bad.append(f"question {i}: needs question text and at least 2 options")
        elif q.get("answer") not in q["options"]:
            bad.append(f"question {i}: answer must be exactly one of its options")
        if not q.get("explanation"):
            bad.append(f"question {i}: needs an explanation")
    if not 1 <= int(test.get("minutes") or 0) <= 90:
        bad.append("minutes must be 1-90")
    return bad


def tests(vault: Path) -> list[dict]:
    out = []
    for f in sorted((vault / ROOT / "Tests").glob("*.json"), reverse=True):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        att = t.get("attempts", [])
        out.append({"path": f.relative_to(vault).as_posix(), "title": t.get("title", f.stem), "kind": t.get("kind"),
                    "minutes": t.get("minutes"), "n": len(t.get("questions", [])),
                    "best": max((a["score"] for a in att), default=None), "attempts": len(att), "created": t.get("created", "")})
    return out


def public(test: dict) -> dict:
    """The test as the page gets it: no answers or explanations until it's submitted."""
    return {k: test[k] for k in ("title", "kind", "minutes", "instructions") if k in test} | {
        "questions": [{k: q[k] for k in ("question", "options", "data") if k in q} for q in test["questions"]]}


def mark(vault: Path, rel: str, answers: list, seconds: float) -> dict:
    f = vault / rel
    t = json.loads(f.read_text(encoding="utf-8"))
    review = []
    for i, q in enumerate(t["questions"]):
        given = answers[i] if i < len(answers) else None
        review.append({"question": q["question"], "given": given, "answer": q["answer"], "right": given == q["answer"],
                       "explanation": q.get("explanation", ""), "data": q.get("data", "")})
    score = round(100 * sum(r["right"] for r in review) / len(review))
    att = {"date": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "score": score, "seconds": round(seconds),
           "answered": sum(a is not None for a in answers)}
    t.setdefault("attempts", []).append(att)
    f.write_text(json.dumps(t, indent=1, ensure_ascii=False), encoding="utf-8")
    md = f.with_suffix(".md")
    lines = ["---", "tags: [careers, online-test]", f"kind: {t['kind']}", "---", f"# {t.get('title', f.stem)}", "",
             f"_{TEST_KINDS.get(t['kind'], t['kind'])} · {len(review)} questions · {t.get('minutes')} min._", "", "## Attempts", ""]
    lines += [f"- {a['date']}: **{a['score']}%** ({a['answered']}/{len(review)} answered, {a['seconds'] // 60}:{a['seconds'] % 60:02d})" for a in t["attempts"]]
    lines += ["", "## Questions (latest attempt)", ""]
    for i, r in enumerate(review, 1):
        lines += [f"### {i}. {'✓' if r['right'] else '✗'} {r['question']}"] + ([f"\n{r['data']}\n"] if r["data"] else []) + [
            f"- Your answer: {r['given'] if r['given'] is not None else '(none)'}", f"- Answer: **{r['answer']}**", f"- Why: {r['explanation']}", ""]
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"score": score, "review": review, "attempt": att, "note": md.relative_to(vault).as_posix()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("metrics")
    m.add_argument("text")
    m.add_argument("--seconds", type=float, required=True)
    c = sub.add_parser("check")
    c.add_argument("path")
    a = ap.parse_args()
    if a.cmd == "metrics":
        print(json.dumps(metrics(a.text, a.seconds), indent=1))
    else:
        problems = check(json.loads((VAULT / a.path).read_text(encoding="utf-8")))
        print("\n".join(problems) or "OK")
        sys.exit(1 if problems else 0)
