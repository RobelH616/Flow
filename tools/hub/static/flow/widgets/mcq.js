// Multiple choice from the verified bank (marked on the server by bank.mark; the page never has the answer).
// Keys: 1-4 or A-D pick an option; Enter submits (handled by the player).
const LETTERS = ["A", "B", "C", "D"];

export function mount(el, card, ctx) {
  const q = card.public;
  let choice = "";
  el.innerHTML = `<div class="fl-body fl-stem"></div><div class="fl-opts" role="radiogroup" aria-label="Options">${LETTERS.filter((L) => q.options[L] !== undefined)
    .map((L, i) => `<button class="fl-opt" role="radio" aria-checked="false" data-l="${L}"><span class="k">${i + 1}</span><span class="t"></span></button>`).join("")}</div>`;
  ctx.renderMd(q.stem, el.querySelector(".fl-stem"));
  el.querySelectorAll(".fl-opt").forEach((b) => {
    const t = b.querySelector(".t");
    ctx.renderMd(q.options[b.dataset.l], t);
    t.querySelectorAll("p").forEach((p) => (p.style.margin = 0));
    b.onclick = () => pick(b.dataset.l);
  });
  function pick(L) {
    choice = L;
    el.querySelectorAll(".fl-opt").forEach((b) => { const on = b.dataset.l === L; b.classList.toggle("sel", on); b.setAttribute("aria-checked", on); });
    ctx.changed();
  }
  return {
    getAnswer: () => choice,
    ready: () => !!choice,
    focus: () => el.querySelector(".fl-opt")?.focus(),
    key(e) {
      const k = e.key.toUpperCase();
      const i = "1234".indexOf(k);   // numbers only: S, E, W, D mean something else on explain cards
      if (i >= 0 && q.options[LETTERS[i]] !== undefined) { pick(LETTERS[i]); return true; }
      return false;
    },
    showResult(fb) {
      el.querySelectorAll(".fl-opt").forEach((b) => {
        b.disabled = true;
        if (b.dataset.l === fb.answer) b.classList.add("right");
        else if (b.dataset.l === choice) b.classList.add("wrong");
      });
    },
  };
}
