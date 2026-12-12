// SQL: the card's tables are shown; the student writes a SELECT. "Try it" runs it on those tables (read-only, in
// memory, not recorded). Check marks it on the server by running both queries and comparing the rows.
// Ctrl+Enter checks; Enter is a new line.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function table(r) {
  if (!r.ok) return `<div class="fl-sqlerr">${esc(r.error)}</div>`;
  return `<table class="fl-rows"><thead><tr>${r.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${r.rows.map((row) => `<tr>${row.map((v) => `<td>${v === null ? "<i>NULL</i>" : esc(v)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${r.columns.length || 1}"><i>no rows</i></td></tr>`}</tbody></table>`;
}

export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <details class="fl-schema" open><summary>Tables</summary><pre class="fl-mono"></pre></details>
    <textarea class="fl-ta fl-mono" rows="4" spellcheck="false" aria-label="Your SQL query" placeholder="SELECT …"></textarea>
    <div class="fl-row" style="display:flex;gap:8px;align-items:center;margin-top:6px">
      <button class="fl-btn" data-go="try" style="padding:4px 12px;font-size:13px">Try it <kbd>Ctrl+Shift+Enter</kbd></button>
      <span class="fl-tag" style="margin:0">Ctrl+Enter checks</span></div>
    <div class="fl-sqlout" aria-live="polite"></div>`;
  ctx.renderMd(card.prompt, el.querySelector(".fl-prompt"));
  el.querySelector("pre").textContent = card.schema;
  const ta = el.querySelector("textarea"), out = el.querySelector(".fl-sqlout");
  ta.value = ctx.draft || "";
  ta.oninput = () => { ctx.saveDraft(ta.value); ctx.changed(); };
  const tryIt = async () => {
    out.innerHTML = "…";
    const r = await window.api("/api/flow/sql", { card_id: card.card_id, query: ta.value }).catch((e) => ({ ok: false, error: e.message }));
    out.innerHTML = table(r);
  };
  el.querySelector('[data-go="try"]').onclick = tryIt;
  ta.onkeydown = (e) => {
    if (e.key === "Enter" && e.ctrlKey && e.shiftKey) { e.preventDefault(); tryIt(); }
    else if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); ctx.submit(); }
  };
  return {
    getAnswer: () => ta.value.trim(),
    ready: () => !!ta.value.trim(),
    focus: () => ta.focus(),
    key: () => false,
    showResult() { ta.disabled = true; el.querySelector('[data-go="try"]').disabled = true; },
  };
}
