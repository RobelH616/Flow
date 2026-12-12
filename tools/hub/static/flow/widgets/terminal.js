// One command line. The card's setup script builds a few files in a throwaway folder; the command runs there in
// the WSL sandbox (no network, no Windows drives) and what it prints is compared with what the right command
// prints, so any command that gives the same output is right. Enter runs it.
// (A live terminal would need pywinpty; the student chose not to install it, so this is the "type the command" form.)
export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <details class="fl-schema"><summary>The folder it runs in (setup)</summary><pre class="fl-mono"></pre></details>
    <div class="fl-term"><span class="fl-ps1">$</span><input class="fl-mono" spellcheck="false" autocomplete="off" aria-label="Your command"></div>
    <div class="fl-tag">Any command that prints the same output counts. Enter runs it in the sandbox.</div>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  el.querySelector("pre").textContent = card.setup || "(an empty folder)";
  const x = el.querySelector("input");
  x.value = ctx.draft || "";
  x.oninput = () => { ctx.saveDraft(x.value); ctx.changed(); };
  x.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (!e.repeat) ctx.submit(); } };
  return {
    getAnswer: () => x.value.trim(),
    ready: () => !!x.value.trim(),
    focus: () => x.focus(),
    key: () => false,
    showResult() { x.readOnly = true; },
  };
}
