"""Lecture mode: the unit of study is a LECTURE (one spoon-feed, one quiz), not a concept note.

  merge(vault, module, base, sti)   the lecture's concept notes with near-duplicate NOTES clustered (titles or text >= 70%
                                    alike) and duplicate IDEAS across them collapsed to one (the one with progress, else
                                    a cached explanation, else the clearest wording). Ids never change, so cached
                                    explanations, checks and progress are all reused. A note left with no idea disappears
                                    (`merged` on the surviving note names it: "Equivalence Relations (2 notes merged)").
  trim(vault, module, entries, sti) the lecture's ideas budgeted to ~spoon_min minutes of cards (the rest are skimmed:
                                    claim only), and never more than quiz_max, so the one quiz tests every kept idea once.
  quiz_ids(...)                     the ideas the lecture quiz asks, once each, mixed order.

Setting `study.unit` = "lecture" (default) or "topic" (the old per-topic sections and tests).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from pathlib import Path

NOTE_SIM = 0.70        # two notes of one lecture are one note when their titles (or texts) are this alike
IDEA_SIM_IN = 0.90     # duplicate ideas: the same sentence almost word for word (text similarity) ...
IDEA_TERMS = 0.60      # ... sharing most of their terms, and saying the same claim (_same_claim); never a short header
IDEA_SIM_ACROSS = 0.90  # ... between different notes of one lecture
DEFAULTS = {"spoon_min": 20, "quiz_min": 10, "quiz_max": 12, "quiz_min_q": 8, "skim_cap": 25}

_W = re.compile(r"[a-z0-9]+")
_memo: dict = {}


IFP = "Imperative and Functional Programming"
SCOPE = {"Mathematics A": 11, IFP: 0}   # Maths A lectures 11-20 (1-10 are done and stay as they are); IFP: all
HOURS = {   # the hours you actually have per module (cram.json study.module_hours overrides): shared out over its lectures
    "Mathematics A": 12,
    IFP: {"F": 8, "C": 4},   # by exam weight: 16 Haskell / 9 C questions
}
LEARN_SHARE = 0.6   # of a lecture's minutes after its worksheet: 60% learn, 40% quiz
WS_MIN = {"Mathematics A": 3.5, IFP: 4.0}   # minutes per worksheet question
WS_MAX = {"Mathematics A": 3, IFP: {"F": 3, "C": 0}}
C_WS = re.compile(r"pointer|array|string|struct|malloc|dynamic|memory|heap", re.I)   # the only C lectures with a worksheet block
C_WS_N = 3
# per lecture (student, 2026-12-15): Maths L11-20 ~7 h in all; Haskell 30+15 min + 3 worksheet questions; C 15+10 min
LEC_MIN = {"Mathematics A": {"learn": 27, "quiz": 6}, IFP: {"F": {"learn": 30, "quiz": 15}, "C": {"learn": 15, "quiz": 10}}}
FULL_CAP = {"Mathematics A": 15, IFP: {"F": 12, "C": 6}}   # full cards per lecture: definitions, rules, methods, worked examples
QUIZ_N = {"Mathematics A": 15, IFP: {"F": 12, "C": 8}}     # quiz questions per lecture, on the full ideas
PACE = {"full": 70, "skim": 15, "quiz": 23}   # skim = one card of up to 2 lines   # seconds, your measured medians (results.jsonl / study.json)
_DEF = re.compile(r"^\W*(definition|def\.)|\bis defined\b|\bis called\b|\bdenoted\b", re.I)
_RULE = re.compile(r"^\W*(theorem|rule|law|lemma|corollary|principle|property|axiom|formula|identity|method|recipe|algorithm|"
                   r"procedure|template|key (idea|fact|rule)|proof)\b|^\W*[A-Z]{1,2}\d+\s*[:.]|\b(theorem|principle|rule|law|"
                   r"formula|inclusion.exclusion|bayes|pigeonhole|binomial|de morgan)\b", re.I)


def core_rank(idea: dict) -> int:
    """0 definition, 1 rule / law / theorem / named method, 2 worked example, 3 anything else (a skim card)."""
    lab, w = (idea.get("label") or "").strip(), (idea.get("where") or "").lower()
    if junk(idea):
        return 3
    if _DEF.search(lab) or "definition" in (idea.get("section") or "").lower():
        return 0
    if _RULE.search(lab):
        return 1
    if w == "example" or lab.lower().startswith("worked example"):
        return 2
    return 3


def _by(table: dict, module: str, lecture: str):
    v = table.get(module)
    return v.get(_strand(module, lecture)) if isinstance(v, dict) else v
CORE_PER_NOTE = 2   # at most this many of a note's ideas taught in full (definitions / claims first)
QUIZ_S = 30   # seconds per quiz question (MCQ, exam pace) when sizing the quiz to its minutes
# not taught as their own card: common-mistake lines, flashcard copies of an idea, table rows, slide crumbs, headings, code lines
JUNK_WHERE = {"common mistakes", "flashcard", "table_row", "slide"}


def junk(idea: dict) -> bool:
    w = (idea.get("where") or "").lower()
    sec = (idea.get("section") or "").lower()
    lab = (idea.get("label") or "").lstrip()
    return w in JUNK_WHERE or sec.startswith("common mistake") or lab.startswith("Code:") or _header(lab)


def on(vault: Path) -> bool:
    from . import planner
    return str(planner.settings(vault)["study"].get("unit", "lecture")) == "lecture"


def lecture_no(lecture: str) -> int:
    m = re.match(r"(\d+)", lecture or "")
    return int(m.group(1)) if m else 0


def scoped(vault: Path, module: str, lecture: str) -> bool:
    """Lecture mode applies to this lecture (Maths A from lecture 11, IFP all, no other module)."""
    from . import planner
    if not on(vault):
        return False
    scope = SCOPE | (planner.settings(vault)["study"].get("lecture_scope") or {})
    if module not in scope:
        return False
    return module == IFP or lecture_no(lecture) >= int(scope[module])


def _strand(module: str, lecture: str) -> str:
    return (lecture or "")[:1].upper() if module == IFP else ""


def _lectures(vault: Path, module: str) -> list[str]:
    from . import ideas, planner
    raw = ideas.module_ideas(vault, module)
    key = ("lectures", str(vault), module, id(raw), len(raw), id(planner.settings(vault)))
    hit = _memo.get(key)
    if hit is not None:
        return hit
    base = remap(vault, module, raw)
    out = [l for l in dict.fromkeys(e["lecture"] for e in base) if scoped(vault, module, l)]
    _memo[key] = out
    return out


def budget(vault: Path, module: str, lecture: str) -> dict:
    """{"learn": min, "quiz": min, "ws": questions (None = all picks), "total": min} for one lecture: the module's hours
    (by strand for IFP) shared equally over its lectures in scope; the worksheet's minutes first, then 60/40 learn/quiz.
    cram.json study.lecture_budget {module: {learn, quiz, ws}} still fixes them by hand."""
    from . import planner, wsblock
    stg = planner.settings(vault)["study"]
    fixed = (stg.get("lecture_budget") or {}).get(module)
    if fixed:
        b = fixed.get(_strand(module, lecture)) or fixed if module == IFP else fixed
        return {"learn": float(b.get("learn", 30)), "quiz": float(b.get("quiz", 15)), "ws": b.get("ws"), "total": None}
    lm = _by(LEC_MIN, module, lecture) or {"learn": 30, "quiz": 10}
    cap = _by(WS_MAX, module, lecture)
    if module == IFP and _strand(module, lecture) == "C" and C_WS.search(lecture):
        cap = C_WS_N
    picks = [p for p in ((wsblock.load_picks().get(module) or {}).get(wsblock.lecture_code(module, lecture)) or []) if not str(p).endswith("?")]
    nws = cap if not picks else (len(picks) if cap is None else min(cap, len(picks)))
    return {"learn": float(lm["learn"]), "quiz": float(lm["quiz"]), "ws": nws,
            "total": round(lm["learn"] + lm["quiz"] + (nws or 0) * WS_MIN.get(module, 4.0), 1)}


PAIRS = {IFP: {"C09": "C08", "C14": "C13"}}   # the lecturers' duplicate lectures: one unit each (config study.lecture_pairs)


def remap(vault: Path, module: str, base: list[dict]) -> list[dict]:
    """Entries with a duplicate lecture's notes moved under the lecture it repeats (C09 -> C08, C14 -> C13)."""
    from . import planner
    pairs = (PAIRS | (planner.settings(vault)["study"].get("lecture_pairs") or {})).get(module) or {}
    if not pairs:
        return base
    names = {lecture_code(module, e["lecture"]): e["lecture"] for e in base}
    mv = {names[a]: names[b] for a, b in pairs.items() if a in names and b in names}
    return [e | {"lecture": mv[e["lecture"]], "lecture_orig": e["lecture"]} if e["lecture"] in mv else e for e in base]


def lecture_code(module: str, lecture: str) -> str:
    m = re.match(r"(\d+)", lecture or "") if module != IFP else re.match(r"([FC]\d+)", lecture or "")
    return m.group(1) if m else ""


def quiz_cap(vault: Path, module: str, lecture: str) -> int:
    return int(_by(QUIZ_N, module, lecture) or max(4, int(budget(vault, module, lecture)["quiz"] * 60 / QUIZ_S)))


def _words(s: str) -> list[str]:
    s = re.sub(r"\\[a-zA-Z]+", " ", str(s or ""))
    return _W.findall(s.lower())


def _key(s: str) -> str:
    return " ".join(_words(s))


def sim(a: str, b: str) -> float:
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    return SequenceMatcher(None, ka, kb, autojunk=False).ratio()


OPPOSITE = {"anti", "not", "non", "never", "no", "without", "cannot", "neq", "except", "unless", "even", "odd", "injective", "surjective",
            "bijective", "union", "intersection", "and", "or", "mean", "variance"}


def _same_claim(la: str, lb: str) -> bool:
    """Alike enough to be one idea, and not opposites or different numbers (Symmetric vs Antisymmetric, R^2 vs R^3)."""
    wa, wb = set(_words(la)), set(_words(lb))
    diff = wa ^ wb
    if diff & OPPOSITE:
        return False
    return {w for w in wa if w.isdigit()} == {w for w in wb if w.isdigit()}


def _header(label: str) -> bool:
    """A bare heading ("**Method:**") is not a claim: never merged, never a core idea."""
    return len(_words(re.sub(r"[*_$`]", " ", label or ""))) < 4 or (label or "").rstrip("* ").endswith(":")


def _jac(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


# ---------------------------------------------------------------- duplicates
TITLE_STOP = {"and", "of", "the", "in", "a", "to", "for", "on"}


def _same_note(ea: dict, eb: dict, ta: set, tb: set) -> bool:
    """Titles say the same (one holds the other's words), backed by some shared ideas; or most ideas of the smaller note
    are in the other (>= 70%)."""
    small, big = (ea, eb) if len(ea["ideas"]) <= len(eb["ideas"]) else (eb, ea)
    tj = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    cont = len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0
    if tj >= 0.9:
        return True
    if not small["ideas"]:
        return False
    bb = [(set(_words(i["label"])), i["label"]) for i in big["ideas"]]
    hit = 0
    for i in small["ideas"]:
        bw = set(_words(i["label"]))
        if any(_jac(bw, w) >= 0.3 and sim(i["label"], l) >= 0.75 for w, l in bb):
            hit += 1
    frac = hit / len(small["ideas"])
    if cont >= 0.9 and tj >= 0.65 and frac >= 0.25:
        return True
    return len(small["ideas"]) >= 3 and frac >= NOTE_SIM


def _clusters(entries: list[dict]) -> list[list[int]]:
    """Indexes of one lecture's entries, grouped: notes alike by title, or by their text's words."""
    parent = list(range(len(entries)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    tw = [{w for w in _words(e["topic"]) if w not in TITLE_STOP} for e in entries]
    for a in range(len(entries)):
        for b in range(a + 1, len(entries)):
            if _same_note(entries[a], entries[b], tw[a], tw[b]):
                parent[find(b)] = find(a)
    groups: dict[int, list[int]] = {}
    for k in range(len(entries)):
        groups.setdefault(find(k), []).append(k)
    return list(groups.values())


def _dup_groups(base: list[dict]) -> dict:
    """{lecture: {"clusters": [[topic..]], "dups": [[iid, iid..]]}} from the notes only (memoised on their hashes)."""
    key = tuple((e["topic"], e.get("hash"), len(e["ideas"])) for e in base)
    hit = _memo.get(("dups", key))   # one slot per set of notes (Maths and IFP used to evict each other)
    if hit is not None:
        return hit
    out: dict = {}
    by: dict[str, list[dict]] = {}
    for e in base:
        by.setdefault(e["lecture"], []).append(e)
    for lec, es in by.items():
        cl = _clusters(es)
        where = {}
        for c_i, c in enumerate(cl):
            for k in c:
                where[es[k]["topic"]] = c_i
        flat = [(e["topic"], i) for e in es for i in e["ideas"]]
        bag = [set(_words(i["label"])) for _, i in flat]
        sims: dict = {}
        groups_: list[list[int]] = []   # each idea joins the first group whose FIRST idea it matches (no chaining)
        for a in range(len(flat)):
            for gr in groups_:
                b = gr[0]
                if flat[a][0] == flat[b][0] or any(flat[a][0] == flat[x][0] for x in gr):
                    continue
                if _jac(bag[a], bag[b]) < IDEA_TERMS or _header(flat[a][1]["label"]) or _header(flat[b][1]["label"]):
                    continue
                need = IDEA_SIM_IN if where[flat[a][0]] == where[flat[b][0]] else IDEA_SIM_ACROSS
                r = sim(flat[a][1]["label"], flat[b][1]["label"])
                if any(flat[x][1]["label"].lstrip().startswith("Code:") for x in (a, b)):
                    need = 0.995   # two lines of code are one idea only when they are the same line
                if r >= need and _same_claim(flat[a][1]["label"], flat[b][1]["label"]):
                    gr.append(a)
                    sims[(flat[b][1]["id"], flat[a][1]["id"])] = r
                    break
            else:
                groups_.append([a])
        g = {k: [flat[x][1]["id"] for x in gr] for k, gr in enumerate(groups_)}
        out[lec] = {"clusters": [[es[k]["topic"] for k in c] for c in cl if len(c) > 1],
                    "dups": [ids for ids in g.values() if len(ids) > 1], "sims": sims}
    _memo[("dups", key)] = out
    return out


def _cached(vault: Path, module: str, e: dict, iid: str) -> bool:
    from . import explain
    return (explain.topic_dir(vault, module, e["topic"]) / f"{iid}.json").exists()


def _progress(rec: dict | None) -> int:
    r = rec or {}
    return 2 if r.get("taught") or r.get("state") in ("taught", "learned", "retired") else 1 if r.get("state", "new") != "new" else 0


def merge(vault: Path, module: str, base: list[dict], sti: dict | None = None) -> list[dict]:
    """The module's entries with each lecture's duplicate ideas collapsed to one and duplicate notes merged."""
    sti = sti or {}
    base = remap(vault, module, base)
    groups = _dup_groups([e for e in base if scoped(vault, module, e["lecture"])])   # Maths A 1-10 stay as they are
    owner = {i["id"]: e for e in base for i in e["ideas"]}
    label = {i["id"]: i["label"] for e in base for i in e["ideas"]}
    drop: set[str] = set()
    into: dict[str, str] = {}
    log = []
    for lec, g in groups.items():
        for ids in g["dups"]:
            def score(iid):
                e = owner[iid]
                return (_progress(sti.get(iid)), _cached(vault, module, e, iid), min(len(label[iid]), 400))
            keep = max(ids, key=score)
            for iid in ids:
                if iid != keep:
                    drop.add(iid)
                    into[iid] = keep
                    r = g.get("sims", {}).get((ids[0], iid)) or g.get("sims", {}).get((ids[0], keep)) or sim(label[keep], label[iid])
                    log.append(f"{module} | {lec} | [{owner[keep]['topic']}] {label[keep][:90]!r} <- [{owner[iid]['topic']}] {label[iid][:90]!r} ({r:.2f})")
    _write_log(vault, module, log)
    out = []
    for e in base:
        left = [i for i in e["ideas"] if i["id"] not in drop]
        gone_to = sorted({owner[into[i["id"]]]["topic"] for i in e["ideas"] if i["id"] in into} - {e["topic"]})
        e2 = e | {"ideas": left, "raw_ideas": len(e["ideas"]), "dup_ideas": len(e["ideas"]) - len(left), "merged_into": gone_to}
        out.append(e2)
    # near-duplicate notes: the one that kept the most leads ("X (2 notes merged)"); the others stay (their own ideas) but
    # are shown under it; a note left with no idea at all disappears
    lead_of: dict[str, str] = {}
    for lec, g in groups.items():
        for c in g["clusters"]:
            ents = {e["topic"]: e for e in out if e["topic"] in c}
            lead = max(c, key=lambda t_: (len(ents[t_]["ideas"]), -c.index(t_)))
            for t_ in c:
                lead_of[t_] = lead
    res = []
    for e in out:
        lead = lead_of.get(e["topic"])
        if lead and lead != e["topic"] and not e["ideas"]:
            continue
        if lead == e["topic"]:
            names = [t_ for t_, l_ in lead_of.items() if l_ == lead and t_ != lead]
            e = e | {"merged": names, "merged_n": 1 + len(names)}
        elif lead:
            e = e | {"cluster": lead}
        res.append(e)
    return res


def _write_log(vault: Path, module: str, lines: list[str]) -> None:
    """.hub/flow/dedupe.log: every idea merge as "kept <- dropped (similarity)", rewritten for the module when it changes."""
    f = vault / ".hub" / "flow" / "dedupe.log"
    try:
        old = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
        new = [x for x in old if not x.startswith(module + " | ")] + lines
        if new != old:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("\n".join(new) + "\n", encoding="utf-8")
    except OSError:
        pass


def merged_notes(vault: Path, module: str) -> dict[str, list[str]]:
    """{surviving topic: the notes merged into it} (for the Topics drawer)."""
    from . import triage
    return {e["topic"]: e["merged"] for e in triage.entries(vault, module) if e.get("merged")}


# ---------------------------------------------------------------- the lecture's budget
def _taught(rec: dict | None) -> bool:
    from . import taught
    return taught.is_taught(rec)


def trim(vault: Path, module: str, entries: list[dict], sti: dict, items: list[dict], open_ideas: set[str]) -> list[dict]:
    """Per lecture (in scope): ideas already taught stay and are recapped in a line (and tested in the quiz); of the rest as many
    as fit the lecture's learn minutes are taught in full (idea_s each, best first); EVERY other idea is skimmed (skim_s, the
    claim only): nothing is skipped. The quiz then asks as many ideas as its minutes allow, full ideas first."""
    from . import cards, planner, triage
    by: dict[str, list[dict]] = {}
    for e in entries:
        by.setdefault(e.get("lecture", ""), []).append(e)
    keep_ids: set[str] = set()
    skim_ok: set[str] = set()
    for lec, es in by.items():
        if not scoped(vault, module, lec):
            for e in es:
                keep_ids.update(i["id"] for i in e["ideas"])
            continue
        for e in es:   # what you already learned or were taught stays (a one-line recap; the quiz asks it)
            for i in e["ideas"] + list(e.get("deferred_ideas", [])):
                r = sti.get(i["id"]) or {}
                if (_taught(r) or r.get("state") in ("learned", "retired")) and r.get("taught_depth") != "skim":
                    keep_ids.add(i["id"])
        # NOTHING is dropped (student, 2026-12-15): full cards only for definitions, rules / methods and worked examples (best
        # first, up to FULL_CAP, and only while the lecture's learn minutes allow, never cutting below definitions / rules);
        # every other idea of every note is a skim card, all in note order.
        cand, rest = [], []
        _ix = {i["id"]: i for e in es for i in e["ideas"] + list(e.get("deferred_ideas", []))}
        for e in es:
            for i in e["ideas"] + list(e.get("deferred_ideas", [])):
                if i["id"] in keep_ids:
                    continue
                r = sti.get(i["id"]) or {}
                rk = 3 if r.get("taught_depth") == "skim" else core_rank(i)
                (cand if rk < 3 else rest).append((rk, int(i.get("line") or 0), i["id"]))
        cand.sort()
        cap = _by(FULL_CAP, module, lec) or 15
        if len(cand) < cap:   # too few definitions / rules / examples: the best of the other real ideas fill up to the target
            pr = {i["id"]: triage._prio(i, False, i["id"] in open_ideas) for e in es for i in e["ideas"] + list(e.get("deferred_ideas", []))}
            fill = sorted((x for x in rest if not junk(_ix[x[2]])), key=lambda x: (pr[x[2]], x[1]))[:cap - len(cand)]
            cand += [(4,) + x[1:] for x in fill]
            rest = [x for x in rest if x not in fill]
        full, skim = cand[:cap], cand[cap:] + rest
        learn_s = budget(vault, module, lec)["learn"] * 60
        while full and full[-1][0] >= 2 and len(full) > cap // 2 and len(full) * PACE["full"] + (len(skim) + 1) // 2 * PACE["skim"] > learn_s:
            skim.append(full.pop())   # over the learn minutes: fillers, then worked examples go to skim (never definitions / rules)
        keep_ids.update(x[2] for x in full)
        skim_ok.update(x[2] for x in skim)
    out = []
    for e in entries:
        und = set((((sti.get("__topics") or {}).get(f"{module}|{e['topic']}") or {}).get("undefer")) or [])
        allx = sorted(e["ideas"] + list(e.get("deferred_ideas", [])), key=lambda i: int(i.get("line") or 0))   # note order
        kept = [i for i in allx if i["id"] in keep_ids or i["id"] in und]
        defer = [i for i in allx if i not in kept]
        out.append(e | {"ideas": kept, "deferred_ideas": defer, "skim_ids": [i["id"] for i in defer if i["id"] in skim_ok]})
    return out


# ---------------------------------------------------------------- the quiz
def lecture_entries(entries: list[dict], lecture: str) -> list[dict]:
    return [e for e in entries if e.get("lecture") == lecture]


def quiz_ids(entries: list[dict], sti: dict, rng, cap: int) -> list[list[str]]:
    """[[topic, idea id]]: the lecture's ideas, each once: the fully taught ones first (unchecked and missed before the rest),
    then the skimmed ones, as many as `cap` (the quiz's minutes) allows; in mixed order."""
    full = [(e["topic"], i["id"]) for e in entries for i in e["ideas"] if not i.get("nonexam")]
    rank = {i["id"]: core_rank(i) for e in entries for i in e["ideas"]}
    full.sort(key=lambda p: (bool((sti.get(p[1]) or {}).get("checked")), -((sti.get(p[1]) or {}).get("misses") or 0),
                             {1: 0, 0: 1}.get(rank.get(p[1], 3), 2)))   # rules and methods first, then definitions
    pairs = full[:cap] if cap else full   # the full ideas only, each at most once (skims carry no check question)
    rng.shuffle(pairs)
    return [list(p) for p in pairs]


# ---------------------------------------------------------------- the report
def report(vault: Path, module: str) -> list[dict]:
    """Per lecture in scope: notes and ideas before / after the merge, the learn plan (full + skim ideas and minutes), the quiz
    (questions and minutes) and the worksheet picks."""
    from . import ideas, planner, triage, wsblock
    from learner import bank
    base = ideas.module_ideas(vault, module)
    st = triage._study(vault)
    sti = st.get("ideas", {})
    items = bank.load(vault, module)
    try:
        import mistakes
        open_ideas = {x.get("idea") for x in mistakes.load(vault) if x.get("status") != "fixed" and not x.get("held")}
    except Exception:
        open_ideas = set()
    base = remap(vault, module, base)
    q0 = planner.q_exp(vault, module, base, items)
    before = triage.compute(vault, module, base, q0, items, sti, open_ideas, st.get("topics"))   # the old per-topic plan
    after = triage.entries(vault, module)
    cfgp = planner.settings(vault)["study"]
    idea_s, skim_s = float(cfgp.get("fast_idea_s", 80)), float(cfgp.get("skim_s", 12))
    rows = []
    for lec in dict.fromkeys(e["lecture"] for e in base):
        if not scoped(vault, module, lec):
            continue
        b = [e for e in base if e["lecture"] == lec]
        a = [e for e in after if e["lecture"] == lec]
        bb = [e for e in before if e["lecture"] == lec]
        raw_b = sum(len(e["ideas"]) for e in b)
        raw_a = sum(len(e["ideas"]) + len(e.get("deferred_ideas", [])) for e in a)
        full = sum(len(e["ideas"]) for e in a)
        skim = sum(len(e.get("skim_ids") or []) for e in a)
        bud = budget(vault, module, lec)
        qn = min(full + skim, quiz_cap(vault, module, lec))
        picks = wsblock.items(vault, module, {"code": wsblock.lecture_code(module, lec)}) if wsblock.has_picks(module, lec) else []
        if bud["ws"] is not None:
            picks = picks[:int(bud["ws"])]
        ws_min = len([p for p in picks if not p["optional"]]) * WS_MIN.get(module, 4.0)
        left_out = sum(1 for e in a for i in e["ideas"] + e.get("deferred_ideas", [])
                       if i["id"] not in set(e.get("skim_ids") or []) and i not in e["ideas"])
        junk_n = sum(1 for e in a for i in e.get("deferred_ideas", []) if junk(i) and i["id"] not in set(e.get("skim_ids") or []))
        rows.append({"lecture": lec, "notes_before": len(b), "notes_after": sum(1 for e in a if not e.get("cluster")),
                     "ideas_before": raw_b, "ideas_after": raw_a, "old_plan": sum(len(e["ideas"]) for e in bb),
                     "full": full, "skim": skim, "learn_min": round((full * idea_s + skim * skim_s) / 60, 1), "learn_budget": bud["learn"],
                     "quiz_q": qn, "quiz_min": round(qn * QUIZ_S / 60, 1), "quiz_budget": bud["quiz"],
                     "quiz_uncovered": max(0, full + skim - qn), "junk": junk_n, "left_out": left_out - junk_n, "total_budget": bud.get("total"), "zero": [e["topic"] for e in a if not e["ideas"] and not e.get("skim_ids")],
                     "merged_into": {e["topic"]: e["merged_into"] for e in a if e.get("merged_into")},
                     "notes_full": {e["topic"]: len(e["ideas"]) for e in a},
                     "ws": [p["id"] + (":" + ",".join(p["parts"]) if p["parts"] else "") + ("?" if p["optional"] else "") for p in picks],
                     "ws_min": ws_min})
    return rows
