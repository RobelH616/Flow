// Find inside Flow (Ctrl+K): ideas, notes, lecture pages and work, every link staying inside Flow.
// Typing ">" lists every action with its key (a small command palette).
import { KEYMAP } from "./keys.js";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

export function createFind({ actions = {} } = {}) {
  const el = document.createElement("div");
  el.className = "fl-find"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Find");
  el.innerHTML = `<div class="fl-findbox"><input class="fl-in" placeholder="Find ideas, notes, slides… (type > for actions)" aria-label="Find">
    <div class="fl-findres" role="listbox"></div><div class="fl-hint">↑↓ choose · Enter open · Esc close</div></div>`;
  const inp = el.querySelector("input"), res = el.querySelector(".fl-findres");
  let items = [], sel = 0, timer = 0, seq = 0, back = null;
  const draw = () => {
    res.innerHTML = items.map((x, i) => `<a role="option" class="${i === sel ? "on" : ""}" ${x.href ? `href="${esc(x.href)}"` : "href=\"#\""} data-i="${i}">
      <span class="fl-chip">${esc(x.kind)}</span> <span data-md="${esc(x.title)}"></span> <span class="fl-hint">${esc(x.sub || "")}</span></a>`).join("") || `<div class="fl-hint">Nothing yet.</div>`;
    res.querySelectorAll("[data-md]").forEach((x) => window.renderMd(x.dataset.md, x));
    res.querySelectorAll("a").forEach((a) => (a.onclick = (e) => { const x = items[+a.dataset.i]; if (x.run) { e.preventDefault(); close(); x.run(); } else close(); }));
  };
  async function search() {
    const q = inp.value.trim();
    if (q.startsWith(">")) {
      const w = q.slice(1).trim().toLowerCase();
      items = KEYMAP.filter(([k, v]) => !w || v.toLowerCase().includes(w) || k.toLowerCase().includes(w))
        .map(([k, v]) => ({ kind: k, title: v, run: actions[v] || null })).slice(0, 30);
      sel = 0; return draw();
    }
    if (q.length < 2) { items = []; return draw(); }
    const me = ++seq;
    const d = await window.api("/api/find?flow=1&q=" + encodeURIComponent(q)).catch(() => null);
    if (!d || me !== seq) return;
    items = [
      ...(d.ideas || []).map((x) => ({ kind: "idea", title: x.label.replace(/\*\*/g, ""), sub: x.topic, href: x.href })),
      ...(d.notes || []).map((x) => ({ kind: x.kind, title: x.title || x.path.split("/").pop(), sub: x.snippet || "", href: x.href })),
      ...(d.pages || []).map((x) => ({ kind: "page", title: `${x.file} p.${x.page}`, sub: x.snippet, href: x.href || `/file/${encodeURI(x.path)}#page=${x.page}` })),
      ...(d.work || []).map((x) => ({ kind: x.kind, title: x.name, href: x.href })),
    ].slice(0, 30);
    sel = 0; draw();
  }
  inp.oninput = () => { clearTimeout(timer); timer = setTimeout(search, 160); };
  inp.onkeydown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(items.length - 1, sel + 1); draw(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, sel - 1); draw(); }
    else if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); const x = items[sel]; if (!x) return; close(); if (x.run) x.run(); else if (x.href) location.href = x.href; }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  };
  el.onclick = (e) => { if (e.target === el) close(); };
  function open(pre = "") { back = document.activeElement; document.body.appendChild(el); inp.value = pre; inp.focus(); search(); }
  function close() { el.remove(); back?.focus?.(); }
  return { open, close, isOpen: () => el.isConnected, el };
}
