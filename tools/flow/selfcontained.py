"""Every card makes sense on its own: it names its topic and idea in the prompt, and what it refers to ("the diagram",
"the example above", a lone formula) is shown on the card or the prompt is replaced by a self-contained one.
No AI calls: slides come from the coverage anchors (or the pack's cited page), examples from the note."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

DANGLING = re.compile(
    r"\b(?:the above|above|the example|this example|that example|the diagram|this diagram|the figure|this figure|"
    r"the table|this table|the picture|the circuit|the graph|the tree|as shown|shown (?:above|below|here)|as before|"
    r"as above|the following|what does it do|(?:does|is|are|do|can|will|would) (?:it|this|that|these|those)\b|"
    r"\b(?:this|that|these|those)(?= (?:is|are|does|do|means|gives|returns|expression|formula|code|program|rule|law)\b)|"
    r"(?:of|in|for|about|with|from) (?:it|this|that)\b)", re.I)
VISUAL = re.compile(r"diagram|figure|table|picture|image|circuit|graph|tree|as shown|shown (?:above|below|here)|illustrat", re.I)
EXAMPLE = re.compile(r"the example|this example|that example|example above|as before|as above|the above|above", re.I)
_WORDS = re.compile(r"[A-Za-z]{3,}")


def _plain(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\*\*|`", "", str(s or ""))).strip()


def concept_of(idea: dict) -> str:
    from . import cards
    return cards._concept(idea)


def prompt_of(card: dict) -> str:
    return _plain(card.get("prompt") or (card.get("public") or {}).get("stem") or "")


def problems(prompt: str, concept: str = "") -> list[str]:
    """What is wrong with a prompt read on its own (empty list = fine)."""
    p = _plain(prompt)
    out = []
    if DANGLING.search(p):
        out.append("dangling")
    if len(_WORDS.findall(re.sub(r"\{\{\d+\}\}|\\[a-z]+", " ", p))) < 4:
        out.append("fragment")
    if concept and not _names(p, concept):
        out.append("unnamed")
    return out


def _names(prompt: str, concept: str) -> bool:
    low = prompt.lower()
    c = _plain(concept).lower()
    if c in low:
        return True
    ws = [w for w in re.findall(r"[a-z]{4,}", c)]
    return bool(ws) and sum(w[:5] in low for w in ws) * 2 >= len(ws)


def example_parts(idea: dict, note_text: str) -> dict | None:
    """A worked-example idea, from the note itself: its givens, each computed step (lhs, answer, whole line) and the
    whole example as markdown. Never cut, never AI."""
    if idea.get("where") != "example" and not str(idea.get("label", "")).startswith("Worked example"):
        return None
    key = re.sub(r"\s+", " ", re.sub(r"[`*#]", "", re.sub(r"^Worked example:\s*", "", idea.get("label", "")))).strip()[:40].lower()
    lines = note_text.splitlines()
    at = next((k for k, l in enumerate(lines) if key and re.sub(r"\s+", " ", re.sub(r"[`*#]", "", l)).strip().lower().startswith(key)), -1)
    if at < 0:
        return None
    block = [lines[at]]
    for l in lines[at + 1:]:
        if not l.strip() or l.startswith("#"):
            break
        block.append(l)
    givens = [l.strip() for l in block if not re.match(r"\s*([-*+]|\d+[.)])\s", l)]
    steps = []
    for l in block:
        m = re.match(r"\s*(?:[-*+]|\d+[.)])\s+(.*)", l)
        if not m:
            continue
        body = m.group(1).strip().strip("$").strip()
        parts, depth, cur = [], 0, ""
        for ch in body:
            depth += (ch == "{") - (ch == "}")
            if ch == "=" and depth == 0:
                parts.append(cur.strip()); cur = ""
            else:
                cur += ch
        parts.append(cur.strip())
        if len(parts) >= 2 and parts[0] and parts[-1]:
            steps.append({"ask": parts[0], "answer": parts[-1], "line": l.strip()})
    return {"givens": " ".join(givens), "steps": steps, "full": "\n".join(givens + [""] + [l.strip() for l in block if l.strip() not in givens])}


def summary_of(idea: dict, note_text: str = "", reveal: bool = False) -> str:
    """The idea's one-sentence summary, in full from the note (never cut with an ellipsis)."""
    from . import cards
    ex = example_parts(idea, note_text) if note_text else None
    if ex:   # a worked example: the givens (a question hides the steps), or all of it on a card that only teaches
        return ex["full"] if reveal else ex["givens"]
    s = _plain(cards.full_text(idea["label"], note_text) if note_text else idea["label"])
    s = re.sub(r"^[^:]{1,40}:\s*", "", s) if re.match(r"^(?:why it works|example|note|key idea|the idea|in short)\s*:", s, re.I) else s
    return s


def earlier_text(idea: dict, note_text: str) -> str:
    """The worked example / formula the idea belongs to: the note's own example lines next to the idea, else its statement."""
    lines = note_text.splitlines()
    lab = _plain(idea["label"])[:40].lower()
    at = next((k for k, l in enumerate(lines) if lab and lab in _plain(l).lower()), -1)
    if at >= 0:
        near = [l for l in lines[at + 1:at + 12] + lines[max(0, at - 4):at] if lab not in _plain(l).lower() and len(_plain(l)) > 12]
        for pat in (r"example|e\.g\.|worked", r"=|≡|⇒|`"):
            hit = next((l for l in near if re.search(pat, l, re.I)), None)
            if hit:
                return _plain(re.sub(r"^\s*[-*]\s+", "", hit))
    return summary_of(idea, note_text)


def figure_for(vault: Path, module: str, idea: dict, entry: dict | None = None, pack_src: dict | None = None) -> dict:
    """A slide page to show: the coverage anchor (or the pack's cited page). Never an AI call."""
    from . import reader
    refs: list[tuple[str, int]] = []
    try:
        cov = reader._cov(vault, module)
        topic = (entry or {}).get("topic") or idea.get("topic", "")
        for s in cov.get("topics", {}).get(topic, {}).get("slides", []):
            if idea["id"] in s.get("ideas", []):
                refs.append((s["path"], int(s["page"])))
    except Exception:
        pass
    refs += [(r["path"], int(r["page"])) for r in idea.get("slide_refs", [])]
    if pack_src and pack_src.get("path") and pack_src.get("page"):
        refs.append((pack_src["path"], int(pack_src["page"])))
    for path, page in refs:
        if reader._slide_ok(vault, path):
            return {"label": f"Slide p.{page}", "png": f"/api/flow/slide.png?path={quote(path)}&page={page}&w=900&crop=1",
                    "pdf": f"/file/{quote(path)}#page={page}", "path": path, "page": page}
    if refs:
        path, page = refs[0]
        return {"missing": True, "label": f"Diagram in the lecture: press O ({Path(path).name} p.{page})", "path": path, "page": page}
    return {"missing": True, "label": "Diagram in the lecture: press O (open the Source)"}


def make_self_contained(card: dict, idea: dict, vault: Path, module: str, entry: dict | None, note_text: str = "",
                        pack_src: dict | None = None) -> dict:
    """Name the idea in the prompt, attach what it refers to, add the context line; fall back to 'Explain X'."""
    from . import cards
    concept = concept_of(idea)
    summ = summary_of(idea, note_text)
    p = prompt_of(card)
    ctx = dict(card.get("ctx") or {}) | {"concept": concept, "summary": summ}
    ex = example_parts(idea, note_text) if note_text else None
    if ex:
        ctx["full"] = ex["full"]
    bad = problems(p if card.get("type") != "cloze" else (p or "Fill the gaps"), concept) if card.get("type") != "cloze" else []
    if card.get("type") == "cloze":   # the sentence itself is the question: it only needs naming
        card["prompt"] = f"{concept}: fill the gap{'s' if len(card.get('blanks') or []) > 1 else ''}."
        card["ctx"] = ctx
        return card
    fixed = p
    if "dangling" in bad or "fragment" in bad:
        vis = bool(VISUAL.search(p))
        if vis:
            ctx["figure"] = figure_for(vault, module, idea, entry, pack_src)
        if (EXAMPLE.search(p) or not vis) and not ctx.get("earlier"):
            ctx["earlier"] = earlier_text(idea, note_text)
        if "fragment" in bad and not vis and len(_WORDS.findall(summ)) < 3:
            bad.append("unfixable")
        if "dangling" in bad and not ctx.get("figure") and not ctx.get("earlier"):
            bad.append("unfixable")
    if "unfixable" in bad or (len(_WORDS.findall(summ)) >= 3 and "fragment" in bad and not ctx.get("earlier")):
        fixed = f"Explain {concept} in one sentence."
        card |= {"type": "written", "expected": summ, "key_points": [summ], "prompt": fixed}
        card.pop("public", None)
        ctx.pop("earlier", None); ctx.pop("figure", None)
    elif fixed and not _names(fixed, concept):
        fixed = f"{concept}: {fixed[0].lower() + fixed[1:] if fixed[:2].isalpha() and not fixed[:2].isupper() else fixed}"
    if fixed != p:
        if card.get("public") and card["public"].get("stem"):
            card["public"] = card["public"] | {"stem": fixed}
        else:
            card["prompt"] = fixed
    card["ctx"] = ctx
    return card


def audit(vault: Path, modules=("Mathematics A", "Imperative and Functional Programming")) -> dict:
    """Run the checker over the cached card packs (no Claude calls). Counts prompts that read badly on their own and
    how many the deterministic fixer repairs (naming / attaching / 'Explain X in one sentence')."""
    import json
    from . import ideas as ideas_mod
    res = {"cards": 0, "failed": 0, "fixed": 0, "need_ai": 0, "examples": []}
    for m in modules:
        try:
            entries = {e["topic"]: e for e in ideas_mod.module_ideas(vault, m)}
        except Exception:
            entries = {}
        for f in sorted((vault / ".hub" / "flow" / "cards" / m).glob("*.json")):
            pack = json.loads(f.read_text(encoding="utf-8"))
            e = entries.get(pack.get("topic", ""))
            byid = {i["id"]: i for i in (e or {}).get("ideas", [])}
            for iid, c in pack.get("ideas", {}).items():
                idea = byid.get(iid) or {"id": iid, "topic": pack.get("topic", ""), "label": "", "terms": []}
                for k in c.get("checks", []):
                    res["cards"] += 1
                    before = prompt_of(k)
                    if not problems(before, concept_of(idea)):
                        continue
                    res["failed"] += 1
                    after = make_self_contained({"type": "written", "prompt": before, "expected": k.get("expected", "")},
                                                idea, vault, m, e, "", c.get("source"))
                    ok = not any(p for p in problems(prompt_of(after), concept_of(idea)) if p != "dangling") and (
                        "dangling" not in problems(prompt_of(after), concept_of(idea)) or after["ctx"].get("figure") or after["ctx"].get("earlier"))
                    res["fixed" if ok else "need_ai"] += 1
                    if len(res["examples"]) < 8:
                        res["examples"].append((before, prompt_of(after), after["ctx"].get("earlier") or after["ctx"].get("figure")))
    return res


def idea_name(idea: dict) -> str:
    """What an idea is called on screen. The stored label (its id depends on it) may be a worked example's first 140
    characters, cut mid-maths: show the topic's name instead, and never end inside $...$."""
    lab = str(idea.get("label", ""))
    if idea.get("where") == "example" or lab.startswith("Worked example"):
        return f"{idea.get('topic', '')}: computing with the example"
    if len(re.findall(r"(?<!\\)\$", lab)) % 2:
        lab = lab[:[m.start() for m in re.finditer(r"(?<!\\)\$", lab)][-1]].rstrip(" ,;:") + "…"
    return lab
