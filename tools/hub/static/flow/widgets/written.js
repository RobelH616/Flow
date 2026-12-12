// "Explain in one or two sentences": graded on the server by flow/grade.py (two quick votes, a third if they
// disagree). Enter submits, Shift+Enter is a new line; the mic (voice.js, on this PC) types for you.
export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <textarea class="fl-ta" rows="3" placeholder="Your answer, in your own words…" aria-label="Your answer"></textarea>
    <div class="fl-row" style="display:flex;justify-content:flex-end;margin-top:6px"><span class="mic-slot"></span></div>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  const ta = el.querySelector("textarea");
  if (ctx.draft) ta.value = ctx.draft;
  ta.oninput = () => { ctx.saveDraft(ta.value); ctx.changed(); };
  ta.onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ctx.submit(); }
    if (e.key === "Escape") ta.blur();
  };
  try { if (window.attachMic) window.attachMic(el.querySelector(".mic-slot"), ta, { hint: ctx.module || "" }); } catch {}
  return {
    getAnswer: () => ta.value.trim(),
    ready: () => true,                       // an empty answer is allowed: it's marked 0 and shows the answer
    focus: () => ta.focus(),
    key: () => false,
    showResult() { ta.disabled = true; },
  };
}
