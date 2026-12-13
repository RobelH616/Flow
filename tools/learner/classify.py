"""Why a mistake happened (§8d.2), which decides what comes next. Pure: `classify(m, items, idea_state=None)`.

  misconception  a wrong belief (a named slug from the grader / a bank trap, held with confidence or seen before;
                 or the same mistake reopened twice)            -> a refutation card that quotes your answer
  missing        never knew it (blank, recall, never taught, a guess that scored 0)  -> a short re-teach
  procedural     the method went wrong (method / notation / incomplete / code, off-by-one, half marks)
                                                                 -> a worked example, then a faded one
  slip           a careless error on something you have shown you know  -> a chip only; one retest tomorrow
  fragile        right, but a guess                              -> a retest later (no Gaps line)
"""
from __future__ import annotations

CLASSES = ("misconception", "missing", "procedural", "slip", "fragile")
SLIP_CATS = {"calculation", "misread"}
SLIP_PATTERNS = {"arithmetic-slip", "misread", "time-pressure"}
PROC_CATS = {"method", "notation", "incomplete", "code-logic", "code-edge", "code-memory"}
PROC_PATTERNS = {"off-by-one", "sign-error", "order-direction", "edge-case", "precedence"}


def _prior_mastery(m: dict, items: list[dict], idea_state: dict | None) -> bool:
    """Shown they know it: right on an earlier day, or right at least twice before."""
    st = idea_state or {}
    if st.get("checked") and str(st["checked"])[:10] < m.get("date", ""):
        return True
    if (st.get("ok") or 0) >= 2:
        return True
    return False


def classify(m: dict, items: list[dict], idea_state: dict | None = None) -> tuple[str, str]:
    if m.get("class") == "fragile":
        return "fragile", m.get("class_src", "rule")
    if (m.get("reopen_count") or 0) >= 2:
        return "misconception", "upgrade"
    slug = m.get("misconception") or ""
    hc = bool(m.get("hc")) or m.get("confidence") == "sure"
    known = slug and any(i.get("misconception") == slug and i.get("id") != m.get("id") for i in items)
    if slug and (hc or known):
        return "misconception", "rule"
    mine = (m.get("mine") or "").strip().lower()
    taught = (idea_state or {}).get("taught") or (idea_state or {}).get("state") in ("taught", "learned", "retired")
    if not mine or mine in ("(no answer)", "(didn't recall it)", "i don't know", "idk") or m.get("category") == "recall" \
            or (idea_state is not None and not taught) or (m.get("confidence") == "guess" and not m.get("score")):
        return "missing", "rule"
    if (m.get("category") in SLIP_CATS or m.get("pattern") in SLIP_PATTERNS) and _prior_mastery(m, items, idea_state):
        return "slip", "rule"
    if m.get("category") in PROC_CATS or m.get("pattern") in PROC_PATTERNS or m.get("half"):
        return "procedural", "rule"
    et = m.get("error_type") or ""
    if et in CLASSES:
        return et, "grader"
    if et == "unclear":
        return "missing", "grader"
    if slug:
        return "misconception", "grader"
    return ("missing" if m.get("category") == "concept" and not slug else "procedural"), "rule"
