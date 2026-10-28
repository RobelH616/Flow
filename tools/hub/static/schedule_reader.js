// Schedule (where each module should be up to, and the term as a calendar) and the book reader (flip through
// Library PDFs page by page). Loaded after app.js and uses its helpers (api, esc, icon, $, $$, qs, store, toast, view).

// ---------------------------------------------------------------- Schedule
const MOD_SHORT = { "Computer Architecture": "Comp Arch", "Imperative and Functional Programming": "IFP",
  "Mathematics A": "Maths A", "Software Tools": "Software Tools" };
const shortMod = (m) => MOD_SHORT[m] || m;
const dshort = (s) => (s ? new Date(s + "T12:00").toLocaleDateString([], { day: "numeric", month: "short" }) : "");
const lectureHref = (l, m) => `#/note?path=${encodeURIComponent(l.path)}&seq=${encodeURIComponent(m)}`;

async function setStudied(path, done) {
  try { await api("/api/lecture/studied", { path, done }); return true; }
  catch (e) { toast(e.message.replace(/^\d+ /, ""), 5000); return false; }
}

// Today: one line per module (where it's up to, and what to catch up on)
async function drawUpTo(box) {
  const s = await api("/api/schedule").catch(() => null);
  if (!s || !box || !document.body.contains(box)) return;
  box.innerHTML = `<div class="head"><h2>Lectures</h2><a class="small" href="#/schedule">Week ${s.week}${s.reading_week ? " · reading week" : ""} ${icon("arrow", 11)}</a></div>
    <ul class="list small">${s.modules.map((m) => {
      const up = m.lectures[m.upto], n = m.behind.length;
      return `<li><span><b>${esc(shortMod(m.module))}</b> · ${up ? `up to <a href="${lectureHref(up, m.module)}">${esc(up.name)}</a>` : "not started"}</span>
        <a class="${n ? "sch-behind" : "faint"}" href="#/schedule">${n ? `${n} to catch up` : "on track"}</a></li>`;
    }).join("")}</ul>`;
}

const catchRow = (l, module) => `<li class="rm-row"><input type="checkbox" data-lst="${esc(l.path)}" aria-label="Studied">
  <div class="rm-text"><a href="${lectureHref(l, module)}">${esc(l.name)}</a> <span class="small faint">week ${l.week}${l.date ? " · " + dshort(l.date) : ""}</span></div></li>`;

// My week: the uni classes the units publish + the student's own study blocks (Progress/Timetable.md)
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
function weekCard(t) {
  const today = WEEKDAYS[(new Date().getDay() + 6) % 7];
  const days = WEEKDAYS.filter((d, i) => i < 5 || t.blocks.some((b) => b.day === d));
  return `<div class="card" id="tt"><div class="head"><h2>${icon("calendar", 15)} My week</h2>
      <a class="small" href="#/note?path=${encodeURIComponent(t.note)}">Timetable note</a></div>
    <p class="small muted" style="margin-top:-4px">Uni classes come from the unit sites (Computer Architecture and IFP times aren't public: add them from your timetable).
      Change anything here, or just tell the <a href="#/tutor">Tutor</a> ("move my Monday study block to 4pm"). Every change is saved in Obsidian.</p>
    <div class="tt-grid" style="--n:${days.length}">${days.map((d) => `<div class="tt-day ${d === today ? "today" : ""}"><div class="tt-h">${d}${d === today ? ' <span class="tag strong">today</span>' : ""}</div>
      ${t.blocks.filter((b) => b.day === d).map((b) => `<div class="tt-b ${b.uni ? "uni" : "mine"}" title="${esc(b.where || "")}${b.source ? " · " + esc(b.source) : ""}">
        <span class="small faint">${esc(b.time)}</span><span>${esc(b.what)}</span>${b.where ? `<span class="small faint">${esc(b.where)}</span>` : ""}
        <button class="ghost small tt-x" data-tt-x="${d}|${esc(b.time)}" title="Remove">×</button></div>`).join("") || '<div class="small faint">–</div>'}</div>`).join("")}</div>
    <div class="composer tt-add"><select id="tt-day">${WEEKDAYS.map((d) => `<option ${d === today ? "selected" : ""}>${d}</option>`).join("")}</select>
      <input id="tt-time" placeholder="14:00-16:00" style="width:120px"><input id="tt-what" placeholder="What (e.g. IFP: pointer exercises)" style="flex:1;min-width:0">
      <label class="small"><input type="checkbox" id="tt-uni"> uni class</label><button class="primary" id="tt-add">Add</button></div>
    ${t.changes.length ? `<details class="small" style="margin-top:8px"><summary class="faint">Recent changes</summary><ul class="list small">${t.changes.slice().reverse().map((c) => `<li><span>${esc(c)}</span></li>`).join("")}</ul></details>` : ""}</div>`;
}
function wireWeek() {
  const redraw = (t) => { $("#tt").outerHTML = weekCard(t); wireWeek(); };
  $("#tt-add").onclick = async () => {
    const what = $("#tt-what").value.trim(); if (!what) return $("#tt-what").focus();
    try { redraw(await api("/api/timetable", { day: $("#tt-day").value, time: $("#tt-time").value, what, uni: $("#tt-uni").checked })); toast("Added to your week"); }
    catch (e) { toast(e.message.replace(/^\d+ /, ""), 5000); }
  };
  $$("[data-tt-x]").forEach((b) => (b.onclick = async () => {
    const [day, time] = b.dataset.ttX.split("|");
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "remove?"; return; }
    redraw(await api("/api/timetable", { day, time, remove: true }));
  }));
}

async function pageSchedule() {
  const [s, tt] = await Promise.all([api("/api/schedule"), api("/api/timetable")]);
  const wk = s.weeks.find((w) => w.week === s.week);
  const moduleCard = (m) => {
    const L = m.lectures, up = L[m.upto], nx = m.next !== null ? L[m.next] : null, mine = L[m.mine];
    const gap = m.behind.length;
    return `<div class="card sch-mod"><div class="head"><h2>${esc(m.module)}</h2>
        <span class="tag ${gap ? (gap > 2 ? "weak" : "shaky") : "strong"}">${gap ? `${gap} behind` : "on track"}</span></div>
      <div class="sch-rows small">
        <div><span class="faint">Should be up to</span>${up ? `<a href="${lectureHref(up, m.module)}">${esc(up.name)}</a><span class="faint">${up.week !== null ? `week ${up.week}` : ""}${up.date ? " · " + dshort(up.date) : ""}</span>` : "<span>nothing yet</span>"}</div>
        <div><span class="faint">You're up to</span>${mine ? `<a href="${lectureHref(mine, m.module)}">${esc(mine.name)}</a><span class="faint">ticked ${dshort(mine.studied)}</span>` : "<span>nothing ticked yet</span>"}</div>
        <div><span class="faint">Next</span>${nx ? `<a href="${lectureHref(nx, m.module)}">${esc(nx.name)}</a><span class="faint">${nx.term === "TB2" ? "next term" : nx.date ? dshort(nx.date) : ""}</span>` : "<span>all given</span>"}</div>
      </div>
      ${gap ? `<div class="head" style="margin:10px 0 4px"><span class="small faint">Catch up (tick each once you've read the notes and done its worksheet or exercises)</span>
          ${gap > 1 ? `<button class="ghost small" data-all="${esc(m.module)}">I've studied all of these</button>` : ""}</div>
        <ul class="rm-list">${m.behind.slice(0, 6).map((i) => catchRow(L[i], m.module)).join("")}</ul>
        ${gap > 6 ? `<details class="sch-more"><summary class="small">${gap - 6} more</summary><ul class="rm-list">${m.behind.slice(6).map((i) => catchRow(L[i], m.module)).join("")}</ul></details>` : ""}` : ""}
    </div>`;
  };
  // the calendar: teaching weeks down, modules across; this week highlighted, reading week marked
  const cell = (m, w) => {
    const here = m.lectures.filter((l) => l.term !== "TB2" && Number(l.week) === w.week);
    if (!here.length) return `<td class="faint">${w.reading ? "" : "·"}</td>`;
    return `<td>${here.map((l) => `<label class="sch-chip ${l.studied ? "done" : l.due ? "due" : ""}" title="${esc(l.name)}${l.date ? " · " + dshort(l.date) : ""}">
      <input type="checkbox" data-lst="${esc(l.path)}" ${l.studied ? "checked" : ""} aria-label="Studied ${esc(l.name)}">
      <a href="${lectureHref(l, m.module)}">${esc(l.name.length > 34 ? l.name.slice(0, 32) + "…" : l.name)}</a></label>`).join("")}</td>`;
  };
  const tb2 = s.modules.map((m) => ({ m, ls: m.lectures.filter((l) => l.term === "TB2") })).filter((x) => x.ls.length);
  view.innerHTML = `<div class="head page-head"><div><div class="eyebrow">Teaching week ${s.week}${wk ? ` · ${dshort(wk.from)}–${dshort(wk.to)}` : ""}</div>
      <h1>Schedule</h1></div></div>
    ${s.reading_week ? `<div class="notice small"><div class="row">${icon("book", 15)} <span><b>Reading week.</b> No new lectures this week: a good time to catch up on anything below and do a mock.</span></div></div>` : ""}
    <p class="small muted" style="margin-top:-6px;max-width:760px">Where each module should be up to, from the units' own schedules (lecture dates, the Software Tools and Maths A timetables; week 6 is reading week). Tick a lecture once you've studied it: the tick is saved in that lecture's Obsidian note.</p>
    ${weekCard(tt)}
    <div class="sch-grid" style="margin-top:var(--s4)">${s.modules.map(moduleCard).join("")}</div>
    <div class="card" style="margin-top:var(--s4)"><h2>${icon("calendar", 15)} Term calendar</h2>
      <div class="sch-cal-wrap"><table class="sch-cal"><thead><tr><th>Week</th>${s.modules.map((m) => `<th>${esc(shortMod(m.module))}</th>`).join("")}</tr></thead>
      <tbody>${s.weeks.map((w) => `<tr class="${w.week === s.week ? "now" : ""} ${w.reading ? "reading" : ""}">
        <th><b>${w.week}</b><span class="small faint">${dshort(w.from)}</span>${w.reading ? '<span class="small faint">reading week</span>' : ""}${w.week === s.week ? '<span class="tag strong">now</span>' : ""}</th>
        ${s.modules.map((m) => cell(m, w)).join("")}</tr>`).join("")}</tbody></table></div>
      <div class="small faint" style="margin-top:8px"><span class="sch-chip done sample">studied</span> <span class="sch-chip due sample">due, not ticked</span> <span class="sch-chip sample">coming up</span></div></div>
    ${tb2.length ? `<div class="card" style="margin-top:var(--s4)"><h2>Next term (TB2)</h2><p class="small muted" style="margin-top:-4px">Dates come once the unit publishes them.</p>
      ${tb2.map((x) => `<div class="small"><b>${esc(x.m.module)}</b>: ${x.ls.map((l) => `<a href="${lectureHref(l, x.m.module)}">${esc(l.name)}</a> <span class="faint">(week ${l.week})</span>`).join(" · ")}</div>`).join("")}</div>` : ""}`;
  wireWeek();
  view.onchange = async (e) => {   // one handler on the page (replaced, not stacked, on each visit)
    const b = e.target.closest("[data-lst]"); if (!b || !location.hash.startsWith("#/schedule")) return;
    if (await setStudied(b.dataset.lst, b.checked)) { toast(b.checked ? "Ticked: saved in the lecture's note" : "Unticked"); setTimeout(route, 300); }
  };
  // tick a whole catch-up list at once; the first click asks, the second does it (no browser dialog)
  $$("[data-all]").forEach((btn) => (btn.onclick = async () => {
    const m = s.modules.find((x) => x.module === btn.dataset.all);
    if (!btn.dataset.sure) { btn.dataset.sure = "1"; btn.textContent = `Tick all ${m.behind.length}? Click again`; return; }
    btn.disabled = true; btn.textContent = "Ticking…";
    for (const i of m.behind) await setStudied(m.lectures[i].path, true);
    toast(`Ticked ${m.behind.length} lectures in ${shortMod(m.module)}`); route();
  }));
}

// the "Studied" tick on a lecture page (inside the reading bar)
function studiedToggle(lecture) {
  if (!lecture || !lecture.path) return "";
  return `<label class="sch-studied small" title="Saved in this lecture's Obsidian note"><input type="checkbox" id="lec-studied" ${lecture.studied ? "checked" : ""}> Studied</label>`;
}
function wireStudied(lecture) {
  const b = document.getElementById("lec-studied");
  if (b) b.onchange = async () => { if (await setStudied(lecture.path, b.checked)) toast(b.checked ? "Marked studied" : "Unmarked"); };
}

// ---------------------------------------------------------------- Book reader: flip through a PDF page by page
// link attributes for a Library book: PDFs open in the reader (at a page), anything else as the raw file
const bookAttrs = (file, path, page) => /\.pdf$/i.test(file)
  ? `href="#/read?file=${encodeURIComponent(file)}${page ? "&page=" + page : ""}"`
  : `href="${fileUrl(path)}" target="_blank" rel="noopener"`;
const PDFJS = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174";
function loadPdfJs() {
  if (window.pdfjsLib) return Promise.resolve(window.pdfjsLib);
  return new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = `${PDFJS}/pdf.min.js`;
    s.onload = () => { window.pdfjsLib.GlobalWorkerOptions.workerSrc = `${PDFJS}/pdf.worker.min.js`; ok(window.pdfjsLib); };
    s.onerror = () => fail(new Error("Couldn't load the PDF viewer (needs the internet once)."));
    document.head.appendChild(s);
  });
}

// the PDF's chapters (its bookmarks): [{title, page, depth}], top level and one level down
async function pdfChapters(pdf) {
  const out = [], ol = await pdf.getOutline().catch(() => null);
  const pageOf = async (dest) => {
    try {
      const d = typeof dest === "string" ? await pdf.getDestination(dest) : dest;
      return d && d[0] ? (await pdf.getPageIndex(d[0])) + 1 : null;
    } catch { return null; }
  };
  for (const it of ol || []) {
    out.push({ title: it.title, page: await pageOf(it.dest), depth: 0 });
    for (const c of (it.items || []).slice(0, 40)) out.push({ title: c.title, page: await pageOf(c.dest), depth: 1 });
  }
  return out.filter((c) => c.page);
}
// does a top-level chapter match a recommendation like "2"? ("2 Linear Algebra", "Chapter 2", "2. …")
const chapterNo = (title) => ((title.match(/^\s*(?:chapter|ch\.?)?\s*(\d+)\b/i) || [])[1]) || "";

// ---------------------------------------------------------------- Drawing on book pages (ink): pen, highlighter, eraser
// Strokes are stored per page as fractions of the page (so they fit any zoom); saved to the vault with a picture of the
// drawn page for the book's Obsidian note. Works with a mouse, a finger or a stylus (pointer events).
const INK_COLORS = [["#111827", "Black"], ["#dc2626", "Red"], ["#2563eb", "Blue"], ["#16a34a", "Green"]];
function inkTools(file) {
  const st = { on: false, tool: "pen", color: INK_COLORS[0][0], size: 2, data: {}, undo: [], layers: [] };
  const timers = {};
  const width = () => (st.tool === "hl" ? 0.018 : [0.0018, 0.0032, 0.006][st.size - 1]);
  const stroke = (g, s, W, H) => {
    const p = s.pts; if (!p.length) return;
    g.save(); g.lineCap = g.lineJoin = "round"; g.strokeStyle = s.color;
    if (s.tool === "hl") { g.globalAlpha = 0.32; g.globalCompositeOperation = "multiply"; }
    g.lineWidth = s.w * W; g.beginPath(); g.moveTo(p[0][0] * W, p[0][1] * H);
    if (p.length === 1) g.lineTo(p[0][0] * W + 0.1, p[0][1] * H);
    for (let i = 1; i < p.length; i++) {
      const a = p[i - 1], b = p[i];
      g.quadraticCurveTo(a[0] * W, a[1] * H, ((a[0] + b[0]) / 2) * W, ((a[1] + b[1]) / 2) * H);
    }
    g.stroke(); g.restore();
  };
  const paint = (L) => {
    const g = L.ov.getContext("2d"); g.clearRect(0, 0, L.ov.width, L.ov.height);
    (st.data[L.page] || []).forEach((s) => stroke(g, s, L.ov.width, L.ov.height));
  };
  const save = (page) => {
    const L = st.layers.find((x) => x.page === page && document.body.contains(x.ov));
    let png = "";
    if (L && (st.data[page] || []).length) {   // a picture of the page with the ink on it, for the Obsidian note
      const k = Math.min(1, 1400 / L.ov.width), c = document.createElement("canvas");
      c.width = Math.round(L.ov.width * k); c.height = Math.round(L.ov.height * k);
      const g = c.getContext("2d"); g.drawImage(L.pageCanvas, 0, 0, c.width, c.height); g.drawImage(L.ov, 0, 0, c.width, c.height);
      png = c.toDataURL("image/png");
    }
    return api("/api/library/ink", { file, page, strokes: st.data[page] || [], png }).catch((e) => toast("Couldn't save the drawing: " + e.message, 5000));
  };
  const changed = (page) => { clearTimeout(timers[page]); timers[page] = setTimeout(() => { delete timers[page]; save(page); }, 1200); };
  const erase = (L, x, y) => {
    const list = st.data[L.page] || [], ar = L.ov.height / L.ov.width;
    const keep = list.filter((s) => !s.pts.some(([a, b]) => Math.hypot(a - x, (b - y) * ar) < 0.015));
    if (keep.length !== list.length) { st.data[L.page] = keep; paint(L); }
  };
  return {
    async load() { st.data = await api(`/api/library/ink?file=${encodeURIComponent(file)}`).catch(() => ({})); },
    on: () => st.on,
    pages: () => Object.keys(st.data).filter((k) => st.data[k].length).map(Number).sort((a, b) => a - b),
    reset() { st.layers = []; },
    flush() { Object.keys(timers).forEach((p) => { clearTimeout(timers[p]); delete timers[p]; save(+p); }); },
    // the page's canvas, wrapped with a transparent canvas on top to draw on
    attach(pageCanvas, page) {
      const wrap = document.createElement("div"), ov = document.createElement("canvas");
      wrap.className = "rd-pg"; ov.className = "rd-ink";
      ov.width = pageCanvas.width; ov.height = pageCanvas.height; ov.style.width = pageCanvas.style.width; ov.style.height = pageCanvas.style.height;
      wrap.append(pageCanvas, ov);
      const L = { page, ov, pageCanvas }; st.layers.push(L); paint(L);
      let cur = null;
      const pt = (e) => { const r = ov.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height, e.pressure || 0.5]; };
      ov.onpointerdown = (e) => {
        if (!st.on) return;
        e.preventDefault(); e.stopPropagation(); ov.setPointerCapture(e.pointerId);
        if (st.tool === "eraser") { cur = { erase: true }; erase(L, ...pt(e)); return; }
        cur = { tool: st.tool, color: st.tool === "hl" ? "#facc15" : st.color, w: width(), pts: [pt(e)] };
        (st.data[page] ||= []).push(cur); st.undo.push(page); paint(L);
      };
      ov.onpointermove = (e) => {
        if (!st.on || !cur) return;
        e.preventDefault();
        if (cur.erase) return erase(L, ...pt(e));
        cur.pts.push(pt(e)); paint(L);
      };
      ov.onpointerup = ov.onpointercancel = () => { if (cur) { cur = null; changed(page); } };
      ov.onclick = (e) => { if (st.on) e.stopPropagation(); };   // drawing never turns the page
      return wrap;
    },
    toolbar(box, onToggle) {
      const draw = () => {
        box.innerHTML = `<div class="rd-tools-row"><span class="small"><b>Draw</b></span>
          ${INK_COLORS.map(([c, n]) => `<button class="rd-sw ${st.tool === "pen" && st.color === c ? "on" : ""}" data-pen="${c}" title="${n} pen" style="--c:${c}"></button>`).join("")}
          <button class="ghost small ${st.tool === "hl" ? "on" : ""}" data-tool="hl" title="Highlighter">▬ Highlight</button>
          <button class="ghost small ${st.tool === "eraser" ? "on" : ""}" data-tool="eraser" title="Eraser: rub over a stroke">⌫ Erase</button>
          <span class="seg">${[1, 2, 3].map((k) => `<button class="${st.size === k ? "on" : ""}" data-size="${k}" title="Pen size">${["thin", "mid", "thick"][k - 1]}</button>`).join("")}</span>
          <button class="ghost small" data-act="undo" title="Undo (Ctrl+Z)">↶ Undo</button>
          <button class="ghost small" data-act="clear" title="Clear the page(s) on screen">Clear page</button>
          <span style="flex:1"></span><span class="small faint">saved to the book's Obsidian note</span>
          <button class="primary small" data-act="done">Done</button></div>`;
        box.onclick = (e) => {
          const b = e.target.closest("button"); if (!b) return;
          if (b.dataset.pen) { st.tool = "pen"; st.color = b.dataset.pen; }
          if (b.dataset.tool) st.tool = b.dataset.tool;
          if (b.dataset.size) st.size = +b.dataset.size;
          if (b.dataset.act === "undo") this.undo();
          if (b.dataset.act === "clear") {
            if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Clear? Click again"; return; }
            st.layers.filter((L) => document.body.contains(L.ov)).forEach((L) => { st.data[L.page] = []; paint(L); changed(L.page); });
          }
          if (b.dataset.act === "done") return this.toggle(box, onToggle);
          draw();
        };
      };
      draw();
    },
    undo() {
      const p = st.undo.pop(); if (p === undefined || !(st.data[p] || []).length) return;
      st.data[p].pop();
      st.layers.filter((L) => L.page === p).forEach(paint); changed(p);
    },
    toggle(box, onToggle) {
      st.on = !st.on;
      box.classList.toggle("hidden", !st.on);
      if (st.on) this.toolbar(box, onToggle); else this.flush();
      onToggle(st.on);
    },
  };
}

async function pageRead() {
  const file = qs().get("file") || "", path = qs().get("path") || (file ? `Library/${file}` : "");
  if (!path.toLowerCase().endsWith(".pdf")) { view.innerHTML = '<div class="card empty">Only PDFs open in the reader.</div>'; return; }
  const lib = file ? await api("/api/library").catch(() => []) : [];
  const book = lib.find((b) => b.file === file);
  const title = book ? book.title : path.split("/").pop().replace(/\.pdf$/i, "");
  let note = file ? await api(`/api/library/note?file=${encodeURIComponent(file)}`).catch(() => null) : null;
  // two pages side by side when there is room for them (the side panel takes some of it)
  const wide = () => store.get("rd-spread", true) && (document.getElementById("rd-stage")?.clientWidth || window.innerWidth) >= 1000;
  const tab = () => store.get("rd-tab", "chapters");
  view.innerHTML = `<div id="rd-wrap" class="rd-wrap ${store.get("rd-side-open", true) ? "side-open" : ""}">
    <div class="head"><div><div class="eyebrow">${file ? '<a href="#/library">Library</a> · book' : "Reader"}</div><h1>${esc(title)}</h1></div>
      <div class="row">
        ${file ? `<button class="ghost small" id="rd-draw" title="Draw on the page: pen, highlighter, eraser (saved in the book's note)">✏ Draw</button>` : ""}
        ${file ? `<button class="ghost small" id="rd-code" title="Make a project for code from this page: it goes in a folder (and GitHub repo) for this book">${icon("code", 13)} Code this</button>` : ""}
        <button class="ghost small" id="rd-spread" title="One page or two side by side">${icon("book", 13)} <span></span></button>
        <button class="ghost small" id="rd-side" title="Chapters, notes and the AI">${icon("tutor", 13)} Panel</button>
        <button class="ghost small" id="rd-full" title="Full screen (Esc to leave)">⛶ Full screen</button>
        ${note ? `<a class="btn ghost small" href="#/note?path=${encodeURIComponent(note.note)}" title="This book's Obsidian note">Note</a>` : ""}
        <a class="btn ghost small" href="${fileUrl(path)}" target="_blank" rel="noopener">PDF ${icon("external", 11)}</a></div></div>
    <div class="rd-layout">
      <div class="rd">
        <div class="rd-tools hidden" id="rd-tools"></div>
        <div class="rd-stage" id="rd-stage"><div class="rd-msg"><span class="spinner"></span> Opening the book…</div></div>
        <div class="rd-bar"><button id="rd-prev" aria-label="Previous page">←</button>
          <span class="rd-pos"><input id="rd-n" inputmode="numeric" aria-label="Page"> <span class="faint">of <span id="rd-of">…</span></span></span>
          <input type="range" id="rd-slider" min="1" value="1" aria-label="Jump through the book">
          <span class="small faint rd-chap" id="rd-chap"></span>
          <button id="rd-next" aria-label="Next page">→</button></div>
        <p class="small faint rd-hint">← → or swipe to turn pages · click the left or right half of the page · F for full screen · ✏ Draw to write on the page</p>
      </div>
      <aside class="rd-side card">
        <div class="seg rd-tabs">${[["chapters", "Chapters"], ...(file ? [["notes", "Notes"]] : []), ["ai", "Ask AI"]].map(([k, n]) =>
          `<button data-rt="${k}" class="${tab() === k ? "on" : ""}">${n}</button>`).join("")}</div>
        <div id="rd-pane"></div>
      </aside>
    </div></div>`;
  let pdf;
  try { pdf = await (await loadPdfJs()).getDocument(fileUrl(path)).promise; }
  catch (e) { $("#rd-stage").innerHTML = `<div class="rd-msg">${esc(e.message || "Couldn't open this PDF.")}</div>`; return; }
  const total = pdf.numPages, chapters = await pdfChapters(pdf);
  const ink = file ? inkTools(file) : null;
  if (ink) await ink.load();
  let page = Math.min(total, Math.max(1, +(qs().get("page") || (book && book.page) || 1)));
  $("#rd-of").textContent = total; $("#rd-slider").max = total;
  const chapterAt = (p) => chapters.filter((c) => c.depth === 0 && c.page <= p).pop();
  const recFor = (c) => note && note.recommended.find((r) => r.chapter === chapterNo(c.title));
  const flagAt = (p) => note && note.flags.find((f) => f.page === p);
  let saveT, busy = false, pageText = "";

  const drawPane = () => {
    const pane = $("#rd-pane"); if (!pane) return;
    $$("[data-rt]").forEach((b) => b.classList.toggle("on", b.dataset.rt === tab()));
    if (tab() === "chapters") {
      const cur = chapterAt(page);
      const recs = note ? note.recommended : [];
      pane.innerHTML = `${recs.length ? `<div class="small faint" style="margin:4px 0">Recommended for you</div><ul class="rd-recs">${recs.map((r) => {
          const c = chapters.find((x) => x.depth === 0 && chapterNo(x.title) === r.chapter);
          return `<li><a href="javascript:void 0" ${c ? `data-go="${c.page}"` : ""}><b>Ch ${esc(r.chapter)}</b> ${esc(c ? c.title.replace(/^\s*(chapter\s*)?\d+\.?\s*/i, "") : r.title)}</a>
            <span class="small faint">${esc(r.why)}${r.task ? ` · for ${esc(r.task.slice(0, 60))}` : ""}</span></li>`; }).join("")}</ul>` : ""}
        ${note && note.flags.length ? `<div class="small faint" style="margin:10px 0 4px">Flagged by you</div><ul class="rd-recs">${note.flags.map((f) =>
          `<li><a href="javascript:void 0" data-go="${f.page}">⚑ ${esc(f.chapter)}</a><span class="small faint">p. ${f.page}${f.why ? " · " + esc(f.why) : ""}</span></li>`).join("")}</ul>` : ""}
        <div class="small faint" style="margin:10px 0 4px">Contents</div>
        ${chapters.length ? `<ul class="rd-toc">${chapters.map((c) => {
          const rec = c.depth === 0 && recFor(c), fl = flagAt(c.page);
          return `<li class="d${c.depth} ${cur && cur.page === c.page && c.depth === 0 ? "here" : ""}"><a href="javascript:void 0" data-go="${c.page}">${esc(c.title)}</a>
            <span class="rd-badges">${rec ? `<span class="tag strong" title="${esc(rec.why)}">recommended</span>` : ""}
            ${file ? `<button class="ghost small rd-flag ${fl ? "on" : ""}" data-flag="${c.page}" data-ch="${esc(c.title)}" title="${fl ? "Unflag" : "Flag this chapter"}">⚑</button>` : ""}
            <span class="faint small">${c.page}</span></span></li>`; }).join("")}</ul>`
          : `<p class="small muted">This PDF has no bookmarked chapters.${file ? ` <button class="ghost small" data-flag="${page}" data-ch="page ${page}">⚑ Flag this page</button>` : ""}</p>`}`;
    } else if (tab() === "notes") {
      const here = note.annotations.filter((a) => a.page === page || (wide() && a.page === page + 1));
      pane.innerHTML = `<div class="small faint" style="margin:4px 0">Notes on page ${page}${wide() && page < total ? "–" + (page + 1) : ""} (saved in this book's Obsidian note)</div>
        <textarea id="rd-ann" rows="3" placeholder="Your note on this page: a summary in your words, a question, a link to your course…"></textarea>
        <div class="row" style="margin:6px 0 12px"><button class="primary small" id="rd-ann-save">Save note</button><span class="small faint" id="rd-ann-msg"></span></div>
        ${here.map((a) => `<div class="rd-ann"><div>${esc(a.text)}</div><div class="small faint">${esc(a.at)} <button class="ghost small" data-del="${a.page}|${esc(a.at)}">Delete</button></div></div>`).join("")}
        ${ink && ink.pages().length ? `<div class="small faint" style="margin:14px 0 4px">Pages you've drawn on</div><div class="row small" style="flex-wrap:wrap;gap:6px">${ink.pages().map((k) => `<a class="chip-link" href="javascript:void 0" data-go="${k}">p. ${k}</a>`).join("")}</div>` : ""}
        <div class="small faint" style="margin:14px 0 4px">All your notes in this book (${note.annotations.length})</div>
        <ul class="rd-recs">${note.annotations.slice().reverse().map((a) => `<li><a href="javascript:void 0" data-go="${a.page}">p. ${a.page}</a><span class="small">${esc(a.text.slice(0, 90))}</span></li>`).join("") || '<li class="small muted">None yet.</li>'}</ul>`;
      $("#rd-ann-save").onclick = async () => {
        const t = $("#rd-ann").value.trim(); if (!t) return;
        note = await api("/api/library/annotate", { file, page, text: t }); drawPane(); toast("Saved to the book's note");
      };
    } else {
      pane.innerHTML = '<div id="rd-chat"></div>';
      const c = chapterAt(page);
      chatPanel($("#rd-chat"), {
        key: "book:" + (file || path), mode: "teach", note: note ? note.note : "",
        about: async () => `Reading the book "${title}" (${file ? "Library/" + file : path}), page ${page} of ${total}${c ? `, in "${c.title}"` : ""}. `
          + `This is the student's own reading (not lecture material: if it touches their course, check the course's version with ask_course.py and say where they differ). `
          + `Explain at their level, link their course notes as [[Note]] where relevant, and end with one check question. Text on this page:\n${pageText.slice(0, 5000)}`,
        starters: ["Explain this page simply", "What are the key ideas here?", "Give me a question to check I understood this", "How does this connect to my course?"],
        empty: "Ask about the page you're on: it sees the page's text. Chats are saved in this book's Obsidian note.",
      });
    }
  };

  const render = async (n, dir) => {
    if (busy) return; busy = true;
    if (ink) { ink.flush(); ink.reset(); }
    page = Math.min(total, Math.max(1, n));
    const two = wide() && page < total;
    const nums = two ? [page, page + 1] : [page];
    const stage = $("#rd-stage"); if (!stage) { busy = false; return; }
    const full = !!document.fullscreenElement;
    const maxW = stage.clientWidth / nums.length - 12, maxH = window.innerHeight - (full ? 140 : 220);
    const pages = await Promise.all(nums.map((k) => pdf.getPage(k)));
    const canvases = await Promise.all(pages.map(async (pg) => {
      const v1 = pg.getViewport({ scale: 1 });
      const scale = Math.min(maxW / v1.width, maxH / v1.height), ratio = window.devicePixelRatio || 1;
      const v = pg.getViewport({ scale: scale * ratio }), c = document.createElement("canvas");
      c.width = v.width; c.height = v.height; c.style.width = `${v.width / ratio}px`; c.style.height = `${v.height / ratio}px`;
      c.className = "rd-page";
      await pg.render({ canvasContext: c.getContext("2d"), viewport: v }).promise;
      return c;
    }));
    pageText = (await Promise.all(pages.map(async (pg) => (await pg.getTextContent()).items.map((i) => i.str).join(" ")))).join("\n");
    const spread = document.createElement("div");
    spread.className = `rd-spread ${dir ? "turn-" + dir : ""}`;
    canvases.forEach((c, i) => spread.appendChild(ink ? ink.attach(c, nums[i]) : c));
    stage.replaceChildren(spread);
    $("#rd-n").value = nums.length > 1 ? `${nums[0]}–${nums[1]}` : page; $("#rd-slider").value = page;
    $("#rd-prev").disabled = page <= 1; $("#rd-next").disabled = page + nums.length > total;
    const c = chapterAt(page);
    $("#rd-chap").textContent = c ? c.title : "";
    history.replaceState(null, "", `#/read?${file ? "file=" + encodeURIComponent(file) : "path=" + encodeURIComponent(path)}&page=${page}`);
    if (file) { clearTimeout(saveT); saveT = setTimeout(() => api("/api/library/position", { file, page, pages: total }).catch(() => {}), 1200); }
    if (tab() !== "ai") drawPane();
    busy = false;
  };
  const step = () => (wide() ? 2 : 1);
  const next = () => { if (page + step() <= total) render(page + step(), "next"); };
  const prev = () => { if (page > 1) render(page - step(), "prev"); };
  $("#rd-next").onclick = next; $("#rd-prev").onclick = prev;
  $("#rd-n").onchange = () => { const n = parseInt($("#rd-n").value, 10); if (n) render(n); };
  $("#rd-slider").oninput = () => { $("#rd-n").value = $("#rd-slider").value; };
  $("#rd-slider").onchange = () => render(+$("#rd-slider").value);
  $("#rd-stage").onclick = (e) => { if (ink && ink.on()) return; const r = e.currentTarget.getBoundingClientRect(); (e.clientX - r.left < r.width / 2 ? prev : next)(); };
  const sp = () => { $("#rd-spread span").textContent = wide() ? "Two pages" : "One page"; };
  $("#rd-spread").onclick = () => { store.set("rd-spread", !store.get("rd-spread", true)); sp(); render(page); };
  $("#rd-side").onclick = () => { const o = !store.get("rd-side-open", true); store.set("rd-side-open", o); $("#rd-wrap").classList.toggle("side-open", o); sp(); render(page); };
  const fullscreen = () => { const w = $("#rd-wrap"); if (document.fullscreenElement) document.exitFullscreen(); else w.requestFullscreen().catch(() => toast("Full screen isn't available here")); };
  $("#rd-full").onclick = fullscreen;
  document.onfullscreenchange = () => { if (location.hash.startsWith("#/read")) setTimeout(() => render(page), 120); };
  if ($("#rd-draw")) $("#rd-draw").onclick = () => ink.toggle($("#rd-tools"), (on) => {
    $("#rd-wrap").classList.toggle("drawing", on); $("#rd-draw").classList.toggle("on", on);
    if (!on && tab() === "notes") drawPane();
  });
  window.addEventListener("hashchange", () => ink && ink.flush(), { once: true });
  if ($("#rd-code")) $("#rd-code").onclick = async () => {
    const c = chapterAt(page);
    const name = prompt("Name this project (it goes in a folder and GitHub repo for this book):", `p${page} ${c ? c.title.slice(0, 40) : "exercise"}`);
    if (!name) return;
    try { const r = await api("/api/coding/folder/project", { book: file, page, name, language: "python" }); location.hash = `#/project?dir=${encodeURIComponent(r.dir)}`; }
    catch (e) { toast(e.message.replace(/^\d+ /, ""), 6000); }
  };
  $$("[data-rt]").forEach((b) => (b.onclick = () => { store.set("rd-tab", b.dataset.rt); drawPane(); }));
  $("#rd-pane").onclick = async (e) => {
    const go = e.target.closest("[data-go]"), fl = e.target.closest("[data-flag]"), del = e.target.closest("[data-del]");
    if (go) render(+go.dataset.go);
    if (fl) {
      const p = +fl.dataset.flag, on = !flagAt(p);
      const why = on ? (prompt(`Flag "${fl.dataset.ch}": why? (optional)`, "") ?? null) : "";
      if (why === null) return;
      note = await api("/api/library/flag", { file, page: p, chapter: fl.dataset.ch, why, on }); drawPane();
    }
    if (del) { const [p, at] = del.dataset.del.split("|"); note = await api("/api/library/annotate", { file, page: +p, at, remove: true }); drawPane(); }
  };
  sp();
  document.onkeydown = (e) => {
    if (!location.hash.startsWith("#/read") || /INPUT|TEXTAREA/.test(document.activeElement.tagName)) return;
    if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); next(); }
    if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); prev(); }
    if (e.key === "f" || e.key === "F") fullscreen();
    if (ink && ink.on() && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); ink.undo(); }
  };
  let x0 = null;
  $("#rd-stage").addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
  $("#rd-stage").addEventListener("touchend", (e) => {
    if (x0 === null || (ink && ink.on())) return; const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 40) { (dx < 0 ? next : prev)(); }
  });
  let rz; window.onresize = () => { if (!location.hash.startsWith("#/read")) return; clearTimeout(rz); rz = setTimeout(() => render(page), 250); };
  await render(page);
  drawPane();
}

// Today: books in progress (continue where you stopped), and the record of everything you do (journal + portfolio)
async function drawReading(box) {
  const lib = await api("/api/library").catch(() => []);
  if (!box || !document.body.contains(box)) return;
  const reading = lib.filter((b) => b.page).sort((a, b) => (b.read || "").localeCompare(a.read || "")).slice(0, 3);
  const today = new Date().toLocaleDateString("en-CA");
  box.innerHTML = `<div class="head"><h2>${icon("book", 15)} Reading and your record</h2><a class="small" href="#/library">Library</a></div>
    ${reading.length ? `<ul class="list small">${reading.map((b) => `<li style="display:block"><a ${bookAttrs(b.file, b.path, b.page)}><b>${esc(b.title)}</b></a>
      <div class="row" style="gap:8px;margin-top:4px"><span class="pb-bar" style="flex:1"><span style="width:${Math.round(100 * b.page / b.pages)}%"></span></span>
      <span class="faint">p. ${b.page}/${b.pages}</span><a ${bookAttrs(b.file, b.path, b.page)}>continue →</a></div></li>`).join("")}</ul>`
      : `<p class="small muted" style="margin:0 0 8px">${lib.length ? "Open a book from the Library to start: the reader remembers your page." : "Add your first book in the Library."}</p>`}
    <div class="row small" style="margin-top:8px;flex-wrap:wrap">
      <a class="btn ghost small" href="#/note?path=${encodeURIComponent(`Journal/${today}.md`)}">Today's journal</a>
      <a class="btn ghost small" href="#/note?path=${encodeURIComponent("Progress/Portfolio.md")}" title="Everything you've done, by skill: for personal statements and your CV">Portfolio</a></div>`;
}
