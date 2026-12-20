// Put the lines in order (Parsons): lines copied from the lecture page, shown shuffled. Drag them, or use the
// keyboard: ↑/↓ choose a line, Alt+↑/↓ move it. Marked on the server against the page's order.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// With card.divider (Practice: lines from the lecture code plus 1-2 that don't belong) a divider sits at the end:
// lines dragged below it aren't used. Marked by running the code, so any order that works is right.
const DIV = "\u0000divider";

export function mount(el, card, ctx) {
  let lines = card.lines.slice();
  if (card.divider) lines.push(DIV);
  const saved = (ctx.draft || "").split("\n").map((l) => (l === "<divider>" ? DIV : l));
  if (saved.length === lines.length && saved.every((l) => lines.includes(l))) lines = saved;
  let at = 0, drag = -1;
  el.innerHTML = `<div class="fl-body fl-prompt"></div><ol class="fl-parsons" role="listbox" aria-label="Lines to put in order"></ol>
    <div class="fl-tag">Drag the lines into order, or ↑/↓ to choose a line and Alt+↑/↓ to move it.</div>`;
  ctx.renderMd(card.prompt || "Put these lines in order.", el.querySelector(".fl-prompt"));
  const list = el.querySelector("ol");
  const draw = () => {
    list.innerHTML = lines.map((l, i) => l === DIV
      ? `<li draggable="true" role="option" tabindex="-1" aria-selected="${i === at}" class="fl-pdiv ${i === at ? "at" : ""}" data-i="${i}">── not used: lines below here ──</li>`
      : `<li draggable="true" role="option" tabindex="-1" aria-selected="${i === at}" class="${i === at ? "at" : ""}" data-i="${i}"><code>${esc(l)}</code></li>`).join("");
    list.querySelectorAll("li").forEach((li) => {
      const i = +li.dataset.i;
      li.onclick = () => { at = i; draw(); list.children[at].focus(); };
      li.ondragstart = (e) => { drag = i; e.dataTransfer.effectAllowed = "move"; };
      li.ondragover = (e) => e.preventDefault();
      li.ondrop = (e) => { e.preventDefault(); if (drag >= 0 && drag !== i) move(drag, i); drag = -1; };
    });
  };
  const move = (from, to) => {
    const [x] = lines.splice(from, 1);
    lines.splice(to, 0, x);
    at = to; ctx.saveDraft(lines.map((l) => (l === DIV ? "<divider>" : l)).join("\n")); ctx.changed(); draw(); list.children[at]?.focus();
  };
  draw();
  return {
    getAnswer: () => (card.divider ? lines.slice(0, lines.indexOf(DIV)) : lines.slice()),
    ready: () => true,
    focus: () => list.children[at]?.focus(),
    key(e) {
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return false;
      const to = e.key === "ArrowUp" ? at - 1 : at + 1;
      if (to < 0 || to >= lines.length) return true;
      if (e.altKey) move(at, to); else { at = to; draw(); list.children[at].focus(); }
      return true;
    },
    showResult() { list.querySelectorAll("li").forEach((li) => (li.draggable = false)); },
  };
}
