// Trace the lecture's algorithm: one line per step (what a step is comes with the card). Marked on the server by
// running the lecture's own code line for line (algo_check); the first step that differs is what's taught.
export function mount(el, card, ctx) {
  const n = card.steps_expected || 4;
  el.innerHTML = `<div class="fl-body fl-prompt"></div><div class="fl-tag" style="margin-top:0">One step per line: ${card.step_help || ""}. ${n} step${n === 1 ? "" : "s"}.</div>
    <div class="fl-steps">${Array.from({ length: n }, (_, i) => `<label><span>${i + 1}</span><input class="fl-in fl-mono" data-i="${i}" autocomplete="off" spellcheck="false" aria-label="Step ${i + 1}"></label>`).join("")}</div>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  const ins = [...el.querySelectorAll("input")];
  const draft = (ctx.draft || "").split("\n");
  ins.forEach((x, i) => {
    x.value = draft[i] || "";
    x.oninput = () => { ctx.saveDraft(ins.map((y) => y.value).join("\n")); ctx.changed(); };
    x.onkeydown = (e) => {
      if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); i < n - 1 ? ins[i + 1].focus() : ctx.submit(); }
      if (e.key === "ArrowDown" && i < n - 1) ins[i + 1].focus();
      if (e.key === "ArrowUp" && i > 0) ins[i - 1].focus();
    };
  });
  return {
    getAnswer: () => { const v = ins.map((x) => x.value.trim()); while (v.length && !v[v.length - 1]) v.pop(); return v; },
    ready: () => true,
    focus: () => ins.find((x) => !x.value)?.focus() || ins[0].focus(),
    key: () => false,
    showResult() { ins.forEach((x) => (x.disabled = true)); },
  };
}
