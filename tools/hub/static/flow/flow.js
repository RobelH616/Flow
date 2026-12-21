// Flow: the one-page learning flow. Slim top bar (mode, module, progress, Find, Settings), one centred card, an Ask
// drawer under it, and a Settings drawer. Old pages stay reachable at #/legacy/<page> (Settings → Old pages).
// Keys: 1-4 answer · Enter submit/continue · / Ask · Esc close · J/K back/forward · T switch mode · Ctrl+K Find · ? help.
import { createPlayer } from "./player.js";
import { confetti, sound } from "./juice.js";
import { helpHTML } from "./keys.js";
import { createTopics } from "./topics.js";
import { createSource } from "./source.js";
import { createFind } from "./find.js";
import { createMaterials, createExam } from "./drawers.js";
import { createPractice } from "./practice.js";
import { createTracks } from "./tracks.js";
import { openLesson } from "./lesson.js";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const get = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const set = (k, v) => localStorage.setItem(k, JSON.stringify(v));

const MODES = [["today", "Today"], ["study", "Study"], ["review", "Review"], ["practice", "Practice"], ["tracks", "Tracks"]];
const MODE_PAGES = {};
const OLD_PAGES = [["home", "Today"], ["topics", "Topics"], ["topic", null], ["drill", "Drill"], ["cards", "Flashcards"],
  ["session", "Daily session"], ["mistakes", "Mistakes"], ["papers", "Papers"], ["cram", "Cram plan"], ["progress", "Progress"],
  ["skills", "Skills"], ["tutor", "Tutor"], ["teachback", "Teach-back"], ["notes-sheet", "Notes sheet"], ["slides", "Slides"],
  ["board", "Whiteboard"], ["code", "Code"], ["schedule", "Schedule"], ["roadmap", "Roadmap"], ["library", "Library"],
  ["careers", "Careers"]].filter(([, n]) => n);

let current = null;

export async function mountFlow(view) {
  current?.destroy();
  document.body.classList.add("flow-on");
  if (get("flow-theme", "dark") === "light") document.body.classList.add("flow-light");
  const S = { module: "", modules: [], overview: null, el: view, mode: "study", pick: get("flow-study-pick", "auto") };
  const { modules, default: dflt } = await window.api("/api/flow/modules");
  S.modules = modules;
  S.module = modules.some((m) => m.name === get("flow-module", "")) ? get("flow-module", "") : dflt;
  view.innerHTML = `<div class="fl">
    <header class="fl-top">
      <span class="fl-brand">Flow</span>
      <div class="fl-modes" role="tablist" aria-label="Mode">${MODES.map(([k, n]) => `<button role="tab" data-mode="${k}" class="${k === "study" ? "on" : ""}" aria-selected="${k === "study"}">${n}</button>`).join("")}</div>
      <select class="fl-mod" aria-label="Module"><option value="auto">Auto: the plan picks</option>${modules.map((m) => `<option value="${esc(m.name)}">${esc(m.name)}${m.exam ? ` · exam ${m.exam.slice(5)}` : ""}</option>`).join("")}</select>
      <div class="fl-stats" aria-live="polite">
        <span class="fl-stat" title="Ideas learned in this topic">topic <b class="s-cov">–</b></span>
        <span class="fl-stat" title="Exam-ready: expected score if the exam were today">ready <b class="s-ready">–</b></span>
        <span class="fl-stat fl-combo" title="Right answers in a row">combo <b class="s-combo">0</b></span>
        <span class="fl-stat" title="Recent accuracy (aim: 75–85%)">acc <b class="s-acc">–</b></span>
      </div>
      <button class="fl-iconbtn" data-act="find" title="Find anything (Ctrl+K)">Find <kbd>Ctrl K</kbd></button>
      <button class="fl-iconbtn" data-act="topics" title="Every topic (G)">Topics <kbd>G</kbd></button>
      <button class="fl-iconbtn" data-act="settings" title="Settings">Settings</button>
    </header>
    <div class="fl-bar" aria-hidden="true"><i class="s-bar" style="width:0"></i></div>
    <section class="fl-stage">
      <div class="fl-where"><span class="w-topic"></span><span class="fl-scope pill" hidden></span><button class="fl-btn fl-breakbtn" data-act="break" title="Take a 5-minute break (P pauses)">Take a break</button></div>
      <div class="fl-cardroot" style="width:min(720px,100%);display:flex;justify-content:center"></div>
      <div class="fl-practiceroot" style="width:min(720px,100%);display:none;justify-content:center"></div>
      <div class="fl-todayroot" style="width:min(720px,100%);display:none"></div>
      <div class="fl-tracksroot" style="width:min(720px,100%);display:none"></div>
      <details class="fl-ask"><summary>Ask about this card <kbd>/</kbd></summary><div class="fl-askbox"></div></details>
    </section>
  </div>`;
  let alive = true;   // async replies that arrive after leaving Flow must not touch the next page
  const $ = (s) => (alive && view.querySelector(s)) || document.createElement("div");
  $(".fl-mod").value = S.pick === "auto" ? "auto" : S.module;

  const shell = {
    get module() { return S.module; },
    get mode() { return S.mode; },
    get pick() { return S.pick; },
    showModule(m) { if (m) S.module = m; },
    setMode: (m) => setMode(m),
    useModule(m) {   // Cram-Learn moves between modules as the plan does
      if (!m || m === S.module) return;
      S.module = m; set("flow-module", m);
      const sel = $(".fl-mod"); if ([...sel.options].some((o) => o.value === m)) sel.value = m;
      refreshStats();
    },
    onCard(card) {
      if (S.mode === "study") drawStudy(card);
      else if (card.coverage) drawCoverage(card);
      else if (S.mode === "review") drawReview(card);
      else if (S.mode === "cram") drawCram(card);
      if (card.topic && card.topic !== S.askTopic) resetAsk(card);
    },
    onMark(fb) {
      if (typeof fb.combo === "number") {
        $(".s-combo").textContent = fb.combo;
        if (fb.combo >= 3 && get("flow-motion", true)) {   // a streak: the counter pulses
          const c = $(".fl-combo"); c.classList.remove("pulse"); void c.offsetWidth; c.classList.add("pulse");
        }
      }
      if (fb.correct === true) (fb.idea_cleared ? sound.idea : sound.right)();
      else if (fb.correct === false) sound.wrong();
      if (typeof fb.accuracy === "number" || fb.accuracy === null) {   // Study sends them with the mark: no extra request
        $(".s-acc").textContent = fb.accuracy == null ? "–" : fb.accuracy + "%";
      } else refreshStats();
    },
    celebrate() {
      sound.topic();
      confetti();
      if (!get("flow-motion", true) || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const bar = $(".s-bar"); bar.style.background = "var(--f-good)"; setTimeout(() => (bar.style.background = ""), 1200);
    },
  };
  const player = createPlayer($(".fl-cardroot"), shell);
  const practice = createPractice($(".fl-practiceroot"), {
    onMark: (fb) => shell.onMark(fb),
    toToday: () => setMode("today"),
    onPractice(c) {
      const p = c.practice;
      $(".w-topic").textContent = p ? `Practice · ${p.module}` : "Practice";
      $(".s-cov").textContent = p ? `${p.i}/${p.n}` : "–";
      $(".s-bar").style.width = p && p.n ? `${(100 * p.i) / p.n}%` : "0";
      if (c.topic && c.topic !== S.askTopic) resetAsk(c);
    },
  });
  const active = () => (S.mode === "practice" ? practice : player);
  const tracks = createTracks($(".fl-tracksroot"), {
    practice: (o) => { setMode("practice"); practice.startWith(o); },
  });

  function drawCoverage(card) {
    const cov = card.coverage || [];
    const done = cov.filter((c) => c.state === "done").length;
    $(".w-topic").innerHTML = `<a href="#/flow?module=${encodeURIComponent(card.module || S.module)}&topic=${encodeURIComponent(card.topic || "")}&view=read" title="Read the note">${esc(card.topic || "")}</a>${card.lecture ? ` · <span>${esc(card.lecture)}</span>` : ""}`;
    const SL = { todo: "not taught", taught: "taught", checked: "checked", gap: "gap / skipped" };
    // no topic-dot row in the plan strip (switch topics in the Topics drawer, G, or [ / ])
    $(".s-cov").textContent = cov.length ? `${done}/${cov.length}` : "–";
    $(".s-bar").style.width = cov.length ? `${(100 * done) / cov.length}%` : "0";
  }
  function drawReview(card) {
    const s = card.summary || {};
    const k = s.kinds || {};
    const parts = [["card", "flashcards"], ["idea", "ideas"], ["mistake", "mistakes"], ["retest", "re-checks"]].filter(([x]) => k[x]).map(([x, n]) => `${k[x]} ${n}`);
    $(".w-topic").innerHTML = `Review · all modules${parts.length ? ` · ${esc(parts.join(", "))}` : ""}`;
   
    $(".s-cov").textContent = s.total ? `${s.total - s.left}/${s.total}` : "–";
    $(".s-bar").style.width = s.total ? `${(100 * (s.total - s.left)) / s.total}%` : "0";
  }
  function drawCram(card) {
    const c = card.cram;
   
    if (!c) { $(".w-topic").textContent = `Cram · ${S.module}`; return; }
    $(".w-topic").innerHTML = `Cram · ${esc(S.module)} · ${c.minutes_left} min left${c.why?.topic ? ` · <span title="Chosen for the marks it can gain: ${Math.round(100 * (c.why.weight || 0))}% of the exam, ${Math.round(100 * (c.why.at_exam || 0))}% expected on the day">why this topic?</span>` : ""}`;
    $(".s-cov").textContent = `${c.right}/${c.done}`;
    $(".s-bar").style.width = `${(100 * (c.step - 1)) / Math.max(1, c.steps)}%`;
  }
  function drawStudy(card) {
    if (card.coverage) drawCoverage(card);
    else { $(".w-topic").textContent = card.kind === "break" ? "Break" : "Study"; }
    if (card.module) $(".w-topic").insertAdjacentHTML("beforeend", ` · <span>${esc(card.module)}</span>`);
    const chip = $(".fl-scope");   // what you picked; × goes back to Auto
    if (chip) {
      chip.hidden = !card.scope;
      chip.innerHTML = card.scope ? `${esc(card.scope)} <button class="fl-btn" data-unscope title="Back to the plan (Auto)" aria-label="Back to the plan">×</button>` : "";
      chip.querySelector("[data-unscope]")?.addEventListener("click", () => {
        S.pick = "auto"; set("flow-study-pick", "auto"); $(".fl-mod").value = "auto"; player.unpin();
      });
    }
    if (card.ready != null) $(".s-ready").textContent = card.ready + "%";
  }
  async function refreshStats() {
    if (S.mode === "study") {
      const o = await window.api("/api/flow/study/overview").catch(() => null);
      if (!o || !alive) return;
      $(".s-combo").textContent = o.combo;
      $(".s-acc").textContent = o.accuracy == null ? "–" : o.accuracy + "%";
      return;
    }
    const o = await window.api(`/api/flow/overview?module=${encodeURIComponent(S.module)}`).catch(() => null);
    if (!o || !alive) return;
    S.overview = o;
    $(".s-combo").textContent = o.combo;
    $(".s-acc").textContent = o.accuracy == null ? "–" : o.accuracy + "%";
  }

  // Ask drawer: the topic's tutor (same thread and saving as the topic page's panel), told which card is showing
  function resetAsk(card) {
    S.askTopic = card.topic;
    const box = $(".fl-askbox");
    box.dataset.ready = "";
    box.innerHTML = "";
    $(".fl-ask").open = false;
  }
  $(".fl-ask").addEventListener("toggle", () => {
    const d = $(".fl-ask");
    if (!d.open) return;
    active().askOpened();
    const box = $(".fl-askbox");
    if (box.dataset.ready) return box.querySelector("textarea")?.focus();
    box.dataset.ready = "1";
    const ctx = active().context();
    window.chatPanel(box, {
      key: "topic:" + (ctx.note || ctx.topic), mode: "auto", module: S.module, topic: ctx.note || "", fold: true,
      placeholder: "Ask about this card…",
      about: async () => {
        const c = active().context();
        if (S.mode === "practice") return `The student is in Flow Practice on "${c.topic}" (${c.module}), on a question card: "${(c.text || "").slice(0, 400)}". `
          + "Give a HINT only (one or two lines, no answer, no option letter): practice answers count only when unassisted, and this one is now logged as helped. Check course facts with ask_course.py and tag sources as usual.\n\n";
        return `The student is in Flow (the hub's learning flow) on the topic "${c.topic}" (${c.note}, ${S.module}), looking at a ${c.kind} card: "${(c.text || "").slice(0, 400)}". `
          + "Answer briefly. If it is a check question they haven't answered yet, give a HINT first (one or two lines, no answer); give the full answer only if they ask again. "
          + "Check course facts with ask_course.py and tag sources as usual.\n\n";
      },
    }).then(() => box.querySelector("textarea")?.focus());
  });

  // Settings drawer
  const shade = document.createElement("div");
  const drawer = document.createElement("aside");
  drawer.className = "fl-drawer"; drawer.setAttribute("aria-label", "Settings");
  drawer.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><b>Settings</b><button class="fl-iconbtn" data-x>Close <kbd>Esc</kbd></button></div>
    <h3>Look and feel</h3>
    <label><input type="checkbox" data-s="light"> Light theme</label>
    <label><input type="checkbox" data-s="motion"> Motion and celebrations (confetti, pulses)</label>
    <label class="fl-accent">Accent <input type="color" data-s="accent" aria-label="Accent colour"> <button class="fl-btn" data-s="accentreset" type="button">Default</button></label>
    <label><input type="checkbox" data-s="sound"> Sound</label>
    <h3>Read aloud (<kbd>T</kbd>)</h3>
    <label>Speed <input type="range" min="0.8" max="1.6" step="0.1" data-s="ttsrate"> <span class="fl-ttsv"></span></label>
    <label><input type="checkbox" data-s="ttsnext"> Move on by itself when it finishes reading</label>
    <h3>Lessons (<kbd>V</kbd>)</h3>
    <label><input type="checkbox" data-s="lessonteach"> Teach new ideas with lesson scenes (when a topic has an AI lesson)</label>
    <h3>Marking</h3>
    <label><input type="checkbox" data-s="nowait"> Don't wait for written marks (move on; the mark shows in the tray)</label>
    <div class="fl-stopnew"><b>Stop new learning</b> (date and time, or Off; empty = the night before the exam)</div>
    <p class="fl-tag">Press <kbd>?</kbd> for every key.</p>
    <h3>AI usage</h3><div class="fl-aiuse fl-hint">Loading…</div>
    <label><input type="checkbox" data-s="bgpause"> Pause background generation now</label>
    <h3>This topic</h3><ul class="fl-cov"></ul>
    <h3>Materials and exams</h3>
    <div class="fl-actions"><button class="fl-btn" data-open="materials">Course material and jobs</button><button class="fl-btn" data-open="exam">Exam: personal mocks</button></div>
    <ul><li><a href="#/legacy/usage">Claude usage</a></li><li><a href="#/legacy/health">Vault health</a></li><li><a href="#/legacy/schedule">Schedule</a></li></ul>
    <h3>Old pages</h3><ul>${OLD_PAGES.map(([k, n]) => `<li><a href="#/legacy/${k}">${n}</a></li>`).join("")}</ul>`;
  const openSettings = (on) => {
    drawer.classList.toggle("open", on);
    if (on) {
      shade.className = "fl-shade"; document.body.appendChild(shade);
      drawer.querySelector('[data-s="light"]').checked = document.body.classList.contains("flow-light");
      drawer.querySelector('[data-s="motion"]').checked = get("flow-motion", true);
      drawer.querySelector('[data-s="accent"]').value = get("flow-accent", "") || getComputedStyle(document.body).getPropertyValue("--f-accent").trim().slice(0, 7) || "#7c9cff";
      drawer.querySelector('[data-s="sound"]').checked = get("flow-sound", false);
      drawer.querySelector('[data-s="ttsrate"]').value = localStorage.getItem("flow-tts-rate") || "1";
      drawer.querySelector(".fl-ttsv").textContent = (localStorage.getItem("flow-tts-rate") || "1") + "×";
      drawer.querySelector('[data-s="ttsnext"]').checked = localStorage.getItem("flow-tts-next") === "1";
      drawer.querySelector('[data-s="lessonteach"]').checked = localStorage.getItem("flow-lesson-teach") === "1";
      drawer.querySelector('[data-s="nowait"]').checked = localStorage.getItem("flow-nowait") === "1";
      const paintUse = (u) => {
        drawer.querySelector('[data-s="bgpause"]').checked = !!u.paused;
        drawer.querySelector(".fl-aiuse").innerHTML = `Today <b>$${u.today_usd}</b> of $${u.cap} (studying $${u.today_fg}, background $${u.today_bg})<br>
          This 5-hour window <b>$${u.window_usd}</b> (background $${u.window_bg} of $${u.limits.bg_window_usd})<br>
          Last rate-limit status: <b>${esc(u.rate)}</b><br>Background: <b>${u.paused ? "paused by you" : u.bg_running ? "running" : "paused"}</b>${u.bg_running && !u.paused ? "" : ` (${esc(u.bg_why)})`}`;
      };
      window.api("/api/flow/ai/usage").then(paintUse).catch(() => {});
      drawer.querySelector('[data-s="bgpause"]').onchange = (e) => window.api("/api/flow/ai/pause", { paused: e.target.checked }).then(paintUse).catch(() => {});
      window.api("/api/flow/study/plan").then((p) => {
        const box = drawer.querySelector(".fl-stopnew");
        box.querySelectorAll("label").forEach((x) => x.remove());
        Object.entries(p.modules || {}).forEach(([m, x]) => {
          const l = document.createElement("label");
          l.innerHTML = `${esc(m)} <input data-stopnew="${esc(m)}" value="${esc(x.stop_new || "off")}" size="16">`;
          l.querySelector("input").onchange = async (e) => {
            const r = await fetch("/api/flow/study/stop-new", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ module: m, value: e.target.value }) }).then((r) => r.json());
            window.toast(r.error || `Saved: ${m} stops new learning ${e.target.value || "the night before"}`, 3000);
          };
          box.appendChild(l);
        });
      }).catch(() => {});
      const cov = (S.overview?.coverage) || [];
      drawer.querySelector(".fl-cov").innerHTML = cov.map((c) => `<li><span>${c.state === "done" ? "✓" : c.state === "doing" ? "◐" : "○"}</span><span>${window.marked.parseInline(esc(c.label))}</span></li>`).join("") || "<li>–</li>";
      drawer.querySelector("[data-x]").focus();
    } else shade.remove();
  };
  document.body.appendChild(drawer);
  shade.onclick = () => openSettings(false);
  drawer.querySelector("[data-x]").onclick = () => openSettings(false);
  drawer.querySelector('[data-s="light"]').onchange = (e) => { document.body.classList.toggle("flow-light", e.target.checked); set("flow-theme", e.target.checked ? "light" : "dark"); };
  drawer.querySelector('[data-s="ttsrate"]').oninput = (e) => { localStorage.setItem("flow-tts-rate", e.target.value); drawer.querySelector(".fl-ttsv").textContent = e.target.value + "×"; };
  drawer.querySelector('[data-s="nowait"]').onchange = (e) => localStorage.setItem("flow-nowait", e.target.checked ? "1" : "0");
  drawer.querySelector('[data-s="ttsnext"]').onchange = (e) => localStorage.setItem("flow-tts-next", e.target.checked ? "1" : "0");
  drawer.querySelector('[data-s="lessonteach"]').onchange = (e) => localStorage.setItem("flow-lesson-teach", e.target.checked ? "1" : "0");
  drawer.querySelector('[data-s="motion"]').onchange = (e) => set("flow-motion", e.target.checked);
  drawer.querySelector('[data-s="accent"]').oninput = (e) => { set("flow-accent", e.target.value); window.applyAccent?.(e.target.value); };
  drawer.querySelector('[data-s="accentreset"]').onclick = () => { localStorage.removeItem("flow-accent"); window.applyAccent?.(null);
    drawer.querySelector('[data-s="accent"]').value = getComputedStyle(document.body).getPropertyValue("--f-accent").trim().slice(0, 7) || "#7c9cff"; };
  drawer.querySelector('[data-s="sound"]').onchange = (e) => { set("flow-sound", e.target.checked); if (e.target.checked) sound.right(); };
  drawer.querySelectorAll("a").forEach((a) => a.addEventListener("click", () => openSettings(false)));

  // top bar
  view.querySelectorAll("[data-mode]").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
  function setMode(m) {
    if (MODE_PAGES[m]) { location.hash = MODE_PAGES[m]; return; }
    if (m === S.mode) return;
    S.mode = m;
    view.querySelectorAll("[data-mode]").forEach((b) => { b.classList.toggle("on", b.dataset.mode === m); b.setAttribute("aria-selected", String(b.dataset.mode === m)); });
    $(".fl-mod").disabled = m === "review";
    $(".fl-mod").value = m === "study" && S.pick === "auto" ? "auto" : S.module;
    $(".w-topic").textContent = "";
    $(".s-bar").style.width = "0"; $(".s-cov").textContent = "–";
    const prac = m === "practice", tod = m === "today", trk = m === "tracks";
    $(".fl-cardroot").style.display = prac || tod || trk ? "none" : "flex";
    $(".fl-practiceroot").style.display = prac ? "flex" : "none";
    $(".fl-todayroot").style.display = tod ? "block" : "none";
    $(".fl-tracksroot").style.display = trk ? "block" : "none";
    $(".fl-mod").disabled = m === "review" || prac || tod || trk;
    $('[data-act="break"]').hidden = prac || tod || trk;
    $(".fl-ask").hidden = tod || trk;
    if (!trk) tracks.stop();
    if (trk) { player.stop(); practice.stop(); $(".w-topic").textContent = "Beyond uni"; tracks.start(S.trackFocus || ""); S.trackFocus = ""; return; }
    if (tod) { player.stop(); practice.stop(); drawToday(); return; }
    if (prac) { player.stop(); practice.start(); return; }
    practice.stop();
    player.start();
  }
  $(".fl-mod").onchange = (e) => {
    const v = e.target.value;
    S.pick = v; set("flow-study-pick", v);
    if (v !== "auto") { S.module = v; set("flow-module", v); }
    refreshStats(); S.mode === "study" ? player.unpin() : player.start();
  };
  view.querySelector('[data-act="find"]').onclick = () => window.flowFind?.();
  view.querySelector('[data-act="break"]').onclick = () => { if (S.mode === "study") player.takeBreak(); };
  view.querySelector('[data-act="settings"]').onclick = () => openSettings(true);
  const topics = createTopics({ onStudy: (m, t) => { if (S.mode !== "study") setMode("study"); player.studyTopic(m, t); } });
  view.querySelector('[data-act="topics"]').onclick = () => topics.toggle();
  const source = createSource({ onRead: (m, t) => { location.hash = `#/flow?module=${encodeURIComponent(m)}&topic=${encodeURIComponent(t)}&view=read`; } });
  const materials = createMaterials(), exam = createExam();
  shell.openSource = (q) => source.open(q);
  shell.openExam = () => exam.open();
  drawer.querySelector('[data-open="materials"]').onclick = () => { openSettings(false); materials.open(); };
  drawer.querySelector('[data-open="exam"]').onclick = () => { openSettings(false); exam.open(); };
  const find = createFind({ actions: {
    "every topic (Topics drawer)": () => topics.open(), "this list": () => document.body.appendChild(help),
    "the note and slides for this idea (Source)": () => { const c = player.context(); if (c.iid) source.open({ module: c.module, idea: c.iid }); },
  } });
  window.flowFind = (pre) => find.open(pre);
  const drawers = () => [source, materials, exam];
  // links to lecturers' PDFs inside Flow open the Source drawer (Ctrl-click: the raw PDF)
  const onPdf = (e) => {
    const a = e.target.closest?.('a[href^="/file/Modules/"]');
    if (!a || e.ctrlKey || e.metaKey || !view.contains(a) && !a.closest(".fl-drawer")) return;
    const m = a.getAttribute("href").match(/^\/file\/(Modules\/([^/]+)\/[^#]+\.pdf)(?:#page=(\d+))?/i);
    if (!m) return;
    e.preventDefault();
    source.open({ module: decodeURIComponent(m[2]), file: decodeURIComponent(m[1]), page: m[3] || 1 });
  };
  document.addEventListener("click", onPdf, true);

  // keyboard (? shows this list)
  const help = document.createElement("div");
  help.className = "fl-help"; help.setAttribute("role", "dialog"); help.setAttribute("aria-label", "Keyboard");
  help.innerHTML = helpHTML();
  help.onclick = () => help.remove();

  const onKey = (e) => {
    if (e.ctrlKey || e.metaKey) return;
    if (e.altKey && !e.key.startsWith("Arrow")) return;   // Alt+↑/↓ moves a line in put-in-order cards
    const typing = e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement;
    if (e.key === "Escape") {
      if (help.isConnected) return help.remove();
      if (topics.isOpen()) return topics.close();
      const dr = drawers().find((d) => d.isOpen());
      if (dr) return dr.close();
      if (drawer.classList.contains("open")) return openSettings(false);
      if ($(".fl-ask").open) { $(".fl-ask").open = false; return; }
      if (S.mode === "practice" && practice.key(e)) return;
      if (player.park?.()) return;   // a worksheet question: Esc parks the worksheet (the Topics drawer reopens it)
      return;
    }
    if (drawer.classList.contains("open") || topics.isOpen() || find.isOpen() || drawers().some((d) => d.isOpen())) return;
    if (!typing && e.key === "/") { e.preventDefault(); $(".fl-ask").open = true; return; }
    if (typing && !e.target.closest(".fl-cardroot, .fl-practiceroot")) return;   // typing in Ask: keys are text, not answers
    if (S.mode === "today") { if (e.key === "Enter" && !typing && S.todayEnter) { e.preventDefault(); S.todayEnter(); } return; }
    if (S.mode === "practice") { if (e.key === "Escape" ? false : practice.key(e)) return; if (typing) return; }
    else if (player.key(e)) return;
    if (typing) return;
    const k = e.key.toLowerCase();
    if (e.key === "?") { help.isConnected ? help.remove() : document.body.appendChild(help); return; }
    if (k === "g") { e.preventDefault(); topics.open(); return; }
    void k;
  };
  document.addEventListener("keydown", onKey);

  current = {
    destroy() {
      alive = false;
      player.stop();
      practice.destroy();
      tracks.stop();
      document.removeEventListener("keydown", onKey);
      drawer.remove(); shade.remove(); help.remove(); topics.el.remove();
      drawers().forEach((d) => d.el.remove()); find.close(); window.flowFind = null;
      document.removeEventListener("click", onPdf, true);
      document.querySelector(".fl-tray")?.remove();
      document.body.classList.remove("flow-on", "flow-light");
    },
  };
  refreshStats();
  // deep links: #/flow?module=&topic=&idea=&view=study|read|source|review|practice[&file=&page=][&loop=&lecture=]
  // Today: the day's blocks in order, each with its minutes and one Start (flow/today.py)
  const KIND_ICON = { prime: "◔", closeout: "◉", relearn: "↻", review: "≡", practice: "✎", quiz: "⏱", ladder: "⌘", mock: "▣", track: "➚" };
  async function drawToday() {
    const root = $(".fl-todayroot");
    root.innerHTML = `<div class="fl-card"><div class="fl-hint">Working out today…</div></div>`;
    const d = await window.api("/api/flow/today").catch((e) => ({ error: e.message }));
    if (!alive || S.mode !== "today") return;
    $(".w-topic").textContent = d.blocks?.length ? `Today · ${d.blocks.length} block${d.blocks.length === 1 ? "" : "s"} · about ${d.minutes} min` : "Today";
    if (d.error) { root.innerHTML = `<div class="fl-card"><div class="fl-body">Couldn't work out today: ${esc(d.error)}</div></div>`; return; }
    if (!d.blocks.length) {
      root.innerHTML = `<div class="fl-card"><div class="fl-big">Nothing due today</div>
        <div class="fl-body">Everything scheduled is done. Practice is there if you want more; otherwise rest.</div>
        <div class="fl-actions"><button class="fl-btn primary" data-go="practice">Practice</button></div></div>`;
      root.querySelector('[data-go="practice"]').onclick = () => setMode("practice");
      return;
    }
    const first = d.blocks.findIndex((b) => b.start);
    root.innerHTML = `<ol class="fl-today">${d.blocks.map((b, i) => `<li class="fl-tblock" data-i="${i}">
        <span class="fl-tico" aria-hidden="true">${KIND_ICON[b.kind] || "•"}</span>
        <div class="fl-tmain"><div class="fl-ttitle">${esc(b.title)}${b.module ? ` <span class="pill">${esc(b.module)}</span>` : ""}</div>
          <div class="fl-hint">${esc(b.why || "")}</div>
          ${b.progress ? `<div class="fl-tprog"><i style="width:${Math.min(100, (100 * b.progress[0]) / Math.max(1, b.progress[1]))}%"></i></div>` : ""}</div>
        <span class="fl-tmin">${b.minutes} min</span>
        ${b.start ? `<button class="fl-btn${i === first ? " primary" : ""}" data-start="${i}">${b.start.api ? "Make it" : "Start"}${i === first ? " <kbd>Enter</kbd>" : ""}</button>` : `<span class="fl-hint">working…</span>`}</li>`).join("")}</ol>`;
    const go = (b) => {
      const s = b.start || {};
      if (s.mode) return setMode(s.mode);
      if (s.api) {   // e.g. make the next mock: runs in the background, Today shows its progress
        window.api(s.api, { module: s.module }).then((r) => {
          if (r.error) return window.toast?.(r.error, 5000);
          if (r.paper) { location.hash = `#/paper?path=${encodeURIComponent(r.paper)}`; return; }
          window.toast?.("Making it now: it appears here when it's ready (a few minutes if new questions are needed).", 5000);
          drawToday();
        }).catch((e) => window.toast?.(e.message, 5000));
        return;
      }
      if (s.href) { location.hash = s.href; return; }
      setMode("practice");
      if (s.loop) practice.startLoop(s.loop, s.module, s.lecture || "");
      else if (s.practice) practice.startWith(s.practice);
    };
    root.querySelectorAll("[data-start]").forEach((btn) => (btn.onclick = () => go(d.blocks[+btn.dataset.start])));
    S.todayEnter = first >= 0 ? () => go(d.blocks[first]) : null;
    clearTimeout(S.todayPoll);   // a mock being made: look again in 20 s
    if (d.blocks.some((b) => !b.start)) S.todayPoll = setTimeout(() => { if (alive && S.mode === "today") drawToday(); }, 20000);
  }
  async function applyLink(q) {
    const m = q.get("module"), t = q.get("topic"), v = q.get("view") || (m && t ? "study" : "today");
    if (v === "today") { setMode("today"); return; }
    if (v === "tracks") { S.trackFocus = q.get("track") || ""; if (S.mode === "tracks") tracks.start(S.trackFocus); else setMode("tracks"); return; }
    if (v === "review") { setMode("review"); return; }
    if (v === "practice") {   // #/flow?view=practice[&loop=closeout|relearn|prime|quiz&module=&lecture=]
      setMode("practice");
      if (q.get("loop") && m) practice.startLoop(q.get("loop"), m, q.get("lecture") || "");
      else if (q.get("lcheck") && m && t) practice.startCheck(m, t, q.get("idea") || "");   // a lesson's check (lesson.js)
      return;
    }
    if (v === "lesson" && m && t) {   // #/flow?view=lesson&module=&topic=[&idea=]: Today underneath, the lesson on top
      setMode("today");
      openLesson({ module: m, topic: t, idea: q.get("idea") || "" });
      return;
    }
    if (v === "source") {
      if (q.get("file")) source.open({ module: m, file: q.get("file"), page: q.get("page") || 1 });
      else if (q.get("idea")) source.open({ module: m, idea: q.get("idea") });
      return player.start();
    }
    if (!m || !t) return player.start();
    if (S.mode !== "study") setMode("study");
    if (v === "read") return player.readTopic(m, t);
    return player.studyTopic(m, t, q.get("idea") || "");
  }
  await applyLink(new URLSearchParams((location.hash.split("?")[1]) || ""));
}

export function unmountFlow() { current?.destroy(); current = null; }

window.Flow = { mount: mountFlow, unmount: unmountFlow };
window.flowResolve?.();
