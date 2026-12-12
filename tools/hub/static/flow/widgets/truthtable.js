// Truth table: the input columns are filled in (in the order of `vars`, counting up in binary); the student
// fills the output column. Click a cell or press 0/1 (the cell moves down). Key computed by verify_math.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function mount(el, card, ctx) {
  const vars = card.vars?.length ? card.vars : [...new Set((card.expression.match(/[a-z]/g) || []))].sort();
  const n = 2 ** vars.length;
  const out = (ctx.draft || "").split("").filter((c) => c === "0" || c === "1");
  while (out.length < n) out.push("");
  let at = Math.max(0, out.indexOf(""));
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <table class="fl-tt"><thead><tr>${vars.map((v) => `<th>${esc(v)}</th>`).join("")}<th class="o">${esc(card.expression)}</th></tr></thead>
    <tbody>${Array.from({ length: n }, (_, r) => `<tr>${vars.map((_, i) => `<td>${(r >> (vars.length - 1 - i)) & 1}</td>`).join("")}
      <td class="o"><button class="fl-cell" data-r="${r}" aria-label="Row ${r + 1} output"></button></td></tr>`).join("")}</tbody></table>
    <div class="fl-tag">Click a cell or type 0 / 1; arrow keys move.</div>`;
  ctx.renderMd(card.prompt || `Fill in the output column of ${card.expression}.`, el.querySelector(".fl-prompt"));
  const cells = [...el.querySelectorAll(".fl-cell")];
  const draw = () => cells.forEach((c, r) => { c.textContent = out[r] || "·"; c.classList.toggle("at", r === at); });
  const set = (r, v) => { out[r] = v; ctx.saveDraft(out.map((x) => x || "-").join("")); ctx.changed(); };
  cells.forEach((c, r) => (c.onclick = () => { at = r; set(r, out[r] === "1" ? "0" : "1"); draw(); }));
  draw();
  return {
    getAnswer: () => out.map((x) => x || "0"),
    ready: () => out.every((x) => x !== ""),
    focus: () => cells[at]?.focus(),
    key(e) {
      if (e.key === "0" || e.key === "1") { set(at, e.key); at = Math.min(n - 1, at + 1); draw(); cells[at].focus(); return true; }
      if (e.key === "ArrowDown") { at = Math.min(n - 1, at + 1); draw(); cells[at].focus(); return true; }
      if (e.key === "ArrowUp") { at = Math.max(0, at - 1); draw(); cells[at].focus(); return true; }
      return false;
    },
    showResult() { cells.forEach((c) => (c.disabled = true)); },
  };
}
