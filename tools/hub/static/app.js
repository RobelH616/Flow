// Study Hub front end: plain JS, hash routing, talks to hub.py.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $("#view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const VAULT_NAME = "Uni Vault";
let CONCEPTS = [];
let MODULES = [];

async function api(path, body) {
  const opts = body instanceof FormData ? { method: "POST", body }
    : body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}
function toast(msg, ms = 2800) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}
const obsidianLink = (path) => `obsidian://open?vault=${encodeURIComponent(VAULT_NAME)}&file=${encodeURIComponent(path.replace(/\.md$/, ""))}`;
const pct = (v) => (v === null || v === undefined ? "–" : Math.round(v) + "%");
const qs = () => new URLSearchParams(location.hash.split("?")[1] || "");
const store = { get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
                set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
let alive = 0;
// ---------------------------------------------------------------- icons: one consistent line set (Lucide-style paths)
const ICON_PATHS = {
  home: '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
  topics: '<circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="19" r="2.2"/><circle cx="19" cy="19" r="2.2"/><path d="M12 7.2v3.3M10.6 12.4 6.4 17M13.4 12.4l4.2 4.6"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
  papers: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
  code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
  tutor: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  cards: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  mistakes: '<circle cx="12" cy="12" r="9.5"/><path d="M12 7.5v5M12 16h.01"/>',
  pencil: '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  minus: '<path d="M5 12h14"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M21 12a9 9 0 0 1-15 6.7L3 16M8 16H3v5"/>',
  play: '<path d="m7 4 13 8-13 8z"/>',
  bulb: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V16h8v-1.3A7 7 0 0 0 12 2z"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-1"/>',
  flag: '<path d="M4 22V4a1 1 0 0 1 1-1h12l-3 5 3 5H5"/>',
  clock: '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2"/>',
  alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3z"/><path d="M12 9v4M12 17h.01"/>',
  back: '<path d="m12 19-7-7 7-7M19 12H5"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  panel: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',
  info: '<circle cx="12" cy="12" r="9.5"/><path d="M12 16v-4M12 8h.01"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
};
const icon = (name, size = 16) => `<svg class="i" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`; // bumps on every navigation so stale pollers stop

// ---------------------------------------------------------------- markdown
marked.setOptions({ breaks: true });
function renderMd(md, el) {
  md = String(md || "");
  md = md.replace(/^(> \[!(\w+)\]([-+]?) ?(.*)\n(?:>.*\n?)*)/gm, (block, _h, type, fold, title) => {
    const body = block.split("\n").slice(1).map((l) => l.replace(/^> ?/, "")).join("\n");
    return `<details${fold === "-" ? "" : " open"}><summary>${esc(title || type)}</summary>\n\n${body}\n\n</details>\n`;
  });
  md = md.replace(/!\[\[([^\]]+)\]\]/g, "");
  md = md.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (_, target, alias) => {
    const name = target.split("/").pop().trim();
    const c = CONCEPTS.find((x) => x.name === name);
    const href = c ? `#/topic?path=${encodeURIComponent(c.path)}` : obsidianLink(target);
    return `<a class="wl${c ? "" : " missing"}" href="${href}">${esc(alias || name)}</a>`;
  });
  md = md.replace(/<!--[\s\S]*?-->/g, "");
  // Maths must be lifted out BEFORE markdown runs, otherwise `_` and `*` inside formulas become italics
  // (\hat{x}_{n-1} → \hat{x}{n-1}) and KaTeX gets garbage. Code is protected first so `$1` in shell code isn't maths.
  const code = [], maths = [];
  md = md.replace(/```[\s\S]*?```|`[^`\n]+`/g, (m) => `CODEPH${code.push(m) - 1}X`);
  md = md.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (m, d1, d2, i1, i2) => {
    maths.push({ tex: d1 ?? d2 ?? i1 ?? i2, display: d1 !== undefined || d2 !== undefined });
    return `MATHPH${maths.length - 1}X`;
  });
  md = md.replace(/CODEPH(\d+)X/g, (_, i) => code[+i]);
  let html = marked.parse(md);
  html = html.replace(/MATHPH(\d+)X/g, (_, i) => {
    const m = maths[+i];
    try { return katex.renderToString(m.tex, { displayMode: m.display, throwOnError: false, strict: "ignore" }); }
    catch { return esc(m.display ? `$$${m.tex}$$` : `$${m.tex}$`); }
  });
  el.innerHTML = html;
  el.classList.add("md");
  linkTimestamps(el);
}

// ---------------------------------------------------------------- YouTube: jump straight to the suggested moment
const ytId = (u) => (u.match(/(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/)|youtu\.be\/)([\w-]{11})/) || [])[1];
function ytStart(u) {
  const m = u.match(/[?&#](?:t|start)=(\d+h)?(\d+m)?(\d+)s?/);
  return m ? (parseInt(m[1]) || 0) * 3600 + (parseInt(m[2]) || 0) * 60 + +m[3] : 0;
}
function openVideo(id, start = 0, title = "") {
  $("#video-modal")?.remove();
  document.body.insertAdjacentHTML("beforeend", `<div id="video-modal" class="video-modal" role="dialog" aria-label="Video">
    <div class="video-box"><div class="row" style="justify-content:space-between;margin-bottom:8px"><span class="small muted">${esc(title)} · from ${Math.floor(start / 60)}:${String(start % 60).padStart(2, "0")}</span>
      <span class="row"><a class="btn ghost" href="https://www.youtube.com/watch?v=${id}&t=${start}s" target="_blank" rel="noopener">${icon("external", 14)} YouTube</a><button class="ghost" id="vm-close">${icon("x", 14)} Close</button></span></div>
    <div class="video-frame"><iframe src="https://www.youtube-nocookie.com/embed/${id}?start=${start}&autoplay=1&rel=0" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe></div></div></div>`);
  const close = () => { $("#video-modal")?.remove(); document.removeEventListener("keydown", esc_); };
  const esc_ = (e) => e.key === "Escape" && close();
  document.addEventListener("keydown", esc_);
  $("#vm-close").onclick = close;
  $("#video-modal").onclick = (e) => e.target.id === "video-modal" && close();
}
function linkTimestamps(root) {
  // 1) YouTube links open in the in-page player at their timestamp
  $$("a[href]", root).forEach((a) => {
    const id = ytId(a.href);
    if (id) a.onclick = (e) => { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); openVideo(id, ytStart(a.href), a.textContent.trim()); };
  });
  // (bare times like "13:32" are NOT turned into jumps: in explainer tables they're video lengths)
}

// ---------------------------------------------------------------- jobs (shown where they were started)
const running = new Set();
function updateBadge() { const b = $("#running-badge"); b.textContent = running.size; b.classList.toggle("hidden", !running.size); }
async function saveToVault(content, source, title) {
  const r = await api("/api/save", { content, source, title });
  toast(`Saved to Obsidian: ${r.path}`);
}
function changedLinks(changed) {
  return (changed || []).filter((p) => !p.startsWith("Chats/")).slice(0, 6).map((p) => {
    const name = p.split("/").pop().replace(/\.md$/, "");
    let href = obsidianLink(p);
    if (p.startsWith("Papers/") && !p.includes("/.schemes/")) href = p.endsWith(" - Marked.md") ? `#/note?path=${encodeURIComponent(p)}` : `#/paper?path=${encodeURIComponent(p)}`;
    else if (p.startsWith("Practice/") && p.endsWith("README.md")) href = `#/problem?dir=${encodeURIComponent(p.replace(/\/README\.md$/, ""))}`;
    else if (p.includes("/Concepts/")) href = `#/topic?path=${encodeURIComponent(p)}`;
    else if (p.includes("/.schemes/")) return "";
    return `<a class="btn" href="${href}">${icon(p.startsWith("Papers/") ? "papers" : p.startsWith("Practice/") ? "code" : "file")} ${esc(name)}</a>`;
  }).join("");
}
// Was this answer checked against the lecturers' material (tools/ask_course.py → local page index)?
const COURSE_KINDS = ["chat", "mark", "paper_full", "paper_targeted", "paper_topic", "paper_quick", "check", "hint", "teach", "problem"];
function checkBadge(j) {
  const cs = j.checks || [];
  if (!COURSE_KINDS.includes(j.kind) && !cs.length) return "";
  const bad = cs.filter((c) => !c.ok).length, good = cs.filter((c) => c.ok).length;
  if (bad) return `<div class="tag shaky check-badge">${icon("alert", 13)} ${bad} fact check${bad > 1 ? "s" : ""} couldn't be checked against your lecture notes yet (queued)</div>`;
  if (good) return `<div class="tag strong check-badge">${icon("check", 13)} Checked against your lecture notes (${good} lookup${good > 1 ? "s" : ""})</div>`;
  return `<div class="tag untested check-badge">${icon("info", 13)} Not checked against lecture notes</div>`;
}
// Undo a finished job: restores the files it changed (files you edited since are kept and listed)
function addUndo(el, j) {
  const links = $(".links", el);
  if (!links || j.kind === "chat" || j.kind === "sync" || !(j.changed || []).length) return;
  if (j.undone) { links.insertAdjacentHTML("beforeend", `<span class="small faint">Undone</span>`); return; }
  links.insertAdjacentHTML("beforeend", `<button class="ghost undo-job">${icon("undo", 14)} Undo</button>`);
  $(".undo-job", links).onclick = async (e) => {
    const files = j.changed.map((p) => "• " + p.split("/").pop().replace(/\.md$/, "")).join("\n");
    if (!confirm(`Undo "${j.title}"?\n\nThis puts these back to how they were before it ran:\n${files}\n\nFiles you've edited since are kept.`)) return;
    try {
      const r = await api(`/api/job/${j.id}/undo`, {});
      e.target.closest("button").outerHTML = `<span class="small faint">Undone (${r.restored.length} file${r.restored.length === 1 ? "" : "s"} restored${r.skipped.length ? `, ${r.skipped.length} kept because you edited them` : ""})</span>`;
      toast("Undone");
    } catch (err) { toast(err.message.replace(/^\d+ /, "").slice(0, 140), 6000); }
  };
}
// Render a live job card into `el`. Resolves when the job finishes.
function jobCard(el, id, { onDone, compact } = {}) {
  const token = alive;
  running.add(id); updateBadge();
  el.innerHTML = `<div class="job"><div class="title"><span class="spinner"></span><span class="t">Working…</span></div>
    <ul class="steps"></ul><div class="live"></div><div class="result"></div><div class="links"></div></div>`;
  let shownStream = "";
  return new Promise((resolve) => {
    const tick = async () => {
      let j; try { j = await api(`/api/job/${id}`); } catch { return setTimeout(tick, 3000); }
      if (token !== alive || !document.body.contains(el)) { if (j.status === "running") setTimeout(tick, 4000); else { running.delete(id); updateBadge(); } return; }
      $(".t", el).textContent = j.title;
      $(".steps", el).innerHTML = (j.log || []).slice(-5).map((s) => `<li>${esc(s)}</li>`).join("");
      if (j.status === "running") {
        if (!compact && j.stream && j.stream !== shownStream) { shownStream = j.stream; renderMd(j.stream, $(".live", el)); }
        return setTimeout(tick, 900);
      }
      running.delete(id); updateBadge();
      $(".spinner", el).outerHTML = j.status === "done" ? `<span class="ok">${icon("check")}</span>` : `<span class="bad">${icon("alert")}</span>`;
      $(".live", el).innerHTML = "";
      if (j.status !== "done" && j.kind !== "sync" && !j.retried_as) {
        $(".links", el).insertAdjacentHTML("beforeend", `<button class="primary retry">${icon("refresh", 14)} Retry</button>`);
        setTimeout(() => { const b = $(".retry", el); if (b) b.onclick = async () => { const r = await api(`/api/job/${id}/retry`, {}); jobCard(el, r.job, { onDone, compact }); }; });
      }
      if (j.result) {
        renderMd(j.result, $(".result", el));
        $(".result", el).insertAdjacentHTML("afterbegin", checkBadge(j));
        $(".links", el).insertAdjacentHTML("afterbegin", changedLinks(j.changed) + (j.saved_to
          ? `<a class="btn ghost" href="${obsidianLink(j.saved_to)}" title="${esc(j.saved_to)}">${icon("check", 14)} Saved in Obsidian</a>`
          : j.status === "done" && j.kind !== "chat" ? `<button class="ghost save">Save to Obsidian</button>` : ""));
        if ($(".save", el)) $(".save", el).onclick = () => saveToVault(j.result, "claude", j.title);
        addUndo(el, j);
      }
      resolve(j); onDone && onDone(j);
    };
    tick();
  });
}
async function startAction(payload, el, opts) {
  const { job } = await api("/api/action", payload);
  return jobCard(el, job, opts);
}
// Re-attach the most recent job for this page (so results don't vanish when you navigate away and back).
async function restoreJob(context, el, opts) {
  const js = await api(`/api/jobs?context=${encodeURIComponent(context)}`);
  const j = js[0];
  if (j && (j.status === "running" || Date.now() / 1000 - (j.finished || 0) < 86400)) jobCard(el, j.id, opts);
}

// ---------------------------------------------------------------- shared UI
const moduleOptions = (sel = "", all = true) => (all ? '<option value="">All modules</option>' : "") +
  MODULES.map((m) => `<option ${m.name === sel ? "selected" : ""}>${esc(m.name)}</option>`).join("");
function bandBar(b) {
  const total = Object.values(b).reduce((a, c) => a + c, 0) || 1;
  return `<div class="bar">${["strong", "shaky", "weak", "untested"].map((k) => `<span style="width:${(100 * b[k]) / total}%;background:var(--${k})"></span>`).join("")}</div>`;
}
// Topic suggestions for one module only ("" = every module)
function topicOptions(module) {
  return CONCEPTS.filter((c) => !module || c.module === module).map((c) => `<option>${esc(c.name)}</option>`).join("");
}
function linkTopicList(moduleSelect, input, datalist) {
  const fill = () => {
    datalist.innerHTML = topicOptions(moduleSelect.value);
    if (input.value && !CONCEPTS.some((c) => c.name === input.value && (!moduleSelect.value || c.module === moduleSelect.value))) input.value = "";
    input.placeholder = moduleSelect.value ? `Any ${moduleSelect.value} topic` : "Any topic";
  };
  moduleSelect.addEventListener("change", fill); fill();
}
const chip = (c) => `<a class="chip ${c.band}" href="#/topic?path=${encodeURIComponent(c.path)}" title="${esc(c.module)}">${esc(c.name)}<span class="pct">${c.mastery === null ? "" : pct(c.mastery)}</span></a>`;

// ---------------------------------------------------------------- Home
async function pageHome() {
  const o = await api("/api/overview");
  MODULES = o.modules;
  const today = new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  view.innerHTML = `
  <div class="head page-head"><div><div class="eyebrow">${esc(today)}</div><h1>Today</h1></div>
    <div class="row"><button id="b-sync">${icon("refresh", 14)} Check for new slides</button><button class="primary" id="b-quick">Quick quiz on weak spots</button></div></div>
  <div id="home-job"></div>
  ${o.sync_notes.length ? `<div class="notice">${o.sync_notes.map((n) => `<div class="row">${icon("alert", 15)} <span>${esc(n)}</span></div>`).join("")}</div>` : ""}
  <div class="cols">
    <div class="stack">
      <div class="grid">${o.modules.map((m) => `
        <a class="card module" href="#/topics?module=${encodeURIComponent(m.name)}">
          <div class="eyebrow">${esc(m.code)}</div><h2>${esc(m.name)}</h2>
          ${m.avg === null
            ? `<div class="module-stat"><span class="muted">Not tested yet</span><span class="small faint">${m.concepts} topics</span></div>`
            : `<div class="module-stat"><span class="stat">${m.avg}%</span><span class="small muted">${m.tested} of ${m.concepts} topics tested</span></div>`}
          ${bandBar(m.bands)}
          <div class="small faint">${m.bands.weak} weak · ${m.bands.shaky} shaky · ${m.bands.strong} strong</div></a>`).join("")}
      </div>
      <div class="card"><div class="head"><h2>New course material</h2><span class="small faint">${o.last_sync ? "checked " + esc(o.last_sync) : "not checked yet"}</span></div>
        <ul class="list feed">${o.material.map((a) => `<li><div><div>${esc(a.file.split("/").pop())}</div><div class="small faint">${esc(a.module)} · ${esc(a.date)}</div></div>
          <div class="checks"><span class="${a.obsidian ? "ok" : "bad"}">${icon(a.obsidian ? "check" : "x", 12)} Obsidian</span><span class="${a.notebooklm ? "ok" : "faint"}" title="optional: only used for audio overviews">${icon(a.notebooklm ? "check" : "minus", 12)} NotebookLM</span><span class="${a.unit ? "ok" : "faint"}">${a.unit ? icon("check", 12) : icon("clock", 12)} Notes</span></div></li>`).join("") || '<li class="empty">Nothing new since the last check.</li>'}</ul></div>
    </div>
    <div class="stack">
      <div class="card"><h2>Deadlines</h2>${o.deadlines.map((d) => `
        <div class="deadline"><div class="days ${d.days <= 7 ? "soon" : ""}">${d.days <= 0 ? "today" : d.days + "d"}</div>
        <div><div class="small" style="font-weight:500">${esc(d.name)}</div><div class="small faint">${esc(d.module)} · ${esc(d.date)}</div></div></div>`).join("") || '<div class="empty">None recorded.</div>'}</div>
      <div class="card"><div class="head"><h2>Focus next</h2><a class="small" href="#/mistakes">Mistakes ${icon("arrow", 12)}</a></div>
        <div class="chips">${o.focus.map(chip).join("") || '<div class="empty">Do a paper or quiz to find your weak spots.</div>'}</div></div>
      <div class="card"><h2>Open work</h2><ul class="list">
        ${o.papers.map((p) => `<li><a href="#/paper?path=${encodeURIComponent(p.path)}">${icon("papers", 15)} ${esc(p.name)}</a><span class="small faint">${esc(p.module)}</span></li>`).join("")}
        ${o.problems.map((p) => `<li><a href="#/problem?dir=${encodeURIComponent(p.dir)}">${icon("code", 15)} ${esc(p.name)}</a><span class="small faint">L${esc(p.level)}</span></li>`).join("")}
        ${!o.papers.length && !o.problems.length ? '<li class="empty">Nothing open.</li>' : ""}</ul></div>
      <div class="card"><h2>Inbox</h2><div class="drop" id="drop">Drop slides, notes or photos of answers</div>
        ${o.inbox.length ? `<div class="small muted" style="margin:8px 0">${o.inbox.map(esc).join(", ")}</div><button id="b-inbox">Process ${o.inbox.length} file(s)</button>` : ""}</div>
    </div>
  </div>`;
  restoreJob("home", $("#home-job"));
  $("#b-quick").onclick = () => startAction({ action: "paper_quick", context: "home" }, $("#home-job"));
  $("#b-sync").onclick = async () => {
    const r = await api("/api/sync", {});
    if (r.running) return toast("Already checking…");
    jobCard($("#home-job"), r.job, { compact: true, onDone: () => setTimeout(route, 800) });
  };
  if ($("#b-inbox")) $("#b-inbox").onclick = () => startAction({ action: "inbox", context: "home" }, $("#home-job"));
  setupDrop($("#drop"));
}
function setupDrop(el) {
  const send = async (files) => { const fd = new FormData(); [...files].forEach((f) => fd.append("files", f));
    const r = await api("/api/upload", fd); toast(`Added ${r.saved.length} file(s) to the inbox`); route(); };
  el.ondragover = (e) => { e.preventDefault(); el.classList.add("over"); };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = (e) => { e.preventDefault(); el.classList.remove("over"); send(e.dataTransfer.files); };
  el.onclick = () => { const i = document.createElement("input"); i.type = "file"; i.multiple = true; i.onchange = () => send(i.files); i.click(); };
}

// ---------------------------------------------------------------- Topics
async function pageTopics() {
  const mod = qs().get("module") || store.get("topics-mod", MODULES[0]?.name || "");
  const mode = store.get("topics-mode", "list");
  view.innerHTML = `<div class="head"><h1>Topics</h1>
    <div class="row"><label class="search" style="margin:0">${icon("topics", 15)}<input id="t-q" type="search" placeholder="Search all topics…  /" aria-label="Search topics"></label>
    <select id="t-mod">${moduleOptions(mod, false)}</select>
    <div class="seg"><button data-f="all">All</button><button data-f="weak">Needs work</button><button data-f="untested">Untested</button></div>
    <div class="seg"><button data-m="list">List</button><button data-m="graph">Graph</button></div></div></div>
    <div class="legend" style="margin-bottom:16px"><span><i class="dot weak"></i>weak &lt;50%</span><span><i class="dot shaky"></i>shaky 50–79%</span><span><i class="dot strong"></i>strong 80%+</span><span><i class="dot untested"></i>untested</span></div>
    <div id="t-body"></div>`;
  let filter = store.get("topics-filter", "all"), m = mode;
  const draw = async () => {
    const module = $("#t-mod").value; store.set("topics-mod", module); store.set("topics-filter", filter); store.set("topics-mode", m);
    $$("[data-f]").forEach((b) => b.classList.toggle("on", b.dataset.f === filter));
    $$("[data-m]").forEach((b) => b.classList.toggle("on", b.dataset.m === m));
    let cs = CONCEPTS.filter((c) => c.module === module);
    if (filter === "weak") cs = cs.filter((c) => c.band === "weak" || c.band === "shaky" || c.gaps.length);
    if (filter === "untested") cs = cs.filter((c) => c.band === "untested");
    const body = $("#t-body");
    if (m === "graph") return drawGraph(body, cs);
    const order = await api(`/api/lectures?module=${encodeURIComponent(module)}`);
    const groups = {};
    cs.forEach((c) => (groups[c.lecture || "Other"] ||= []).push(c));
    const keys = Object.keys(groups).sort((a, b) => (order.indexOf(a) + 1 || 999) - (order.indexOf(b) + 1 || 999));
    body.innerHTML = keys.map((k) => `<div class="lecture-group"><h3>${esc(k)}</h3><div class="chips">${groups[k].map(chip).join("")}</div></div>`).join("")
      || '<div class="card empty">No topics match.</div>';
  };
  $("#t-mod").onchange = draw;
  $$("[data-f]").forEach((b) => (b.onclick = () => { filter = b.dataset.f; draw(); }));
  $$("[data-m]").forEach((b) => (b.onclick = () => { m = b.dataset.m; draw(); }));
  // Search: topic names first, then anything mentioning the words inside notes (all modules)
  const q = $("#t-q");
  let t;
  q.oninput = () => { clearTimeout(t); t = setTimeout(async () => {
    const term = q.value.trim();
    if (!term) return draw();
    const rs = await api(`/api/search?q=${encodeURIComponent(term)}`);
    const mark = (s) => esc(s).replace(new RegExp(`(${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").split(/\s+/).join("|")})`, "gi"), "<mark>$1</mark>");
    $("#t-body").innerHTML = rs.length ? `<div class="card"><ul class="list">${rs.map((r) => `<li style="display:block">
        <a href="${r.kind === "topic" ? `#/topic?path=${encodeURIComponent(r.path)}` : `#/note?path=${encodeURIComponent(r.path)}`}" class="row" style="gap:8px">
          ${r.kind === "topic" ? `<span class="dot ${r.band}"></span>` : icon("file", 14)}<b style="font-weight:550">${mark(r.name)}</b></a>
        <div class="small faint">${esc(r.module)}${r.kind === "lecture" ? " · lecture" : ""}</div>
        ${r.snippet ? `<div class="small muted" style="margin-top:2px">${mark(r.snippet)}</div>` : ""}</li>`).join("")}</ul></div>`
      : `<div class="card empty">Nothing in your notes matches “${esc(term)}”. Try the Tutor, which searches every page of your lecture files.</div>`;
  }, 180); };
  document.addEventListener("keydown", function slash(e) {
    if (!document.body.contains(q)) return document.removeEventListener("keydown", slash);
    if (e.key === "/" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) { e.preventDefault(); q.focus(); }
  });
  draw();
}
function drawGraph(body, cs) {
  body.innerHTML = '<div id="graph"></div><div class="small faint" style="margin-top:8px">Arrows point from a prerequisite to what builds on it. Click a topic to open it.</div>';
  if (!window.vis) return setTimeout(() => drawGraph(body, cs), 300);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const names = new Set(cs.map((c) => c.name));
  const nodes = cs.map((c) => ({ id: c.name, label: c.name.length > 28 ? c.name.slice(0, 26) + "…" : c.name, title: `${c.name} · ${pct(c.mastery)}`,
    color: { background: css(`--${c.band}`), border: css(`--${c.band}`), highlight: { background: css("--accent"), border: css("--accent") } },
    font: { color: css("--muted"), size: 11, face: "Inter" }, size: 7 + Math.min(10, c.links.length) }));
  const edges = [];
  cs.forEach((c) => c.prereqs.filter((p) => names.has(p)).forEach((p) => edges.push({ from: p, to: c.name })));
  const net = new vis.Network($("#graph"), { nodes, edges }, {
    nodes: { shape: "dot", borderWidth: 0 },
    edges: { arrows: { to: { enabled: true, scaleFactor: .4 } }, color: { color: css("--line"), highlight: css("--accent") }, width: 1, smooth: { type: "continuous" } },
    physics: { barnesHut: { gravitationalConstant: -6000, springLength: 120, avoidOverlap: .4 }, stabilization: { iterations: 250 } },
    interaction: { hover: true, tooltipDelay: 120 } });
  net.once("stabilizationIterationsDone", () => net.setOptions({ physics: false }));
  net.on("click", (e) => { const c = cs.find((x) => x.name === e.nodes[0]); if (c) location.hash = `#/topic?path=${encodeURIComponent(c.path)}`; });
}

async function pageTopic() {
  const n = await api(`/api/note?path=${encodeURIComponent(qs().get("path"))}`);
  const c = CONCEPTS.find((x) => x.path === n.path) || { gaps: [] };
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(c.module)}${c.lecture ? " · " + esc(c.lecture) : ""}</div><h1>${esc(n.name)}</h1></div>
      <div class="row"><button class="ghost" data-push="${esc(n.path)}">Send to NotebookLM</button><a class="btn" href="${obsidianLink(n.path)}">Open in Obsidian</a></div></div>
    <div class="row" style="margin-bottom:16px"><span class="tag ${c.band}">${esc(c.band)}</span><span class="pill">theory ${pct(c.mastery)}</span><span class="pill">code ${pct(c.code)}</span>
      <span class="pill">tested ${c.tested || 0}×</span>${c.last_tested ? `<span class="pill">last ${esc(c.last_tested)}</span>` : ""}</div>
    <div class="row" style="margin-bottom:16px">
      <button class="primary" id="a-tutor">Quiz me in the tutor</button><button id="a-explain">Explain it</button>
      <button id="a-paper">Make a quick quiz paper</button><button id="a-code">Coding problem</button><button id="a-vid">Find video explainers</button><a class="btn" href="${boardHref(`topic:${n.path}`, n.name)}">${icon("pencil", 14)} Whiteboard</a></div>
    <div id="topic-job"></div>
    ${c.gaps.length ? `<div class="card flat" style="margin-bottom:14px;border-left:3px solid var(--weak)"><h2>Your mistakes on this</h2><ul class="list">${c.gaps.map((g) => `<li class="small">${esc(g)}</li>`).join("")}</ul></div>` : ""}
    <div class="card flat hidden" id="topic-slides" style="margin-bottom:14px"><h2>Lecture slides</h2><div class="chips"></div></div>
    <div class="card"><div id="note"></div></div>`;
  // Gaps are shown above; flashcards live on the Flashcards page, not as raw Q::A lines here
  renderMd(n.content.replace(/## Gaps[\s\S]*?(?=\n## )/, "").replace(/\n## Flashcards[\s\S]*$/, ""), $("#note"));
  if (c.lecture) api(`/api/sources?module=${encodeURIComponent(c.module)}&lecture=${encodeURIComponent(c.lecture)}`).then((fs) => {
    if (!fs.length) return;
    $("#topic-slides").classList.remove("hidden");
    $("#topic-slides .chips").innerHTML = fs.map((f) => `<a class="chip" href="${fileUrl(f.path)}" target="_blank" rel="noopener">${fileIcon(f.name)} ${esc(f.name)}</a>`).join("");
  });
  const ctx = `topic:${n.path}`;
  restoreJob(ctx, $("#topic-job"));
  const base = { module: c.module, topic: n.name, context: ctx };
  const toTutor = (msg) => { sessionStorage.setItem("tutor-prefill", msg); sessionStorage.setItem("tutor-module", c.module || ""); location.hash = "#/tutor"; };
  $("#a-tutor").onclick = () => toTutor(`Quiz me on ${n.name}, one question at a time, focusing on my past mistakes.`);
  $("#a-explain").onclick = () => toTutor(`Explain ${n.name} step by step using my course's notation, then check I understood.`);
  $("#a-paper").onclick = () => startAction({ ...base, action: "paper_quick" }, $("#topic-job"));
  $("#a-code").onclick = () => startAction({ ...base, action: "problem" }, $("#topic-job"));
  $("#a-vid").onclick = () => startAction({ ...base, action: "explainers" }, $("#topic-job"));
}

async function pageNote() {
  const n = await api(`/api/note?path=${encodeURIComponent(qs().get("path"))}`);
  view.innerHTML = `<div class="head"><h1>${esc(n.name)}</h1><div class="row"><button class="ghost" data-push="${esc(n.path)}">Send to NotebookLM</button><a class="btn" href="${obsidianLink(n.path)}">Open in Obsidian</a></div></div><div class="card"><div id="note"></div></div>`;
  renderMd(n.content, $("#note"));
}

// ---------------------------------------------------------------- Slides (the lecturers' original files)
const fileIcon = (n) => icon(/\.(c|hs)$/.test(n) ? "code" : /\.(png|jpg)$/.test(n) ? "image" : "file", 15);
const fileUrl = (path) => "/file/" + path.split("/").map(encodeURIComponent).join("/");
const prettySize = (b) => (b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB");
async function pageSlides() {
  const mod = qs().get("module") || store.get("slides-mod", MODULES[0]?.name || "");
  view.innerHTML = `<div class="head"><h1>Slides & course files</h1><div class="row"><input id="s-q" placeholder="Filter, e.g. lec-03 or lab"><select id="s-mod">${moduleOptions(mod, false)}</select></div></div>
    <p class="small muted" style="margin-top:-6px">The lecturers' original files. Every page is searchable by the Tutor and the fact checks, and the files are in Obsidian (<em>Modules/…/Sources</em>). New ones are added automatically.</p>
    <div id="s-body"></div>`;
  const draw = async () => {
    const m = $("#s-mod").value; store.set("slides-mod", m);
    const files = await api(`/api/sources?module=${encodeURIComponent(m)}`);
    const q = $("#s-q").value.toLowerCase();
    const groups = {};
    files.filter((f) => !q || f.name.toLowerCase().includes(q)).forEach((f) => (groups[f.folder || "Other"] ||= []).push(f));
    $("#s-body").innerHTML = Object.entries(groups).map(([g, fs]) => `<div class="card" style="margin-bottom:14px"><div class="head"><h2>${esc(g)}</h2><span class="pill">${fs.length}</span></div>
      <ul class="list">${fs.map((f) => `<li><a href="${fileUrl(f.path)}" target="_blank" rel="noopener">${fileIcon(f.name)} ${esc(f.name)}</a>
        <span class="row small faint">${f.new ? `<span class="tag strong">new ${esc(f.added.slice(5, 10))}</span>` : ""}${prettySize(f.size)}</span></li>`).join("")}</ul></div>`).join("")
      || `<div class="card empty">${MODULES.find((x) => x.name === m && x.concepts === 0) ? "No files yet. This module needs the one-time Bristol sign-in (Download Uni Files.bat)." : "No files match."}</div>`;
  };
  $("#s-mod").onchange = draw;
  let t; $("#s-q").oninput = () => { clearTimeout(t); t = setTimeout(draw, 200); };
  draw();
}

// ---------------------------------------------------------------- Whiteboard (Excalidraw, loaded only when a board opens)
const XL = { react: "https://unpkg.com/react@18.2.0/umd/react.production.min.js",
  dom: "https://unpkg.com/react-dom@18.2.0/umd/react-dom.production.min.js",
  ex: "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/excalidraw.production.min.js" };
const loadScript = (src) => new Promise((res, rej) => { if ($(`script[src="${src}"]`)) return res();
  const s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = () => rej(new Error("Couldn't load " + src)); document.head.appendChild(s); });
async function loadExcalidraw() {
  if (window.ExcalidrawLib) return window.ExcalidrawLib;
  window.EXCALIDRAW_ASSET_PATH = "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/";
  // Monaco's AMD loader defines window.define; UMD bundles would then register as AMD modules instead of
  // globals (→ "ReactDOM is not defined"). Hide it while these load.
  const amd = window.define; window.define = undefined;
  try { await loadScript(XL.react); await loadScript(XL.dom); await loadScript(XL.ex); }
  finally { window.define = amd; }
  return window.ExcalidrawLib;
}
// key = what the board belongs to (a paper question, problem, topic, card…); back = where "Done" returns to
const boardHref = (key, title, back, extra = {}) => `#/board?${new URLSearchParams({ key, title, back: back || location.hash, ...extra })}`;
// What the board is for, shown beside it: the paper question, the problem statement, the card or the topic.
async function boardContext(key, q) {
  try {
    if (key.startsWith("paper:")) {
      const qid = key.slice(key.lastIndexOf(":") + 1), path = key.slice(6, key.lastIndexOf(":"));
      const p = await api(`/api/paper?path=${encodeURIComponent(path)}`);
      const i = p.parts.findIndex((x) => x.answer === qid);
      let md = i > 0 ? p.parts[i - 1].md : "";
      const cut = Math.max(md.lastIndexOf("\n### "), md.lastIndexOf("\n## Q"));
      if (cut > 0) md = md.slice(cut);
      return { title: `${p.name} · ${qid}`, md: md.replace(/\*\*Answer:\*\*\s*$/, "").trim(), link: `#/paper?path=${encodeURIComponent(path)}` };
    }
    if (key.startsWith("problem:")) {
      const dir = key.slice(8);
      const pr = (await api("/api/problems")).find((x) => x.dir === dir);
      const n = pr && (await api(`/api/note?path=${encodeURIComponent(pr.readme)}`));
      return n ? { title: pr.name, md: n.content, link: `#/problem?dir=${encodeURIComponent(dir)}` } : null;
    }
    if (key.startsWith("topic:")) {
      const n = await api(`/api/note?path=${encodeURIComponent(key.slice(6))}`);
      return { title: n.name, md: n.content.split(/\n## (Gaps|Flashcards)/)[0], link: `#/topic?path=${encodeURIComponent(key.slice(6))}` };
    }
    if (q) return { title: "Flashcard", md: q };
  } catch {}
  return null;
}

async function pageBoard() {
  const qp = qs(); const key = qp.get("key"), title = qp.get("title") || "Working out", back = qp.get("back") || "#/home";
  const paper = qp.get("paper"), qid = qp.get("qid");
  const panelOpen = store.get("board-panel", true);
  view.innerHTML = `<div class="board-head"><a class="btn" href="${esc(back)}">${icon("back", 14)} Done</a>
      <button class="ghost" id="b-panel" title="Show or hide the question">${icon("panel", 15)} Question</button>
      <div class="board-title"><div class="eyebrow">Whiteboard · private</div><b>${esc(title)}</b></div>
      <span class="small faint" id="b-state">Loading…</span>
      <button class="ghost" id="b-undo-clear" title="Bring back the previous saved version">Restore previous</button>
      <button id="b-png">${icon("image", 14)} Save image</button>${paper ? '<button class="primary" id="b-attach">Attach to my answer</button>' : ""}</div>
    <div class="board-wrap ${panelOpen ? "" : "panel-closed"}" id="b-wrap">
      <aside class="q-panel" id="q-panel"><div class="empty">Loading question…</div></aside>
      <div id="board" class="board"><div class="empty" style="padding:30px">Loading whiteboard…</div></div>
    </div>
    <details class="small muted" style="margin-top:8px"><summary>Can't draw here? Type your working instead</summary><textarea id="b-text" placeholder="Plain-text working (saved with the board)"></textarea></details>`;
  document.body.classList.add("wide");
  $("#b-panel").onclick = () => { const open = $("#b-wrap").classList.toggle("panel-closed"); store.set("board-panel", !open); };
  const token = alive;
  boardContext(key, qp.get("q")).then((ctx) => {
    if (token !== alive) return;
    const panel = $("#q-panel");
    if (!ctx) { $("#b-wrap").classList.add("no-panel"); $("#b-panel").classList.add("hidden"); return; }
    panel.innerHTML = `<div class="eyebrow">${esc(ctx.title)}</div><div class="q-body"></div>${ctx.link ? `<a class="small" href="${ctx.link}">Open the full page ${icon("arrow", 12)}</a>` : ""}`;
    renderMd(ctx.md, $(".q-body", panel));
  });
  let saved, Lib;
  try { [saved, Lib] = await Promise.all([api(`/api/board?key=${encodeURIComponent(key)}`), loadExcalidraw()]); }
  catch (e) { $("#board").innerHTML = `<div class="card">The whiteboard couldn't load (are you offline?). Use the text box below instead.<pre>${esc(e.message)}</pre></div>`; return; }
  if (token !== alive) return;
  if (saved.error) toast(saved.error, 5000);
  const scene = saved.scene || {};
  $("#b-text").value = scene.notes || "";
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  let api_, timer, lastJson = JSON.stringify(scene.elements || []);
  const save = async () => {
    if (!api_) return;
    const elements = api_.getSceneElements(), json = JSON.stringify(elements);
    const notes = $("#b-text").value;
    if (json === lastJson && notes === (scene.notes || "")) return;
    lastJson = json; scene.notes = notes;
    $("#b-state").textContent = "Saving…";
    try { await api("/api/board", { key, title, scene: { elements, files: api_.getFiles(), appState: { viewBackgroundColor: api_.getAppState().viewBackgroundColor }, notes } });
      $("#b-state").textContent = "Saved " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
    catch (e) { $("#b-state").textContent = "Not saved: " + e.message.slice(0, 60); }
  };
  const root = ReactDOM.createRoot($("#board"));
  root.render(React.createElement(Lib.Excalidraw, {
    initialData: { elements: scene.elements || [], files: scene.files || {}, appState: { viewBackgroundColor: dark ? "#161615" : "#ffffff",
      currentItemStrokeColor: dark ? "#ecebe6" : "#1c1c1a", currentItemStrokeWidth: 1, currentItemRoughness: 0, theme: dark ? "dark" : "light" }, scrollToContent: true },
    theme: dark ? "dark" : "light",
    excalidrawAPI: (x) => { api_ = x; setTimeout(() => x.setActiveTool({ type: "freedraw" }), 50); },
    onChange: (elements) => {
      if (JSON.stringify(elements) === lastJson) return;   // Excalidraw also fires on load, zoom and selection
      clearTimeout(timer); $("#b-state").textContent = "Editing…"; timer = setTimeout(save, 1200); },
    UIOptions: { canvasActions: { loadScene: false, saveToActiveFile: false, export: { saveFileToDisk: true } } },
  }));
  $("#b-state").textContent = saved.scene ? "Saved" : "New board";
  $("#b-text").oninput = () => { clearTimeout(timer); timer = setTimeout(save, 1200); };
  const toPng = async () => {
    const blob = await Lib.exportToBlob({ elements: api_.getSceneElements(), files: api_.getFiles(), mimeType: "image/png",
      appState: { exportBackground: true, viewBackgroundColor: "#ffffff", exportWithDarkMode: false } });
    return new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(blob); });
  };
  $("#b-png").onclick = async () => { const el = document.createElement("a"); el.href = await toPng(); el.download = `${title}.png`; el.click(); };
  $("#b-undo-clear").onclick = async () => { if (!confirm("Replace this board with the previously saved version?")) return;
    try { await api("/api/board/restore", { key }); route(); } catch { toast("No earlier version yet"); } };
  if (paper) $("#b-attach").onclick = async () => {
    if (!api_.getSceneElements().length) return toast("Draw your working first");
    await save(); await api("/api/board/attach", { paper, qid, png: await toPng() });
    toast("Attached: the marker will see this working"); };
  const leave = () => { save(); window.removeEventListener("hashchange", leave); document.body.classList.remove("wide"); try { setTimeout(() => root.unmount(), 0); } catch {} };
  window.addEventListener("hashchange", leave);
}

// ---------------------------------------------------------------- Mistakes
async function pageMistakes() {
  const rows = await api("/api/mistakes");
  const mod = store.get("mistakes-mod", "");
  view.innerHTML = `<div class="head"><h1>Mistakes</h1><select id="m-mod">${moduleOptions(mod)}</select></div>
    <p class="muted small">Every mistake from marked papers, code reviews, the tutor and missed flashcards. Stored in each topic's <em>Gaps</em> section in Obsidian, so papers and the tutor target them.</p>
    <div class="card"><ul class="list" id="m-list"></ul></div>`;
  const draw = () => {
    const m = $("#m-mod").value; store.set("mistakes-mod", m);
    const rs = rows.filter((r) => !m || r.module === m);
    $("#m-list").innerHTML = rs.map((r) => `<li><div><div class="small">${esc(r.text)}</div><div class="small faint">${esc(r.date)} · ${esc(r.module)}</div></div>
      <a class="chip" href="#/topic?path=${encodeURIComponent(r.path)}">${esc(r.concept)}</a></li>`).join("") || '<li class="empty">No mistakes recorded yet.</li>';
  };
  $("#m-mod").onchange = draw; draw();
}

// ---------------------------------------------------------------- Papers
async function pagePapers() {
  const ps = await api("/api/papers");
  view.innerHTML = `<div class="head"><h1>Papers</h1></div><div class="cols">
    <div class="card"><ul class="list">${ps.map((p) => `
      <li><div><a href="#/paper?path=${encodeURIComponent(p.path)}">${esc(p.name)}</a><div class="small faint">${esc(p.module)} · ${esc(p.type)} · ${esc(p.marks ?? "?")} marks · ${esc(p.time ?? "?")}</div></div>
      <div class="row">${p.status === "marked" ? `<span class="tag ${p.score >= 70 ? "strong" : p.score >= 50 ? "shaky" : "weak"}">${esc(p.score)}%</span>` : `<span class="pill">${esc(p.status || "to do")}</span>`}
      ${p.marked ? `<a class="small" href="#/note?path=${encodeURIComponent(p.marked)}">feedback</a>` : ""}</div></li>`).join("") || '<li class="empty">No papers yet.</li>'}</ul></div>
    <div class="stack"><div class="card"><h2>New paper</h2>
      <label>Module</label><select id="p-mod" style="width:100%">${moduleOptions("", true)}</select>
      <label>Type</label><select id="p-type" style="width:100%"><option value="paper_targeted">Targeted: weak and overdue topics</option><option value="paper_full">Full coverage: mock exam</option><option value="paper_topic">One topic</option><option value="paper_quick">Quick quiz (15 min)</option></select>
      <label>Topic (optional)</label><input id="p-topic" list="concept-names" placeholder="e.g. Two's Complement" style="width:100%">
      <label>Anything else? (optional)</label><input id="p-notes" placeholder="e.g. weeks 1–5 only, harder" style="width:100%">
      <datalist id="concept-names"></datalist>
      <button class="primary" id="p-go" style="margin-top:14px;width:100%;justify-content:center">Generate paper</button></div>
      <div id="papers-job"></div></div></div>`;
  linkTopicList($("#p-mod"), $("#p-topic"), $("#concept-names"));
  restoreJob("papers", $("#papers-job"));
  const refreshList = () => setTimeout(() => { if (location.hash.startsWith("#/papers")) route(); }, 600);
  $("#p-go").onclick = () => startAction({ action: $("#p-type").value, module: $("#p-mod").value, topic: $("#p-topic").value, notes: $("#p-notes").value, context: "papers" },
    $("#papers-job"), { compact: true, onDone: refreshList });
}

async function pagePaper() {
  const p = await api(`/api/paper?path=${encodeURIComponent(qs().get("path"))}`);
  const marked = p.meta.status === "marked";
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(p.meta.module)}</div><h1>${esc(p.name)}</h1></div>
      <div class="row">${marked ? `<span class="tag ${p.meta.score >= 70 ? "strong" : p.meta.score >= 50 ? "shaky" : "weak"}">${esc(p.meta.score)}%</span>` : ""}
      <a class="btn" href="${obsidianLink(p.path)}">Obsidian</a></div></div>
    <div class="card" id="paper"></div>
    <div class="sticky-bar"><button id="timer">${icon("clock", 14)} <span>${esc(p.meta.time_limit || "Timer")}</span></button><span class="small faint" id="savestate"></span><span style="flex:1"></span>
      <button id="save">Save</button><button class="primary" id="markit">${marked ? "Re-mark" : "Submit for marking"}</button></div>
    <div id="paper-job" style="margin-top:16px"></div>`;
  const box = $("#paper");
  p.parts.forEach((part) => {
    const d = document.createElement("div");
    if (part.md !== undefined) { renderMd(part.md, d); box.appendChild(d); return; }
    d.className = "q-answer";
    const wk = `<div class="row small" style="margin-top:6px"><a href="${boardHref(`paper:${p.path}:${part.answer}`, `${p.name} · ${part.answer}`, location.hash, { paper: p.path, qid: part.answer })}">${icon("pencil", 13)} Work it out</a>
      ${(part.images || []).map((i) => `<a href="${fileUrl(i)}" target="_blank"><img src="${fileUrl(i)}" alt="attached working" class="thumb"></a>`).join("")}</div>`;
    if (part.options && part.options.length >= 2) {
      d.innerHTML = `<div class="mcq" data-id="${esc(part.answer)}">${part.options.map((o) => `<label><input type="radio" name="${esc(part.answer)}" value="${o}" ${part.text.trim().toUpperCase().slice(0, 1) === o ? "checked" : ""}><span>${o}</span></label>`).join("")}</div>${wk}`;
    } else d.innerHTML = `<textarea data-id="${esc(part.answer)}" placeholder="Your answer…">${esc(part.text)}</textarea>${wk}`;
    box.appendChild(d);
  });
  const collect = () => {
    const a = {};
    $$("textarea[data-id]", box).forEach((t) => (a[t.dataset.id] = t.value));
    $$(".mcq", box).forEach((m) => (a[m.dataset.id] = ($("input:checked", m) || {}).value || ""));
    return a;
  };
  const save = async () => { await api("/api/paper/answers", { path: p.path, answers: collect() }); $("#savestate").textContent = "saved " + new Date().toLocaleTimeString().slice(0, 5); };
  box.addEventListener("change", save);
  let typing; box.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(save, 1500); });
  $("#save").onclick = save;
  const ctx = `paper:${p.path}`;
  const done = () => setTimeout(() => toast("Marked: mastery updated"), 100);
  restoreJob(ctx, $("#paper-job"), { onDone: done });
  $("#markit").onclick = async () => { await save(); startAction({ action: "mark", path: p.path, context: ctx }, $("#paper-job"), { onDone: done });
    $("#paper-job").scrollIntoView({ behavior: "smooth" }); };
  $("#timer").onclick = (e) => {
    const mins = parseInt(p.meta.time_limit) || 60; let left = mins * 60; const b = e.target; b.disabled = true;
    const t = setInterval(() => { if (!document.body.contains(b)) return clearInterval(t); left--; $("span", b).textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
      if (left <= 0) { clearInterval(t); $("span", b).textContent = "Time's up"; toast("Time's up", 6000); } }, 1000);
  };
}

// ---------------------------------------------------------------- Code
async function pageCode() {
  const ps = await api("/api/problems");
  const codeMods = MODULES.filter((m) => m.language);
  view.innerHTML = `<div class="head"><h1>Code</h1></div><div class="cols">
    <div class="card"><ul class="list">${ps.map((p) => `
      <li><div><a href="#/problem?dir=${encodeURIComponent(p.dir)}">${esc(p.name)}</a><div class="small faint">${esc(p.module)} · ${esc(p.language)} · level ${esc(p.level)}</div></div>
      <span class="tag ${p.status === "solved" ? "strong" : "untested"}">${esc(p.status)}</span></li>`).join("") || '<li class="empty">No problems yet. Set one →</li>'}</ul></div>
    <div class="stack"><div class="card"><h2>New problem</h2>
      <label>Module</label><select id="c-mod" style="width:100%">${codeMods.map((m) => `<option>${esc(m.name)}</option>`).join("")}</select>
      <label>Topic (optional: default is your weakest)</label><input id="c-topic" list="cn" style="width:100%">
      <datalist id="cn"></datalist>
      <label>Anything else?</label><input id="c-notes" placeholder="e.g. harder, use pointers" style="width:100%">
      <div class="row" style="margin-top:14px"><button class="primary" id="c-go">Set problem</button><button id="c-teach">Teach me this topic</button></div>
      <p class="small faint" style="margin-bottom:0">Levels: 1 predict · 2 fix the bug · 3 implement · 4 apply · 5 optimise.</p></div>
      <div id="code-job"></div></div></div>`;
  linkTopicList($("#c-mod"), $("#c-topic"), $("#cn"));
  restoreJob("code", $("#code-job"), { compact: true });
  const refreshList = () => setTimeout(() => { if (location.hash.startsWith("#/code")) route(); }, 600);
  const val = () => ({ module: $("#c-mod").value, topic: $("#c-topic").value, notes: $("#c-notes").value, context: "code" });
  $("#c-go").onclick = () => startAction({ action: "problem", ...val() }, $("#code-job"), { compact: true, onDone: refreshList });
  $("#c-teach").onclick = () => { if (!$("#c-topic").value) return toast("Pick a topic first"); startAction({ action: "teach", ...val() }, $("#code-job"), { compact: true }); };
}

const MONACO = "https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min";
function loadMonaco() {
  if (window.monaco) return Promise.resolve(window.monaco);
  return new Promise((res) => {
    const go = () => {
      window.MonacoEnvironment = { getWorkerUrl: () => `data:text/javascript;charset=utf-8,${encodeURIComponent(`self.MonacoEnvironment={baseUrl:'${MONACO}/'};importScripts('${MONACO}/vs/base/worker/workerMain.js');`)}` };
      require.config({ paths: { vs: `${MONACO}/vs` } });
      require(["vs/editor/editor.main"], () => res(window.monaco));
    };
    window.require ? go() : setTimeout(() => loadMonaco().then(res), 200);
  });
}
const LANG = { py: "python", c: "c", h: "c", hs: "haskell", java: "java", sh: "shell", sql: "sql", js: "javascript" };

async function pageProblem() {
  const dir = qs().get("dir");
  const p = (await api("/api/problems")).find((x) => x.dir === dir);
  if (!p) { view.innerHTML = "<p>Problem not found.</p>"; return; }
  const readme = await api(`/api/note?path=${encodeURIComponent(p.readme)}`);
  const sol = p.solution ? await api(`/api/file?path=${encodeURIComponent(p.solution)}`) : null;
  const autorun = store.get("autorun", true);
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(p.module)} · level ${esc(p.level)} · ${esc(p.language)}</div><h1>${esc(p.name)}</h1></div>
      <div class="row"><span class="tag ${p.status === "solved" ? "strong" : "untested"}">${esc(p.status)}</span>
      ${sol ? `<a class="btn" href="vscode://file/${encodeURI(sol.abs.replace(/\\/g, "/"))}">Open in VS Code</a>` : ""}</div></div>
    <div class="ide">
      <div class="card"><div id="readme"></div></div>
      <div><div id="editor"></div>
        <div class="toolbar"><button class="primary" id="run">${icon("play", 13)} Run tests <kbd>Ctrl ↵</kbd></button>
          <label class="row" style="margin:0;font-size:.85em"><input type="checkbox" id="autorun" ${autorun ? "checked" : ""}> run on save</label>
          <span style="flex:1"></span><span class="small faint" id="savestate"></span>
          <a class="btn" href="${boardHref(`problem:${p.dir}`, p.name)}">${icon("pencil", 14)} Whiteboard</a><button id="hint">${icon("bulb", 14)} Hint</button><button id="check">Review my code</button></div>
        <div class="out hidden" id="out"></div>
        <div id="problem-job" style="margin-top:12px"></div></div></div>`;
  renderMd(readme.content, $("#readme"));
  const ext = (p.solution || "").split(".").pop();
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const monaco = await loadMonaco();
  const ed = monaco.editor.create($("#editor"), { value: sol ? sol.content : "", language: LANG[ext] || "plaintext", theme: dark ? "vs-dark" : "vs",
    automaticLayout: true, fontSize: 14, fontFamily: "JetBrains Mono, Consolas, monospace", minimap: { enabled: false }, scrollBeyondLastLine: false, tabSize: 4 });
  let timer;
  const save = async () => { if (!p.solution) return; await api("/api/file", { path: p.solution, content: ed.getValue() }); $("#savestate").textContent = "saved"; };
  const run = async () => {
    await save(); const out = $("#out"); out.classList.remove("hidden", "pass", "fail"); out.textContent = "Running…";
    const r = await api("/api/problem/test", { dir: p.dir });
    out.classList.add(r.ok ? "pass" : "fail");
    out.textContent = `${r.ok ? "All public tests pass" : "Some tests fail"} · ${r.secs}s\n\n${r.output}`;
  };
  ed.onDidChangeModelContent(() => { $("#savestate").textContent = "…"; clearTimeout(timer);
    timer = setTimeout(async () => { await save(); if ($("#autorun").checked) run(); }, 1200); });
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, run);
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => { save(); if ($("#autorun").checked) run(); });
  $("#autorun").onchange = (e) => store.set("autorun", e.target.checked);
  $("#run").onclick = run;
  const ctx = `problem:${p.dir}`;
  restoreJob(ctx, $("#problem-job"));
  $("#check").onclick = async () => { await save(); startAction({ action: "check", dir: p.dir, context: ctx }, $("#problem-job")); };
  $("#hint").onclick = async () => { await save(); startAction({ action: "hint", dir: p.dir, context: ctx }, $("#problem-job")); };
}

// ---------------------------------------------------------------- Tutor (Claude + your lecture files)
async function pageTutor() {
  let chatId = qs().get("chat") || store.get("chat-id", null);
  if (qs().get("chat")) store.set("chat-id", chatId);
  const mod = sessionStorage.getItem("tutor-module") ?? store.get("tutor-module", "");
  sessionStorage.removeItem("tutor-module");
  view.innerHTML = `<div class="head"><h1>Tutor</h1><div class="row"><select id="t-module">${moduleOptions(mod)}</select><button id="newchat">New chat</button></div></div>
    <p class="small muted" style="margin-top:-6px">Checks your Obsidian notes and past mistakes first, checks exact course content against your lecture files (with page numbers), then teaches and quizzes you. Every chat is saved in <em>Chats/</em> in Obsidian.</p>
    <div class="chat" id="chat"></div>
    <div class="composer"><textarea id="cmsg" rows="1" placeholder="Ask anything, e.g. 'quiz me on K-maps' or 'why is my overflow answer wrong'"></textarea><button class="primary" id="csend">Send</button></div>`;
  const chat = $("#chat");
  const addMe = (text) => { const d = document.createElement("div"); d.className = "msg me"; d.textContent = text; chat.appendChild(d); };
  const addBot = (jobId) => {
    const d = document.createElement("div"); d.className = "msg bot"; chat.appendChild(d);
    jobCard(d, jobId).then(() => window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" }));
  };
  if (chatId) {
    const js = (await api(`/api/jobs?context=${encodeURIComponent("chat:" + chatId)}`)).reverse();
    js.forEach((j) => { addMe(j.user_message || j.title); addBot(j.id); });
  }
  if (!chat.children.length) chat.innerHTML = '<div class="empty" id="hello">Try: “Explain two\'s complement overflow with an example”, or “Quiz me on what I got wrong this week”.</div>';
  const send = async () => {
    const m = $("#cmsg").value.trim(); if (!m) return;
    $("#cmsg").value = ""; $("#hello")?.remove();
    const module = $("#t-module").value; store.set("tutor-module", module);
    addMe(m);
    const r = await api("/api/chat", { message: m, chat_id: chatId, module });
    chatId = r.chat_id; store.set("chat-id", chatId);
    addBot(r.job);
    window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  };
  $("#csend").onclick = send;
  $("#cmsg").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  $("#cmsg").oninput = (e) => { e.target.style.height = "auto"; e.target.style.height = e.target.scrollHeight + "px"; };
  $("#newchat").onclick = () => { store.set("chat-id", null); route(); };
  const pre = sessionStorage.getItem("tutor-prefill");
  if (pre) { sessionStorage.removeItem("tutor-prefill"); $("#cmsg").value = pre; send(); }
}

// ---------------------------------------------------------------- Flashcards (spaced repetition over the cards in your notes)
async function pageCards() {
  const mode = store.get("cards-mode", "spaced");
  view.innerHTML = `<div class="head"><h1>Flashcards</h1><div class="row"><select id="f-mod">${moduleOptions(store.get("cards-mod", ""))}</select>
    <div class="seg"><button data-mode="spaced">Review</button><button data-mode="proposals">New cards <span id="prop-n" class="badge hidden"></span></button><button data-mode="simple">Simple</button></div></div></div>
    <div id="f-body"></div>`;
  $$("[data-mode]").forEach((b) => { b.classList.toggle("on", b.dataset.mode === mode); b.onclick = () => { store.set("cards-mode", b.dataset.mode); route(); }; });
  $("#f-mod").onchange = () => { store.set("cards-mod", $("#f-mod").value); route(); };
  api(`/api/proposals?module=${encodeURIComponent($("#f-mod").value)}`).then((ps) => { const b = $("#prop-n"); if (b && ps.length) { b.textContent = ps.length; b.classList.remove("hidden"); } });
  return mode === "simple" ? simpleCards() : mode === "proposals" ? proposalCards() : spacedCards();
}

async function spacedCards() {
  const body = $("#f-body"), module = $("#f-mod").value, token = alive;
  let q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`);
  let shown = false, typed = store.get("cards-typed", false);
  const keyHandler = (e) => {
    if (token !== alive) return document.removeEventListener("keydown", keyHandler);
    if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) && e.key !== "Enter") return;
    const k = e.key.toLowerCase();
    if (!shown && (k === " " || k === "enter")) { e.preventDefault(); reveal(); }
    else if (shown && ["1", "2", "3", "4"].includes(k)) grade(["again", "hard", "good", "easy"][+k - 1]);
    else if (k === "z" || k === "u") undo();
    else if (k === "s") suspend();
    else if (k === "f") report();
    else if (k === "o") openSource();
  };
  document.addEventListener("keydown", keyHandler);
  const card = () => q.cards[0];
  const draw = () => {
    const c = card();
    if (!c) return drawDone();
    body.innerHTML = `<div class="row small faint" style="margin-bottom:8px"><span>${q.due} due · ${q.new} new</span><span style="flex:1"></span>
        <a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.concept)}</a>·<span class="tag ${c.status === "new" ? "untested" : "strong"}">${esc(c.status)}</span></div>
      <div class="card flash" id="fc" tabindex="0" aria-live="polite"><div class="q" id="fq"></div>
        ${typed && !shown ? '<input id="typed" placeholder="Type your answer, then Enter" style="max-width:420px;margin:0 auto;width:100%">' : ""}
        <div class="a ${shown ? "" : "hidden"}" id="fa"></div>${shown && c._typed ? `<div class="small muted">You typed: ${esc(c._typed)}</div>` : ""}
        ${shown ? "" : '<div class="faint small">Space to reveal</div>'}</div>
      ${shown ? `<div class="grades">${["again", "hard", "good", "easy"].map((g, i) => `<button class="${g === "good" ? "primary" : ""}" data-g="${g}"><b>${g[0].toUpperCase() + g.slice(1)}</b><span class="small">${esc(c.preview[g])} · ${i + 1}</span></button>`).join("")}</div>` : ""}
      <div class="row small" style="justify-content:center;margin-top:14px;gap:14px">
        <button class="ghost" id="k-undo">${icon("undo", 14)} Undo <kbd>Z</kbd></button><button class="ghost" id="k-sus">Suspend <kbd>S</kbd></button><button class="ghost" id="k-rep">${icon("flag", 14)} Bad card <kbd>F</kbd></button>
        <button class="ghost" id="k-src">Source <kbd>O</kbd></button><a class="btn ghost" href="${boardHref(`card:${c.concept}:${c.q.slice(0, 40)}`, c.concept, location.hash, { q: c.q })}">${icon("pencil", 14)} Work it out</a>
        <label class="row" style="margin:0"><input type="checkbox" id="k-typed" ${typed ? "checked" : ""}> type answers</label></div>`;
    renderMd(c.q, $("#fq")); renderMd(c.a, $("#fa"));
    $("#fc").onclick = () => !shown && !typed && reveal();
    $$("[data-g]").forEach((b) => (b.onclick = () => grade(b.dataset.g)));
    $("#k-undo").onclick = undo; $("#k-sus").onclick = suspend; $("#k-rep").onclick = report; $("#k-src").onclick = openSource;
    $("#k-typed").onchange = (e) => { typed = e.target.checked; store.set("cards-typed", typed); draw(); };
    if ($("#typed")) { $("#typed").focus(); $("#typed").onkeydown = (e) => { if (e.key === "Enter") { card()._typed = e.target.value; reveal(); } }; }
  };
  const reveal = () => { if (!card()) return; shown = true; draw(); };
  const busy = { v: false };
  const grade = async (g) => {
    if (busy.v || !card()) return; busy.v = true;
    const c = card();
    try {
      const r = await api("/api/srs/review", { id: c.id, grade: g, review_id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random()) });
      if (r.leech) toast("This card keeps slipping, so it's suspended and flagged for a rewrite (see Flagged cards)", 6000);
      else toast(`${g[0].toUpperCase() + g.slice(1)}: back in ${r.next}`, 1400);
      q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`);
    } finally { busy.v = false; shown = false; draw(); }
  };
  const undo = async () => { const r = await api("/api/srs/undo", {}); toast(r.undone ? "Undid last review" : "Nothing to undo");
    q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`); if (r.card) q.cards.sort((a, b) => (b.id === r.card) - (a.id === r.card)); shown = false; draw(); };
  const suspend = async () => { if (!card()) return; await api("/api/srs/flag", { id: card().id, suspend: true }); toast("Suspended. Unsuspend from the stats below."); q.cards.shift(); shown = false; draw(); };
  const report = async () => { if (!card()) return; const why = prompt("What's wrong with this card? (wrong, vague, too long, duplicate…)"); if (!why) return;
    await api("/api/srs/flag", { id: card().id, report: why }); toast("Flagged: listed in Progress/flashcards/Flagged cards.md"); };
  const openSource = () => card() && (location.hash = `#/topic?path=${encodeURIComponent(card().path)}`);
  const drawDone = async () => {
    const s = await api("/api/srs/stats");
    const max = Math.max(1, ...s.forecast);
    body.innerHTML = `<div class="card flash" style="cursor:default"><div class="q">All done for now</div>
        <div class="muted small">${q.new_done} new and ${q.rev_done} reviews today. New cards per day: <input id="npd" type="number" min="0" max="999" value="${q.settings.new_per_day}" style="width:70px"></div></div>
      <div class="grid" style="margin-top:14px">
        <div class="card"><h2>Retention</h2><div class="stat">${s.retention === null ? "–" : s.retention + "%"}</div><div class="small faint">of review cards remembered, last 30 days (${s.retention_n} reviews)</div></div>
        <div class="card"><h2>Next 7 days</h2><div class="forecast">${s.forecast.map((n, i) => `<div title="${n} cards"><span style="height:${(100 * n) / max}%"></span><small>${i === 0 ? "today" : "+" + i}</small></div>`).join("")}</div></div>
        <div class="card"><h2>Cards</h2><div class="small">${s.total} total · ${s.new} not started · ${s.suspended} suspended</div>
          ${s.hardest.length ? `<div class="small faint" style="margin-top:8px">Most forgotten: ${s.hardest.map(([p, n]) => esc(p.split("/").pop().replace(".md", "")) + ` (${n})`).join(", ")}</div>` : ""}</div>
      </div>
      ${s.leeches.length ? `<div class="card" style="margin-top:14px"><h2>Cards to rewrite (forgotten 6+ times)</h2><ul class="list">${s.leeches.map((l) => `<li><span class="small">${esc(l.q)}</span>
        <span class="row"><a class="small" href="#/topic?path=${encodeURIComponent(l.path)}">${esc(l.concept)}</a><button class="ghost small" data-unsus="${esc(l.id)}">Unsuspend</button></span></li>`).join("")}</ul></div>` : ""}`;
    $("#npd").onchange = async (e) => { await api("/api/srs/settings", { new_per_day: e.target.value }); route(); };
    $$("[data-unsus]").forEach((b) => (b.onclick = async () => { await api("/api/srs/flag", { id: b.dataset.unsus, suspend: false }); route(); }));
  };
  draw();
}

async function proposalCards() {
  // AI-written cards wait here. Nothing reaches your notes or reviews until you approve it.
  const body = $("#f-body");
  const items = await api(`/api/proposals?module=${encodeURIComponent($("#f-mod").value)}`);
  if (!items.length) { body.innerHTML = '<div class="card empty">No new cards waiting. When new lectures are processed, their suggested cards appear here for you to check.</div>'; return; }
  const groups = {};
  items.forEach((i) => (groups[i.note] ||= []).push(i));
  const showRejected = store.get("show-rejected", false);
  body.innerHTML = `<p class="small muted" style="margin-top:0">Suggested from your lecture notes. Check each one against its quoted evidence, then edit, approve or reject it.
      <b>${items.filter((i) => i.gate.verdict === "ok").length}</b> passed every check, <b>${items.filter((i) => i.gate.verdict === "warn").length}</b> need a look,
      <b>${items.filter((i) => i.gate.verdict === "reject").length}</b> were auto-rejected
      (<a href="#" id="tog-rej">${showRejected ? "hide" : "show"}</a>).</p>` +
    Object.entries(groups).map(([note, ps]) => {
      const vis = ps.filter((p) => showRejected || p.gate.verdict !== "reject");
      if (!vis.length) return "";
      const clean = vis.filter((p) => p.gate.verdict === "ok").length;
      return `<div class="card prop-group" style="margin-bottom:14px"><div class="head"><div><h2 style="margin:0">${esc(ps[0].concept)}</h2><div class="small faint">${esc(ps[0].module)} · ${esc(ps[0].lecture)}</div></div>
        ${clean ? `<button data-bulk="${esc(vis.filter((p) => p.gate.verdict === "ok").map((p) => p.id).join(","))}">Approve the ${clean} clean card${clean > 1 ? "s" : ""}</button>` : ""}</div>
        ${vis.map((p) => `<div class="prop" data-id="${esc(p.id)}">
          <div class="row" style="justify-content:space-between"><span class="tag ${p.gate.verdict === "ok" ? "strong" : p.gate.verdict === "warn" ? "shaky" : "weak"}">${p.gate.verdict === "ok" ? "Passed checks" : p.gate.verdict === "warn" ? "check this" : "auto-rejected"}</span>
            <span class="small faint">${esc(p.type)}${p.source ? " · " + esc(p.source) : ""}</span></div>
          <label>Question</label><textarea class="pq" rows="2">${esc(p.q)}</textarea>
          <label>Answer</label><textarea class="pa" rows="2">${esc(p.a)}</textarea>
          ${p.evidence ? `<blockquote class="small">“${esc(p.evidence)}”</blockquote>` : '<div class="small bad">No evidence quote: check this against the slides.</div>'}
          ${p.gate.reasons.length ? `<div class="small muted row">${icon("alert", 13)} ${p.gate.reasons.map(esc).join(" · ")}</div>` : ""}
          <div class="row" style="margin-top:8px"><button class="primary" data-act="approve">Approve</button><button data-act="reject">Reject</button>
            <a class="small" href="${obsidianLink(p.note)}">open note</a></div></div>`).join("")}</div>`;
    }).join("");
  $("#tog-rej").onclick = (e) => { e.preventDefault(); store.set("show-rejected", !showRejected); route(); };
  $$(".prop").forEach((el) => $$("[data-act]", el).forEach((b) => (b.onclick = async () => {
    const orig = items.find((i) => i.id === el.dataset.id);
    const q = $(".pq", el).value.trim(), a = $(".pa", el).value.trim();
    const edited = b.dataset.act === "approve" && (q !== orig.q || a !== orig.a);
    await api("/api/proposals/decide", { id: el.dataset.id, action: b.dataset.act, ...(edited ? { q, a } : {}) });
    el.outerHTML = `<div class="small ${b.dataset.act === "approve" ? "ok" : "faint"}" style="padding:8px 0">${b.dataset.act === "approve" ? "Added to your notes and reviews" : "Rejected"}${edited ? " (with your edits)" : ""}</div>`;
  })));
  $$("[data-bulk]").forEach((b) => (b.onclick = async () => {
    const r = await api("/api/proposals/bulk", { ids: b.dataset.bulk.split(",") });
    toast(`Approved ${r.approved} card(s)`); route();
  }));
}

async function simpleCards() {
  // The original mode: every card, weakest topics first, no scheduling.
  const body = $("#f-body");
  const cards = await api(`/api/flashcards?module=${encodeURIComponent($("#f-mod").value)}`);
  let i = 0, shown = false, right = 0;
  const show = () => {
    if (!cards.length) { body.innerHTML = '<div class="card empty">No flashcards yet.</div>'; return; }
    if (i >= cards.length) { body.innerHTML = `<div class="card flash"><div class="q">Done: ${right}/${cards.length}</div><div><button id="again">Again</button></div></div>`; $("#again").onclick = route; return; }
    const c = cards[i];
    body.innerHTML = `<div class="small faint row" style="margin:0 0 8px">${i + 1} / ${cards.length} · <a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.concept)}</a></div>
      <div class="card flash" id="fc"><div class="q" id="fq"></div><div class="a ${shown ? "" : "hidden"}" id="fa"></div>${shown ? "" : '<div class="faint small">tap to reveal</div>'}</div>
      ${shown ? '<div class="row" style="justify-content:center;margin-top:14px"><button id="no">Didn\'t know</button><button class="primary" id="yes">Knew it</button></div>' : ""}`;
    renderMd(c.q, $("#fq")); renderMd(c.a, $("#fa"));
    $("#fc").onclick = () => { shown = true; show(); };
    if (shown) {
      $("#yes").onclick = () => { right++; i++; shown = false; show(); };
      $("#no").onclick = () => { api("/api/flashcards/miss", { path: c.path, q: c.q }); i++; shown = false; show(); };
    }
  };
  show();
}

// ---------------------------------------------------------------- Activity (a log, never re-renders under you)
// Where a job was started, as a link back to that page
function contextHref(j) {
  const c = j.context || "";
  if (c.startsWith("paper:")) return [`#/paper?path=${encodeURIComponent(c.slice(6))}`, "the paper"];
  if (c.startsWith("problem:")) return [`#/problem?dir=${encodeURIComponent(c.slice(8))}`, "the problem"];
  if (c.startsWith("topic:")) return [`#/topic?path=${encodeURIComponent(c.slice(6))}`, "the topic"];
  if (c.startsWith("chat:")) return [`#/tutor?chat=${encodeURIComponent(c.slice(5))}`, "the chat"];
  return { papers: ["#/papers", "Papers"], code: ["#/code", "Code"], home: ["#/home", "Today"], sync: ["#/slides", "Slides"] }[c] || null;
}
async function pageActivity() {
  const js = await api("/api/jobs");
  view.innerHTML = `<div class="head"><h1>Activity</h1></div><p class="small muted" style="margin-top:-12px">Everything Claude and the sync have done. Open one to see the result, jump to what it made, or <b>Undo</b> it. × removes an entry from this list.</p>
    <div class="card"><ul class="list">${js.map((j) => { const where = contextHref(j); return `<li style="display:block"><details data-id="${esc(j.id)}"><summary style="cursor:pointer;list-style:none">
      <div class="act-row"><span class="row">${j.status === "running" ? '<span class="spinner"></span>' : j.status === "done" ? `<span class="ok">${icon("check", 14)}</span>` : `<span class="bad">${icon("alert", 14)}</span>`} ${esc(j.title)}</span>
      <span class="row small faint">${where ? `<a class="where" href="${where[0]}" onclick="event.stopPropagation()">Go to ${esc(where[1])} ${icon("arrow", 12)}</a>` : ""}
      ${new Date(j.started * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}
      ${j.status !== "running" ? `<button class="ghost del-job" data-del="${esc(j.id)}" title="Remove from this list (keeps its changes)" aria-label="Remove from list">${icon("x", 13)}</button>` : ""}</span></div></summary><div class="body" style="margin-top:8px"></div></details></li>`; }).join("") || '<li class="empty">Nothing yet.</li>'}</ul></div>`;
  $$("details[data-id]").forEach((d) => d.addEventListener("toggle", () => { if (d.open && !d.dataset.loaded) { d.dataset.loaded = 1; jobCard($(".body", d), d.dataset.id); } }));
  $$("[data-del]").forEach((b) => (b.onclick = async (e) => {
    e.preventDefault(); e.stopPropagation();
    await api(`/api/job/${b.dataset.del}/delete`, {});
    b.closest("li").remove(); toast("Removed from Activity (its changes are kept)");
  }));
}

// ---------------------------------------------------------------- router
const routes = { board: pageBoard, home: pageHome, topics: pageTopics, slides: pageSlides, topic: pageTopic, note: pageNote, mistakes: pageMistakes, papers: pagePapers, paper: pagePaper,
  code: pageCode, problem: pageProblem, tutor: pageTutor, cards: pageCards, activity: pageActivity };
const tabOf = { topic: "topics", paper: "papers", problem: "code", note: "home", activity: "" };
async function route() {
  alive++;
  const name = (location.hash.replace(/^#\//, "").split("?")[0]) || "home";
  $$("#tabs a").forEach((x) => x.classList.toggle("active", x.dataset.tab === (tabOf[name] ?? name)));
  try {
    CONCEPTS = await api("/api/concepts");
    if (!MODULES.length) MODULES = (await api("/api/overview")).modules;
    await (routes[name] || pageHome)();
  } catch (e) { view.innerHTML = `<div class="card"><b>Something went wrong.</b><pre>${esc(e.message)}</pre></div>`; }
  window.scrollTo(0, 0);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-push]");
  if (!b) return;
  b.disabled = true; const label = b.textContent; b.textContent = "Sending…";
  try {
    const r = await api("/api/nlm/push", { path: b.dataset.push });
    b.outerHTML = `<a class="btn ghost" href="${r.url}" target="_blank" rel="noopener">${icon("check", 14)} In "My notes: ${esc(r.module)}" ${icon("external", 12)}</a>`;
  } catch (err) { b.disabled = false; b.textContent = label; toast(err.message.replace(/^\d+ /, "").slice(0, 160), 6000); }
});
window.addEventListener("hashchange", route);
route();
