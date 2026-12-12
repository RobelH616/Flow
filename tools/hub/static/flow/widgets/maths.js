// Maths and Boolean answers typed as text, with a live preview. Marked on the server by equivalence (maths:
// math_equiv / sympy; Boolean: verify_math, every row of the truth table), so any equal form is right.
// Boolean answers use the lectures' notation: a'b + c (' = not, juxtaposition = and, + = or).
export function mount(el, card, ctx) {
  const bool = card.type === "boolean";
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <input class="fl-in fl-mono" aria-label="Your answer" autocomplete="off" spellcheck="false"
      placeholder="${bool ? "e.g. a'b + c" : "e.g. 3/4, 2x + 1, {1, 2}"}">
    <div class="fl-preview" aria-live="polite"></div>
    <div class="fl-tag">${bool ? "' is NOT, writing letters together is AND, + is OR." : "Any equal form counts, unless the question asks for a form."}${card.form ? ` Give it as: ${card.form.replace(/_/g, " ")}.` : ""}</div>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  const x = el.querySelector("input"), pv = el.querySelector(".fl-preview");
  x.value = ctx.draft || "";
  const preview = () => {
    if (bool || !x.value.trim() || !window.katex) { pv.textContent = ""; return; }
    const tex = x.value.replace(/\*\*/g, "^").replace(/\*/g, "\\cdot ").replace(/sqrt\(([^)]*)\)/g, "\\sqrt{$1}")
      .replace(/(\d+)\s*\/\s*(\d+)/g, "\\frac{$1}{$2}");
    try { window.katex.render(tex, pv, { throwOnError: false }); } catch { pv.textContent = ""; }
  };
  preview();
  x.oninput = () => { preview(); ctx.saveDraft(x.value); ctx.changed(); };
  x.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (!e.repeat) ctx.submit(); } };
  return {
    getAnswer: () => x.value.trim(),
    ready: () => true,
    focus: () => x.focus(),
    key: () => false,
    showResult() { x.disabled = true; },
  };
}
