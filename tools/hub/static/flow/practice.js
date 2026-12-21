// Practice mode: the term-time question bank. One compact block builder, then one card at a time.
// Rules the page keeps: a confidence tap before the answer is revealed, feedback that can't be skipped and explains
// every option, a Mark flag on every card, N opens the note (and it opens by itself after a miss), time in the
// notes vs time on questions is measured, timed blocks hold all feedback to the end.
// Keys: 1-4 pick · S/U/G sure/unsure/guess · Enter check/continue · N notes · M mark · Esc close notes.
import { widgetFor } from "./widgets/index.js";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const post = (p, b) => window.api(p, b || {});
const get = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const set = (k, v) => localStorage.setItem(k, JSON.stringify(v));
const SCOPE_NAMES = { week: "this week", weak: "weak", due: "due", all: "everything so far" };
const SHORT = (m) => ({ "Mathematics A": "Maths A", "Imperative and Functional Programming": "IFP", "Computer Architecture": "Comp Arch" }[m] || m);

export function createPractice(root, shell) {
  const Q = { card: null, widget: null, conf: "", phase: "idle", started: 0, enter: null, asked: new Set(),
              notesOpen: 0, notesS: 0, fbCard: null, alive: true };
  const renderMd = (md, el) => window.renderMd(md, el);
  const notes = document.createElement("aside");
  notes.className = "fl-drawer fl-pnotes";
  notes.setAttribute("aria-label", "Notes");
  document.body.appendChild(notes);

  // ------------------------------------------------------------ notes drawer (N)
  async function openNotes(module, topic, idea) {
    if (!topic) return;
    notes.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><b>${esc(topic)}</b><button class="fl-iconbtn" data-x>Close <kbd>Esc</kbd></button></div><div class="fl-body">Loading…</div>`;
    notes.classList.add("open");
    Q.notesOpen = performance.now();
    notes.querySelector("[data-x]").onclick = closeNotes;
    const r = await window.api(`/api/flow/read?module=${encodeURIComponent(module)}&topic=${encodeURIComponent(topic)}`).catch(() => null);
    const box = notes.querySelector(".fl-body");
    if (!r || r.error) { box.textContent = "Couldn't load the note."; return; }
    box.innerHTML = r.spans.filter((s) => !s.nonexam).map((s, i) => `<div class="fl-pspan${idea && s.ideas.includes(idea) ? " hit" : ""}" data-i="${i}"></div>`).join("");
    r.spans.filter((s) => !s.nonexam).forEach((s, i) => renderMd(s.md, box.querySelector(`[data-i="${i}"]`)));
    box.querySelector(".hit")?.scrollIntoView({ block: "center" });
  }
  function closeNotes() {
    if (!notes.classList.contains("open")) return false;
    notes.classList.remove("open");
    if (Q.notesOpen) { Q.notesS += (performance.now() - Q.notesOpen) / 1000; Q.notesOpen = 0; }
    return true;
  }
  function notesSecs() {   // time in the notes since the last answer (an open drawer counts up to now)
    let s = Q.notesS;
    if (Q.notesOpen) { s += (performance.now() - Q.notesOpen) / 1000; Q.notesOpen = performance.now(); }
    Q.notesS = 0;
    return Math.round(s);
  }

  // ------------------------------------------------------------ the block builder
  async function drawSetup(msg = "") {
    Q.phase = "setup"; Q.card = null; Q.enter = null;
    root.innerHTML = `<div class="fl-card" data-kind="practice-setup"><div class="fl-kind">Practice</div><div class="fl-body">Loading…</div></div>`;
    const s = await window.api("/api/flow/practice/setup").catch((e) => ({ error: e.message }));
    if (!Q.alive) return;
    if (s.error) { root.querySelector(".fl-body").textContent = s.error; return; }
    if (s.block) return next();   // a block is running: carry on with it
    const mods = s.modules;
    if (!mods.length) { root.querySelector(".fl-body").innerHTML = "No running units. Turn on <b>show finished units</b> to practise old ones."; }
    const cfg = get("flow-practice", { module: mods[0]?.name || "", scope: "week", n: 20, mode: "tutor", filter: "unused" });
    if (!mods.some((m) => m.name === cfg.module)) cfg.module = mods[0]?.name || "";
    const card = root.querySelector(".fl-card");
    card.innerHTML = `<div class="fl-kind">Practice · build a block</div>
      ${msg ? `<div class="fl-warn">${esc(msg)}</div>` : ""}
      <div class="fl-pbuild">
        <label>Unit <select data-f="module">${mods.map((m) => `<option value="${esc(m.name)}">${esc(SHORT(m.name))}${m.finished ? " (finished)" : ""}</option>`).join("")}</select></label>
        <div class="fl-seg" data-f="scope">${Object.entries(SCOPE_NAMES).map(([k, n]) => `<button data-v="${k}">${n}</button>`).join("")}</div>
        <div class="fl-seg" data-f="n">${s.sizes.map((n) => `<button data-v="${n}">${n}</button>`).join("")}</div>
        <div class="fl-seg" data-f="mode"><button data-v="tutor" title="Feedback after each question">Tutor</button><button data-v="timed" title="Exam pace; feedback at the end">Timed</button></div>
        <label>Questions <select data-f="filter">${s.filters.map((f) => `<option value="${f}">${f}</option>`).join("")}</select></label>
      </div>
      <div class="fl-tag fl-pcount">…</div>
      <div class="fl-pstats"></div>
      <div class="fl-actions"><button class="fl-btn primary" data-go="start">Start <kbd>Enter</kbd></button>
        <label class="fl-hint"><input type="checkbox" data-f="fin" ${s.show_finished ? "checked" : ""}> show finished units</label></div>`;
    const sel = (f) => card.querySelector(`[data-f="${f}"]`);
    sel("module").value = cfg.module;
    sel("filter").value = cfg.filter;
    const segs = () => card.querySelectorAll(".fl-seg").forEach((g) => g.querySelectorAll("button").forEach((b) => b.classList.toggle("on", String(cfg[g.dataset.f]) === b.dataset.v)));
    card.querySelectorAll(".fl-seg").forEach((g) => g.querySelectorAll("button").forEach((b) => (b.onclick = () => {
      cfg[g.dataset.f] = g.dataset.f === "n" ? +b.dataset.v : b.dataset.v; segs(); refresh();
    })));
    segs();
    sel("module").onchange = (e) => { cfg.module = e.target.value; refresh(); };
    sel("filter").onchange = (e) => { cfg.filter = e.target.value; refresh(); };
    sel("fin").onchange = async (e) => { await post("/api/flow/practice/show-finished", { on: e.target.checked }); drawSetup(); };
    async function refresh() {
      set("flow-practice", cfg);
      if (!cfg.module) return;
      const [p, st] = await Promise.all([
        post("/api/flow/practice/preview", { module: cfg.module, scope: cfg.scope, filter: cfg.filter }).catch(() => null),
        window.api(`/api/flow/practice/stats?module=${encodeURIComponent(cfg.module)}`).catch(() => null)]);
      if (!Q.alive || Q.phase !== "setup") return;
      const cnt = card.querySelector(".fl-pcount");
      if (p) cnt.innerHTML = `${p.topics.length} topic${p.topics.length === 1 ? "" : "s"} · ${p.bank} bank${p.checks ? ` · ${p.checks} checks` : ""}${p.unlimited ? ` · ${p.templates} computed (unlimited variants)` : ""}`
        + (p.topics.length && !p.with_questions.length ? " · no questions yet on these topics" : "");
      card.querySelector(".fl-pstats").innerHTML = st ? statsHTML(st) : "";
    }
    const go = async () => {
      set("flow-practice", cfg);
      const c = await post("/api/flow/practice/start", { module: cfg.module, scope: cfg.scope, n: cfg.n, mode: cfg.mode, filter: cfg.filter });
      if (c.kind === "practice-empty") return drawSetup(c.why);
      show(c);
    };
    card.querySelector('[data-go="start"]').onclick = go;
    Q.enter = go;
    refresh();
  }
  function statsHTML(st) {
    if (!st.answered) return `<div class="fl-tag">No practice on this unit in the last 7 days.</div>`;
    const t = Math.round(st.question_s / 60), n = Math.round(st.notes_s / 60);
    return `<div class="fl-tag">This week: <b>${st.answered}</b> answered · ${t} min on questions, ${n} min in notes</div>
      <table class="fl-ptable"><tr><th>Topic</th><th>answered</th><th>new variants</th><th>seen before</th><th></th></tr>
      ${st.topics.slice(0, 8).map((x) => `<tr><td>${esc(x.topic)}</td><td>${x.answered}</td><td>${x.new_acc == null ? "–" : x.new_acc + "%"}</td><td>${x.seen_acc == null ? "–" : x.seen_acc + "%"}</td>
        <td>${x.pattern_matching ? `<span class="pill fl-warnpill" title="High on questions you've seen, low on new ones: you may be recognising questions, not knowing the topic">pattern-matching</span>` : ""}</td></tr>`).join("")}</table>`;
  }

  // ------------------------------------------------------------ cards
  async function next() { show(await post("/api/flow/practice/next")); }
  function head(c, label) {
    const p = c.practice || {};
    return `<div class="fl-kind">${esc(p.loop_label ? `${p.loop_label} · ${label}` : label)} · ${p.i || 0}/${p.n || 0}${p.mode === "timed" ? " · timed" : ""}<span class="pill">${esc(c.topic || "")}</span>
      <button class="fl-btn fl-pmark${c.marked ? " on" : ""}" data-go="mark" title="Mark this question (M)">${c.marked ? "★ marked" : "☆ mark"}</button>
      <button class="fl-btn" data-go="notes" title="Open the note (N)">Notes <kbd>N</kbd></button>
      <button class="fl-btn" data-go="stop" title="End the block">End</button></div>`;
  }
  function wireHead(el, c) {
    el.querySelector('[data-go="mark"]').onclick = mark;
    el.querySelector('[data-go="notes"]').onclick = () => openNotes(c.practice?.module, c.topic, c.idea);
    el.querySelector('[data-go="stop"]').onclick = async () => show(await post("/api/flow/practice/stop"));
  }
  async function mark() {
    const c = Q.card;
    if (!c?.card_id) return;
    const r = await post("/api/flow/practice/mark", { card_id: c.card_id }).catch(() => null);
    if (!r) return;
    c.marked = r.marked;
    const b = root.querySelector('[data-go="mark"]');
    if (b) { b.classList.toggle("on", r.marked); b.textContent = r.marked ? "★ marked" : "☆ mark"; }
  }
  async function show(c) {
    if (!Q.alive || !c) return;
    shell.onPractice?.(c);
    if (c.kind === "practice-setup" || c.kind === "practice-empty") return drawSetup(c.why || "");
    if (c.kind === "practice-done") return drawDone(c);
    if (c.kind === "practice-why") return drawWhy(c);
    if (c.kind !== "practice-q") return drawSetup();
    Q.card = c; Q.conf = ""; Q.phase = "answer"; Q.started = performance.now();
    root.innerHTML = `<div class="fl-card" data-kind="practice-q">${head(c, c.label || "Practice")}<div class="fl-w"></div>
      <div class="fl-actions"><button class="fl-btn primary" data-go="submit">Check <kbd>Enter</kbd></button>
      <div class="fl-conf fl-pconf" role="group" aria-label="How sure are you? (required)">sure? ${[["sure", "S"], ["unsure", "U"], ["guess", "G"]].map(([x, k]) => `<button data-c="${x}">${x} <kbd>${k}</kbd></button>`).join("")}</div></div></div>`;
    const el = root.querySelector(".fl-card");
    wireHead(el, c);
    el.querySelectorAll("[data-c]").forEach((b) => (b.onclick = () => setConf(b.dataset.c)));
    const W = await widgetFor(c.type === "worksheet" ? "whiteboard" : c.type);
    if (Q.card !== c) return;
    Q.widget = W.mount(el.querySelector(".fl-w"), c, { renderMd, module: c.practice?.module, submit, changed: () => {}, draft: "", saveDraft: () => {} });
    el.querySelector('[data-go="submit"]').onclick = submit;
    Q.enter = submit;
    if (c.notes_first) openNotes(c.practice?.module, c.topic, c.idea);
    if (c.type === "worksheet") wireWorksheet(el, c);   // close-out: the note first while the idea is new
    Q.widget.focus();
  }
  function setConf(x) {
    Q.conf = x;
    root.querySelectorAll("[data-c]").forEach((b) => b.classList.toggle("on", b.dataset.c === x));
  }
  // a worksheet question: work it on the whiteboard, tap how sure you are, Show answer, then mark yourself (1 / 2 / 3)
  function wireWorksheet(el, c) {
    renderMd(c.prompt || "", el.querySelector(".fl-w").insertAdjacentElement("afterbegin", document.createElement("div")));
    const btn = el.querySelector('[data-go="submit"]');
    btn.innerHTML = "Show answer <kbd>Enter</kbd>";
    const box = document.createElement("div");
    box.className = "fl-pws";
    box.hidden = true;
    box.innerHTML = `<div class="fl-kind">Answer</div><div class="fl-body" data-md="sol"></div>
      <div class="fl-actions"><button class="fl-btn" data-self="right">Right <kbd>1</kbd></button>
      <button class="fl-btn" data-self="partial">Partly <kbd>2</kbd></button><button class="fl-btn" data-self="wrong">Wrong <kbd>3</kbd></button></div>`;
    el.appendChild(box);
    const reveal = async () => {
      if (!Q.conf) { const g = root.querySelector(".fl-pconf"); g?.classList.remove("fl-shake"); void g?.offsetWidth; g?.classList.add("fl-shake");
        return window.toast?.("How sure are you? Tap sure / unsure / guess (S / U / G) first.", 3000); }
      const r = await post("/api/flow/practice/reveal", { card_id: c.card_id, confidence: Q.conf }).catch((e) => ({ error: e.message }));
      if (r.error) return window.toast?.(r.error, 4000);
      renderMd(r.solution, box.querySelector('[data-md="sol"]'));
      box.hidden = false; btn.hidden = true; Q.phase = "self"; Q.enter = null;
    };
    btn.onclick = reveal; Q.enter = reveal;
    box.querySelectorAll("[data-self]").forEach((b) => (b.onclick = () => selfMark(b.dataset.self)));
  }
  async function selfMark(v) {
    const c = Q.card;
    if (Q.phase !== "self") return;
    Q.phase = "sending";
    const seconds = Math.round((performance.now() - Q.started) / 100) / 10;
    const out = await post("/api/flow/practice/answer", { card_id: c.card_id, answer: { self: v }, seconds,
      confidence: Q.conf, asked: Q.asked.has(c.card_id), notes_s: notesSecs() }).catch((e) => ({ error: e.message }));
    if (out.error && !out.next) { Q.phase = "self"; return window.toast?.(out.error, 4000); }
    if (out.error) return show(out.next);
    shell.onMark?.(out.feedback || {});
    show(out.next);
  }
  async function submit() {
    const c = Q.card;
    if (Q.phase !== "answer" || !Q.widget) return;
    if (!Q.widget.ready()) return window.toast?.("Answer first, then Check.", 2500);
    if (!Q.conf) {
      const g = root.querySelector(".fl-pconf"); g?.classList.remove("fl-shake"); void g?.offsetWidth; g?.classList.add("fl-shake");
      return window.toast?.("How sure are you? Tap sure / unsure / guess (S / U / G) first.", 3000);
    }
    Q.phase = "sending";
    const seconds = Math.round((performance.now() - Q.started) / 100) / 10;
    const out = await post("/api/flow/practice/answer", { card_id: c.card_id, answer: Q.widget.getAnswer(), seconds,
      confidence: Q.conf, asked: Q.asked.has(c.card_id), notes_s: notesSecs() }).catch((e) => ({ error: e.message }));
    if (out.need === "confidence") { Q.phase = "answer"; return; }
    if (out.error && !out.next) { Q.phase = "answer"; return window.toast?.(out.error, 4000); }
    if (out.error) return show(out.next);
    const fb = out.feedback || {};
    shell.onMark?.(fb);
    if (fb.held) return show(out.next);   // timed: no feedback until the end
    drawFeedback(c, fb, out.next);
  }
  function optionsHTML(fb) {
    const opts = fb.options || {};
    if (!Object.keys(opts).length) return "";
    return `<ol class="fl-pwhy">${Object.entries(opts).map(([L, t]) => {
      const key = L === fb.answer;
      return `<li class="${key ? "right" : ""}"><b>${L}.</b> <span data-md="opt-${L}"></span><div class="fl-tag" data-md="why-${L}"></div></li>`;
    }).join("")}</ol>`;
  }
  function fillOptions(el, fb) {
    Object.entries(fb.options || {}).forEach(([L, t]) => {
      const o = el.querySelector(`[data-md="opt-${L}"]`); if (o) { renderMd(t, o); o.querySelectorAll("p").forEach((p) => (p.style.margin = 0)); }
      const w = el.querySelector(`[data-md="why-${L}"]`);
      if (w) renderMd(L === fb.answer ? "✓ The answer. " + (fb.explain || "") : "✗ " + ((fb.why_wrong || {})[L] || ""), w);
    });
  }
  function drawFeedback(c, fb, nextCard) {
    Q.phase = "feedback";
    Q.widget?.showResult?.(fb);
    const el = root.querySelector(".fl-card");
    const box = document.createElement("div");
    box.className = "fl-fb " + (fb.correct ? "good" : "miss");
    const hasOpts = Object.keys(fb.options || {}).length;
    box.innerHTML = `<div class="fl-big">${fb.correct ? "Right" : "Not quite"}${fb.confidence === "sure" && !fb.correct ? " (you were sure: this one will stick once fixed)" : ""}</div>
      ${hasOpts ? optionsHTML(fb) : `<div data-md="exp"></div>`}
      ${fb.diagnosis && !hasOpts ? `<div class="fl-tag" data-md="diag"></div>` : ""}
      ${fb.retest ? `<div class="fl-tag">${esc(fb.retest)}</div>` : ""}
      ${fb.loop_note ? `<div class="fl-tag">${esc(fb.loop_note)}</div>` : ""}
      <div class="fl-actions"><button class="fl-btn primary" data-go="cont" disabled>Continue <kbd>Enter</kbd></button></div>`;
    el.querySelector(".fl-actions").replaceWith(box);
    if (hasOpts) fillOptions(box, fb);
    else {
      const exp = box.querySelector('[data-md="exp"]');
      renderMd(`**Answer:** ${fb.expected || fb.key_text || fb.answer || ""}${fb.explain ? `\n\n${fb.explain}` : ""}${fb.feedback ? `\n\n${fb.feedback}` : ""}`, exp);
      const d = box.querySelector('[data-md="diag"]'); if (d) renderMd(fb.diagnosis, d);
    }
    const cont = box.querySelector('[data-go="cont"]');
    // feedback can't be skipped: Continue unlocks after a short read (longer after a miss)
    const wait = fb.correct ? 1200 : 3000;
    setTimeout(() => { if (Q.phase === "feedback") { cont.disabled = false; cont.focus(); } }, wait);
    const go = () => { if (cont.disabled) return; closeNotes(); show(nextCard); };
    cont.onclick = go;
    Q.enter = go;
    if (!fb.correct && fb.open_notes) openNotes(c.practice?.module, c.topic, c.idea);
  }
  function drawWhy(c) {
    Q.card = c; Q.phase = "why"; Q.started = performance.now();
    root.innerHTML = `<div class="fl-card" data-kind="practice-why"><div class="fl-kind">Quick why · ${esc(c.topic || "")}</div>
      <div class="fl-body" data-md="q"></div>
      <input class="fl-in" placeholder="One line: why is it wrong?" aria-label="Why it's wrong">
      <div class="fl-actions"><button class="fl-btn primary" data-go="sub">Check <kbd>Enter</kbd></button><button class="fl-btn" data-go="skip">Skip</button></div></div>`;
    renderMd(`${c.stem}\n\n**Why is option ${c.letter} wrong?** _${c.option}_`, root.querySelector('[data-md="q"]'));
    const inp = root.querySelector("input");
    const send = async (text) => {
      if (Q.phase !== "why") return;
      Q.phase = "sending";
      const out = await post("/api/flow/practice/answer", { card_id: c.card_id, answer: text }).catch((e) => ({ error: e.message }));
      const fb = out.feedback || {};
      const el = root.querySelector(".fl-card");
      const box = document.createElement("div");
      box.className = "fl-fb " + (fb.correct ? "good" : fb.correct === false ? "miss" : "");
      box.innerHTML = `<div data-md="r"></div><div class="fl-actions"><button class="fl-btn primary" data-go="cont">Continue <kbd>Enter</kbd></button></div>`;
      el.querySelector(".fl-actions").replaceWith(box);
      renderMd(`${fb.correct ? "**Right.**" : fb.correct === false ? "**Not quite.**" : ""} ${fb.feedback || ""}\n\n**The reason:** ${fb.expected || ""}`, box.querySelector('[data-md="r"]'));
      Q.phase = "feedback";
      const go = () => show(out.next);
      box.querySelector("button").onclick = go; Q.enter = go; box.querySelector("button").focus();
    };
    root.querySelector('[data-go="sub"]').onclick = () => send(inp.value);
    root.querySelector('[data-go="skip"]').onclick = () => send("");
    inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); send(inp.value); } };
    Q.enter = () => send(inp.value);
    inp.focus();
  }
  function drawDone(c) {
    Q.phase = "done"; Q.card = null;
    const cw = c.confident_wrong || [];
    root.innerHTML = `<div class="fl-card" data-kind="practice-done"><div class="fl-kind">${esc(c.loop_label || "Practice")} · block done</div>
      <div class="fl-big">${c.pct == null ? "Nothing answered" : `${c.right}/${c.n} · ${c.pct}%`}</div>
      <div class="fl-tag">${Math.round(c.question_s / 60)} min on questions · ${Math.round(c.notes_s / 60)} min in notes${cw.length ? ` · ${cw.length} confident miss${cw.length === 1 ? "" : "es"} (back tomorrow as new questions)` : ""}</div>
      <div class="fl-preview-list"></div>
      <div class="fl-actions">${shell.toToday ? `<button class="fl-btn primary" data-go="today">Back to Today <kbd>Enter</kbd></button><button class="fl-btn" data-go="again">New block</button>`
        : `<button class="fl-btn primary" data-go="again">New block <kbd>Enter</kbd></button>`}</div></div>`;
    const list = root.querySelector(".fl-preview-list");
    (c.review || []).forEach((fb, i) => {   // timed: every question's full feedback, now
      const d = document.createElement("div");
      d.className = "fl-fb " + (fb.correct ? "good" : "miss");
      d.innerHTML = `<div class="fl-tag"><b>${i + 1}.</b> ${fb.correct ? "right" : "missed"} · ${esc(fb.topic || "")}</div><div data-md="stem"></div>${optionsHTML(fb) || `<div data-md="exp"></div>`}`;
      list.appendChild(d);
      renderMd(fb.stem || "", d.querySelector('[data-md="stem"]'));
      if (Object.keys(fb.options || {}).length) fillOptions(d, fb);
      else renderMd(`**Answer:** ${fb.expected || fb.key_text || ""}${fb.explain ? `\n\n${fb.explain}` : ""}`, d.querySelector('[data-md="exp"]'));
    });
    const go = () => drawSetup();
    root.querySelector('[data-go="again"]').onclick = go; Q.enter = go;
    const back = root.querySelector('[data-go="today"]');
    if (back) { back.onclick = () => shell.toToday(); Q.enter = () => shell.toToday(); }
    let resume = null;   // a lesson's check: straight back into the lesson, at the next scene
    try { resume = c.scope === "lesson" ? JSON.parse(sessionStorage.getItem("flow-lesson-resume") || "null") : null; } catch (e) { resume = null; }
    if (resume && window.flowLesson) {
      const acts = root.querySelector(".fl-actions");
      acts.insertAdjacentHTML("afterbegin", `<button class="fl-btn primary" data-go="lesson">Back to the lesson <kbd>Enter</kbd></button>`);
      acts.querySelector('[data-go="today"]')?.classList.remove("primary");
      const toLesson = () => { sessionStorage.removeItem("flow-lesson-resume"); window.flowLesson.open({ module: resume.module, topic: resume.topic, scene: resume.scene ?? 0 }); if (shell.toToday) shell.toToday(); };
      acts.querySelector('[data-go="lesson"]').onclick = toLesson; Q.enter = toLesson;
    }
  }

  return {
    start() { Q.alive = true; drawSetup(); },
    // the lecture loop (flow/loop.py): close-out / relearn / prime / weekly quiz, run as a block here
    async startCheck(module, topic, idea = "") { Q.alive = true; show(await post("/api/flow/practice/check", { module, topic, idea, n: 3 })); },
    async startLoop(kind, module, lecture = "") { Q.alive = true; show(await post("/api/flow/loop/start", { kind, module, lecture })); },
    // a block from Today: straight into a Practice block on these settings (no setup screen)
    async startWith(o) { Q.alive = true; show(await post("/api/flow/practice/start", o)); },
    stop() { Q.alive = false; closeNotes(); Q.enter = null; },
    destroy() { Q.alive = false; notes.remove(); },
    askOpened() { if (Q.card?.card_id) Q.asked.add(Q.card.card_id); },
    context() { const c = Q.card || {}; return { topic: c.topic || "", note: "", kind: "practice", text: c.public?.stem || c.prompt || "", module: c.practice?.module || "" }; },
    key(e) {
      const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement;
      if (e.key === "Escape") return closeNotes();
      if (e.key === "Enter" && !e.shiftKey) {
        if (e.repeat) { e.preventDefault(); return true; }
        if (typing && Q.phase === "answer" && e.target.closest(".fl-w") && !(e.target instanceof HTMLInputElement)) return false;
        if (Q.enter) { e.preventDefault(); Q.enter(); return true; }
        return false;
      }
      if (typing) return false;
      if (Q.phase === "self" && ["1", "2", "3"].includes(e.key)) { selfMark({ 1: "right", 2: "partial", 3: "wrong" }[e.key]); return true; }
      if (Q.phase === "answer" && Q.widget?.key(e)) return true;
      const k = e.key.toLowerCase();
      if (Q.phase === "answer" && { s: "sure", u: "unsure", g: "guess" }[k]) { setConf({ s: "sure", u: "unsure", g: "guess" }[k]); return true; }
      if (k === "n" && Q.card?.topic) { notes.classList.contains("open") ? closeNotes() : openNotes(Q.card.practice?.module, Q.card.topic, Q.card.idea); return true; }
      if (k === "m" && Q.card?.card_id && Q.phase !== "setup") { mark(); return true; }
      return false;
    },
  };
}
