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
IDEA_SIM_IN = 0.60     # duplicate ideas between notes of one cluster
IDEA_SIM_ACROSS = 0.97  # ... between different notes of one lecture
DEFAULTS = {"spoon_min": 20, "quiz_min": 10, "quiz_max": 12, "quiz_min_q": 8, "skim_cap": 25}

_W = re.compile(r"[a-z0-9]+")
_memo: dict = {}


def on(vault: Path) -> bool:
    from . import planner
    return str(planner.settings(vault)["study"].get("unit", "lecture")) == "lecture"


def cfg(vault: Path) -> dict:
    from . import planner
    return DEFAULTS | (planner.settings(vault)["study"].get("lecture") or {})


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
    hit = _memo.get("dups")
    if hit and hit[0] == key:
        return hit[1]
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
        groups_: list[list[int]] = []   # each idea joins the first group whose FIRST idea it matches (no chaining)
        for a in range(len(flat)):
            for gr in groups_:
                b = gr[0]
                if flat[a][0] == flat[b][0] or any(flat[a][0] == flat[x][0] for x in gr):
                    continue
                if _jac(bag[a], bag[b]) < 0.3:
                    continue
                need = IDEA_SIM_IN if where[flat[a][0]] == where[flat[b][0]] else IDEA_SIM_ACROSS
                if sim(flat[a][1]["label"], flat[b][1]["label"]) >= need:
                    gr.append(a)
                    break
            else:
                groups_.append([a])
        g = {k: [flat[x][1]["id"] for x in gr] for k, gr in enumerate(groups_)}
        out[lec] = {"clusters": [[es[k]["topic"] for k in c] for c in cl if len(c) > 1],
                    "dups": [ids for ids in g.values() if len(ids) > 1]}
    _memo["dups"] = (key, out)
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
    groups = _dup_groups(base)
    owner = {i["id"]: e for e in base for i in e["ideas"]}
    drop: set[str] = set()
    for lec, g in groups.items():
        for ids in g["dups"]:
            def score(iid):
                e = owner[iid]
                idea = next(i for i in e["ideas"] if i["id"] == iid)
                return (_progress(sti.get(iid)), _cached(vault, module, e, iid), min(len(idea["label"]), 400))
            keep = max(ids, key=score)
            drop |= {iid for iid in ids if iid != keep}
    out = []
    for e in base:
        left = [i for i in e["ideas"] if i["id"] not in drop]
        e2 = e | {"ideas": left, "raw_ideas": len(e["ideas"]), "dup_ideas": len(e["ideas"]) - len(left)}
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


def merged_notes(vault: Path, module: str) -> dict[str, list[str]]:
    """{surviving topic: the notes merged into it} (for the Topics drawer)."""
    from . import triage
    return {e["topic"]: e["merged"] for e in triage.entries(vault, module) if e.get("merged")}


# ---------------------------------------------------------------- the lecture's budget
def _taught(rec: dict | None) -> bool:
    from . import taught
    return taught.is_taught(rec)


def trim(vault: Path, module: str, entries: list[dict], sti: dict, items: list[dict], open_ideas: set[str]) -> list[dict]:
    """Per lecture: ideas already taught stay (and are tested in the quiz, not re-taught); of the rest as many as fit in
    spoon_min minutes (idea_s each, the other ideas skimmed at skim_s) and in quiz_max questions are kept; the rest defer."""
    from . import cards, planner, triage
    c = cfg(vault)
    st = planner.settings(vault)["study"]
    idea_s, skim_s = float(st.get("fast_idea_s", 80)), float(st.get("skim_s", 12))
    by: dict[str, list[dict]] = {}
    for e in entries:
        by.setdefault(e.get("lecture", ""), []).append(e)
    keep_ids: set[str] = set()
    skim_ok: set[str] = set()
    for lec, es in by.items():
        if any((sti.get(i["id"]) or {}).get("state", "new") != "new" for e in es for i in e["ideas"] + list(e.get("deferred_ideas", []))):
            for e in es:   # a lecture you are already in keeps its plan (only the duplicates went)
                keep_ids.update(i["id"] for i in e["ideas"])
                skim_ok.update(i["id"] for i in e.get("deferred_ideas", []))
            continue
        pool = []   # (priority, order, entry, idea) of the ideas still to teach
        n_done = 0
        order = 0
        for e in es:
            for i in e["ideas"] + list(e.get("deferred_ideas", [])):
                order += 1
                rec = sti.get(i["id"])
                if (rec or {}).get("taught_depth") == "skim":   # already skimmed: stays out
                    continue
                if _taught(rec) or (rec or {}).get("state") in ("learned", "retired"):
                    n_done += 1
                    keep_ids.add(i["id"])
                else:
                    pool.append((triage._prio(i, bool(cards.bank_for(items, e["topic"], i)), i["id"] in open_ideas), order, i))
        n = len(pool)
        cap_k = max(3, c["quiz_max"] - n_done)   # the one quiz asks every kept idea once
        k = 0
        for kk in range(min(n, cap_k), -1, -1):   # the most full ideas that still fit the lecture's minutes
            if kk * idea_s + min(n - kk, c["skim_cap"]) * skim_s <= c["spoon_min"] * 60:
                k = kk
                break
        ranked = [p[2]["id"] for p in sorted(pool, key=lambda p: (p[0], p[1]))]
        keep_ids.update(ranked[:k])
        skim_ok.update(ranked[k:k + c["skim_cap"]])   # the next few are skimmed (claim only); the rest wait in the Topics drawer
    # an idea you brought back from the drawer stays
    out = []
    for e in entries:
        und = set((((sti.get("__topics") or {}).get(f"{module}|{e['topic']}") or {}).get("undefer")) or [])
        allx = e["ideas"] + list(e.get("deferred_ideas", []))
        kept = [i for i in allx if i["id"] in keep_ids or i["id"] in und]
        defer = [i for i in allx if i not in kept]
        out.append(e | {"ideas": kept, "deferred_ideas": defer, "skim_ids": [i["id"] for i in defer if i["id"] in skim_ok]})
    return out


# ---------------------------------------------------------------- the quiz
def lecture_entries(entries: list[dict], lecture: str) -> list[dict]:
    return [e for e in entries if e.get("lecture") == lecture]


def quiz_ids(entries: list[dict], sti: dict, rng, cap: int) -> list[list[str]]:
    """[[topic, idea id]]: every kept examinable idea of the lecture's entries once (if more than `cap`, the unchecked and
    missed ones first), in mixed order."""
    pairs = [(e["topic"], i["id"]) for e in entries for i in e["ideas"] if not i.get("nonexam")]
    pairs.sort(key=lambda p: (bool((sti.get(p[1]) or {}).get("checked")), -((sti.get(p[1]) or {}).get("misses") or 0)))
    pairs = pairs[:cap] if cap and len(pairs) > cap else pairs
    rng.shuffle(pairs)
    return [list(p) for p in pairs]


# ---------------------------------------------------------------- the report
def report(vault: Path, module: str) -> list[dict]:
    """Per lecture: notes, raw ideas, ideas after the merge, and the planned (budgeted) ideas before and after."""
    from . import ideas, planner, triage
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
    merged = merge(vault, module, base, sti)
    q0 = planner.q_exp(vault, module, base, items)
    before = triage.compute(vault, module, base, q0, items, sti, open_ideas, st.get("topics"))
    q1 = planner.q_exp(vault, module, merged, items)
    mid = triage.compute(vault, module, merged, q1, items, sti, open_ideas, st.get("topics"))
    after = trim(vault, module, mid, sti | {"__topics": st.get("topics") or {}}, items, open_ideas)
    c = cfg(vault)
    idea_s, skim_s = float(planner.settings(vault)["study"].get("fast_idea_s", 80)), float(planner.settings(vault)["study"].get("skim_s", 12))
    rows = []
    lecs = list(dict.fromkeys(e["lecture"] for e in base))
    for lec in lecs:
        b = [e for e in base if e["lecture"] == lec]
        m_ = [e for e in merged if e["lecture"] == lec]
        bb = [e for e in before if e["lecture"] == lec]
        aa = [e for e in after if e["lecture"] == lec]
        taught_ = sum(1 for e in aa for i in e["ideas"] if _taught(sti.get(i["id"])))
        new = sum(1 for e in aa for i in e["ideas"] if not _taught(sti.get(i["id"])))
        skim = sum(len(e.get("skim_ids", [])) for e in aa)
        rows.append({"lecture": lec, "notes_before": len(b), "notes_after": sum(1 for e in m_ if not e.get("cluster")),
                     "raw_before": sum(len(e["ideas"]) for e in b), "raw_after": sum(len(e["ideas"]) for e in m_),
                     "plan_before": sum(len(e["ideas"]) for e in bb), "plan_after": sum(len(e["ideas"]) for e in aa),
                     "spoon_ideas": new, "skimmed": skim, "tested": taught_ + new,
                     "spoon_min": round((new * idea_s + skim * skim_s) / 60, 1)})
    return rows
