// What does this program print? The key is what it really printed when the card was made (run in the sandbox),
// so marking is instant: line by line, trailing spaces ignored. Ctrl+Enter checks.
export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div><div class="fl-prog"></div>
    <textarea class="fl-ta fl-mono" rows="4" spellcheck="false" placeholder="Exactly what it prints, one line per line" aria-label="Its output"></textarea>
    <div class="fl-tag">Ctrl+Enter checks; Enter is a new line.</div>`;
  ctx.renderMd(card.prompt || "What does this print?", el.querySelector(".fl-prompt"));
  ctx.renderMd("```" + (card.lang || "") + "\n" + (card.program || "") + "\n```", el.querySelector(".fl-prog"));
  const ta = el.querySelector("textarea");
  ta.value = ctx.draft || "";
  ta.oninput = () => { ctx.saveDraft(ta.value); ctx.changed(); };
  ta.onkeydown = (e) => { if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); ctx.submit(); } };
  return {
    getAnswer: () => ta.value,
    ready: () => true,
    focus: () => ta.focus(),
    key: () => false,
    showResult() { ta.readOnly = true; },
  };
}
