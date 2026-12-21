// Outline review before an expensive build (lesson, personal mock, paper, problem set): drop, reorder, add, change a
// purpose or a count, then "Build this", or skip the review with "Just build it". The editable-outline pattern is
// adapted from OpenMAIC's outlines-editor.tsx (MIT, https://github.com/THU-MAIC/OpenMAIC @
// 36aa75ebbcfdaebda6627f2efe643299741493ea; THIRD_PARTY/OpenMAIC-LICENSE): no React here, plain DOM.
(function () {
  "use strict";
  // ---- pure list operations (tested in tools/test_outline.py under node)
  const Core = {
    move(rows, i, d) { const j = i + d; if (i < 0 || j < 0 || i >= rows.length || j >= rows.length) return rows.slice(); const r = rows.slice(); [r[i], r[j]] = [r[j], r[i]]; return r; },
    drop(rows, i) { return rows.filter((_, k) => k !== i); },
    add(rows, row) { return rows.concat([row]); },
    set(rows, i, key, v) { return rows.map((r, k) => (k === i ? { ...r, [key]: v } : r)); },
    setN(rows, i, n, max = 6) { const v = Math.max(1, Math.min(max, Math.round(+n) || 1)); return Core.set(rows, i, "n", v); },
    total(rows) { return rows.reduce((a, r) => a + (+r.n || 0), 0); },
    over(rows, totalMax) { return !!totalMax && Core.total(rows) > totalMax; },
  };

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  /** opts: { title, rows, purposes: [{id, why}], purposeKey = "purpose", showN = true, totalMax, label(row) -> text,
   *  editableLabel: key of a row field the student may retitle, addOptions: [{label, row}], onBuild(rows), onSkip(),
   *  buildLabel, note } */
  function mount(host, opts) {
    const pk = opts.purposeKey || "purpose", showN = opts.showN !== false;
    let rows = (opts.rows || []).map((r) => ({ ...r }));
    const label = opts.label || ((r) => r.topic);
    const draw = () => {
      const tot = Core.total(rows), over = Core.over(rows, opts.totalMax);
      const used = new Set(rows.map((r) => JSON.stringify(r.__key || label(r))));
      const adds = (opts.addOptions || []).filter((a) => !used.has(JSON.stringify(a.row.__key || label(a.row))));
      host.innerHTML = `<div class="ol-ed" role="region" aria-label="${esc(opts.title || "Plan")}">
        <div class="ol-head"><b>${esc(opts.title || "The plan")}</b>
          <span class="ol-tot ${over ? "bad" : "faint"}">${showN ? `${tot} question${tot === 1 ? "" : "s"}${opts.totalMax ? ` (max ${opts.totalMax})` : ""}` : `${rows.length} part${rows.length === 1 ? "" : "s"}`}</span></div>
        ${opts.note ? `<div class="small faint ol-note">${esc(opts.note)}</div>` : ""}
        <ol class="ol-list">${rows.map((r, i) => `<li class="ol-row" data-i="${i}">
          <span class="ol-move"><button class="ghost small" data-up="${i}" ${i ? "" : "disabled"} aria-label="Move up" title="Move up">↑</button><button class="ghost small" data-down="${i}" ${i < rows.length - 1 ? "" : "disabled"} aria-label="Move down" title="Move down">↓</button></span>
          <span class="ol-label">${opts.editableLabel ? `<input data-lab="${i}" value="${esc(r[opts.editableLabel])}" aria-label="Title">` : esc(label(r))}
            ${r.sub ? `<span class="small faint ol-sub">${esc(r.sub)}</span>` : r.misconception ? `<span class="small faint ol-sub">aims at: ${esc(r.misconception)}</span>` : ""}</span>
          <select data-p="${i}" aria-label="Purpose" title="${esc((opts.purposes.find((p) => p.id === r[pk]) || {}).why || "")}">${opts.purposes.map((p) => `<option value="${esc(p.id)}" ${p.id === r[pk] ? "selected" : ""} title="${esc(p.why || "")}">${esc(p.id)}</option>`).join("")}</select>
          ${showN ? `<input class="ol-n" type="number" min="1" max="6" value="${esc(r.n || 1)}" data-n="${i}" aria-label="Questions">` : ""}
          <button class="ghost small" data-drop="${i}" aria-label="Drop" title="Drop this">✕</button></li>`).join("")}</ol>
        ${adds.length ? `<div class="ol-add"><select aria-label="Add">${adds.map((a, k) => `<option value="${k}">${esc(a.label)}</option>`).join("")}</select><button class="ghost small" data-add>+ Add</button></div>` : ""}
        <div class="ol-go"><button class="primary" data-build ${rows.length && !over ? "" : "disabled"}>${esc(opts.buildLabel || "Build this")}</button>
          <button class="ghost" data-skip title="Skip the review and build the plan as proposed">Just build it</button></div></div>`;
      const q = (s) => host.querySelectorAll(s);
      q("[data-up]").forEach((b) => (b.onclick = () => { rows = Core.move(rows, +b.dataset.up, -1); draw(); }));
      q("[data-down]").forEach((b) => (b.onclick = () => { rows = Core.move(rows, +b.dataset.down, 1); draw(); }));
      q("[data-drop]").forEach((b) => (b.onclick = () => { rows = Core.drop(rows, +b.dataset.drop); draw(); }));
      q("[data-p]").forEach((s) => (s.onchange = () => { rows = Core.set(rows, +s.dataset.p, pk, s.value); draw(); }));
      q("[data-n]").forEach((s) => (s.onchange = () => { rows = Core.setN(rows, +s.dataset.n, s.value); draw(); }));
      q("[data-lab]").forEach((s) => (s.oninput = () => { rows = Core.set(rows, +s.dataset.lab, opts.editableLabel, s.value); }));
      const addBtn = host.querySelector("[data-add]");
      if (addBtn) addBtn.onclick = () => { const a = adds[+host.querySelector(".ol-add select").value]; if (a) { rows = Core.add(rows, { ...a.row }); draw(); } };
      host.querySelector("[data-build]").onclick = (e) => { e.target.disabled = true; opts.onBuild(rows.map(({ __key, sub, ...r }) => r)); };
      host.querySelector("[data-skip]").onclick = (e) => { e.target.disabled = true; opts.onSkip(); };
    };
    draw();
    window.uiMotion?.enter(host.firstElementChild, "up");
    return { get rows() { return rows; } };
  }

  /** Propose -> review -> build, for a mock / paper / problem set. build(outline) gets the approved rows, or null for
   *  "Just build it" (and when there's nothing to review, e.g. no learner model yet). */
  async function review({ host, kind, module, topic = "", title, buildLabel, build }) {
    if (!module) return build(null);
    host.innerHTML = `<div class="small faint">Working out the plan…</div>`;
    let p;
    try { p = await window.api("/api/outline", { kind, module, topic }); } catch (e) { p = { error: e.message }; }
    if (p.error || !(p.rows || []).length) { host.innerHTML = ""; return build(null); }
    const purposes = p.purposes;
    mount(host, {
      title: title || "The plan", rows: p.rows, purposes, totalMax: p.total_max, buildLabel,
      note: "Drop, reorder or add topics and change what each is for, then build. fix = weak or an open mistake, probe = never tested, maintain = fading, sharpen = strong (harder).",
      addOptions: p.topics.map((t) => ({ label: t, row: { topic: t, purpose: "probe", n: 1, __key: t } })),
      onBuild: (rows) => { host.innerHTML = ""; build(rows); },
      onSkip: () => { host.innerHTML = ""; build(null); },
    });
  }

  const api = { mount, Core, review };
  if (typeof window !== "undefined") window.outlineReview = api;
  if (typeof module !== "undefined") module.exports = api;
})();
