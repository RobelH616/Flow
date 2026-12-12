// Fill in the blanks: a sentence from the lecture page with {{1}}, {{2}}.. replaced by inputs. Marked on the server
// (flow/answers.py), every blank against the words removed. Tab moves between blanks, Enter checks.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function mount(el, card, ctx) {
  const parts = String(card.text || "").split(/(\{\{\d+\}\})/);
  el.innerHTML = `<div class="fl-body fl-prompt"></div><div class="fl-body fl-cloze">${parts.map((p) => {
    const m = p.match(/^\{\{(\d+)\}\}$/);
    return m ? `<input class="fl-blank" data-i="${+m[1] - 1}" aria-label="Blank ${m[1]}" autocomplete="off" spellcheck="false">` : esc(p);
  }).join("")}</div>`;
  ctx.renderMd(card.prompt || "Fill in the blanks.", el.querySelector(".fl-prompt"));
  const inputs = [...el.querySelectorAll(".fl-blank")].sort((a, b) => a.dataset.i - b.dataset.i);
  const draft = (ctx.draft || "").split("\n");
  inputs.forEach((x, i) => {
    x.value = draft[i] || "";
    const fit = () => (x.style.width = `${Math.max(6, x.value.length + 2)}ch`);
    fit();
    x.oninput = () => { fit(); ctx.saveDraft(inputs.map((y) => y.value).join("\n")); ctx.changed(); };
    x.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (!e.repeat) ctx.submit(); } };
  });
  return {
    getAnswer: () => inputs.map((x) => x.value.trim()),
    ready: () => true,
    focus: () => inputs[0]?.focus(),
    key: () => false,
    showResult() { inputs.forEach((x) => (x.disabled = true)); },
  };
}
