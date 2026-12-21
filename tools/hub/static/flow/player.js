// The question player: draws one card at a time and talks to /api/flow/*. The next card always comes back WITH
// the answer's mark, so nothing waits between cards; written answers are marked in the background and their
// result lands in the tray (bottom right) when it's ready.
import { widgetFor } from "./widgets/index.js";
import * as tts from "./tts.js";
import { mountStep, steppable } from "./step.js";
import { scopeOf } from "./keys.js";
import { mountScratch } from "./widgets/scratch.js";
import { mountBoard } from "./board.js";

const post = (path, body) => window.api(path, body);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

export function createPlayer(root, shell) {
  const P = {
    card: null, next: null, widget: null, started: 0, confidence: "", asked: new Set(), drafts: {},
    history: [], back: 0, phase: "answer",   // answer | feedback
    variants: {}, writes: 0,
  };
  const tray = document.createElement("div");
  tray.className = "fl-tray";
  tray.setAttribute("aria-live", "polite");
  document.body.appendChild(tray);

  const renderMd = (md, el) => window.renderMd(md, el);
  const readHref = (c) => `#/flow?module=${encodeURIComponent(c.module || shell.module || "")}&topic=${encodeURIComponent(c.topic || "")}&view=read`;
  root.addEventListener("click", (e) => { if (e.target.closest("[data-exam]")) { e.preventDefault(); shell.openExam?.(); } });
  const review = () => shell.mode === "review";
  const cramOn = () => shell.mode === "cram";
  const studyOn = () => shell.mode === "study";
  const studyNext = (resume = false) => safeShow(() => post("/api/flow/study/next", { module: shell.pick || "auto", resume }));
  if (!window.__flExpMore) {   // once per page (the player is created again each time Flow opens)
    window.__flExpMore = true;
    document.addEventListener("click", (e) => { const b = e.target.closest?.("[data-expmore]"); if (b) toggleExpected(b); });
  }
  async function safeShow(fn, tries = 0, gen = P.gen) {   // a failed request draws a Retry card instead of a dead screen
    try { const c = await fn(); if (gen !== P.gen) return; return show(c); } catch (e) {   // a reply from before a module/topic switch is dropped
      if (tries < 3) { await sleep(1000 * 2 ** tries); return safeShow(fn, tries + 1, gen); }
      P.card = { kind: "error" }; P.enter = () => safeShow(fn);
      root.innerHTML = `<div class="fl-card" data-kind="error"><div class="fl-kind">Connection</div><div class="fl-body">The hub didn't answer (${esc(e.message || "")}). Your progress is saved.</div>
        <div class="fl-actions"><button class="fl-btn primary">Retry <kbd>Enter</kbd></button></div></div>`;
      root.querySelector("button").onclick = P.enter;
    }
  }
  const qmod = () => (review() ? "*" : studyOn() ? (P.card?.module || shell.module) : shell.module);   // Review is one queue across every module
  const REVIEW_LABEL = { card: "Flashcard", idea: "Due for review", mistake: "Mistake retest", retest: "Review" };

  async function show(card) {
    if (!card || P.stopped) return;
    if (P.back > 0) { P.queued = card; return; }   // looking back: a late reply waits until you return to the live card
    // a reply that arrives after switching mode belongs to the other mode: drop it
    const isReview = card.mode === "review" || card.kind === "review-done";
    const isCram = card.mode === "cram";
    if (studyOn() || card.engine === "study") {   // Study mode: only its own cards, whichever record mode they use
      if (!studyOn() || (card.engine !== "study" && !card.error)) return;
    } else if (card.cl) {   // a Cram-Learn card: Learn's loop on the plan's topic, shown in Cram (and in Learn if switched)
      if (review()) return;
      if (card.module && card.module !== shell.module) shell.useModule(card.module);
    } else if (isReview !== review() || isCram !== cramOn()) return;
    tts.stop(); P.gotit = null; P.step = null; P.vkey = null; P.skip = null; P.enter = null; P.scratch = null; clearTimeout(P.poll);
    if (P.board) { P.board.destroy?.(); P.board = null; }   // a worksheet board saves itself when its card goes
    if (card.kind !== "writing") P.writes = 0;
    if (card.kind !== "wait") P.waits = 0;
    pushHistory();
    P.back = 0; P.live = null; P.queued = null;
    P.card = card; P.next = null; P.widget = null; P.phase = "answer"; P.confidence = "";
    P.started = performance.now();
    shell.onCard(card);
    const k = card.kind;
    if (k === "wait") return waitThenNext(card);
    if (card.engine === "study" && card.module) shell.showModule?.(card.module);
    const el = document.createElement("div");
    el.className = "fl-card";
    el.dataset.kind = k; el.dataset.type = card.type || "";
    root.replaceChildren(el);
    setFull(el, k === "worksheet" ? !P.wsWindowed : P.full);   // full screen: worksheets by default, any card with F
    if (card.dots?.length) { P.dots = card.dots; P.dotTopic = card.topic; P.dotModule = card.module; }
    if (card.module === "Mathematics A" && ["check", "explain"].includes(k)) setTimeout(async () => {   // a scratch board on every Maths A card, B opens it
      if (P.card !== card) return;
      const host = document.createElement("div"); host.className = "fl-scratchhost"; el.appendChild(host);
      const sc = await mountScratch(host, `sc-${card.card_id}`, { renderMd });
      if (P.card === card) P.scratch = sc;
    }, 120);
    if (card.kind === "check" && P.drafts?.[card.iid || card.idea]) setTimeout(() => {   // a parked section's draft comes back
      const ta = el.querySelector("textarea, input[type=text]");
      if (ta && !ta.value) ta.value = P.drafts[card.iid || card.idea];
      delete P.drafts[card.iid || card.idea];
    }, 60);
    if ((card.iid || card.idea) && card.module && ["explain", "check", "teach"].includes(k)) setTimeout(() => {   // Source (O)
      if (P.card !== card || el.querySelector("[data-src]")) return;
      const b = document.createElement("button"); b.className = "fl-linkbtn"; b.dataset.src = "1";
      b.innerHTML = `Source <kbd>O</kbd>`; b.onclick = () => shell.openSource?.({ module: card.module, idea: card.iid || card.idea });
      el.appendChild(b);
    }, 0);
    if (k === "offer-testout") return drawTestout(el, card);
    if (k === "teach") return drawTeach(el, card);
    if (k === "check") { const r = drawCheck(el, card); addCtx(el, card); return r; }
    if (k === "cleared") return drawCleared(el, card);
    if (k === "boss-failed") return drawBossFailed(el, card);
    if (k === "review-done") return drawReviewDone(el, card);
    if (k === "cram-setup") return drawCramSetup(el);
    if (k === "cram-learn" || k === "cram-reteach") return drawCramRead(el, card);
    if (k === "cram-done") return drawCramDone(el, card);
    if (k === "anchor") return drawAnchor(el, card);
    if (k === "topic-start") return drawTopicStart(el, card);
    if (k === "writing") return drawWriting(el, card);
    if (k === "resume") return drawResume(el, card);
    if (k === "pretrain") return drawPretrain(el, card);
    if (k === "explain") { const r = drawExplain(el, card); addCtx(el, card); return r; }
    if (k === "break") return drawBreak(el, card);
    if (k === "topic-done") return drawTopicDone(el, card);
    if (k === "endquiz-done") return drawEndQuiz(el, card);
    if (k === "recall") { const r = drawRecall(el, card); addCtx(el, card); return r; }
    if (k === "worksheet") return drawWorksheet(el, card);
    if (k === "mock") return drawMock(el, card);
    if (k === "study-done") return drawStudyDone(el, card);
    if (k === "cl-done") return drawClDone(el, card);
    if (k === "read") return drawRead(el, card);
    el.innerHTML = `<div class="fl-body">${esc(card.text || card.error || "Nothing to show.")}</div>`;
  }

  // A card must make sense alone: its idea's name, what "the diagram / the example above" refers to, and a grey one-line summary
  // when the previous card was about something else.
  function addCtx(el, c) {
    const x = c.ctx; if (!x) return;
    const id = c.iid || c.idea || "";
    const fresh = P.prevIdea !== id; P.prevIdea = id;
    const box = document.createElement("div"); box.className = "fl-ctx";
    const add = (cls, md, figure) => {   // every text slot goes through the same maths + markdown renderer as the card body
      const d = document.createElement("div"); d.className = cls;
      if (figure) d.innerHTML = figure; else renderMd(md, d);
      d.querySelectorAll("p").forEach((q) => (q.style.margin = "0"));
      box.appendChild(d); return d;
    };
    if (c.kind === "recall") add("fl-ctxname", `**${x.concept}:** ${x.summary}`);
    else if (fresh && x.summary && x.summary !== x.earlier) add("fl-ctxsum", `${x.concept}: ${x.summary}`);
    if (x.earlier) add("fl-earlier", `<span class="fl-hint">Refers to</span> ${x.earlier}`);
    const f = x.figure;
    if (f && f.png) {
      const d = add("fl-figbox", "", `<details class="fl-fig" open><summary>${esc(f.label)}</summary><img src="${f.png}" alt="${esc(f.label)}" loading="lazy"></details>`);
      d.querySelector("img").onclick = (e) => e.target.classList.toggle("zoom");
    } else if (f) add("fl-earlier", f.label);
    if (!box.children.length) return;
    const k = el.querySelector(".fl-kind"); if (k) k.after(box);
  }
  // Text that can't hold HTML (a tooltip, a pill): the same maths as readable plain text, never "$" or a backslash command.
  const TEXSYM = { neg: "¬", lnot: "¬", wedge: "∧", land: "∧", vee: "∨", lor: "∨", Rightarrow: "⇒", to: "→", rightarrow: "→", Leftrightarrow: "⇔",
    equiv: "≡", in: "∈", notin: "∉", cup: "∪", cap: "∩", subseteq: "⊆", forall: "∀", exists: "∃", leq: "≤", geq: "≥", neq: "≠", times: "×", emptyset: "∅" };
  const plainTex = (t) => String(t ?? "").replace(/\$\$?([^$]+?)\$\$?/g, "$1").replace(/\\([{}])/g, "$1")
    .replace(/\\([A-Za-z]+)/g, (_, w) => TEXSYM[w] ?? w).replace(/\$/g, "").replace(/[{}](?=\w)/g, (m) => m);

  // One short line saying why the explanation isn't here yet; never "still generating" for ever.
  function fallbackWhy(c) {
    const g = c.gen || {};
    if (g.status === "making") return "Writing the explanation now: your note meanwhile, it swaps in by itself.";
    if (g.status === "queued") return "Explanation queued: your note meanwhile, it swaps in by itself.";
    if (g.status === "paused") return `${g.why || "Paused: usage guard"}. Showing your note.`;
    if (g.status === "off") return "AI explanations are off on this hub. Showing your note.";
    return "No explanation written yet. Showing your note.";
  }

  P.full = localStorage.getItem("flowFull") === "1";
  function setFull(el, on) {
    el.classList.toggle("fl-full", !!on);
    document.body.classList.toggle("fl-fullon", !!on);
  }
  function toggleFull() {
    const el = root.querySelector(".fl-card");
    if (!el) return;
    const on = !el.classList.contains("fl-full");
    if (P.card?.kind === "worksheet") P.wsWindowed = !on;
    else { P.full = on; localStorage.setItem("flowFull", on ? "1" : "0"); }
    setFull(el, on);
    window.dispatchEvent(new Event("resize"));   // Excalidraw re-measures
  }

  function kindLine(label, extra = "") {
    return `<div class="fl-kind">${label}${extra}</div>`;
  }

  function drawTestout(el, c) {
    el.innerHTML = kindLine("New topic") + `<div class="fl-big"></div>
      <div class="fl-body">${c.ideas} ideas to learn. Already know it? Answer ${c.n} hard questions cold: all right and every idea is ticked off, straight to the boss round.</div>
      <div class="fl-actions"><button class="fl-btn primary" data-go="learn">Learn it <kbd>Enter</kbd></button>
      <button class="fl-btn" data-go="test">Test out <kbd>T</kbd></button></div>`;
    el.querySelector(".fl-big").textContent = c.topic;
    if (!c.bank) {   // no verified exam-style questions yet: writing them uses Claude usage, so only on request
      const d = document.createElement("div"); d.className = "fl-tag";
      d.innerHTML = `No verified exam-style questions on this topic yet, so checks come from your note and the lecture pages. <button class="fl-btn" style="padding:4px 10px;font-size:12px" data-go="bank">Write verified questions (runs in the background, uses Claude)</button>`;
      el.appendChild(d);
      d.querySelector("button").onclick = async (e) => {
        e.target.disabled = true;
        try { await window.api("/api/path/prepare", { module: shell.module, topics: [c.topic] }); e.target.textContent = "Writing them: they join this topic's checks when they pass the gate"; }
        catch (err) { e.target.disabled = false; window.toast(err.message, 5000); }
      };
    }
    el.querySelector('[data-go="learn"]').onclick = () => testout(false);
    el.querySelector('[data-go="test"]').onclick = () => testout(true);
    el.querySelector('[data-go="learn"]').focus();
  }
  async function testout(take) { show(await post("/api/flow/testout", { module: shell.module, topic: P.card.topic, take })); }

  function drawTeach(el, c) {
    const pred = c.predict && c.predict.question;
    el.innerHTML = kindLine(pred ? "Predict first" : "Learn", `<span class="pill">${esc(c.topic)}</span>`)
      + (pred ? `<div class="fl-body fl-pred"></div><textarea class="fl-ta" rows="2" placeholder="Your guess (not marked)"></textarea>
         <div class="fl-actions"><button class="fl-btn primary" data-go="reveal">Reveal <kbd>Enter</kbd></button></div><div class="fl-after" hidden></div>`
        : `<div class="fl-after"></div>`);
    const after = el.querySelector(".fl-after");
    const teach = () => {
      after.hidden = false;
      after.innerHTML = `<div class="fl-body fl-lines"></div><div class="fl-tag"></div>
        <div class="fl-actions"><button class="fl-btn primary" data-go="cont">Got it <kbd>Enter</kbd></button>
        <a class="fl-btn" href="${readHref(c)}">Read the note</a>
        <span class="fl-hint"><kbd>/</kbd> ask</span></div>`;
      renderMd(c.lines.map((l) => (c.lines.length > 1 ? "- " : "") + l).join("\n"), after.querySelector(".fl-lines"));
      renderMd(c.tag || "", after.querySelector(".fl-tag"));
      after.querySelector('[data-go="cont"]').onclick = taught;
      P.enter = taught;
      after.querySelector('[data-go="cont"]').focus();
    };
    if (pred) {
      renderMd(c.predict.question, el.querySelector(".fl-pred"));
      const ta = el.querySelector("textarea");
      const reveal = async () => {
        el.querySelector('[data-go="reveal"]').closest(".fl-actions").remove();
        ta.disabled = true;
        const r = await window.api(`/api/flow/predict?module=${encodeURIComponent(shell.module)}&card_id=${c.card_id}`).catch(() => ({}));
        if (r.answer) { const d = document.createElement("div"); d.className = "fl-fb"; el.insertBefore(d, after); renderMd(`**Answer:** ${r.answer}`, d); }
        teach();
      };
      P.enter = reveal;
      el.querySelector('[data-go="reveal"]').onclick = reveal;
      ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); reveal(); } };
      ta.focus();
    } else teach();
  }
  async function taught() {
    P.enter = null;
    show(await post("/api/flow/taught", { module: shell.module, card_id: P.card.card_id }));
  }

  async function drawCheck(el, c) {
    const label = c.engine === "study" ? `${esc(plainTex(c.label || "Check"))}${c.pace ? ` · exam pace ${Math.round(c.pace)} s` : ""}` : c.mode === "cram" ? `${c.cram_label || "Timed"} · exam pace ${Math.round(c.cram?.pace || 0)} s` : c.mode === "review" ? `${REVIEW_LABEL[c.review_kind] || "Review"}${c.summary ? ` · ${c.summary.total - c.summary.left}/${c.summary.total}` : ""}` : c.boss ? `Boss round ${c.boss_i}/${c.boss_n}` : c.mode === "testout" ? `Test-out ${c.testout_i}/3` : c.reask ? "Again, another way" : c.recall ? "Quick recall" : "Check";
    el.innerHTML = kindLine(label, `<span class="pill">${esc(c.topic)}</span>`) + `<div class="fl-w"></div>
      <div class="fl-actions"><button class="fl-btn primary" data-go="submit">Check <kbd>Enter</kbd></button>
      <div class="fl-conf" role="group" aria-label="How sure are you?">sure? ${["guess", "unsure", "sure"].map((x) => `<button data-c="${x}">${x}</button>`).join("")}</div>
      <span class="fl-hint"><kbd>/</kbd> ask</span></div>`;
    el.querySelectorAll("[data-c]").forEach((b) => (b.onclick = () => { P.confidence = b.dataset.c; el.querySelectorAll("[data-c]").forEach((x) => x.classList.toggle("on", x === b)); }));
    const W = await widgetFor(c.type);
    if (P.card !== c) return;
    P.widget = W.mount(el.querySelector(".fl-w"), c, {
      renderMd, module: shell.module, submit, changed: () => {}, draft: P.drafts[c.card_id] || "",
      saveDraft: (v) => (P.drafts[c.card_id] = v),
    });
    if (!el.querySelector(".fl-w").querySelector("input, textarea, select, button, [contenteditable], canvas, .monaco-editor, [tabindex]")) {
      console.warn("flow: a", c.type, "card with no answer control: skipped");   // never an unanswerable card
      if (c.engine === "study") return safeShow(() => post("/api/flow/study/skip-card", { card_id: c.card_id }));
    }
    el.querySelector('[data-go="submit"]').onclick = submit;
    P.enter = submit;
    P.widget.focus();
    if (c.mode === "cram" && c.cram?.pace) paceBar(el, c.cram.pace);
    if (c.engine === "study" && c.pace) paceBar(el, c.pace);
    if (["written", "maths", "boolean"].includes(c.type)) {   // working, diagrams, K-maps: draw it instead of typing
      const b = document.createElement("button");
      b.className = "fl-btn"; b.dataset.go = "draw"; b.textContent = "✏ Draw instead";
      el.querySelector(".fl-actions").insertBefore(b, el.querySelector(".fl-conf"));
      b.onclick = async () => {
        const WB = await widgetFor("whiteboard");
        if (P.card !== c) return;
        const host = el.querySelector(".fl-w");
        const drawn = !host.dataset.drawing;
        host.dataset.drawing = drawn ? "1" : "";
        P.widget = (drawn ? WB : W).mount(host, c, { renderMd, module: shell.module, submit, changed: () => {},
          draft: drawn ? "" : P.drafts[c.card_id] || "", saveDraft: (v) => { if (!drawn) P.drafts[c.card_id] = v; } });
        b.textContent = drawn ? "⌨ Type instead" : "✏ Draw instead";
        P.widget.focus();
      };
    }
  }
  function paceBar(el, secs) {   // exam pace: a quiet bar, not a hard limit
    const b = document.createElement("div"); b.className = "fl-pace"; b.innerHTML = "<i></i>";
    el.prepend(b);
    const i = b.firstElementChild; i.style.transition = `width ${secs}s linear`;
    requestAnimationFrame(() => requestAnimationFrame(() => (i.style.width = "100%")));
  }
  async function cramNext() { show(await post("/api/flow/cram/next", { module: shell.module })); }
  async function drawCramSetup(el, forceDrill) {
    el.innerHTML = kindLine("Cram") + `<div class="fl-body">Loading your exam plan…</div>`;
    const scope = store("flow-cl-scope", "both");
    const st = forceDrill ? null : await window.api(`/api/flow/cramlearn/status?modules=${encodeURIComponent(scope)}`).catch(() => null);
    if (P.card?.kind !== "cram-setup") return;
    if (st && st.learning && st.next && (sessionStorage.getItem("flow-cram-sub") || "learn") !== "drill") return drawLearnNew(el, st, scope);
    return drawDrillSetup(el, st);
  }
  function drawLearnNew(el, st, scope) {
    const n = st.next, p = st.plan;
    const exams = (p.exams || []).filter((e) => e.learning || e.ready != null);
    const strip = `<div class="fl-strip">
      <span>Today: <b>${(p.today || []).length}</b> blocks</span>
      <span>Lessons ready: <b>${st.lessons.ready}/${st.lessons.of}</b></span>
      ${exams.map((e) => `<span>${esc(MOD_SHORT(e.module))}: exam-ready <b>${e.ready}%</b> → ${e.projected}%</span>`).join("")}</div>`;
    el.innerHTML = kindLine("Cram · Learn new", `<span class="pill">${esc(MOD_SHORT(n.module))}</span>${n.depth === "shallow" ? `<span class="pill">shallow</span>` : ""}`)
      + `<div class="fl-big">Next: ${esc(n.topic)} · ~${Math.round(n.minutes)} min</div>
      <div class="fl-tag">${esc(n.why)}</div>${strip}
      <div class="fl-body fl-summary">${(p.summary || []).map((l) => `<div>${esc(l)}</div>`).join("")}${(p.warnings || []).map((w) => `<div class="fl-warn">${esc(w)}</div>`).join("")}</div>
      ${(st.needs_questions || []).length ? `<div class="fl-tag">No verified questions yet for: ${st.needs_questions.map((t) => esc(t.topic)).join(", ")}. <button class="fl-btn" style="padding:4px 10px;font-size:12px" data-go="bank">Write verified questions (uses Claude)</button></div>` : ""}
      <div class="fl-cramform"><label>Time <input type="number" min="10" max="900" step="5" value="${store("flow-cl-min", 150)}" data-f="min"> min</label>
      <label>Bedtime <input type="time" value="${esc(store("flow-cram-bed", "23:30"))}" data-f="bed"></label>
      <label>Plan <select data-f="scope"><option value="both">both exams</option>${(p.exams || []).map((e) => `<option value="${esc(e.module)}">${esc(MOD_SHORT(e.module))} only</option>`).join("")}</select></label></div>
      <div class="fl-actions"><button class="fl-btn primary" data-go="start">Start <kbd>Enter</kbd></button>
      <button class="fl-btn" data-go="drill">Drill what I've learned</button>
      <button class="fl-btn" data-go="days">The plan to the exams</button></div><div class="fl-days" hidden></div>`;
    el.querySelector('[data-f="scope"]').value = scope;
    el.querySelector('[data-f="scope"]').onchange = (e) => { localStorage.setItem("flow-cl-scope", JSON.stringify(e.target.value)); drawCramSetup(el); };
    const go = async () => {
      const min = +el.querySelector('[data-f="min"]').value || 150, bed = el.querySelector('[data-f="bed"]').value;
      localStorage.setItem("flow-cl-min", JSON.stringify(min)); localStorage.setItem("flow-cram-bed", JSON.stringify(bed));
      el.querySelector('[data-go="start"]').textContent = "Planning…";
      const card = await post("/api/flow/cramlearn/start", { modules: scope, minutes: min, bedtime: bed });
      if (card.kind === "cl-done" && card.why === "bed") return window.toast("It's past bedtime: sleep is part of learning.", 6000);
      show(card);
    };
    el.querySelector('[data-go="start"]').onclick = go; P.enter = go;
    el.querySelector('[data-go="drill"]').onclick = () => { sessionStorage.setItem("flow-cram-sub", "drill"); drawCramSetup(el, true); };
    el.querySelector('[data-go="days"]').onclick = async () => {
      const box = el.querySelector(".fl-days");
      if (!box.hidden) { box.hidden = true; return; }
      const full = await window.api(`/api/flow/cramlearn/plan?modules=${encodeURIComponent(scope)}`).catch(() => null);
      box.innerHTML = full ? planDays(full) : "Couldn't load the plan.";
      box.hidden = false;
    };
    const bank = el.querySelector('[data-go="bank"]');
    if (bank) bank.onclick = async (e) => {
      e.target.disabled = true;
      const by = {};
      st.needs_questions.forEach((t) => (by[t.module] = [...(by[t.module] || []), t.topic]));
      try { for (const [m, ts] of Object.entries(by)) await window.api("/api/path/prepare", { module: m, topics: ts }); e.target.textContent = "Writing them in the background"; }
      catch (err) { e.target.disabled = false; window.toast(err.message, 5000); }
    };
    el.querySelector('[data-go="start"]').focus();
  }
  function planDays(full) {
    const sw = Object.fromEntries((full.exams || []).map((e) => [e.module, e.switch]));
    return Object.entries(full.days || {}).map(([d, rows]) => {
      const by = {};
      rows.forEach((r) => { (by[r.module] = by[r.module] || []).push(r); });
      return `<div class="fl-day"><b>${esc(d)}</b> ${Object.entries(by).map(([m, rs]) => `${esc(MOD_SHORT(m))}: ${rs.length} topics, ${Math.round(rs.reduce((a, r) => a + r.minutes, 0) / 60 * 10) / 10} h${rs.some((r) => r.depth === "shallow") ? ` (${rs.filter((r) => r.depth === "shallow").length} shallow)` : ""}${sw[m] === d ? " · last day of new learning" : ""}`).join(" · ")}</div>`;
    }).join("") + (full.exams || []).map((e) => e.skipped?.length ? `<div class="fl-tag">${esc(MOD_SHORT(e.module))} skipped (≈${e.skipped_questions} questions): ${e.skipped.slice(0, 12).map(esc).join(", ")}${e.skipped.length > 12 ? ` and ${e.skipped.length - 12} more` : ""}</div>` : "").join("");
  }
  const MOD_SHORT = (m) => ({ "Mathematics A": "Maths A", "Imperative and Functional Programming": "IFP", "Software Tools": "Software Tools", "Computer Architecture": "Comp Arch" }[m] || m);
  function drawAnchor(el, c) {
    const a = c.anchor || {};
    el.innerHTML = kindLine("Before you start: guess", `<span class="pill">${esc(c.topic)}</span>`)
      + `<div class="fl-body fl-q"></div>${a.options ? `<ul class="fl-anchor-opts">${Object.entries(a.options).map(([k, v]) => `<li data-k="${esc(k)}"></li>`).join("")}</ul>` : ""}
      <textarea class="fl-ta" rows="2" placeholder="Your best guess (not marked, not recorded as evidence)"></textarea>
      <div class="fl-actions"><button class="fl-btn primary">Start learning <kbd>Enter</kbd></button><span class="fl-hint">You'll see the answer once the topic is cleared.</span></div>`;
    renderMd(a.question || "", el.querySelector(".fl-q"));
    if (a.options) Object.entries(a.options).forEach(([k, v]) => renderMd(`**${k}.** ${v}`, el.querySelector(`[data-k="${CSS.escape(k)}"]`)));
    const ta = el.querySelector("textarea");
    const go = async () => { P.enter = null; show(await post("/api/flow/cramlearn/anchor", { module: shell.module, topic: c.topic, guess: ta.value })); };
    el.querySelector("button").onclick = go; P.enter = go;
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); go(); } };
    ta.focus();
  }
  function drawClDone(el, c) {
    const msg = { time: "Time's up for this session.", plan: "Everything planned is learned.", bed: "Sleep: it's part of learning." }[c.why] || "Done.";
    el.innerHTML = kindLine("Cram · Learn new") + `<div class="fl-big">${esc(msg)}</div>
      <div class="fl-body">What you cleared is scheduled for review, and tomorrow starts with a short warm-up on it.</div>
      <div class="fl-actions"><button class="fl-btn primary">Back to the plan <kbd>Enter</kbd></button></div>`;
    const go = () => show({ kind: "cram-setup", mode: "cram" });
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
  }
  async function drawDrillSetup(el, st) {
    el.innerHTML = kindLine("Cram · Drill") + `<div class="fl-big">Most marks per minute</div><div class="fl-body">Loading…</div>`;
    const s = await window.api(`/api/flow/cram/setup?module=${encodeURIComponent(shell.module)}`).catch((e) => ({ error: e.message }));
    if (P.card?.kind !== "cram-setup") return;
    if (s.error) { el.querySelector(".fl-body").textContent = s.error; return; }
    const days = s.exam ? Math.round((new Date(s.exam) - new Date(new Date().toDateString())) / 864e5) : null;
    el.querySelector(".fl-body").innerHTML = `${s.exam ? `Exam <b>${esc(s.exam)}</b>${days != null ? ` (${days <= 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`})` : ""}. ` : "No exam date set. "}
      Questions closed book at exam pace (${Math.round(s.pace)} s each), a re-teach after every miss, until the time or bedtime runs out.
      <div class="fl-cramform"><label>Time <input type="number" min="10" max="600" step="5" value="${store("flow-cram-min", 60)}" data-f="min"> min</label>
      <label>Bedtime <input type="time" value="${esc(store("flow-cram-bed", s.bedtime))}" data-f="bed"></label></div>
      ${s.top.length ? `<div class="fl-tag">First up (marks gained per minute): ${s.top.slice(0, 5).map((t) => `${esc(t.topic)} <span class="pill">${t.untested ? "new" : Math.round(100 * t.at_exam) + "% at exam"}</span>`).join(" · ")}</div>` : `<div class="fl-tag">Everything is above 85% at the exam. Do a mock instead.</div>`}
      <div class="fl-actions"><button class="fl-btn primary" data-go="start">Start <kbd>Enter</kbd></button>
      ${st && st.next ? `<button class="fl-btn" data-go="learnnew">Learn new instead</button>` : ""}</div>`;
    const ln = el.querySelector('[data-go="learnnew"]');
    if (ln) ln.onclick = () => { sessionStorage.setItem("flow-cram-sub", "learn"); drawCramSetup(el); };
    const go = async () => {
      const min = +el.querySelector('[data-f="min"]').value || 60, bed = el.querySelector('[data-f="bed"]').value;
      localStorage.setItem("flow-cram-min", JSON.stringify(min)); localStorage.setItem("flow-cram-bed", JSON.stringify(bed));
      const plan = await post("/api/flow/cram/start", { module: shell.module, minutes: min, bedtime: bed });
      if (!plan.budget) return window.toast("It's past bedtime: sleep is worth more marks now.", 6000);
      cramNext();
    };
    el.querySelector('[data-go="start"]').onclick = go; P.enter = go;
  }
  function drawCramRead(el, c) {
    el.innerHTML = kindLine(c.kind === "cram-reteach" ? "Another way to see it" : "Quick first pass", `<span class="pill">${esc(c.topic)}</span>`)
      + `<div class="fl-body fl-lines"></div><div class="fl-tag"></div><div class="fl-actions"><button class="fl-btn primary">Carry on <kbd>Enter</kbd></button>
      ${c.note ? `<a class="fl-btn" href="${readHref(c)}">Read the note</a>` : ""}</div>`;
    renderMd((c.lines || []).map((l) => (c.lines.length > 1 ? "- " : "") + l).join("\n"), el.querySelector(".fl-lines"));
    renderMd(c.tag || "", el.querySelector(".fl-tag"));
    el.querySelector("button").onclick = cramNext; P.enter = cramNext; el.querySelector("button").focus();
  }
  function drawCramDone(el, c) {
    const pct = c.done ? Math.round((100 * c.right) / c.done) : null;
    el.innerHTML = kindLine("Cram") + `<div class="fl-big">${c.why === "time" ? "Time's up" : "Plan done"}${pct != null ? `: ${pct}%` : ""}</div>
      <div class="fl-body">${c.done ? `${c.right}/${c.done} right. Misses are in your mistakes list and come back in Review.` : "Nothing was answered."}
      When every lecture is studied, the full mock is in the <a href="#" data-exam>Exam drawer</a>.</div>
      ${(c.where || []).length ? `<h3 style="margin:14px 0 6px;font-size:14px">Where to look (open book): your slowest questions</h3><ul class="fl-where-list">${c.where.map((w) => `<li><b>${esc(w.topic)}</b>: ${esc(w.stem)}… <span class="pill">${w.seconds}s${w.wrong ? ", missed" : ""}</span> → <a href="/file/${encodeURI(w.file)}#page=${w.page}" target="_blank" rel="noopener">${esc(w.file.split("/").pop())} p.${w.page}</a></li>`).join("")}</ul>` : ""}
      <div class="fl-actions"><button class="fl-btn primary">New cram <kbd>Enter</kbd></button></div>`;
    const go = () => show({ kind: "cram-setup", mode: "cram" });
    el.querySelector("button").onclick = go; P.enter = go;
  }
  function store(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }

  async function submit() {
    const c = P.card;
    if (P.widget && P.phase === "answer" && !P.widget.ready()) {   // nothing silently ignored: say what's missing
      const card = root.querySelector(".fl-card");
      card?.classList.remove("fl-shake"); void card?.offsetWidth; card?.classList.add("fl-shake");
      window.toast?.(P.widget.readyHint?.() || "Answer first (pick an option or type something), then Check.", 2500);
      return;
    }
    if (!P.widget || P.phase !== "answer") return;
    P.phase = "sending";
    const given = P.widget.getAnswer();
    const seconds = Math.round((performance.now() - P.started) / 100) / 10;
    const btn = root.querySelector('[data-go="submit"]');
    if (btn) { btn.setAttribute("aria-disabled", "true"); btn.textContent = "Checking…"; }
    let out;
    try {
      out = await post("/api/flow/answer", { module: qmod(), card_id: c.card_id, answer: given, seconds,
        confidence: P.confidence, asked: P.asked.has(c.card_id), nowait: localStorage.getItem("flow-nowait") === "1" });
    } catch (e) { P.phase = "answer"; if (btn) { btn.removeAttribute("aria-disabled"); btn.textContent = "Check"; } return window.toast(e.message, 5000); }
    delete P.drafts[c.card_id];
    if (out.error) { window.toast(out.error, 4000); return show(out.next); }
    P.next = out.next;
    const fb = out.feedback || {};
    if (fb.status === "error") return showUnmarked(c, fb, c.card_id);
    if (fb.status === "marking" && fb.wait) return waitForMark(c, fb.card_id);   // stay on the card until it's marked
    if (fb.status === "marking") {   // "don't wait for written marks": the mark comes later; carry straight on
      trayWait(fb.card_id, c);
      return show(P.next);
    }
    showFeedback(c, fb);
  }

  async function waitForMark(c, cardId) {
    const card = root.querySelector(".fl-card");
    card.querySelector(".fl-actions")?.remove();
    const line = document.createElement("div");
    line.className = "fl-marking"; line.innerHTML = `<span class="fl-pulse">Marking…</span> <i class="fl-spin"></i>`;
    card.appendChild(line);
    card.querySelectorAll(".fl-w textarea, .fl-w input").forEach((x) => (x.readOnly = true));
    const t0 = performance.now();
    while (P.card === c && performance.now() - t0 < 15000) {
      await sleep(300);
      const r = await window.api(`/api/flow/result/${cardId}`).catch(() => null);
      if (r && (r.status === "done" || r.status === "error")) {
        line.remove();
        if (r.status === "error") return showUnmarked(c, r, cardId);   // never shown as wrong
        return showFeedback(c, r);
      }
    }
    if (P.card !== c) return;
    line.innerHTML = "Couldn't mark it just now. Continue, and it'll be marked in the background (it'll show in the tray).";
    trayWait(cardId, c);
    const act = document.createElement("div"); act.className = "fl-actions";
    act.innerHTML = `<button class="fl-btn primary">Continue <kbd>Enter</kbd></button>`;
    card.appendChild(act);
    const go = () => { P.enter = null; if (P.readReturn) return P.readReturn(); studyOn() ? studyNext() : show(P.next); };
    act.querySelector("button").onclick = go; P.enter = go;
  }
  function showUnmarked(c, r, cardId) {   // the grader failed: your answer beside the expected one; you mark it (or move on)
    const card = root.querySelector(".fl-card");
    card.querySelector(".fl-actions")?.remove();
    P.phase = "feedback";
    const box = document.createElement("div");
    box.className = "fl-unmarked";
    box.innerHTML = `${r.budget ? `<div class="fl-banner">Daily AI budget reached: mark yourself / showing your notes</div>` : r.paused ? `<div class="fl-banner">AI marking paused (usage)</div>` : ""}
      <div class="fl-fbhead">Couldn't mark this right now</div>
      <div class="fl-cmp"><div><b>Your answer</b><div class="fl-mine"></div></div><div><b>Expected</b><div class="fl-exp"></div></div></div>
      <div class="fl-actions">Mark myself: <button class="fl-btn" data-sm="1">Right <kbd>I</kbd></button>
        <button class="fl-btn" data-sm="0">Wrong</button> <button class="fl-btn" data-sm="skip">Skip for now <kbd>Enter</kbd></button></div>`;
    card.appendChild(box);
    box.querySelector(".fl-mine").textContent = r.given || "(your drawing)";
    renderMd(r.expected || "", box.querySelector(".fl-exp"));
    let busy = false;
    const mark = async (correct) => {
      if (busy) return; busy = true;
      box.querySelectorAll("button").forEach((b) => (b.disabled = true));
      const out = await post("/api/flow/study/self-mark", { card_id: cardId, correct }).catch((e) => ({ error: e.message }));
      if (out.error && !out.next) { busy = false; box.querySelectorAll("button").forEach((b) => (b.disabled = false)); return window.toast(out.error, 4000); }
      P.next = out.next;
      return out.feedback ? showFeedback(c, out.feedback) : show(out.next);
    };
    const skip = () => { P.enter = null; studyOn() ? studyNext() : show(P.next); };
    box.querySelector('[data-sm="1"]').onclick = () => mark(true);
    box.querySelector('[data-sm="0"]').onclick = () => mark(false);
    box.querySelector('[data-sm="skip"]').onclick = skip;
    P.enter = skip;
    P.vkey = (k) => { if (k === "i") { mark(true); return true; } return false; };
  }
  function showFeedback(c, fb) {
    P.phase = "feedback";
    P.widget?.showResult?.(fb);
    shell.onMark(fb);
    const card = root.querySelector(".fl-card");
    card.querySelector(".fl-actions")?.remove();
    const box = document.createElement("div");
    box.className = "fl-fb " + (fb.correct ? "fl-good" : "fl-bad");
    card.appendChild(box);
    renderMd(feedbackMd(fb), box);
    if (c.cl && c.type === "mcq" && fb.correct) {   // thinking through a wrong option: optional, not marked
      const el2 = document.createElement("div");
      el2.className = "fl-elim";
      el2.innerHTML = `<label>Why is one of the other options wrong? <span class="fl-hint">(optional · Enter to skip)</span><input class="fl-in" type="text" maxlength="200"></label>`;
      card.appendChild(el2);
    }
    let refl = null;
    if (fb.reflect && !fb.correct) {   // a misconception or a confident error: their own words, optional
      refl = document.createElement("div");
      refl.className = "fl-refl";
      refl.innerHTML = `<div class="fl-hint">In your own words (optional · leave empty to skip). It goes on your top traps list.</div>
        <label>What did you think?<input class="fl-in" data-k="thought" maxlength="300" value="${esc(fb.reflect.mine || "")}"></label>
        <label>Why did it seem right?<input class="fl-in" data-k="because" maxlength="300"></label>
        <label>What will you check next time?<input class="fl-in" data-k="check" maxlength="300"></label>`;
      card.appendChild(refl);
    }
    const act = document.createElement("div");
    act.className = "fl-actions";
    const canFix = c.engine === "study" || P.engine === "study" || studyOn();
    act.innerHTML = `<button class="fl-btn primary">${fb.blanks ? "Continue" : "Next"} <kbd>Enter</kbd></button>` + (canFix && c.card_id ? `
      <button class="fl-btn" data-fix="undo" title="Take this answer back (a misclick)">Undo <kbd>U</kbd></button>` +
      (!fb.correct && !fb.overridden ? `<button class="fl-btn" data-fix="right" title="The marker got it wrong">I was right <kbd>I</kbd></button>` : "") : "");
    card.appendChild(act);
    P.fix = canFix && c.card_id ? async (what) => {
      P.fix = null; P.enter = null;
      if (what === "undo") {
        const r = await post("/api/flow/undo", { card_id: c.card_id }).catch(() => null);
        if (r && r.ok) { P.next = null; show(c); }
        return;
      }
      const r = await post("/api/flow/override", { card_id: c.card_id, correct: true }).catch(() => null);
      if (r && r.feedback) { P.next = r.next; box.className = "fl-fb fl-good"; renderMd("#### ✓ Counted as right\n\nThanks: it's been re-recorded as right, and the miss (and its re-teach) taken back. Logged so the marker can be checked.", box); act.querySelector('[data-fix="right"]')?.remove(); P.enter = go; }
    } : null;
    act.querySelectorAll("[data-fix]").forEach((b) => (b.onclick = () => P.fix?.(b.dataset.fix === "undo" ? "undo" : "right")));
    const go = () => {
      P.enter = null; P.fix = null;
      if (refl) {
        const v = {}; refl.querySelectorAll("input").forEach((i) => { v[i.dataset.k] = i.value.trim(); });
        const skip = !v.because && !v.check;
        window.api("/api/flow/reflect", { method: "POST", body: JSON.stringify({ id: fb.reflect.id, skip, ...v }) }).catch(() => {});
      }
      if (P.readReturn) return P.readReturn(); P.next ? show(P.next) : studyOn() ? studyNext() : null;
    };
    act.querySelector("button").onclick = go;
    P.enter = go;
    act.querySelector("button").focus();
  }

  function feedbackMd(fb) {
    const parts = [];
    if (fb.correct) parts.push(`#### ✓ Right${fb.idea_cleared ? " · idea cleared" : ""}${fb.combo > 1 ? ` · combo ${fb.combo}` : ""}`);
    else parts.push(fb.score === 1 ? "#### ◐ Partly right" : "#### ✗ Not quite");
    if (fb.feedback) parts.push(fb.feedback);
    if (!fb.correct && fb.diagnosis && !/^[a-z0-9-]+$/.test(fb.diagnosis)) parts.push(`**What went wrong:** ${fb.diagnosis}`);
    else if (!fb.correct && fb.diagnosis) parts.push(`**Misconception:** ${fb.diagnosis.replace(/-/g, " ")}`);
    const wrongBlanks = (fb.blanks || []).filter((b) => !b.ok);
    if (wrongBlanks.length) parts.push(wrongBlanks.map((b) => `- **Blank ${b.n}:** you wrote ${b.given ? `“${b.given.replace(/[*_`]/g, "\\$&")}”` : "nothing"} → **${b.key}**`).join("\n"));
    if (fb.expected && !fb.correct) parts.push(fb.expected.length > 320   // long: 4 lines, then "Show full answer" (Space)
      ? `<div class="fl-exp">\n\n**Expected:** ${fb.expected}\n\n</div><button class="fl-btn fl-expmore" data-expmore>Show full answer <kbd>Space</kbd></button>`
      : `**Expected:** ${fb.expected}`);
    const cx = P.card?.ctx;   // the whole statement, with its source tag, so the answer stands alone too
    if ((cx?.full || cx?.summary) && P.card.kind === "check") parts.push(`**${cx.concept}:** ${cx.full || cx.summary}${P.card.tag ? ` _${P.card.tag}_` : ""}`);
    if (fb.explain) parts.push(fb.explain);
    if (fb.relapse) parts.push("⚠ This mistake had been fixed and has come back.");
    const why = { misconception: "a wrong idea: next time it's tackled head-on", missing: "not learned yet: it's re-taught in a few cards",
      procedural: "a method slip: a worked example comes next", slip: "a slip on something you know: one retest tomorrow, no re-teach" };
    if (!fb.correct && why[fb.mistake_class]) parts.push(`<span class="fl-chip">Why: ${why[fb.mistake_class]}</span>`);
    if (fb.correct && fb.fragile) parts.push(`<span class="fl-chip">Right, but a guess: it comes back in a day or two.</span>`);
    if (fb.topic_done) parts.push(`<div class="re">\n\n**Topic done: ${fb.topic_done.topic}.**${fb.topic_done.question ? `\n\nThe question from the start: ${fb.topic_done.question}\n\n**Answer:** ${fb.topic_done.answer || ""}` : ""}\n\n</div>`);
    if (!fb.correct && fb.reteach?.length) parts.push(`<div class="re">\n\n**Another way to see it:**\n\n${fb.reteach.map((l) => (fb.reteach.length > 1 ? "- " : "") + l).join("\n")}\n\n${fb.reteach_tag || ""}\n\n</div>`);
    if (fb.over_pace) parts.push(`_Slower than exam pace (${Math.round(fb.pace)} s)._`);
    if (fb.fsrs_grade) parts.push(`_Counted as **${fb.fsrs_grade}** (right/wrong and time)${fb.next_due ? `: next review ${fb.next_due}` : ""}._`);
    else if (fb.retest) parts.push(fb.correct ? "_Retest recorded. A mistake counts as fixed after right answers on three separate days (two on new questions), the last one answered sure._" : "_Retest recorded: this one stays on your list._");
    else if (!fb.correct && shell.mode !== "review" && fb.mistake_class !== "slip") parts.push("_A different question on this comes back in a few cards._");
    return parts.join("\n\n");
  }

  // marks for written answers, arriving in the background
  async function trayWait(cardId, c) {
    const d = document.createElement("details");
    d.className = "fl-mark fl-wait";
    d.innerHTML = `<summary>Marking: ${esc(c.prompt)}</summary>`;
    tray.prepend(d);
    for (let k = 0; k < 90; k++) {
      await sleep(k < 10 ? 1500 : 3000);
      if (P.stopped) return;
      const r = await window.api(`/api/flow/result/${cardId}`).catch(() => null);
      if (!r || r.status === "marking") continue;
      if (r.status === "error") { d.className = "fl-mark fl-bad"; d.querySelector("summary").textContent = "Couldn't mark it: it'll be asked again."; return; }
      if (r.status === "unknown") { d.remove(); return; }
      d.className = "fl-mark " + (r.correct ? "fl-good" : "fl-bad");
      d.querySelector("summary").textContent = `${r.correct ? "✓" : r.score === 1 ? "◐" : "✗"} ${c.prompt}`;
      const body = document.createElement("div");
      d.appendChild(body);
      renderMd(feedbackMd(r), body);
      while (tray.children.length > 3) tray.lastElementChild.remove();   // the newest three; older ones are in Mistakes
      shell.onMark(r);
      setTimeout(() => { if (!d.open) d.remove(); }, r.correct ? 6000 : 45000);
      return;
    }
    d.remove();
  }

  async function waitThenNext(card) {
    P.waits = (P.waits || 0) + 1;
    if (P.waits > 20) {   // stuck: offer a way on instead of polling for ever
      P.waits = 0;
      root.innerHTML = `<div class="fl-card" data-kind="error"><div class="fl-body">This is taking too long.</div><div class="fl-actions"><button class="fl-btn primary">Carry on <kbd>Enter</kbd></button></div></div>`;
      P.enter = () => (studyOn() ? studyNext() : safeShow(() => post("/api/flow/next", { module: shell.module })));
      root.querySelector("button").onclick = P.enter;
      return;
    }
    root.innerHTML = `<div class="fl-card"><div class="fl-body">${esc(card.text || "One moment…")}</div></div>`;
    await sleep(1500);
    if (studyOn()) return studyNext();
    show(await post("/api/flow/next", { module: shell.module }));
  }

  function drawCleared(el, c) {
    if (c.cl_next) return drawClCleared(el, c);
    el.innerHTML = kindLine("Topic cleared") + `<div class="fl-big"></div>
      <div class="fl-body">${c.score != null ? `Boss round: <b>${c.score}%</b>. ` : c.boss_best != null ? `Best boss round: <b>${c.boss_best}%</b>. ` : ""}Every idea in this topic is done.</div>
      <div class="fl-actions">${c.next_topic ? `<button class="fl-btn primary" data-go="next">Next: ${esc(c.next_topic)} <kbd>Enter</kbd></button>` : `<span>That's every topic in this module.</span>`}</div>`;
    el.querySelector(".fl-big").textContent = c.topic;
    const go = async () => show(await post("/api/flow/next", { module: shell.module, topic: c.next_topic }));
    if (c.next_topic) { el.querySelector('[data-go="next"]').onclick = go; P.enter = go; el.querySelector('[data-go="next"]').focus(); }
    if (c.fresh) shell.celebrate();
  }

  function drawClCleared(el, c) {
    const a = c.anchor || {};
    el.innerHTML = kindLine("Topic cleared", `<span class="pill">${esc(MOD_SHORT(c.exam_module || shell.module))}</span>`) + `<div class="fl-big"></div>
      <div class="fl-body">${c.score != null ? `Boss round <b>${c.score}%</b>. ` : ""}${c.marks_gained != null ? `<b>+${c.marks_gained}</b> expected marks · exam-ready <b>${c.exam_ready}%</b>` : ""}</div>
      ${a.question ? `<div class="fl-fb"><div class="fl-q"></div></div>` : ""}
      <div class="fl-actions"><button class="fl-btn primary">Next in the plan <kbd>Enter</kbd></button></div>`;
    el.querySelector(".fl-big").textContent = c.topic;
    if (a.question) renderMd(`**The question you guessed at the start:** ${a.question}\n\n${a.guess ? `_Your guess:_ ${a.guess}\n\n` : ""}**Answer:** ${a.answer || ""}${a.explain ? `\n\n${a.explain}` : ""}`, el.querySelector(".fl-q"));
    const go = async () => { P.enter = null; show(await post("/api/flow/cramlearn/next", {})); };
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
    if (c.fresh) shell.celebrate();
  }

  document.addEventListener("visibilitychange", () => {   // no AI generation while the Flow tab is hidden
    post("/api/flow/presence", { hidden: document.hidden }).catch(() => {});
  });

  // ---------------------------------------------------------------- Study mode cards
  const KIND_NAME = { claim: "The idea", example: "Example", why: "Why", trap: "Watch out", exam: "In the exam", reteach: "Another way to see it" };
  function drawTopicStart(el, c) {
    const ms = c.exam_days != null ? `Exam in ${c.exam_days} day${c.exam_days === 1 ? "" : "s"}` : "";
    el.innerHTML = kindLine("Next topic", `<span class="pill">${esc(MOD_SHORT(c.module))}</span>${c.depth === "recognition" ? `<span class="pill">quick pass</span>` : ""}`)
      + `<div class="fl-big"></div>
      <div class="fl-strip"><span>~<b>${c.minutes}</b> min</span><span>${c.ideas_left} ideas</span><span>${ms}</span><span><b>${c.ready}%</b> ready</span>${c.ai ? `<span>AI today <b>$${Number(c.ai.usd).toFixed(2)}</b> / $${Number(c.ai.cap).toFixed(2)}</span>` : ""}</div>
      ${c.ai?.capped ? `<div class="fl-banner">Daily AI budget reached: mark yourself / showing your notes</div>` : ""}
      ${c.summary ? `<div class="fl-body fl-gist"></div>` : ""}
      <div class="fl-body fl-summary">${(c.triage || []).map((l) => `<div>${esc(l)}</div>`).join("")}${(c.warnings || []).map((w) => `<div class="fl-warn">${esc(w)}</div>`).join("")}</div>
      <div class="fl-actions"><button class="fl-btn primary">Start <kbd>Enter</kbd></button>
      <a class="fl-btn" href="${readHref(c)}">Read the note</a><button class="fl-btn" data-g="watch" title="The topic as a lesson: narration, spotlight and a board">Watch it</button></div>`;
    el.querySelector(".fl-big").textContent = c.topic;
    el.querySelector('[data-g="watch"]').onclick = () => window.flowLesson?.open({ module: c.module, topic: c.topic });
    if (c.summary) renderMd(c.summary, el.querySelector(".fl-gist"));
    const go = async () => { P.enter = null; safeShow(() => post("/api/flow/study/advance", { card_id: "" })); };
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
  }
  const VNAME = { simpler: "simpler", example: "example", why: "why", diagram: "diagram", deeper: "deeper" };
  const dense = (t) => (t || "").split(/\s+/).length > 45 || /\$|```/.test(t || "");
  function drawExplain(el, c) {
    const dots = Array.from({ length: c.of }, (_, k) => `<i class="${k < c.chunk - 1 ? "done" : k === c.chunk - 1 ? "doing" : ""}"></i>`).join("");
    const FP = c.fast ? "fl-fast" : "";
    el.innerHTML = kindLine(c.reteach ? "Another way to see it" : c.fast ? (c.known ? "You know this" : c.section_label || "Learn") : KIND_NAME[c.k] || "Learn",
      `<span class="pill">${esc(c.topic)}</span>${c.of > 1 || !c.fast ? `<span class="fl-chunkno">chunk ${c.chunk}/${c.of}</span>` : ""}`)
      + `<div class="fl-chunkdots">${dots}</div><div class="fl-vers" hidden></div><div class="fl-body fl-explain"></div><div class="fl-tag"></div>
      ${c.fast ? `<div class="fl-deeper" hidden></div>` : ""}
      <div class="fl-vwait" hidden><span class="fl-pulse">writing…</span></div>
      ${c.fallback && c.ai?.capped ? `<div class="fl-fallback">Paused: daily AI cap reached. Showing your note.</div>` : c.fallback ? `<div class="fl-fallback"><span class="fl-fbwhy">${esc(fallbackWhy(c))}</span> <button class="fl-btn" data-g="explain">Explain this properly <kbd>E</kbd></button> <span class="fl-hint fl-fbstate"></span></div>` : ""}
      <div class="fl-gotit" hidden>Got it? <button class="fl-btn" data-g="y">Yes <kbd>Y</kbd></button><button class="fl-btn" data-g="s">Not yet, simpler <kbd>S</kbd></button></div>
      <div class="fl-actions"><button class="fl-btn" data-go="back">← Back</button><button class="fl-btn primary"><i class="fl-dwell"></i>Continue <kbd>Enter</kbd></button>
      ${c.fast ? `<span class="fl-hint fl-vkeys">${c.known ? "You know this, " : ""}<kbd>S</kbd> more · <kbd>Shift</kbd>+<kbd>S</kbd> simpler · <kbd>E</kbd> example · <kbd>W</kbd> why · <kbd>T</kbd> read aloud</span>`
        : `<span class="fl-hint fl-vkeys"><kbd>S</kbd> simpler · <kbd>E</kbd> example · <kbd>W</kbd> why · <kbd>D</kbd> diagram · <kbd>K</kbd> check me · <kbd>T</kbd> read aloud</span>`}</div>`;
    if (c.fast) el.classList.add("fl-fast");
    if (c.for_you) {   // only on a chunk actually changed for me: a small ✦, the reason (from my record) on hover/focus
      const pill = document.createElement("span");
      pill.className = "fl-tailored on"; pill.tabIndex = 0; pill.textContent = "✦";
      const why = (c.tailored?.reasons || [])[0];
      pill.title = why ? `Tailored to you: because ${plainTex(why)}` : "Tailored to you";
      pill.setAttribute("aria-label", pill.title);
      el.appendChild(pill);
    }
    const body = el.querySelector(".fl-explain");
    const fastText = c.parts ? c.parts.map((x) => (c.parts.length > 1 ? `**${x.h}**\n\n` : "") + x.text).join("\n\n") : c.text || "";
    const vers = P.variants[c.card_id] = P.variants[c.card_id] || [{ label: "v1", text: fastText, tag: c.tag || "" }];
    let cur = 0;
    const paint = () => {
      const v = vers[cur];
      renderMd(v.text, body);
      renderMd(v.tag || "", el.querySelector(".fl-tag"));
      const vb = el.querySelector(".fl-vers");
      vb.hidden = vers.length < 2;
      vb.innerHTML = vers.map((x, i) => `<button class="${i === cur ? "on" : ""}" data-v="${i}">${esc(x.label)}</button>`).join(" | ") + ` <span class="fl-hint"><kbd>[</kbd> <kbd>]</kbd></span>`;
      vb.querySelectorAll("[data-v]").forEach((b) => (b.onclick = () => { cur = +b.dataset.v; paint(); }));
      const st = steppable(body);   // code or a derivation: one line per →
      P.step = st ? mountStep(st.pre, { lang: st.lang, lines: st.lines, render: (ol) => window.renderMathInElement?.(ol) }) : null;
      P.gotit = !c.fast && !P.step && dense(v.text) && !v.seenGot ? v : null;   // fast cards: Enter or Y is the one key
      el.querySelector(".fl-gotit").hidden = !P.gotit;
    };
    paint();
    const t0 = performance.now();
    let going = false;
    const dwellEnd = t0 + (c.fast ? (c.dwell_s || 0) * 1000 : 0);
    const dw = el.querySelector(".fl-dwell");
    if (c.fast && c.dwell_s) { dw.style.animationDuration = `${c.dwell_s}s`; dw.classList.add("run"); }
    const go = async () => {   // Continue, Enter, Yes and Y: one function, exactly one step forward
      if (performance.now() < dwellEnd) return;   // fast pace: time to read first (words / 450 wpm, capped)
      if (P.step && !P.step.done()) { P.step.next(); return; }
      if (going || P.back > 0) return;   // already on its way (no double-advance), or looking back
      going = true;
      if (P.gotit) P.gotit.seenGot = true;
      el.querySelectorAll(".fl-gotit button, .fl-actions .fl-btn").forEach((x) => { x.disabled = true; });
      const pb = el.querySelector(".fl-actions .fl-btn.primary"); if (pb) pb.textContent = "…";
      P.enter = null; tts.stop();
      safeShow(() => post("/api/flow/study/advance", { card_id: c.card_id, seconds: Math.round((performance.now() - t0) / 1000) }));   // fails -> a Retry (Enter) card
    };
    const skip = async () => { P.enter = null; safeShow(() => post("/api/flow/study/skip", { card_id: c.card_id })); };
    const counts = {};
    const ask = async (kind) => {
      const n = kind === "example" ? Math.min(2, counts.example ?? 0) : 0;
      if (kind === "example") counts.example = (counts.example ?? 0) + 1;
      const label = `v${vers.length + 1} (${VNAME[kind]}${n ? " " + (n + 1) : ""})`;
      const have = vers.findIndex((x) => x.label === label);
      if (have >= 0) { cur = have; return paint(); }
      const wait = el.querySelector(".fl-vwait"); wait.hidden = false;
      let r = await post("/api/flow/variant", { card_id: c.card_id, kind, n });
      const job = r.job;
      for (let tries = 0; r.status === "making" && P.card === c && tries < 80; tries++) {
        await sleep(tries < 4 ? 1500 : 3000);
        r = await window.api(`/api/flow/variant/job?job=${encodeURIComponent(job)}`);
      }
      if (P.card !== c) return;
      wait.hidden = true;
      if (r.status !== "ready") { el.querySelector(".fl-vwait").hidden = false; el.querySelector(".fl-vwait").textContent = r.error || (r.status === "off" ? "Variants are off on this hub." : "Couldn't write that just now."); return; }
      vers.push({ label, text: r.chunks.map((x) => x.text).join("\n\n"), tag: r.chunks.map((x) => x.tag).filter((x, i, a) => a.indexOf(x) === i).join(" ") });
      cur = vers.length - 1; paint();
    };
    const explainNow = async () => {   // note fallback: write the real explanation now (P0) and swap it in
      const box = el.querySelector(".fl-fbstate"), btn = el.querySelector('[data-g="explain"]');
      if (!box || btn.disabled) return;
      btn.disabled = true; box.textContent = "writing…";
      for (let tries = 0; P.card === c && tries < 100; tries++) {
        let r;
        try { r = await post("/api/flow/study/explain-now", {}); } catch (e) { r = { status: "error" }; }
        if (P.card !== c) return;
        if (r.status === "ready" && r.card) return show(r.card);
        if (r.status === "paused" || r.status === "off" || r.status === "error") { box.textContent = r.error || "Couldn't start it just now."; btn.disabled = false; return; }
        await sleep(tries < 5 ? 2000 : 4000);
      }
    };
    if (c.fallback && !c.ai?.capped) el.querySelector('[data-g="explain"]').onclick = explainNow;
    if (c.fallback && !c.ai?.capped && !["off", "paused"].includes(c.gen?.status)) {   // the explanation arrives while you're here: swap it in
      (async () => {
        for (let tries = 0; P.card === c && tries < 150; tries++) {
          await sleep(tries < 5 ? 2500 : 5000);
          if (P.card !== c) return;
          let r;
          try { r = await post("/api/flow/study/explain-now", { peek: true }); } catch (e) { continue; }
          if (P.card !== c) return;
          const why = el.querySelector(".fl-fbwhy");
          if (r.status === "ready") {
            const y = window.scrollY, box = document.querySelector(".fl-card") || el;
            const top = box.scrollTop;
            const go = await post("/api/flow/study/explain-now", {});
            if (P.card !== c) return;
            if (go.status === "ready" && go.card) {
              await show(go.card);
              window.scrollTo(0, y); box.scrollTop = top;
              window.toast?.("Explanation ready", 2500);
            }
            return;
          }
          if (r.status === "paused" && why) { why.textContent = `${r.why || "Paused: usage guard"}. Showing your note.`; return; }
          if (why && (r.status === "making" || r.status === "queued")) why.textContent = fallbackWhy({ gen: r });
        }
      })();
    }
    const showDeeper = () => {   // S on a fast card: the why / trap / how it's examined, in place
      const box = el.querySelector(".fl-deeper");
      if (!box || !(c.deeper || []).length) { if (box) { box.hidden = false; box.textContent = "Nothing deeper for this idea yet."; } return; }
      box.hidden = false;
      box.innerHTML = c.deeper.map((d) => `<div class="fl-dpart"><b>${esc(KIND_NAME[d.k] || "More")}</b><div class="md"></div><div class="fl-tag"></div></div>`).join("");
      box.querySelectorAll(".fl-dpart").forEach((n, i) => { renderMd(c.deeper[i].text, n.querySelector(".md")); renderMd(c.deeper[i].tag || "", n.querySelector(".fl-tag")); });
    };
    P.vkey = (k) => {
      if (c.fast && k === "s") { showDeeper(); return true; }
      if (k === "shift-s") k = "s";
      if (k === "e" && c.fallback) { explainNow(); return true; }
      if (k === "e" && c.skim && c.iid) {   // a skim card: open this idea as a full card (explanation + example)
        return safeShow(() => post("/api/flow/study/next", { module: c.module, topic: c.topic, idea: c.iid })), true;
      }
      const kind = { s: "simpler", e: "example", w: "why", d: "diagram" }[k];
      if (kind) { ask(kind); return true; }
      if (k === "[") { if (cur > 0) { cur--; paint(); } return true; }
      if (k === "]") { if (cur < vers.length - 1) { cur++; paint(); } return true; }
      if (k === "t") { tts.speaking() ? tts.stop() : tts.speak(body, go); return true; }
      if (k === "v" && c.iid && c.module) { watch(); return true; }
      if (k === "y" && P.gotit) { go(); return true; }
      if (k === "s" && P.gotit) { P.gotit.seenGot = true; P.gotit = null; el.querySelector(".fl-gotit").hidden = true; ask("simpler"); return true; }
      return false;
    };
    // Watch it (V): this idea as a lesson scene (lesson.js); its check hands back to this card, whose own check follows
    const watch = () => { tts.stop(); window.flowLesson?.open({ module: c.module, topic: c.topic, idea: c.iid, only: true,
      onCheck: () => window.flowLesson && document.querySelector(".fl-lesson [data-l=close]")?.click(),
      onClose: () => { if (P.card === c) el.querySelector(".fl-btn.primary")?.focus(); } }); };
    if (c.iid && c.module) {
      el.querySelector(".fl-actions .fl-btn.primary").insertAdjacentHTML("afterend", `<button class="fl-btn" data-g="watch" title="Play this idea as a lesson scene: narration, spotlight and a board">Watch it <kbd>V</kbd></button>`);
      el.querySelector('[data-g="watch"]').onclick = watch;
      // Settings: "Teach new ideas with lesson scenes": a new idea with an AI lesson scene plays it first
      if (localStorage.getItem("flow-lesson-teach") === "1" && !c.reteach && !c.skim && !c.known) lessonScene(c.module, c.topic, c.iid).then((ok) => { if (ok && P.card === c) watch(); });
    }
    el.querySelector('[data-g="y"]').onclick = () => P.vkey("y");
    el.querySelector('[data-g="s"]').onclick = () => P.vkey("s");
    el.querySelector('[data-go="back"]').onclick = () => fwdBack(-1);
    el.querySelector(".fl-btn.primary").onclick = go; P.enter = go; P.skip = c.fast ? null : skip;   // K does nothing in fast pace
    el.querySelector(".fl-btn.primary").focus();
  }
  const lessonCache = new Map();   // module|topic -> promise of the topic's AI lesson scene ideas (empty for a walkthrough)
  function lessonScene(module, topic, iid) {
    const k = module + "|" + topic;
    if (!lessonCache.has(k)) lessonCache.set(k, window.api(`/api/flow/lesson?module=${encodeURIComponent(module)}&topic=${encodeURIComponent(topic)}`)
      .then((l) => new Set(l.made_by === "ai" ? l.scenes.map((s) => s.idea).filter(Boolean) : [])).catch(() => new Set()));
    return lessonCache.get(k).then((ids) => ids.has(iid));
  }
  function pushHistory() {   // every finished card (feedback, retests, read checks included), as it was last shown
    if (!P.card || ["wait", "writing"].includes(P.card.kind)) return;
    const html = (P.live || root.querySelector(".fl-card"))?.outerHTML || "";
    if (html) { P.history.push(html); P.history = P.history.slice(-30); }
  }
  function fwdBack(d) { if (d < 0) { if (P.back < P.history.length) { P.back++; peek(); } } else if (P.back > 0) { P.back--; P.back ? peek() : restore(); } }
  function drawWriting(el, c) {   // the explanation is streaming in: ask again soon (600 ms x 10, then every 1.5 s)
    el.innerHTML = kindLine("Learn") + `<div class="fl-body fl-explain"><span class="fl-pulse">${esc(c.text || "Writing your explanation…")}</span></div>`;
    P.writes = (P.writes || 0) + 1;
    P.poll = setTimeout(() => studyNext(), P.writes <= 10 ? 600 : 1500);
  }
  function drawResume(el, c) {
    el.innerHTML = kindLine("Welcome back") + `<div class="fl-big">Resume where you left off</div>
      <div class="fl-body">${esc(c.topic)}${c.learned_today ? ` · ${c.learned_today} idea${c.learned_today === 1 ? "" : "s"} learned today` : ""}${c.away_min ? ` · away ${c.away_min < 120 ? c.away_min + " min" : Math.round(c.away_min / 60) + " h"}` : ""}.
      ${c.recap ? "<br>One quick recap question first, to warm back up." : ""}</div>
      <div class="fl-actions"><button class="fl-btn primary">Carry on <kbd>Enter</kbd></button></div>`;
    el.querySelector("button").onclick = () => studyNext(); P.enter = () => studyNext(); el.querySelector("button").focus();
  }
  function drawPretrain(el, c) {
    el.innerHTML = kindLine("Key words first", `<span class="pill">${esc(c.topic)}</span>`)
      + `<div class="fl-terms"></div>${c.prequestion ? `<div class="fl-preq"><b>Keep this question in mind</b> (you'll be able to answer it by the end):<div class="fl-preq-q"></div></div>` : ""}
      <div class="fl-actions"><button class="fl-btn primary">Start <kbd>Enter</kbd></button></div>`;
    const box = el.querySelector(".fl-terms");
    for (const t of c.terms || []) {
      const d = document.createElement("div"); d.className = "fl-term";
      d.innerHTML = `<b></b><span></span><small></small>`;
      d.querySelector("b").textContent = t.term; renderMd(t.text || "", d.querySelector("span")); d.querySelector("small").textContent = t.tag || "";
      box.appendChild(d);
    }
    if (c.prequestion) renderMd(c.prequestion, el.querySelector(".fl-preq-q"));
    const go = async () => { P.enter = null; safeShow(() => post("/api/flow/study/advance", { card_id: "" })); };
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
  }
  function drawBreak(el, c) {
    el.innerHTML = kindLine("Break") + `<div class="fl-big">${c.offer ? "Take five?" : `Break until ${esc(c.until)}`}</div>
      <div class="fl-body">${esc(c.why || "Stand up, drink some water, look out of a window.")}</div>
      <div class="fl-actions">${c.offer ? `<button class="fl-btn primary" data-go="start">Take 5 minutes <kbd>Enter</kbd></button><button class="fl-btn" data-go="end">Carry on</button>`
        : `<button class="fl-btn primary" data-go="end">I'm back <kbd>Enter</kbd></button>`}</div>`;
    const act = async (a) => { P.enter = null; safeShow(() => post("/api/flow/study/break", { action: a })); };
    el.querySelectorAll("[data-go]").forEach((b) => (b.onclick = () => act(b.dataset.go)));
    P.enter = () => act(c.offer ? "start" : "end");
  }
  async function drawWorksheet(el, c) {   // a worksheet question, full screen: the PDF crop on top, the whiteboard under it, the answer sliding over
    el.classList.add("fl-ws");
    const imgs = (c.qimgs || []).map((u) => `<img class="fl-wsimg" src="${esc(u)}" alt="Question ${esc(c.n)} from the worksheet" title="Click to zoom">`).join("");
    el.innerHTML = `<div class="fl-wsbar">${kindLine(esc(plainTex(c.label || "Worksheet")), `<span class="pill">${esc(c.topic || "")}</span><span class="fl-hint">${"★".repeat(c.stars || 1)} · ${c.core === false ? "optional · " : ""}no calculator</span>`)}
        <div class="fl-actions"><button class="fl-btn primary" data-ws="show">Show answer <kbd>A</kbd></button>
        <span class="fl-marks" hidden><button class="fl-btn" data-m="right">Right <kbd>1</kbd></button><button class="fl-btn" data-m="partial">Partly <kbd>2</kbd></button><button class="fl-btn" data-m="wrong">Wrong <kbd>3</kbd></button></span>
        <button class="fl-btn" data-ws="skip">Skip <kbd>S</kbd></button><button class="fl-btn" data-ws="park">Later</button><button class="fl-btn" data-ws="full" title="Full screen on/off">⛶ <kbd>F</kbd></button>
        ${c.file ? `<a class="fl-hint" href="/file/${encodeURI(c.file)}" target="_blank" rel="noopener">PDF</a>` : ""}</div></div>
      <div class="fl-wsq">${imgs || `<div class="fl-body fl-q"></div>`}<div class="fl-sr">${esc(c.alt || "")}</div>
        ${c.skipped ? `<div class="fl-hint">${c.skipped} question${c.skipped === 1 ? "" : "s"} on lower-weight ideas left out (short on time).</div>` : ""}</div>
      <div class="fl-wsboard"><div class="fl-scratchhost"></div>
        <aside class="fl-sol" hidden><div class="fl-solbody"></div>
          <div class="fl-wsmark" hidden><div class="fl-actions"><button class="fl-btn" data-ws="markboard">Mark my board <kbd>M</kbd></button></div>
            <div class="fl-wsai" hidden></div>
            <div class="fl-kind">Ask about the solution <kbd>Q</kbd></div><div class="fl-wsaskbox"></div></div></aside></div>`;
    if (!imgs && c.text) renderMd(c.text, el.querySelector(".fl-q"));
    el.querySelectorAll(".fl-wsq .fl-wsimg").forEach((im) => {
      im.onclick = () => el.querySelector(".fl-wsq").classList.toggle("zoom");
      im.onerror = () => {   // the crop failed: the question's text from pypdfium2 (spaces kept) instead
        const pre = document.createElement("pre"); pre.className = "fl-wstext"; pre.textContent = c.alt || c.text || "(couldn't show this question: open the PDF)";
        im.replaceWith(pre);
      };
    });
    const sol = el.querySelector(".fl-sol"), solBody = el.querySelector(".fl-solbody"), marks = el.querySelector(".fl-marks"), btn = el.querySelector('[data-ws="show"]'),
      mineBox = el.querySelector(".fl-wsmark"), host = el.querySelector(".fl-scratchhost");
    el.querySelector('[data-ws="full"]').onclick = () => toggleFull();
    const board = await mountBoard(host, c.board_key, { height: 400, fill: true });
    if (board) P.board = board; else P.scratch = await mountScratch(host, c.board_key, { open: true, renderMd });
    P.wsExpand = () => (P.board || P.scratch)?.toggle?.();
    let shown = false, busy = false, solText = "", aiMark = null, marking = false;
    const aiBox = el.querySelector(".fl-wsai"), mbBtn = el.querySelector('[data-ws="markboard"]');
    const VERD = { right: "✓", partly: "½", wrong: "✗", missing: "–" };
    const markBoard = async () => {   // Claude reads the whiteboard and marks it against the official solution; you still press 1/2/3
      if (!shown || marking) return;
      if (!P.board?.png) { aiBox.hidden = false; aiBox.textContent = "This board can't be exported (the whiteboard didn't load)."; return; }
      marking = true; mbBtn.disabled = true; mbBtn.innerHTML = "Marking your board…"; aiBox.hidden = false; aiBox.textContent = "Reading your handwriting…";
      try {
        await P.board.flush?.();
        const png = await P.board.png();
        if (!png) { aiBox.textContent = "The board is empty: write your working on it first."; return; }
        const r = await post("/api/flow/study/worksheet-markboard", { card_id: c.card_id, png });
        if (r.error) { aiBox.textContent = r.error; return; }
        aiMark = r;
        const sug = { right: "right", partial: "partial", wrong: "wrong" }[r.overall] || "";
        const label = { right: "Right (1)", partial: "Partly (2)", wrong: "Wrong (3)" }[r.overall] || "";
        aiBox.innerHTML = `<div class="fl-kind">Claude's marking ${r.abstain ? "· couldn't read it" : `· suggests <b>${label}</b>`}</div>
          <details class="fl-wsread"><summary>What it read from your board</summary><div class="md" data-md="read"></div></details>
          <ul class="fl-wsparts">${(r.parts || []).map((x, i) => `<li class="v-${esc(x.verdict)}"><b>${VERD[x.verdict] || ""} ${esc(x.part)}</b> <span data-md="p${i}"></span></li>`).join("")}</ul>
          ${r.first_error ? `<div><b>First mistake:</b> <span data-md="err"></span></div>` : ""}${r.fix ? `<div><b>Fix:</b> <span data-md="fix"></span></div>` : ""}
          <div class="fl-hint">Misread something? Say so in the chat below. Your mark is still yours: press 1 / 2 / 3.</div>`;
        renderMd(r.read || "", aiBox.querySelector('[data-md="read"]'));
        (r.parts || []).forEach((x, i) => renderMd(x.note || "", aiBox.querySelector(`[data-md="p${i}"]`)));
        if (r.first_error) renderMd(r.first_error, aiBox.querySelector('[data-md="err"]'));
        if (r.fix) renderMd(r.fix, aiBox.querySelector('[data-md="fix"]'));
        marks.querySelectorAll("[data-m]").forEach((b) => b.classList.toggle("suggest", !r.abstain && b.dataset.m === sug));
      } catch (e) { aiBox.textContent = "Couldn't mark it: " + (e.message || e); }
      finally { marking = false; mbBtn.disabled = false; mbBtn.innerHTML = `Mark again <kbd>M</kbd>`; }
    };
    mbBtn.onclick = markBoard;
    const askBox = el.querySelector(".fl-wsaskbox");
    const mountAsk = () => {   // follow-up questions on the official solution (its own remembered thread per question)
      if (askBox.dataset.ready) return;
      askBox.dataset.ready = "1";
      window.chatPanel(askBox, {
        key: "ws:" + (c.board_key || c.card_id), mode: "auto", module: c.module || "", topic: c.note || "", fold: true,
        placeholder: "A step you don't follow, why the method works, where your working went wrong…",
        empty: "Ask anything about this solution.",
        about: async () => `The student is doing a worksheet question in Flow (${c.module || ""}, ${c.label || ""}, topic "${c.topic || ""}") and has `
          + `revealed the official solution. The question (text from the PDF): """${(c.alt || c.text || "").slice(0, 2500)}""". `
          + `The official solution${solText ? `: """${solText.slice(0, 2500)}"""` : " was shown to them as an image of the solutions sheet"}. `
          + (aiMark ? `Claude marked their whiteboard: it read """${(aiMark.read || "").slice(0, 1500)}"""; verdicts: ${(aiMark.parts || []).map((x) => `${x.part}: ${x.verdict} (${x.note})`).join("; ")}; first mistake: ${aiMark.first_error || "none"}. If they say it misread something, re-mark with their correction. ` : "")
          + "Answer their follow-up about it: explain the step or the method, why it works, or where their working went wrong. "
          + "Use the lecture's notation and methods; check course facts with ask_course.py and tag sources as usual. Be brief.\n\n",
      });
    };
    const focusAsk = () => { if (!shown) return; sol.hidden = false; mountAsk(); setTimeout(() => askBox.querySelector("textarea")?.focus(), 50); };
    const reveal = async () => {
      if (shown) { sol.hidden = !sol.hidden; return; }   // A again: hide / show the answer panel (the board stays)
      shown = true; btn.disabled = true;
      const r = await post("/api/flow/study/worksheet-solution", { card_id: c.card_id, typed: "" });
      solText = [r.solution, r.note, r.method].filter(Boolean).join("\n\n");
      sol.hidden = false;
      const simgs = (r.images || []).map((u) => `<img class="fl-wsimg" src="${esc(u)}" alt="Official solution">`).join("");
      if (simgs) solBody.innerHTML = `<div class="fl-kind">Official solution ${esc(r.tag || "")}</div><div class="fl-wsimgs">${simgs}</div>`;
      else renderMd(`**Official solution**${r.tag ? ` ${r.tag}` : ""}\n\n${r.solution || "(the sheet has no solution for this one)"}`, solBody);
      if (r.note) { const n = document.createElement("div"); n.className = "fl-wsnote"; renderMd(`**Note:** ${r.note}`, n); solBody.appendChild(n); }
      if (r.method) { const mth = document.createElement("div"); mth.className = "fl-wsmethod"; renderMd(`**The method, in plain words** [generated]\n\n${r.method}`, mth); solBody.appendChild(mth); }
      marks.hidden = false; mineBox.hidden = false; mountAsk(); btn.disabled = false; btn.innerHTML = `Hide / show answer <kbd>A</kbd>`;
    };
    const mark = async (m) => {
      if (!shown || busy || !m) return;
      busy = true;
      marks.querySelectorAll("button").forEach((b) => (b.disabled = true));
      safeShow(() => post("/api/flow/study/worksheet-mark", { card_id: c.card_id, mark: m, mine: aiMark?.first_error ? `[Claude, from the board] ${aiMark.first_error}`.slice(0, 300) : "" }));
    };
    const go = (path) => { if (busy) return; busy = true; safeShow(() => post(path, { card_id: c.card_id })); };
    btn.onclick = reveal; P.enter = null;
    el.querySelector('[data-ws="skip"]').onclick = () => go("/api/flow/study/worksheet-skip");
    el.querySelector('[data-ws="park"]').onclick = () => go("/api/flow/study/worksheet-park");
    marks.querySelectorAll("[data-m]").forEach((b) => (b.onclick = () => mark(b.dataset.m)));
    P.vkey = (k) => {
      if (k === "a" || (k === " " && !shown)) { reveal(); return true; }
      if (k === "s") { go("/api/flow/study/worksheet-skip"); return true; }
      if (k === "q") { focusAsk(); return true; }
      if (k === "m" && shown) { markBoard(); return true; }
      if (shown && ["1", "2", "3"].includes(k)) { mark(["right", "partial", "wrong"][+k - 1]); return true; }
      return false;
    };
    P.wsPark = () => go("/api/flow/study/worksheet-park");
    P.wsKey = true;
  }

  function drawRecall(el, c) {   // light retrieval: an ungraded gap, tap to reveal; nothing is recorded
    el.innerHTML = kindLine("Quick recall", `<span class="pill">${esc(c.topic || "")}</span><span class="fl-hint">not marked</span>`)
      + `<div class="fl-body fl-cloze"></div>
      <div class="fl-actions"><button class="fl-btn primary">Continue <kbd>Enter</kbd></button></div>`;
    window.renderBlanks(c.text, el.querySelector(".fl-cloze"), (i) => `<button class="fl-reveal" data-i="${i}">tap to reveal</button>`);
    el.querySelectorAll(".fl-reveal").forEach((b) => (b.onclick = () => { renderMd((c.blanks?.[+b.dataset.i] || [""])[0], b); b.querySelectorAll("p").forEach((p) => (p.style.display = "inline")); b.classList.add("on"); }));
    const go = () => { P.enter = null; safeShow(() => post("/api/flow/study/advance", { card_id: "" })); };
    el.querySelector(".fl-btn.primary").onclick = go; P.enter = go;
  }
  function drawEndQuiz(el, c) {
    const rv = (c.review || []).map((r) => `<li class="${r.ok ? "ok" : "bad"}"><div><b>${r.ok ? "✓" : "✗"}</b> <span class="fl-rv-label" data-md="${esc(String(r.label || "").replace(/\*\*/g, ""))}"></span></div>
        ${r.q ? `<div class="fl-rv-q" data-md="${esc(r.q)}"></div>` : ""}${r.answer ? `<div class="fl-rv-a"><b>Answer:</b> <span data-md="${esc(r.answer)}"></span></div>` : ""}${r.explain ? `<div class="fl-rv-e" data-md="${esc(r.explain)}"></div>` : ""}</li>`).join("");
    el.innerHTML = kindLine(c.lecture ? "Lecture quiz done" : c.section ? "Quick quiz done" : "End-of-topic quiz", `<span class="pill">${esc(MOD_SHORT(c.module))}</span>`) + `<div class="fl-big">${esc(c.topic)}</div>
      <div class="fl-body"><b>${esc(plainTex(c.text))}</b>${rv ? `<ol class="fl-rv">${rv}</ol>` : ""}</div>
      <div class="fl-actions"><button class="fl-btn primary">Continue <kbd>Enter</kbd></button></div>`;
    el.querySelectorAll("[data-md]").forEach((x) => renderMd(x.dataset.md, x));
    const go = () => { P.enter = null; studyNext(); };
    el.querySelector(".fl-btn").onclick = go; P.enter = go;
  }
  function drawTopicDone(el, c) {   // a pinned topic is finished: never drift into another one silently
    el.innerHTML = kindLine("Topic done", `<span class="pill">${esc(MOD_SHORT(c.module))}</span>`) + `<div class="fl-big">${esc(c.topic)}: done</div>
      <div class="fl-body">Every idea in it is learned and checked.</div>
      <div class="fl-actions">${c.next_topic ? `<button class="fl-btn primary" data-go="next">Next topic: ${esc(c.next_topic)} <kbd>Enter</kbd></button>` : ""}<button class="fl-btn${c.next_topic ? "" : " primary"}" data-go="plan">Back to plan</button></div>`;
    const nxt = () => { P.enter = null; P.card = null; safeShow(() => post("/api/flow/study/next", { module: c.module, topic: c.next_topic })); };
    const plan = () => { P.enter = null; safeShow(() => post("/api/flow/study/next", { module: shell.pick || "auto", unpin: true })); };
    el.querySelector('[data-go="plan"]').onclick = plan;
    if (c.next_topic) el.querySelector('[data-go="next"]').onclick = nxt;
    P.enter = c.next_topic ? nxt : plan;
    if (c.next_topic) {   // go on by itself: nothing to click or scroll to
      window.toast?.(`${c.topic}: done. On to ${c.next_topic}`, 2500);
      const card = c;
      setTimeout(() => { if (P.card === card || P.enter === nxt) nxt(); }, 900);
    }
  }
  function drawMock(el, c) {
    el.innerHTML = kindLine("Mock exam", `<span class="pill">${esc(MOD_SHORT(c.module))}</span>`) + `<div class="fl-big">Time for a full mock</div>
      <div class="fl-body">The exam is close: one full timed mock now shows where you'll lose marks. It's in the Exam drawer.${c.sheet ? ` Then finish your <a href="#/notes-sheet?module=${encodeURIComponent(c.module)}">notes sheet</a>: its candidates come from your own mistakes.` : ""}</div>
      <div class="fl-actions"><button class="fl-btn primary" data-exam>Open the Exam drawer</button><button class="fl-btn" data-go="later">Not now <kbd>Enter</kbd></button></div>`;
    el.querySelector('[data-go="later"]').onclick = studyNext; P.enter = studyNext;
  }
  // ---------------------------------------------------------------- Read mode: the note span by span, checks in between
  async function readMode(module, topic) {
    root.innerHTML = `<div class="fl-card"><div class="fl-body">Loading the note…</div></div>`;
    const d = await window.api(`/api/flow/read?module=${encodeURIComponent(module)}&topic=${encodeURIComponent(topic)}`);
    if (d.error) { window.toast?.(d.error, 5000); return studyNext(); }
    const first = d.spans.findIndex((x) => !x.seen);
    P.read = { module, topic, d, i: first < 0 ? d.spans.length : first };
    P.readReturn = null; P.card = null;
    show({ kind: "read", engine: "study", module, topic, note: d.note, lecture: d.lecture, dots: d.dots, coverage: [] });
  }
  function drawRead(el, c) {
    const R = P.read;
    const sp = R.d.spans;
    const st = R.d.status || {};
    el.innerHTML = kindLine("Read the note", `<span class="pill">${esc(MOD_SHORT(c.module))}</span>`)
      + `<div class="fl-big"></div><div class="fl-hint fl-rstat">${esc(st.header || "")}${st.fully_learned ? ` · <b>Fully learned</b>` : ""}</div>
      <div class="fl-read"></div><div class="fl-actions"></div>`;
    el.querySelector(".fl-big").textContent = c.topic;
    const box = el.querySelector(".fl-read");
    sp.slice(0, R.i).forEach((x, k) => {
      const d = document.createElement("div");
      d.className = "fl-span k-" + x.kind + (x.nonexam ? " nonexam" : "") + (k === R.i - 1 ? " last" : "");
      if (x.kind === "heading") d.innerHTML = `<h4>${esc(x.md)}</h4>`; else renderMd(x.md, d);
      if (x.nonexam) d.insertAdjacentHTML("afterbegin", `<span class="fl-chip">non-examinable · context</span>`);
      box.appendChild(d);
    });
    const done = R.i >= sp.length;
    const act = el.querySelector(".fl-actions");
    act.innerHTML = done ? `<button class="fl-btn primary">Back to Study <kbd>Enter</kbd></button>` :
      `<button class="fl-btn primary">${R.i ? "Next" : "Start reading"} <kbd>Enter</kbd></button><button class="fl-btn" data-out>Back to Study</button>
       <span class="fl-hint">${R.i}/${sp.length}</span>`;
    const go = done ? () => { P.read = null; location.hash = "#/flow"; } : nextSpan;
    act.querySelector("button").onclick = go; P.enter = go;
    act.querySelector("[data-out]")?.addEventListener("click", () => { P.read = null; location.hash = "#/flow"; });
    act.insertAdjacentHTML("beforeend", `<button class="fl-btn" data-watch title="The topic as a lesson: narration, spotlight on this note and a board">Watch it</button>`);
    act.querySelector("[data-watch]").onclick = () => window.flowLesson?.open({ module: c.module, topic: c.topic });
    box.lastElementChild?.scrollIntoView({ block: "nearest" });
  }
  async function nextSpan() {
    const R = P.read;
    if (!R) return;
    R.pending = R.pending || [];
    do {   // a heading comes with what follows it
      const x = R.d.spans[R.i++];
      x.seen = true;
      post("/api/flow/read/seen", { module: R.module, topic: R.topic, sid: x.sid }).catch(() => {});
      R.pending.push(...(x.checks || (x.check_after ? [x.check_after] : [])));
    } while (R.i < R.d.spans.length && R.d.spans[R.i - 1].kind === "heading");
    return nextReadCheck();
  }
  async function nextReadCheck() {   // each idea whose last span was just read gets its check, one after another
    const R = P.read;
    while (R && R.pending.length) {
      const iid = R.pending.shift();
      const c = await post("/api/flow/read/check", { module: R.module, topic: R.topic, idea: iid }).catch(() => null);
      if (c && c.kind === "check") { P.readReturn = () => { P.readReturn = null; nextReadCheck(); }; return show(c); }
    }
    if (R) show({ kind: "read", engine: "study", module: R.module, topic: R.topic });
  }
  function drawStudyDone(el, c) {
    el.innerHTML = kindLine("Study") + `<div class="fl-big">Nothing more right now</div><div class="fl-body">${esc(c.why || "")}</div>
      <div class="fl-actions"><button class="fl-btn primary">Check again <kbd>Enter</kbd></button></div>`;
    el.querySelector("button").onclick = studyNext; P.enter = studyNext;
  }

  function drawReviewDone(el, c) {
    const s = c.summary || {};
    el.innerHTML = kindLine("Review") + `<div class="fl-big">${s.total ? "Review done" : "Nothing due"}</div>
      <div class="fl-body">${s.total ? `${s.right}/${s.done} right. Everything due today has been seen; the schedule brings each back when it's about to fade.`
        : "No flashcards, ideas or mistakes are due right now. Learn something new, or come back tomorrow."}</div>
      <div class="fl-actions"><button class="fl-btn primary">Back to Learn <kbd>Enter</kbd></button></div>`;
    const go = () => shell.setMode("learn");
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
  }

  function drawBossFailed(el, c) {
    el.innerHTML = kindLine("Boss round") + `<div class="fl-big">${c.score}%: not yet</div>
      <div class="fl-body">${c.missed} idea${c.missed === 1 ? "" : "s"} go back for another pass, then a new boss round (80% clears the topic).</div>
      <div class="fl-actions"><button class="fl-btn primary">Carry on <kbd>Enter</kbd></button></div>`;
    const go = async () => show(await post("/api/flow/next", { module: shell.module }));
    el.querySelector("button").onclick = go; P.enter = go; el.querySelector("button").focus();
  }

  return {
    show,
    jumpTo(module, topic, iid) {   // a dot: that section now; the half-done one is parked (with its draft)
      if (P.read && P.card?.kind === "read") return readJump(iid);
      const ta = root.querySelector(".fl-card textarea, .fl-card input[type=text]");
      const cur = P.card?.iid || P.card?.idea;
      if (ta && ta.value && cur && cur !== iid) (P.drafts ||= {})[cur] = ta.value;
      restore(true); P.gen = (P.gen || 0) + 1; clearTimeout(P.poll); P.card = null;
      return safeShow(() => post("/api/flow/study/next", { module, topic, idea: iid }));
    },
    unpin() { restore(true); P.gen = (P.gen || 0) + 1; clearTimeout(P.poll); P.card = null; return safeShow(() => post("/api/flow/study/next", { module: shell.pick || "auto", unpin: true })); },
    takeBreak() { restore(true); return safeShow(() => post("/api/flow/study/break", { action: "start" })); },
    stop() { P.stopped = true; P.enter = null; },
    studyTopic(module, topic, idea = "") { restore(true); P.gen = (P.gen || 0) + 1; clearTimeout(P.poll); P.card = null; P.history = []; P.read = null; P.readReturn = null; return safeShow(() => post("/api/flow/study/next", { module, topic, idea })); },
    readTopic: (module, topic) => readMode(module, topic),
    async start(topic) {
      P.stopped = false;
      restore(true); root.innerHTML = `<div class="fl-card"><div class="fl-body">Loading…</div></div>`;
      P.card = null; P.history = [];
      if (review()) { await post("/api/flow/review/start", { module: "*" }); return show(await post("/api/flow/review/next", { module: "*" })); }
      if (studyOn()) return studyNext(true);
      if (cramOn()) return show(await post("/api/flow/cram/next", { module: shell.module }));   // carries on a running cram, else setup
      show(await post("/api/flow/next", { module: shell.module, topic }));
    },
    key(e) {
      if (e.key === "Enter" && e.repeat) { e.preventDefault(); return true; }
      if (P.back > 0) {   // looking back: only ←/→/Enter/Esc/J/K do anything (no U, I or answers)
        if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); P.back = 0; restore(); return true; }
        if (e.key === "ArrowLeft") { e.preventDefault(); fwdBack(-1); return true; }
        if (e.key === "ArrowRight") { e.preventDefault(); fwdBack(1); return true; }
        return !["j", "k"].includes(e.key.toLowerCase());
      }
      if (e.key === "Enter" && !e.shiftKey && P.enter && !(e.target instanceof HTMLTextAreaElement)) { e.preventDefault(); P.enter(); return true; }
      if (P.card?.kind === "offer-testout" && e.key.toLowerCase() === "t") { testout(true); return true; }
      const scope = scopeOf(P, e);
      const lk = e.key.toLowerCase();
      if (scope === "stepthrough") {
        if (e.key === "ArrowRight" || e.key === " ") { e.preventDefault(); P.step.next(); return true; }
        if (e.key === "ArrowLeft") { e.preventDefault(); P.step.prev(); return true; }
      }
      if (e.key === "ArrowLeft" && P.history.length && (e.altKey || (scope !== "typing" && !(P.phase === "answer" && P.widget)))) {
        e.preventDefault(); fwdBack(-1); return true;   // ← from explain, feedback and read cards; Alt+← from inside an input
      }
      if (lk === "f" && scope !== "typing" && !e.shiftKey && !e.target.closest?.(".fl-xboard")) { e.preventDefault(); toggleFull(); return true; }   // F: full screen on/off
      if (P.card?.kind === "worksheet" && scope !== "typing" && e.shiftKey && lk === "b" && P.wsExpand) { e.preventDefault(); P.wsExpand(); return true; }
      if (P.card?.kind === "worksheet" && scope !== "typing" && !e.target.closest?.(".fl-xboard") && P.vkey && P.vkey(lk)) { if (lk === " ") e.preventDefault(); return true; }   // keys typed on the board belong to the board
      if (lk === "b" && scope !== "typing" && !e.ctrlKey && !e.metaKey && P.scratch && P.card?.kind !== "worksheet") { P.scratch.toggle(); return true; }
      if (P.card?.kind === "explain" && scope !== "typing") {
        if (lk === "k" && P.skip) { P.skip(); return true; }
        if (e.key === " ") { e.preventDefault(); P.enter?.(); return true; }
        if (P.vkey && P.vkey(e.key === "[" || e.key === "]" ? e.key : e.shiftKey && lk === "s" ? "shift-s" : lk)) return true;
      }
      if (lk === "i" && scope !== "typing" && root.querySelector(".fl-unmarked") && P.vkey && P.vkey("i")) return true;   // couldn't mark: I = Right
      if (P.phase === "answer" && P.widget && P.widget.key(e)) return true;
      if (scope === "check-feedback" && P.fix && (lk === "u" || (lk === "i" && root.querySelector('[data-fix="right"]')))) { P.fix(lk === "u" ? "undo" : "right"); return true; }
      if ((e.key === "," || e.key === ".") && scope !== "typing" && !e.ctrlKey && !e.metaKey && P.dots?.length) {
        const k = Math.max(0, P.dots.findIndex((d) => d.current || (P.card?.iid && d.ids?.includes(P.card.iid))));
        const n = Math.min(P.dots.length - 1, Math.max(0, k + (e.key === "." ? 1 : -1)));
        if (n !== k) jumpDot(n);
        return true;
      }
      if (e.key === " " && scope !== "typing" && toggleExpected()) { e.preventDefault(); return true; }
      if (lk === "o" && scope !== "typing" && (P.card?.iid || P.card?.idea)) { shell.openSource?.({ module: P.card.module, idea: P.card.iid || P.card.idea }); return true; }
      return false;
    },
    park() {   // Esc: leave full screen first; on a windowed worksheet, park it
      const el = root.querySelector(".fl-card");
      if (el?.classList.contains("fl-full")) { toggleFull(); return true; }
      if (P.card?.kind === "worksheet" && P.wsPark) { P.wsPark(); return true; }
      return false;
    },
    askOpened() { if (P.card?.kind === "check" && P.phase === "answer") P.asked.add(P.card.card_id); },
    context() {
      const c = P.card || {};
      return { topic: c.topic, note: c.note, kind: c.kind, module: c.module, iid: c.iid || c.idea, text: c.kind === "check" ? (c.prompt || c.public?.stem || "") : (c.lines || []).join(" ") };
    },
    // J/K: look back at earlier cards (read-only); K returns to the live card
    backward() { if (P.back < P.history.length) { P.back++; peek(); } },
    forward() { if (P.back > 0) { P.back--; P.back ? peek() : restore(); } },
  };
  function peek() {
    if (!P.live) P.live = root.firstElementChild;
    const d = document.createElement("div");
    d.innerHTML = P.history[P.history.length - P.back];
    const c = d.firstElementChild;
    if (!c) return;
    c.style.opacity = ".75";
    c.querySelectorAll("button, textarea").forEach((x) => (x.disabled = true));
    const note = document.createElement("div"); note.className = "fl-tag"; note.textContent = `Earlier card (${P.back} back) · → forward · Enter back to your card`;
    c.prepend(note);
    root.replaceChildren(c);
  }
  function toggleExpected(btn = root.querySelector("[data-expmore]")) {
    const box = btn?.closest(".fl-fb, .fl-mark, .fl-card")?.querySelector(".fl-exp");
    if (!box) return false;
    const open = box.classList.toggle("open");
    btn.firstChild.textContent = open ? "Show less " : "Show full answer ";
    return true;
  }
  function jumpDot(n) {
    P.dots = P.dots.map((d, k) => ({ ...d, current: k === n }));
    if (P.read && P.card?.kind === "read") return readJump(P.dots[n].id);
    restore(true); P.gen = (P.gen || 0) + 1; clearTimeout(P.poll); P.card = null;
    return safeShow(() => post("/api/flow/study/next", { module: P.dotModule, topic: P.dotTopic, idea: P.dots[n].id }));
  }
  function readJump(iid) {   // Read mode: show up to that span group and scroll to it (nothing is marked read or taught)
    const R = P.read, sp = R.d.spans;
    const k = sp.findIndex((x) => (x.ideas || []).includes(iid));
    if (k < 0) return;
    if (k + 1 > R.i) R.i = k + 1;
    const el = root.querySelector(".fl-card");
    drawRead(el, P.card);
    P.dots = (P.dots || []).map((d) => ({ ...d, current: d.ids?.includes(iid) }));
    shell.onCard({ ...P.card, dots: P.dots, coverage: [] });
    el.querySelectorAll(".fl-read .fl-span")[k]?.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  function restore(drop = false) {
    P.back = 0;
    if (P.live) { root.replaceChildren(P.live); P.live = null; }
    const q = P.queued; P.queued = null;
    if (q && !drop) show(q);   // a reply that came in while looking back
  }
}
