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

async function pageSchedule() {
  const s = await api("/api/schedule");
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
    <p class="small muted" style="margin-top:-6px;max-width:760px">Where each module should be up to, from the units' own schedules (lecture dates, the Software Tools and Maths A timetables; week 6 is reading week). Tick a lecture once you've studied it: the tick is saved in that lecture's Obsidian note, and Today's plan uses it.</p>
    <div class="sch-grid">${s.modules.map(moduleCard).join("")}</div>
    <div class="card" style="margin-top:var(--s4)"><h2>${icon("calendar", 15)} Term calendar</h2>
      <div class="sch-cal-wrap"><table class="sch-cal"><thead><tr><th>Week</th>${s.modules.map((m) => `<th>${esc(shortMod(m.module))}</th>`).join("")}</tr></thead>
      <tbody>${s.weeks.map((w) => `<tr class="${w.week === s.week ? "now" : ""} ${w.reading ? "reading" : ""}">
        <th><b>${w.week}</b><span class="small faint">${dshort(w.from)}</span>${w.reading ? '<span class="small faint">reading week</span>' : ""}${w.week === s.week ? '<span class="tag strong">now</span>' : ""}</th>
        ${s.modules.map((m) => cell(m, w)).join("")}</tr>`).join("")}</tbody></table></div>
      <div class="small faint" style="margin-top:8px"><span class="sch-chip done sample">studied</span> <span class="sch-chip due sample">due, not ticked</span> <span class="sch-chip sample">coming up</span></div></div>
    ${tb2.length ? `<div class="card" style="margin-top:var(--s4)"><h2>Next term (TB2)</h2><p class="small muted" style="margin-top:-4px">Dates come once the unit publishes them.</p>
      ${tb2.map((x) => `<div class="small"><b>${esc(x.m.module)}</b>: ${x.ls.map((l) => `<a href="${lectureHref(l, x.m.module)}">${esc(l.name)}</a> <span class="faint">(week ${l.week})</span>`).join(" · ")}</div>`).join("")}</div>` : ""}`;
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

async function pageRead() {
  const file = qs().get("file") || "", path = qs().get("path") || (file ? `Library/${file}` : "");
  if (!path.toLowerCase().endsWith(".pdf")) { view.innerHTML = '<div class="card empty">Only PDFs open in the reader.</div>'; return; }
  const lib = file ? await api("/api/library").catch(() => []) : [];
  const book = lib.find((b) => b.file === file);
  const title = book ? book.title : path.split("/").pop().replace(/\.pdf$/i, "");
  const wide = () => window.innerWidth >= 1100 && store.get("rd-spread", true);
  view.innerHTML = `<div class="head"><div><div class="eyebrow">${file ? '<a href="#/library">Library</a> · book' : "Reader"}</div><h1>${esc(title)}</h1></div>
      <div class="row"><button class="ghost small" id="rd-spread" title="One page or two side by side">${icon("book", 13)} <span></span></button>
        <a class="btn ghost small" href="${fileUrl(path)}" target="_blank" rel="noopener">Open PDF ${icon("external", 11)}</a></div></div>
    <div class="rd" id="rd"><div class="rd-stage" id="rd-stage"><div class="rd-msg"><span class="spinner"></span> Opening the book…</div></div>
      <div class="rd-bar"><button id="rd-prev" aria-label="Previous page">←</button>
        <span class="rd-pos"><input id="rd-n" inputmode="numeric" aria-label="Page"> <span class="faint">of <span id="rd-of">…</span></span></span>
        <input type="range" id="rd-slider" min="1" value="1" aria-label="Jump through the book">
        <button id="rd-next" aria-label="Next page">→</button></div>
      <p class="small faint rd-hint">← → or swipe to turn pages · click the left or right half of the page</p></div>`;
  let pdf;
  try { pdf = await (await loadPdfJs()).getDocument(fileUrl(path)).promise; }
  catch (e) { $("#rd-stage").innerHTML = `<div class="rd-msg">${esc(e.message || "Couldn't open this PDF.")}</div>`; return; }
  const total = pdf.numPages;
  let page = Math.min(total, Math.max(1, +(qs().get("page") || (book && book.page) || 1)));
  $("#rd-of").textContent = total; $("#rd-slider").max = total;
  let saveT, busy = false;
  const render = async (n, dir) => {
    if (busy) return; busy = true;
    page = Math.min(total, Math.max(1, n));
    const two = wide() && page < total;
    const nums = two ? [page, page + 1] : [page];
    const stage = $("#rd-stage"); if (!stage) return;
    const maxW = stage.clientWidth / nums.length - 12, maxH = window.innerHeight - 220;
    const canvases = await Promise.all(nums.map(async (k) => {
      const pg = await pdf.getPage(k), v1 = pg.getViewport({ scale: 1 });
      const scale = Math.min(maxW / v1.width, maxH / v1.height), ratio = window.devicePixelRatio || 1;
      const v = pg.getViewport({ scale: scale * ratio }), c = document.createElement("canvas");
      c.width = v.width; c.height = v.height; c.style.width = `${v.width / ratio}px`; c.style.height = `${v.height / ratio}px`;
      c.className = "rd-page";
      await pg.render({ canvasContext: c.getContext("2d"), viewport: v }).promise;
      return c;
    }));
    const spread = document.createElement("div");
    spread.className = `rd-spread ${dir ? "turn-" + dir : ""}`;
    canvases.forEach((c) => spread.appendChild(c));
    stage.replaceChildren(spread);
    $("#rd-n").value = nums.length > 1 ? `${nums[0]}–${nums[1]}` : page; $("#rd-slider").value = page;
    $("#rd-prev").disabled = page <= 1; $("#rd-next").disabled = page + nums.length > total;
    history.replaceState(null, "", `#/read?${file ? "file=" + encodeURIComponent(file) : "path=" + encodeURIComponent(path)}&page=${page}`);
    if (file) { clearTimeout(saveT); saveT = setTimeout(() => api("/api/library/position", { file, page, pages: total }).catch(() => {}), 800); }
    busy = false;
  };
  const step = () => (wide() ? 2 : 1);
  const next = () => { if (page + step() <= total) render(page + step(), "next"); };
  const prev = () => { if (page > 1) render(page - step(), "prev"); };
  $("#rd-next").onclick = next; $("#rd-prev").onclick = prev;
  $("#rd-n").onchange = () => { const n = parseInt($("#rd-n").value, 10); if (n) render(n); };
  $("#rd-slider").oninput = () => { $("#rd-n").value = $("#rd-slider").value; };
  $("#rd-slider").onchange = () => render(+$("#rd-slider").value);
  $("#rd-stage").onclick = (e) => { const r = e.currentTarget.getBoundingClientRect(); (e.clientX - r.left < r.width / 2 ? prev : next)(); };
  const sp = () => { $("#rd-spread span").textContent = wide() ? "Two pages" : "One page"; };
  $("#rd-spread").onclick = () => { store.set("rd-spread", !store.get("rd-spread", true)); sp(); render(page); };
  sp();
  document.onkeydown = (e) => {
    if (!location.hash.startsWith("#/read") || /INPUT|TEXTAREA/.test(document.activeElement.tagName)) return;
    if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === " ") { e.preventDefault(); next(); }
    if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); prev(); }
  };
  let x0 = null;
  $("#rd-stage").addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
  $("#rd-stage").addEventListener("touchend", (e) => {
    if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 40) { (dx < 0 ? next : prev)(); }
  });
  let rz; window.onresize = () => { if (!location.hash.startsWith("#/read")) return; clearTimeout(rz); rz = setTimeout(() => render(page), 250); };
  render(page);
}
