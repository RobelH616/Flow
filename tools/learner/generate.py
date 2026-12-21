"""Fill the question bank. Every candidate goes through the same pipeline and only survivors are kept:

    1. DRAFT    Claude (Opus, no tools) writes questions for a few topics from the lecturers' pages, each with a
                word-for-word source quote, distractors that name the misconception they catch, and, where the
                answer can be computed, the tools/verify_math.py call that computes it.
    2. COMPUTE  that call is run here and its output kept.
    3. SOLVE    a second, separate Claude call sits the questions blind: it sees the question, the options and the
                lecture pages, never the answer or explanation. An unsure solve counts as a disagreement.
    4. GATE     learner/bank.py admits a question only if the quote is on the cited page and the independent solve
                or the computation confirms the answer, with nothing disagreeing. The rest go to rejected.json.

    python tools/learner/generate.py --module "Mathematics A" [--topics "Sets;Relations"] [--per-topic 3] [--max-topics 8]
    python tools/learner/generate.py --status            how many verified questions each module and topic has

Bringing in questions that already exist (they go through the same blind solve and gate; nothing is trusted on sight):
    python tools/learner/generate.py --module "Software Tools" --import-paper "Modules/Software Tools/Sources/Exams/tb1-example-answers.pdf"
        the lecturers' own multiple-choice questions, transcribed from an indexed PDF that shows the answers
    python tools/learner/generate.py --module "Mathematics A" --import-file my_questions.json
        your own: a JSON list of {"stem", "options": {"A".."D"}, "answer", "explain", "concepts": [...], "difficulty",
        "source": {"file" or "path", "page", "quote"}}  (the idea of importing a question file is from DeepTutor)

Uses the Claude subscription like every hub job (never an API key). Run it when you aren't studying: a batch of
4 topics is two Opus calls.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VAULT = Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(VAULT / "tools"))
import course_index  # noqa: E402
from learner import bank, model, patterns  # noqa: E402

CLAUDE = shutil.which("claude") or "claude"
MODEL = os.environ.get("STUDY_BANK_MODEL", "opus")
COMPUTABLE = ("minimise", "check-min", "equiv", "table", "entails", "num", "bits", "add", "relation", "sets")
BATCH = 2

QUESTION = {"type": "object", "required": ["concepts", "stem", "options", "answer", "explain", "difficulty", "source"], "properties": {
    "concepts": {"type": "array", "items": {"type": "string"}},
    "stem": {"type": "string"}, "answer": {"type": "string", "enum": list(bank.LETTERS)},
    "options": {"type": "object", "required": list(bank.LETTERS), "properties": {x: {"type": "string"} for x in bank.LETTERS}},
    "explain": {"type": "string"}, "difficulty": {"type": "integer", "enum": [1, 2, 3]},
    "traps": {"type": "object", "additionalProperties": {"type": "object", "properties": {
        "misconception": {"type": "string"}, "why": {"type": "string"}, "pattern": {"type": "string"}, "root_concept": {"type": "string"}}}},
    "source": {"type": "object", "required": ["excerpt", "quote"], "properties": {"excerpt": {"type": "integer"}, "quote": {"type": "string"}}},
    "compute": {"type": "object", "properties": {"args": {"type": "array", "items": {"type": "string"}}, "expect": {"type": "string"}}}}}
DRAFT_SCHEMA = {"type": "object", "required": ["questions"], "properties": {"questions": {"type": "array", "items": QUESTION}}}
SOLVE_SCHEMA = {"type": "object", "required": ["answers"], "properties": {"answers": {"type": "array", "items": {
    "type": "object", "required": ["n", "answer", "sure"], "properties": {
        "n": {"type": "integer"}, "answer": {"type": "string"}, "sure": {"type": "boolean"}, "problem": {"type": "string"}}}}}}

DRAFT_SYSTEM = """You write multiple-choice exam questions for one university computer science student, from their lecturers' own material.

You are given lecture excerpts (numbered), the topics to cover, the unit's exam format, and what is known about this student's mistakes. Write questions that an examiner for this unit could set.

Each question:
- Is answerable from the excerpts alone, in the lecturers' notation and terminology. Do not use outside conventions or facts the excerpts don't support.
- Has four options A-D and exactly one defensible answer. Spread the correct answers evenly across A, B, C and D over the set (decide the position before writing the options), and in `explain` refer to options by their letter. A careful marker must not be able to argue for a second option. No "all of the above" or "none of the above".
- Tests understanding or application, not recall of a sentence. Vary the form: evaluate, apply a definition to a fresh example, spot the error, choose the valid step.
- Has distractors that each come from a specific mistake a student really makes. For each such wrong option add a trap: `misconception` is a short kebab-case name for the wrong idea (reuse one from the list provided when it is the same idea), `why` is one sentence saying what the student who picks it is thinking, `pattern` is one of the pattern ids provided when one fits, and `root_concept` names a prerequisite topic only when that is the real cause.
- Carries `source`: the number of the excerpt it rests on and a quote of 8-25 consecutive words copied exactly from that excerpt.
- Has an `explain` of two to four sentences: why the answer is right, and the precise reason the most tempting wrong option fails.
- Has `difficulty` 1 (direct use of one definition), 2 (apply to a new case, two steps), or 3 (combine ideas or resist a strong trap).
- Lists in `concepts` only topic names from the list provided, usually one.

When the answer is a value that can be computed, also give `compute`: the argument list for the checker described in the prompt and an `expect` string that must appear in its output. Only use it when the checker fits exactly.

Work each question through yourself before writing it down, and discard any where you are not certain of the single answer. Fewer good questions are better than the full number with a doubtful one."""

SOLVE_SYSTEM = """You are sitting a multiple-choice exam. For each numbered question, work it out carefully from the lecture excerpts provided (use their definitions and notation) and choose one option.

Set `sure` to false if two options both seem defensible, none seems right, the question is ambiguous, or it cannot be answered from the excerpts, and say what the problem is in `problem`. Do not guess to be agreeable: flagging a flawed question is the more useful answer."""


IMPORT_SYSTEM = """You transcribe multiple-choice questions from a university exam paper into structured form, for one student's practice bank.

You are given numbered excerpts (pages of the paper, which show the official answers) and the list of the unit's topic names.

For each multiple-choice question on these pages:
- Copy the question text and options exactly as printed, keeping code and notation. Keep options A-D only; leave out an option such as "I do not want any marks". Skip any question that does not have exactly one official answer among A-D, or that depends on a figure you cannot see.
- `answer` is the OFFICIAL answer shown on the page, even if you would have chosen differently.
- `explain`: two to four sentences on why that answer is right, using the paper's own explanation where it gives one.
- `traps`: for each wrong option that reflects a real mistake, a short kebab-case `misconception` name, a one-sentence `why`, and a `pattern` id from the list when one fits.
- `concepts`: one or two names taken exactly from the topic list: the closest ones, even when the fit is loose. Do not skip a question for this reason.
- `difficulty`: 1, 2 or 3.
- `source`: the excerpt number the question is printed on, and a quote of 8-25 consecutive words copied exactly from the question text."""


def call(system: str, prompt: str, schema: dict, timeout: int = 1800, model: str = "") -> dict:
    cmd = [CLAUDE, "-p", "--model", model or MODEL, "--output-format", "json", "--json-schema", json.dumps(schema),
           "--system-prompt", system, "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, cwd=tempfile.gettempdir())   # outside the vault: no CLAUDE.md, no skills
    out = json.loads(r.stdout)
    try:   # every background call shares the daily AI cap (flow/spend.py)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from flow import spend
        spend.add(out.get("total_cost_usd"), "bank", Path(os.environ.get("STUDY_VAULT") or Path(__file__).resolve().parents[2]))
    except Exception:
        pass
    if out.get("is_error"):
        raise RuntimeError((out.get("result") or "Claude error")[:300])
    data = out.get("structured_output")
    if data is None:
        data = json.loads(re.search(r"\{.*\}", out.get("result", ""), re.S).group(0))
    return data


def pages_for(module: str, topics: list[str], per_topic: int = 3) -> list[dict]:
    seen, hits = set(), []
    for t in topics:
        for h in course_index.search(module, t, per_topic):
            if (h["path"], h["page"]) not in seen:
                seen.add((h["path"], h["page"]))
                hits.append(h)
    return hits


def excerpts(hits: list[dict]) -> str:
    return "\n\n".join(f"<excerpt n={i}> {h['file']} p.{h['page']}\n{h['text'][:3500]}\n</excerpt>" for i, h in enumerate(hits, 1))


def student_block(vault: Path, module: str, topics: list[str]) -> str:
    f = vault / "Progress" / "mistakes.json"
    ms = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    lines = ["Pattern ids: " + ", ".join(patterns.PATTERNS)]
    cat = patterns.catalogue(vault, ms)
    if cat:
        lines.append("Misconceptions already named (reuse the name when it is the same idea): " + "; ".join(f"{s} = {c['statement'][:90]}" for s, c in cat.items()))
    mine = [m for m in ms if m["concept"] in topics and m.get("status") != "fixed"]
    if mine:
        lines.append("This student's open mistakes on these topics (write at least one option that would catch each):")
        lines += [f"- {m['concept']}: {m['summary'][:160]}" for m in mine[:10]]
    rec = patterns.recurring(vault, ms)
    if rec:
        lines.append("Mistakes they repeat across topics (set traps for these where natural): " + "; ".join(f"{p['id']} ({p['what']})" for p in rec[:5]))
    return "\n".join(lines)


def draft(vault: Path, module: str, topics: list[str], per_topic: int, model: str = "") -> tuple[list[dict], list[dict]]:
    hits = pages_for(module, topics)
    if not hits:
        return [], []
    blueprint = vault / "Modules" / module / "Exam blueprint.md"
    style = blueprint.read_text(encoding="utf-8")[:1800] if blueprint.exists() else "(no blueprint: 1-mark multiple choice)"
    prompt = (f"Unit: {module}\nTopics (write {per_topic} questions on each, at mixed difficulty): {'; '.join(topics)}\n\n"
              f"Exam format and style:\n{style}\n\n{student_block(vault, module, topics)}\n\n"
              "Checker for `compute` (the args are passed to it as given; only these forms exist):\n"
              '  ["equiv", "<expr>", "<expr>"]   ["table", "<expr>"]   ["entails", "<premise>", ..., "--conclusion", "<expr>"]\n'
              '  ["num", "<value>", "--bits", "<n>"]   ["bits", "<pattern>"]   ["add", "<bits>", "<bits>"]\n'
              '  ["relation", "{(1,2),(2,3)}", "--on", "{1,2,3}"]   ["sets", "A={1,2}", "B={2,4}", "--expr", "(A ∪ B) \\\\ (A ∩ B)"]\n\n'
              f"Lecture excerpts:\n{excerpts(hits)}")
    out = []
    for q in call(DRAFT_SYSTEM, prompt, DRAFT_SCHEMA, model=model).get("questions", []):
        n = (q.get("source") or {}).get("excerpt", 0)
        if 1 <= n <= len(hits):
            h = hits[n - 1]
            q["source"] = {"path": h["path"], "file": h["file"], "page": h["page"], "quote": q["source"].get("quote", "")}
            out.append(q)
    return out, hits


def compute(q: dict, runner=None) -> None:
    """Run the question's verify_math call (if it has one) and keep the output for the gate."""
    c = q.pop("compute", None) or {}
    args = [str(a) for a in c.get("args") or []]
    if not args or args[0] not in COMPUTABLE or not c.get("expect"):
        return
    runner = runner or (lambda a: subprocess.run(["uv", "run", str(VAULT / "tools" / "verify_math.py"), *a], capture_output=True,
                                                 text=True, encoding="utf-8", errors="replace", timeout=120).stdout)
    try:
        output = runner(args)
    except (OSError, subprocess.TimeoutExpired) as e:
        output = f"(could not run: {e})"
    q.setdefault("verification", {})["computed"] = {"cmd": args, "expect": c["expect"], "output": output[:2000]}


def solve_blind(module: str, qs: list[dict], hits: list[dict], caller=None) -> None:
    """A second, separate attempt that never sees the answers. Unsure = disagree."""
    if not qs:
        return
    body = "\n\n".join(f"Question {i}:\n{q['stem']}\n" + "\n".join(f"{k}. {q['options'][k]}" for k in bank.LETTERS)
                       for i, q in enumerate(qs, 1))
    data = (caller or call)(SOLVE_SYSTEM, f"Unit: {module}\n\n{body}\n\nLecture excerpts:\n{excerpts(hits)}", SOLVE_SCHEMA)
    got = {a.get("n"): a for a in data.get("answers", [])}
    for i, q in enumerate(qs, 1):
        a = got.get(i)
        ans = a["answer"].strip().upper()[:1] if a and a.get("sure") else "?"
        q.setdefault("verification", {}).setdefault("solves", []).append(
            {"by": f"blind second solve ({MODEL})", "answer": ans, "problem": (a or {}).get("problem", "") or ("" if a else "no answer given")})


def page_text(path: str, page: int) -> str:
    return course_index.page_text(path, page)


# ---------------------------------------------------------------- strict mode (the per-lecture pipeline, flow/pipeline.py)
STRICT_SOLVES = 3
STRICT_SCHEMA = {"type": "object", "required": ["answers"], "properties": {"answers": {"type": "array", "items": {
    "type": "object", "required": ["n", "answer", "sure", "stem_only"], "properties": {
        "n": {"type": "integer"}, "answer": {"type": "string"}, "sure": {"type": "boolean"}, "problem": {"type": "string"},
        "stem_only": {"type": "boolean"}}}}}}
STRICT_EXTRA = """

Also set `stem_only` to true when a student could write the correct answer from the question stem alone, without seeing any of the options (the options add nothing: the question is too easy for practice)."""


def solve_strict(module: str, qs: list[dict], hits: list[dict], n: int = STRICT_SOLVES, caller=None) -> None:
    """n separate blind solves on Opus (each a fresh call that never sees the answers or the other solves). Every one
    is recorded as a solve, so the gate rejects a question unless all n agree with the key and were sure (two
    defensible options = unsure = rejected). Each also says whether the stem alone gives the answer away."""
    if not qs:
        return
    body = "\n\n".join(f"Question {i}:\n{q['stem']}\n" + "\n".join(f"{k}. {q['options'][k]}" for k in bank.LETTERS)
                       for i, q in enumerate(qs, 1))
    for k in range(n):
        data = (caller or call)(SOLVE_SYSTEM + STRICT_EXTRA, f"Unit: {module}\n\n{body}\n\nLecture excerpts:\n{excerpts(hits)}",
                                STRICT_SCHEMA, model="opus")
        got = {a.get("n"): a for a in data.get("answers", [])}
        for i, q in enumerate(qs, 1):
            a = got.get(i)
            ans = a["answer"].strip().upper()[:1] if a and a.get("sure") else "?"
            v = q.setdefault("verification", {})
            v.setdefault("solves", []).append({"by": f"strict blind solve {k + 1} (opus)", "answer": ans,
                                               "problem": (a or {}).get("problem", "") or ("" if a else "no answer given")})
            v.setdefault("stem_only", []).append(bool((a or {}).get("stem_only")))


def strict_problems(q: dict) -> list[str]:
    """The pipeline's extra gates (on top of bank.admit, which is unchanged)."""
    bad = []
    so = (q.get("verification") or {}).get("stem_only") or []
    if so and sum(so) * 2 > len(so):
        bad.append("answerable from the stem alone (too easy)")
    ans = q.get("answer", "")
    traps = q.get("traps") or {}
    for L in bank.LETTERS:
        if L != ans and not ((traps.get(L) or {}).get("misconception") or "").strip():
            bad.append(f"option {L} is not tied to a misconception")
    return bad


def run_strict(vault: Path, module: str, topics: list[str], per_topic: int, log=print, caller=None, drafter=None) -> dict:
    """Bank questions for one lecture's topics: drafted on Sonnet, 3 blind Opus solves that must all agree, the
    stem-only and distractor checks, then the usual gate. Stops at the AI spend cap."""
    from flow import spend
    names = set(model.graph(vault))
    total = {"drafted": 0, "admitted": 0, "rejected": 0}
    for i in range(0, len(topics), BATCH):
        if spend.capped(vault):
            log("  stopped: the daily AI cap is reached")
            break
        batch = topics[i:i + BATCH]
        try:
            qs, hits = (drafter or (lambda: draft(vault, module, batch, per_topic, model="sonnet")))()
            for q in qs:
                compute(q)
            solve_strict(module, qs, hits, caller=caller)
        except (RuntimeError, ValueError, AttributeError, subprocess.TimeoutExpired, OSError) as e:
            log(f"  stopped: {e}")
            break
        ok, pre = [], []
        for q in qs:
            why = strict_problems(q)
            (pre if why else ok).append((q, why))
        out = bank.admit(vault, module, [q for q, _ in ok], names, page_text)
        total["drafted"] += len(qs)
        total["admitted"] += len(out["admitted"])
        total["rejected"] += len(out["rejected"]) + len(pre)
        log(f"  {', '.join(batch)}: drafted {len(qs)}, admitted {len(out['admitted'])}, "
            f"rejected {len(out['rejected']) + len(pre)}")
        for q, why in pre + out["rejected"]:
            log(f"    rejected: {q.get('stem', '')[:70]}... ({'; '.join(why)[:160]})")
    return total


def run(vault: Path, module: str, topics: list[str], per_topic: int = 3, log=print) -> dict:
    names = set(model.graph(vault))
    total = {"drafted": 0, "admitted": 0, "rejected": 0}
    for i in range(0, len(topics), BATCH):
        batch = topics[i:i + BATCH]
        log(f"{module}: {', '.join(batch)}")
        try:
            qs, hits = draft(vault, module, batch, per_topic)
            for q in qs:
                compute(q)
            solve_blind(module, qs, hits)
        except (RuntimeError, ValueError, AttributeError, subprocess.TimeoutExpired, OSError) as e:
            log(f"  stopped: {e}")      # e.g. the usage limit: what is already admitted stays admitted
            break
        out = bank.admit(vault, module, qs, names, page_text)
        total["drafted"] += len(qs)
        total["admitted"] += len(out["admitted"])
        total["rejected"] += len(out["rejected"])
        log(f"  drafted {len(qs)}, admitted {len(out['admitted'])}, rejected {len(out['rejected'])}")
        for q, why in out["rejected"]:
            log(f"    rejected: {q['stem'][:70]}... ({'; '.join(why)[:160]})")
    return total


def verify_and_admit(vault: Path, module: str, qs: list[dict], log=print) -> dict:
    """The shared second half of every route into the bank: computed check, blind second solve (reading the lecture
    pages for the questions' topics, never the page the answers are on), then the gate."""
    names = set(model.graph(vault))
    qs = [q for q in qs if q.get("concepts")]
    for q in qs:
        compute(q)
    for i in range(0, len(qs), 10):
        part = qs[i:i + 10]
        solve_blind(module, part, pages_for(module, sorted({c for q in part for c in q["concepts"]})[:8], 2))
    out = bank.admit(vault, module, qs, names, page_text)
    log(f"  checked {len(qs)}, admitted {len(out['admitted'])}, rejected {len(out['rejected'])}")
    for q, why in out["rejected"]:
        log(f"    rejected: {q.get('stem', '')[:70]}... ({'; '.join(why)[:160]})")
    return {"drafted": len(qs), "admitted": len(out["admitted"]), "rejected": len(out["rejected"])}


def import_paper(vault: Path, module: str, pdf: str, log=print, pages_per_call: int = 3, reserve: str = "") -> dict:
    """The lecturers' own MCQs from an indexed PDF that shows the answers. reserve="mock": kept out of Drill and
    Practice so the paper can still be sat unseen as a mock."""
    rows = course_index.connect().execute("SELECT page, text FROM pages WHERE path=? ORDER BY page", (pdf,)).fetchall()
    if not rows:
        raise SystemExit(f"{pdf} is not in the page index (use the path shown by tools/course_index.py)")
    topics = sorted(n for n, t in model.graph(vault).items() if t["module"] == module)
    total = {"drafted": 0, "admitted": 0, "rejected": 0}
    for i in range(0, len(rows), pages_per_call):
        hits = [{"path": pdf, "file": Path(pdf).name, "page": pg, "text": text} for pg, text in rows[i:i + pages_per_call]]
        log(f"{Path(pdf).name} p.{hits[0]['page']}-{hits[-1]['page']}")
        prompt = (f"Unit: {module}\nTopic names: {'; '.join(topics)}\nPattern ids: {', '.join(patterns.PATTERNS)}\n\n"
                  f"Pages:\n{excerpts(hits)}")
        try:
            qs = []
            for q in call(IMPORT_SYSTEM, prompt, DRAFT_SCHEMA).get("questions", []):
                n = (q.get("source") or {}).get("excerpt", 0)
                if 1 <= n <= len(hits):
                    q["source"] = {"path": pdf, "file": Path(pdf).name, "page": hits[n - 1]["page"], "quote": q["source"].get("quote", "")}
                    q["origin"] = "lecturer"
                    if reserve:
                        q["reserved"] = reserve
                    q.pop("compute", None)
                    qs.append(q)
            got = verify_and_admit(vault, module, qs, log)
        except (RuntimeError, ValueError, AttributeError, subprocess.TimeoutExpired, OSError) as e:
            log(f"  stopped: {e}")
            break
        for k in total:
            total[k] += got[k]
    return total


def import_file(vault: Path, module: str, file: Path, log=print) -> dict:
    """The student's own questions from a JSON list. Anything already carrying a verification record is ignored:
    the checks are redone here."""
    qs = json.loads(Path(file).read_text(encoding="utf-8"))
    for q in qs:
        q.pop("verification", None)
        q["origin"] = "imported"
        q.setdefault("difficulty", 2)
    return verify_and_admit(vault, module, qs, log)


def status(vault: Path) -> dict:
    g = model.graph(vault)
    out = {}
    for module in sorted({t["module"] for t in g.values()}):
        items = bank.load(vault, module)
        per = {}
        for i in items:
            for c in i["concepts"]:
                per[c] = per.get(c, 0) + 1
        names = [n for n, t in g.items() if t["module"] == module]
        out[module] = {"questions": len(items), "topics": len(names), "covered": sum(1 for n in names if per.get(n)), "per_topic": per}
    return out


def thinnest(vault: Path, module: str, limit: int) -> list[str]:
    """The topics with the fewest verified questions, in lecture order."""
    from learner import path
    per: dict[str, int] = {}
    for i in bank.load(vault, module):
        for c in i["concepts"]:
            per[c] = per.get(c, 0) + 1
    names = [n for n, _ in path.ordered(vault, module, model.graph(vault))]   # teaching order, incl. topics filed elsewhere
    return sorted(names, key=lambda n: per.get(n, 0))[:limit]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", default="")
    ap.add_argument("--topics", default="", help="semicolon-separated; default: the topics with the fewest questions")
    ap.add_argument("--per-topic", type=int, default=3)
    ap.add_argument("--max-topics", type=int, default=8)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--import-paper", default="", help="vault-relative path of an indexed PDF that shows the answers")
    ap.add_argument("--import-file", default="", help="a JSON list of your own questions")
    a = ap.parse_args()
    if a.module and a.import_paper:
        print(json.dumps(import_paper(VAULT, a.module, a.import_paper.replace("\\", "/"))))
    elif a.module and a.import_file:
        print(json.dumps(import_file(VAULT, a.module, Path(a.import_file))))
    elif a.status or not a.module:
        for mod, s in status(VAULT).items():
            print(f"{mod}: {s['questions']} verified questions covering {s['covered']} of {s['topics']} topics")
    else:
        ts = [t.strip() for t in a.topics.split(";") if t.strip()] or thinnest(VAULT, a.module, a.max_topics)
        print(json.dumps(run(VAULT, a.module, ts, a.per_topic)))
