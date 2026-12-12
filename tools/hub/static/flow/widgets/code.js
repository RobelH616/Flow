// Write a small function. The starter file is given; the answer runs against hidden tests in the WSL sandbox
// (no network, no Windows drives), so the mark arrives in the tray a second or two later.
// Tab indents (Shift+Tab to leave the box), Ctrl+Enter checks.
const LABEL = { c: "C", haskell: "Haskell", python: "Python", bash: "Bash" };

export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <div class="fl-tag" style="margin:0 0 6px">${LABEL[card.lang] || card.lang} · runs against hidden tests in the sandbox · Ctrl+Enter checks</div>
    <textarea class="fl-ta fl-mono fl-code" rows="${Math.min(18, Math.max(6, (card.starter || "").split("\n").length + 3))}" spellcheck="false" aria-label="Your code"></textarea>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  const ta = el.querySelector("textarea");
  ta.value = ctx.draft || card.starter || "";
  ta.oninput = () => { ctx.saveDraft(ta.value); ctx.changed(); };
  ta.onkeydown = (e) => {
    if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); ctx.submit(); return; }
    if (e.key === "Tab" && !e.shiftKey) {
      e.preventDefault();
      const a = ta.selectionStart;
      ta.setRangeText("    ", a, ta.selectionEnd, "end");
      ta.oninput();
    }
  };
  return {
    getAnswer: () => ta.value,
    ready: () => ta.value.trim() !== (card.starter || "").trim(),
    focus: () => ta.focus(),
    key: () => false,
    showResult() { ta.readOnly = true; },
  };
}
