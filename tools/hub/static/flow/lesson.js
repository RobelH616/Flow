// The lesson player ("Watch it"): a topic played as timed scenes over the note's blocks, a slide page, or a
// structured board, with a spotlight and a laser pointer, narration as captions (karaoke-style sentence highlight)
// and an optional browser voice (speechSynthesis: free, on this PC). Checks are Flow's own: a `check` action hands
// over to a 3-question Practice block (or, inside Learn, back to the card's own check).
// Ideas, overlay geometry and timings adapted from OpenMAIC (MIT, https://github.com/THU-MAIC/OpenMAIC @
// 36aa75ebbcfdaebda6627f2efe643299741493ea; THIRD_PARTY/OpenMAIC-LICENSE): SpotlightOverlay.tsx / choreography
// spotlight.v1 (dim 0.5, cutout eases in from +-8 to a tight frame over 600 ms, white border 500 ms after 50 ms,
// cubic-bezier(0.16, 1, 0.3, 1)), LaserPointerOverlay.tsx (the dot flies in to the element's centre).
// Everything rendered from a lesson is escaped text, KaTeX (trust off) or our own tags; note blocks go through
// renderMd and then sanitize() (an allow-list), so a lesson can never run anything.
import { createEngine } from "./lesson_engine.js";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
const EASE = "cubic-bezier(0.16, 1, 0.3, 1)";   // their spotlight expo-out
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const chromeEase = () => getComputedStyle(document.body).getPropertyValue("--f-chrome-ease").trim() || EASE;   // WAAPI can't read var()
const motion = (el, frames, opts) => { try { return el.animate(frames, opts); } catch (e) { return null; } };   // motion never stops playback
const synth = window.speechSynthesis;
const LS = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
const setLS = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } };

// ---------------------------------------------------------------- safe rendering
const ALLOWED = new Set(["P", "DIV", "SPAN", "B", "STRONG", "I", "EM", "CODE", "PRE", "UL", "OL", "LI", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD",
  "H1", "H2", "H3", "H4", "H5", "H6", "BLOCKQUOTE", "A", "BR", "HR", "IMG", "SUP", "SUB", "DEL", "MARK", "KBD", "SMALL", "DETAILS", "SUMMARY",
  "MATH", "SEMANTICS", "MROW", "MI", "MO", "MN", "MSUP", "MSUB", "MFRAC", "MSQRT", "MTEXT", "MSPACE", "ANNOTATION", "MOVER", "MUNDER", "MTABLE", "MTR", "MTD", "MSTYLE", "MSUBSUP", "MUNDEROVER", "MPADDED", "MROOT",
  "SVG", "PATH", "LINE", "G", "RECT", "USE", "DEFS"]);
const ATTRS = new Set(["class", "href", "src", "alt", "title", "colspan", "rowspan", "style", "aria-hidden", "viewbox", "width", "height", "d",
  "x1", "y1", "x2", "y2", "fill", "stroke", "stroke-width", "preserveaspectratio", "xmlns", "encoding", "mathvariant", "stretchy", "fence", "separator", "lspace", "rspace", "data-el"]);
export function sanitize(root) {
  for (const el of [...root.querySelectorAll("*")]) {
    if (!ALLOWED.has(el.tagName.toUpperCase())) { el.replaceWith(document.createTextNode(el.textContent || "")); continue; }
    for (const a of [...el.attributes]) {
      const n = a.name.toLowerCase(), v = a.value.trim().toLowerCase();
      if (!ATTRS.has(n) || ((n === "href" || n === "src") && !/^(https?:|#|\/|data:image\/)/.test(v)) || (n === "style" && /url\(|expression|@import/.test(v))) el.removeAttribute(a.name);
    }
    if (el.tagName === "A") { el.target = "_blank"; el.rel = "noopener"; }
  }
  return root;
}
const tex = (src, display = false) => {
  try { return window.katex.renderToString(src, { displayMode: display, throwOnError: false, strict: "ignore", trust: false, maxExpand: 200 }); }
  catch (e) { return `<code>${esc(src)}</code>`; }
};
// plain lesson text -> HTML: $maths$ through KaTeX, **bold**, *em*, `code`; everything else escaped
export function inline(text) {
  return String(text ?? "").split(/(\$\$[^$]+\$\$|\$[^$\n]+\$)/g).map((part) => {
    if (/^\$\$[^$]+\$\$$/.test(part)) return tex(part.slice(2, -2), true);
    if (/^\$[^$\n]+\$$/.test(part)) return tex(part.slice(1, -1));
    return esc(part).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
  }).join("");
}
const spoken = (t) => String(t || "").replace(/\$\$?([^$]+)\$\$?/g, (_, m) => m.replace(/\\[a-zA-Z]+/g, " ").replace(/[{}^_\\]/g, " ")).replace(/[*`]/g, "");
const sentencesOf = (t) => window.Intl?.Segmenter
  ? [...new Intl.Segmenter("en", { granularity: "sentence" }).segment(t)].map((s) => s.segment.trim()).filter(Boolean)
  : t.split(/(?<=[.!?])\s+/).filter(Boolean);

// ---------------------------------------------------------------- board items
function boardItem(a, seq) {
  const d = document.createElement("div");
  d.className = "fl-lbi fl-lbi-" + a.type.slice(3);
  d.dataset.seq = seq;
  if (a.id) d.dataset.el = "w:" + a.id;
  if (a.type === "wb_text") d.innerHTML = inline(a.text);
  else if (a.type === "wb_latex") d.innerHTML = tex(a.latex, true);
  else if (a.type === "wb_table") d.innerHTML = `<table>${a.rows.map((r, i) => `<tr>${r.map((c) => `<${i ? "td" : "th"}>${inline(c)}</${i ? "td" : "th"}>`).join("")}</tr>`).join("")}</table>`;
  else if (a.type === "wb_code") {
    const hl = new Set(a.highlight || []);
    d.innerHTML = `<pre><code>${a.code.split("\n").map((l, i) => `<span class="ln${hl.has(i + 1) ? " hl" : ""}"><i>${i + 1}</i>${esc(l) || " "}</span>`).join("")}</code></pre>${a.lang ? `<span class="fl-lblang">${esc(a.lang)}</span>` : ""}`;
  } else if (a.type === "wb_chart") d.innerHTML = chartSvg(a);
  return d;
}
function chartSvg(a) {
  const W = 100, H = 56, n = a.values.length, mx = Math.max(...a.values, 0), mn = Math.min(...a.values, 0), span = (mx - mn) || 1;
  const y = (v) => 6 + (H - 16) * (1 - (v - mn) / span), bw = (W - 8) / n;
  const marks = a.kind === "line"
    ? `<path d="${a.values.map((v, i) => `${i ? "L" : "M"}${(4 + bw * (i + .5)).toFixed(2)} ${y(v).toFixed(2)}`).join(" ")}" fill="none" stroke="var(--f-accent)" stroke-width=".8"/>`
    : a.values.map((v, i) => `<rect x="${(4 + bw * i + bw * .15).toFixed(2)}" y="${Math.min(y(v), y(0)).toFixed(2)}" width="${(bw * .7).toFixed(2)}" height="${Math.abs(y(v) - y(0)).toFixed(2) || .3}" fill="var(--f-accent)" rx=".6"/>`).join("");
  const labels = a.labels.map((l, i) => `<text x="${(4 + bw * (i + .5)).toFixed(2)}" y="${H - 2}" text-anchor="middle">${esc(l)}</text>`).join("");
  return `${a.title ? `<div class="fl-lbtitle">${inline(a.title)}</div>` : ""}<svg viewBox="0 0 ${W} ${H}" class="fl-lchart">${marks}${labels}</svg>`;
}
function diagramOf(items) {   // wb_shape / wb_line items in one 100 x 60 drawing
  let svg = items.querySelector("svg.fl-ldiag");
  if (!svg) {
    const d = document.createElement("div"); d.className = "fl-lbi fl-lbi-diag";
    d.innerHTML = `<svg class="fl-ldiag" viewBox="0 0 100 60"><defs><marker id="fl-larrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="currentColor"/></marker></defs></svg>`;
    items.appendChild(d); svg = d.querySelector("svg");
  }
  return svg;
}
function drawShape(items, a, seq) {
  const svg = diagramOf(items), NS = "http://www.w3.org/2000/svg";
  if (svg.querySelector(`[data-seq="${seq}"]`)) return null;
  const g = document.createElementNS(NS, "g"); g.dataset.seq = seq;
  if (a.id) g.dataset.el = "w:" + a.id;
  if (a.type === "wb_shape") {
    const s = document.createElementNS(NS, a.shape === "circle" ? "ellipse" : "rect");
    if (a.shape === "circle") { s.setAttribute("cx", a.x + a.w / 2); s.setAttribute("cy", a.y + a.h / 2); s.setAttribute("rx", a.w / 2); s.setAttribute("ry", a.h / 2); }
    else { s.setAttribute("x", a.x); s.setAttribute("y", a.y); s.setAttribute("width", a.w); s.setAttribute("height", a.h); s.setAttribute("rx", 1.2); }
    g.appendChild(s);
    if (a.label) { const t = document.createElementNS(NS, "text"); t.setAttribute("x", a.x + a.w / 2); t.setAttribute("y", a.y + a.h / 2 + 1.2); t.setAttribute("text-anchor", "middle"); t.textContent = a.label; g.appendChild(t); }
  } else {
    const l = document.createElementNS(NS, "line");
    for (const k of ["x1", "y1", "x2", "y2"]) l.setAttribute(k, a[k]);
    if (a.arrow) l.setAttribute("marker-end", "url(#fl-larrow)");
    g.appendChild(l);
  }
  svg.appendChild(g);
  return g;
}

// ---------------------------------------------------------------- the player
let current = null;
export function openLesson(opts) { current?.close(); current = mount(opts); return current; }

function mount({ module, topic, idea = "", scene: startScene = null, only = false, onClose = null, onCheck = null }) {
  const root = document.createElement("div");
  root.className = "fl-lesson"; root.setAttribute("role", "dialog"); root.setAttribute("aria-label", `Lesson: ${topic}`);
  root.innerHTML = `<header class="fl-lhead"><b class="fl-ltopic">${esc(topic)}</b><span class="fl-lscene"></span><span class="fl-lmade"></span>
      <button class="fl-btn" data-l="close" title="Close the lesson">Close <kbd>Esc</kbd></button></header>
    <div class="fl-lstage"><div class="fl-ltarget"><div class="fl-lnote"></div><div class="fl-lslide" hidden><img alt=""></div></div>
      <div class="fl-lboard"><div class="fl-lbhead"><span>Board</span><button class="fl-btn" data-l="send" title="Copy the board into an Excalidraw whiteboard you can draw on">Send to my whiteboard</button></div><div class="fl-lbitems"></div></div>
      <div class="fl-lfx" aria-hidden="true"></div></div>
    <div class="fl-lcap" aria-live="polite"></div><div class="fl-lsrc"></div>
    <div class="fl-lcheck" hidden></div>
    <div class="fl-lctl"><button class="fl-btn" data-l="prev" title="Previous scene">◀ <kbd>←</kbd></button>
      <button class="fl-btn primary" data-l="play"><span class="fl-lplay">Play</span> <kbd>Space</kbd></button>
      <button class="fl-btn" data-l="next" title="Next scene"><kbd>→</kbd> ▶</button>
      <span class="fl-lpos fl-hint"></span>
      <label class="fl-hint">Speed <select data-l="speed">${[1, 1.25, 1.5, 1.75, 2].map((s) => `<option value="${s}">${s}×</option>`).join("")}</select></label>
      <label class="fl-hint">Voice <select data-l="voice"><option value="off">Off</option></select></label><span class="fl-hint fl-lvnote" aria-live="polite"></span>
      <button class="fl-btn" data-l="slide" style="display:none">Slide</button></div>
    <nav class="fl-lrail" aria-label="Scenes"></nav>
    <div class="fl-lwb" hidden><div class="fl-lwbbar"><b>Your whiteboard</b><span class="fl-hint">the board's items are added below what's already there</span><button class="fl-btn" data-l="wbclose">Done</button></div><div class="fl-lwbhost"></div></div>`;
  document.body.appendChild(root);
  const $ = (s) => root.querySelector(s);
  // voice: a custom voice made on this PC (default "custom", .hub/voice), the browser's voice, or off (captions only)
  const L = { lesson: null, engine: null, vmode: LS("flow-lesson-vmode", null), speed: LS("flow-lesson-speed", 1), cap: [], capI: -1, raf: 0,
    speakRun: 0, sentence: 0, slideOn: false, closed: false, checksOff: false, audio: null, audioId: "", vpoll: 0, readyIds: new Set(), vscene: -1 };
  const custom = () => L.vmode && L.vmode !== "off" && L.vmode !== "browser";
  $('[data-l="speed"]').value = String(L.speed);

  const fx = $(".fl-lfx"), stage = $(".fl-lstage"), noteEl = $(".fl-lnote"), slideEl = $(".fl-lslide"), items = $(".fl-lbitems");
  let spot = null, spotTarget = null, laser = null, laserTarget = null;

  // ------------------------------------------------ overlays (spotlight + laser), in % of the stage
  function rectOf(target) {
    const st = stage.getBoundingClientRect();
    let r;
    if (typeof target === "string" && target.startsWith("r:")) {
      const [x, y, w, h] = target.slice(2).split(",").map(Number), im = slideEl.querySelector("img").getBoundingClientRect();
      r = { left: im.left + x * im.width, top: im.top + y * im.height, width: w * im.width, height: h * im.height };
    } else if (target && target.xy) {
      const t = $(".fl-ltarget").getBoundingClientRect(); r = { left: t.left + target.xy[0] * t.width, top: t.top + target.xy[1] * t.height, width: 0, height: 0 };
    } else {
      const el = root.querySelector(`[data-el="${CSS.escape(target)}"]`);
      if (!el) return null;
      r = el.getBoundingClientRect();
    }
    if (!st.width || !st.height) return null;
    return { x: 100 * (r.left - st.left) / st.width, y: 100 * (r.top - st.top) / st.height, w: 100 * r.width / st.width, h: 100 * r.height / st.height };
  }
  function scrollTo(target) {
    if (typeof target !== "string" || target.startsWith("r:")) return;
    const el = root.querySelector(`[data-el="${CSS.escape(target)}"]`);
    el?.scrollIntoView({ block: "center", behavior: reduced() ? "auto" : "smooth" });
  }
  function showSpot(target, dim = 0.5, animate = true) {
    const r = rectOf(target);
    if (!r) return hideSpot();
    spotTarget = { target, dim };
    if (!spot) {
      fx.insertAdjacentHTML("beforeend", `<svg class="fl-lspot" viewBox="0 0 100 100" preserveAspectRatio="none"><defs><mask id="fl-lmask"><rect x="0" y="0" width="100" height="100" fill="white"/><rect class="cut" fill="black"/></mask></defs><rect class="dim" x="0" y="0" width="100" height="100" mask="url(#fl-lmask)"/><rect class="edge" fill="none" stroke="rgba(255,255,255,.7)" stroke-width="1.2" vector-effect="non-scaling-stroke"/></svg>`);
      spot = fx.lastElementChild;
    }
    spot.querySelector(".dim").setAttribute("fill", `rgba(0,0,0,${dim})`);
    const cut = spot.querySelector(".cut"), edge = spot.querySelector(".edge");
    const tight = { x: r.x - 0.4, y: r.y - 0.6, width: r.w + 0.8, height: r.h + 1.2 };
    const set = (el, o, rx) => { for (const [k, v] of Object.entries(o)) el.setAttribute(k, v); el.setAttribute("rx", rx); };
    set(cut, tight, 1); set(edge, tight, 1);
    if (!animate || reduced()) return;
    const from = (pad) => ({ x: `${r.x - pad}px`, y: `${r.y - pad}px`, width: `${r.w + 2 * pad}px`, height: `${r.h + 2 * pad}px` });
    const px = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, `${v}px`]));
    try {   // SVG geometry is animatable as CSS in Chromium (user units -> px in a 0-100 viewBox)
      cut.animate([{ ...from(8), rx: "4px" }, { ...px(tight), rx: "1px" }], { duration: 600, easing: EASE });
      edge.animate([{ ...from(4), opacity: 0 }, { ...px(tight), opacity: 1 }], { duration: 500, delay: 50, easing: EASE, fill: "backwards" });
      spot.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 300, easing: EASE });
    } catch (e) { /* no WAAPI on SVG: no motion */ }
  }
  function hideSpot() { spot?.remove(); spot = null; spotTarget = null; }
  function showLaser(target, animate = true) {
    const r = rectOf(target);
    if (!r) return;
    laserTarget = target;
    const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
    if (!laser) { fx.insertAdjacentHTML("beforeend", `<i class="fl-llaser"></i>`); laser = fx.lastElementChild; }
    const prev = laser.style.left ? [parseFloat(laser.style.left), parseFloat(laser.style.top)] : [104, cy];   // flies in from the right
    laser.style.left = cx + "%"; laser.style.top = cy + "%";
    if (animate && !reduced()) motion(laser, [{ left: prev[0] + "%", top: prev[1] + "%" }, { left: cx + "%", top: cy + "%" }], { duration: 600, easing: EASE });
  }
  function hideLaser() { laser?.remove(); laser = null; laserTarget = null; }
  const refit = () => { if (spotTarget) showSpot(spotTarget.target, spotTarget.dim, false); if (laserTarget) showLaser(laserTarget, false); };
  noteEl.addEventListener("scroll", () => requestAnimationFrame(refit), { passive: true });
  items.addEventListener("scroll", () => requestAnimationFrame(refit), { passive: true });
  window.addEventListener("resize", refit);

  // ------------------------------------------------ captions + voice
  function caption(text, source, made, tag = "") {
    L.cap = sentencesOf(text); L.capI = -1;
    $(".fl-lcap").innerHTML = L.cap.map((s, i) => `<span data-s="${i}">${inline(s)}</span>`).join(" ");
    const s = source;
    $(".fl-lsrc").innerHTML = !s ? (tag === "generated" ? `<span class="fl-tagline" title="Not quoted from your lecture files: an example or explanation the lesson made up">[generated]</span>` : "")
      : made === "note" || s.file === L.lesson.note
      ? `<span class="fl-tagline">[from your note]</span>`
      : `<span class="fl-tagline">[course${s.verified ? " ✓" : ""}: ${esc(s.file)}${s.page ? ` p.${s.page}` : ""}]</span>`;
    highlight(0);
  }
  function highlight(i) {
    if (i === L.capI) return;
    L.capI = i;
    $(".fl-lcap").querySelectorAll("[data-s]").forEach((el) => el.classList.toggle("on", +el.dataset.s === i));
  }
  function tick() {   // caption follows the reading clock when there's no voice
    L.raf = requestAnimationFrame(tick);
    const e = L.engine;
    if (!e || L.vmode === "browser" || e.mode !== "playing" || !L.cap.length) return;
    let p;
    if (custom()) { if (!L.audio || !L.audio.duration || L.audioId !== L.capFor) return; p = L.audio.currentTime / L.audio.duration; }
    else p = e.progress();
    const words = L.cap.map((s) => s.split(/\s+/).length), total = words.reduce((a, b) => a + b, 0), at = p * total;
    let acc = 0, i = 0;
    for (; i < words.length - 1; i++) { acc += words[i]; if (at < acc) break; }
    highlight(i);
  }
  function speak(from = 0) {
    const run = ++L.speakRun;
    synth.cancel();
    const say = (i) => {
      if (run !== L.speakRun || L.closed) return;
      if (i >= L.cap.length) { L.sentence = 0; return L.engine.release(); }
      L.sentence = i; highlight(i);
      const u = new SpeechSynthesisUtterance(spoken(L.cap[i]));
      const v = synth.getVoices().find((x) => /en-GB/i.test(x.lang)) || synth.getVoices().find((x) => /^en/i.test(x.lang));
      if (v) u.voice = v;
      u.rate = Math.min(2, L.speed);
      u.onend = () => say(i + 1); u.onerror = () => say(i + 1);
      synth.speak(u);
    };
    say(from);
  }
  const hush = () => { L.speakRun++; synth?.cancel(); L.audio?.pause(); clearTimeout(L.vpoll); };
  const vnote = (t) => { $(".fl-lvnote").textContent = t; };

  // a custom-voice clip: played if ready, else wait for it (the background worker makes the nearest lines first)
  function ensureVoice(scene) {
    if (!custom() || scene === L.vscene) return;
    L.vscene = scene;
    window.api("/api/flow/voice/ensure", { module, topic, voice: L.vmode, scene }).catch(() => {});
  }
  function playClip(a, again) {
    const run = ++L.speakRun;
    clearTimeout(L.vpoll);
    const bind = (au) => {
      au.onended = () => { if (run === L.speakRun) { L.audio = null; L.audioId = ""; L.engine.release(); } };
      au.onerror = () => { if (run === L.speakRun) { vnote("couldn't play this line"); L.audio = null; L.engine.release(); } };
      au.playbackRate = L.speed; au.preservesPitch = true;
      au.play().catch(() => vnote("press Play to hear the voice"));
    };
    if (again && L.audio && L.audioId === a.vid && !L.audio.ended) return bind(L.audio);   // resume where it paused
    L.audio?.pause(); L.audio = null; L.audioId = "";
    const start = () => {
      if (run !== L.speakRun || L.closed) return;
      vnote("");
      L.audio = new Audio(`/api/flow/voice/${encodeURIComponent(L.vmode)}/${a.vid}.ogg`); L.audioId = a.vid;
      bind(L.audio);
    };
    if (a.vready || L.readyIds.has(a.vid)) return start();
    vnote("recording this line in the voice…");
    ensureVoice(L.engine.scene);
    const poll = async () => {
      if (run !== L.speakRun || L.closed) return;
      const r = await window.api(`/api/flow/voice/ready?voice=${encodeURIComponent(L.vmode)}&ids=${a.vid}`).catch(() => ({ ready: [] }));
      if (run !== L.speakRun || L.closed) return;
      if ((r.ready || []).includes(a.vid)) { L.readyIds.add(a.vid); return start(); }
      if (r.failed && r.failed[a.vid]) { vnote("this line couldn't be voiced: captions only"); return L.engine.release(); }
      L.vpoll = setTimeout(poll, 2000);
    };
    poll();
  }

  // ------------------------------------------------ scenes
  function drawScene(n, preview = false) {
    const sc = L.lesson.scenes[n];
    hideSpot(); hideLaser(); hush(); items.innerHTML = ""; $(".fl-lcheck").hidden = true;
    $(".fl-lscene").innerHTML = inline(sc.title || `Scene ${n + 1}`);
    $(".fl-lpos").textContent = `${n + 1} / ${L.lesson.scenes.length}`;
    $(".fl-lmade").innerHTML = sc.generated ? `<span class="pill">[generated]</span>` : "";
    $(".fl-lrail").querySelectorAll("button").forEach((b) => { b.classList.toggle("on", +b.dataset.n === n); if (+b.dataset.n === n) b.scrollIntoView({ block: "nearest", inline: "nearest" }); });
    const showSlide = sc.target === "pdf_page" || (L.slideOn && sc.page?.path);
    const slideBtn = $('[data-l="slide"]');
    slideBtn.style.display = sc.page?.path && sc.target !== "pdf_page" ? "" : "none";   // .fl-btn overrides [hidden]
    slideBtn.textContent = L.slideOn ? "Note" : `Slide p.${sc.page?.page || ""}`;
    slideEl.hidden = !showSlide; noteEl.hidden = showSlide || sc.target === "board" || !L.lesson.blocks?.length;
    if (showSlide && sc.page?.path) {
      const im = slideEl.querySelector("img"), src = `/api/flow/slide.png?path=${encodeURIComponent(sc.page.path)}&page=${sc.page.page}&w=1100`;
      if (im.getAttribute("src") !== src) { im.src = src; im.alt = `${sc.page.file} page ${sc.page.page}`; im.onload = refit; }
    }
    root.classList.toggle("board-only", sc.target === "board" && !showSlide);
    $(".fl-lcap").innerHTML = ""; $(".fl-lsrc").innerHTML = ""; L.cap = [];
    if (preview) sc.actions.forEach((a, i) => { if (a.type.startsWith("wb_")) act(a, { scene: n, index: i }, false); });
    const firstSpot = sc.actions.find((a) => a.type === "spotlight");
    if (firstSpot && !preview) scrollTo(firstSpot.element);
  }
  function act(a, at, animate = true) {
    const seq = `${at.scene}.${at.index}`;
    if (a.type === "speech") {
      caption(a.text, a.source, L.lesson.made_by, a.tag); L.capFor = a.vid || "";
      if (custom() && a.vid) { playClip(a, at.again); return "hold"; }
      if (L.vmode === "browser" && synth) { speak(at.again ? L.sentence : 0); return "hold"; }
      return;
    }
    if (a.type === "spotlight") { scrollTo(a.element); setTimeout(() => showSpot(a.element, a.dim, animate), reduced() ? 0 : 250); return; }
    if (a.type === "laser") { const t = a.element || { xy: [a.x, a.y] }; scrollTo(t); setTimeout(() => showLaser(t, animate), reduced() ? 0 : 250); return; }
    if (a.type.startsWith("wb_") && spotTarget && animate) hideSpot();   // focus moves to what's being drawn
    if (a.type === "wb_shape" || a.type === "wb_line") { const g = drawShape(items, a, seq); if (g && animate && !reduced()) motion(g, [{ opacity: 0 }, { opacity: 1 }], { duration: 400, easing: EASE }); return; }
    if (a.type.startsWith("wb_")) {
      if (items.querySelector(`[data-seq="${seq}"]`)) return;
      const d = boardItem(a, seq); items.appendChild(d);
      if (a.source) d.insertAdjacentHTML("beforeend", `<span class="fl-tagline">${a.source.file === L.lesson.note ? "[from your note]" : `[course${a.source.verified ? " ✓" : ""}: ${esc(a.source.file)}${a.source.page ? ` p.${a.source.page}` : ""}]`}</span>`);
      else if (a.tag === "generated") d.insertAdjacentHTML("beforeend", `<span class="fl-tagline">[generated]</span>`);
      if (animate && !reduced()) motion(d, [{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 420, easing: chromeEase() });
      d.scrollIntoView({ block: "nearest" });
      requestAnimationFrame(refit);   // the board moved: keep the laser / spotlight on their items
    }
  }
  function onCheckAction(a, n) {
    if (onCheck) return onCheck(a, n);   // inside Learn: back to the card, whose own check follows
    if (L.checksOff) return L.engine.resume();
    const box = $(".fl-lcheck");
    box.hidden = false;
    box.innerHTML = `<b>Check yourself on this</b> <span class="fl-hint">3 questions in Practice, then back here</span>
      <button class="fl-btn primary" data-c="go">Check now <kbd>Enter</kbd></button><button class="fl-btn" data-c="on">Keep watching <kbd>Space</kbd></button>
      <button class="fl-btn" data-c="off">No checks this lesson</button>`;
    box.querySelector('[data-c="go"]').onclick = () => checkNow(a, n);
    box.querySelector('[data-c="on"]').onclick = () => { box.hidden = true; L.engine.resume(); };
    box.querySelector('[data-c="off"]').onclick = () => { L.checksOff = true; box.hidden = true; L.engine.resume(); };
    box.querySelector('[data-c="go"]').focus();
  }
  function checkNow(a, n) {
    const next = Math.min(n + 1, L.lesson.scenes.length - 1);
    try { sessionStorage.setItem("flow-lesson-resume", JSON.stringify({ module, topic, scene: n + 1 < L.lesson.scenes.length ? next : null })); } catch (e) { /* ignore */ }
    close();
    const q = new URLSearchParams({ view: "practice", lcheck: "1", module, topic, idea: a.idea || L.lesson.scenes[n].idea || "" });
    location.hash = `#/flow?${q}`;
  }

  // ------------------------------------------------ controls
  const playLabel = (m, why) => { $(".fl-lplay").textContent = m === "playing" ? "Pause" : why === "ended" ? "Replay" : "Play"; root.dataset.mode = m; };
  function close() {
    if (L.closed) return;
    L.closed = true; hush(); L.audio = null; cancelAnimationFrame(L.raf); clearTimeout(L.poll); L.engine?.stop();
    window.removeEventListener("keydown", keys, true); window.removeEventListener("resize", refit);
    root.remove(); if (current === api) current = null;
    onClose?.();
  }
  function keys(e) {
    if (!root.isConnected) return;
    const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement || e.target instanceof HTMLSelectElement;
    if (!$(".fl-lwb").hidden) { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeWb(); } return; }
    const chk = !$(".fl-lcheck").hidden;
    let used = true;
    if (e.key === "Escape") close();
    else if (typing) used = false;
    else if (chk && e.key === "Enter") $('.fl-lcheck [data-c="go"]').click();
    else if (e.key === " " || e.code === "Space") { if (chk) $('.fl-lcheck [data-c="on"]').click(); else toggle(); }
    else if (e.key === "ArrowRight") L.engine.next();
    else if (e.key === "ArrowLeft") L.engine.prev();
    else if (e.key === "+" || e.key === "=") setSpeed(Math.min(2, L.speed + 0.25));
    else if (e.key === "-") setSpeed(Math.max(1, L.speed - 0.25));
    else used = false;
    if (used) e.preventDefault();
    if (used || !typing) e.stopPropagation();   // the card underneath never sees keys meant for the lesson
  }
  function toggle() {
    const e = L.engine;
    if (e.mode === "idle" && e.why === "ended") return e.play(0);
    if (e.mode === "playing") { hush(); e.pause(); } else e.play();
  }
  function setSpeed(s) { L.speed = s; setLS("flow-lesson-speed", s); $('[data-l="speed"]').value = String(s); L.engine.setSpeed(s); if (L.audio) L.audio.playbackRate = s; }
  window.addEventListener("keydown", keys, true);
  $('[data-l="close"]').onclick = close;
  $('[data-l="play"]').onclick = toggle;
  $('[data-l="next"]').onclick = () => L.engine.next();
  $('[data-l="prev"]').onclick = () => L.engine.prev();
  $('[data-l="speed"]').onchange = (e) => setSpeed(Number(e.target.value));
  $('[data-l="voice"]').onchange = (e) => {
    L.vmode = e.target.value; setLS("flow-lesson-vmode", L.vmode); vnote(""); L.vscene = -1;
    L.audio?.pause(); L.audio = null; L.audioId = "";
    if (custom()) ensureVoice(L.engine?.scene || 0);
    if (L.engine.mode === "playing") { L.engine.pause(); hush(); L.engine.resume(); }   // restart the current speech the new way
  };
  $('[data-l="slide"]').onclick = () => { L.slideOn = !L.slideOn; drawScene(L.engine.scene, true); };
  $('[data-l="send"]').onclick = () => sendToBoard();
  $('[data-l="wbclose"]').onclick = () => closeWb();

  // ------------------------------------------------ "Send to my whiteboard" (Excalidraw)
  let wb = null;
  async function sendToBoard() {
    const host = $(".fl-lwbhost"), sheet = $(".fl-lwb");
    if (L.engine.mode === "playing") { hush(); L.engine.pause(); }
    sheet.hidden = false; host.innerHTML = `<span class="fl-pulse">opening…</span>`;
    const { mountBoard } = await import("./board.js");
    wb = await mountBoard(host, `lesson-${(module + "-" + topic).replace(/[^A-Za-z0-9]+/g, "-").slice(0, 80)}`, { height: Math.round(innerHeight * 0.7) });
    if (!wb) { host.innerHTML = `<div class="fl-hint">The whiteboard couldn't load (it needs the internet the first time).</div>`; return; }
    const sc = L.lesson.scenes[L.engine.scene];
    for (let k = 0; k < 40 && !wb.api?.(); k++) await new Promise((ok) => setTimeout(ok, 100));
    const ex = wb.api?.(), Lib = wb.lib;
    if (!ex || !Lib?.convertToExcalidrawElements) return;
    const old = ex.getSceneElements();
    let y = old.reduce((m, e) => Math.max(m, e.y + (e.height || 0)), 0) + (old.length ? 80 : 0);
    const skel = [{ type: "text", x: 0, y, text: `${topic} · ${sc.title || ""}`.slice(0, 120), fontSize: 24 }];
    y += 50;
    const flat = (t) => spoken(t).replace(/\s+/g, " ").trim();
    sc.actions.forEach((a) => {
      if (a.type === "wb_text") { skel.push({ type: "text", x: 0, y, text: flat(a.text), fontSize: 20 }); y += 40 + 24 * Math.floor(flat(a.text).length / 70); }
      else if (a.type === "wb_latex") { skel.push({ type: "text", x: 0, y, text: a.latex, fontSize: 20, fontFamily: 3 }); y += 44; }
      else if (a.type === "wb_table") { const t = a.rows.map((r) => r.map(flat).join("  │  ")).join("\n"); skel.push({ type: "text", x: 0, y, text: t, fontSize: 18, fontFamily: 3 }); y += 28 * a.rows.length + 20; }
      else if (a.type === "wb_code") { skel.push({ type: "text", x: 0, y, text: a.code, fontSize: 16, fontFamily: 3 }); y += 22 * (a.code.split("\n").length) + 24; }
      else if (a.type === "wb_chart") {
        const mx = Math.max(...a.values.map(Math.abs), 1);
        a.values.forEach((v, i) => { const h = Math.max(4, 160 * Math.abs(v) / mx); skel.push({ type: "rectangle", x: i * 60, y: y + 160 - h, width: 40, height: h, backgroundColor: "#a5d8ff", fillStyle: "solid" }); skel.push({ type: "text", x: i * 60, y: y + 166, text: a.labels[i] || "", fontSize: 14 }); });
        y += 210;
      } else if (a.type === "wb_shape") skel.push({ type: a.shape === "circle" ? "ellipse" : "rectangle", x: a.x * 8, y: y + a.y * 8, width: a.w * 8, height: a.h * 8, ...(a.label ? { label: { text: a.label } } : {}) });
      else if (a.type === "wb_line") skel.push({ type: "arrow", x: a.x1 * 8, y: y + a.y1 * 8, points: [[0, 0], [(a.x2 - a.x1) * 8, (a.y2 - a.y1) * 8]], ...(a.arrow ? {} : { endArrowhead: null }) });
    });
    if (sc.actions.some((a) => a.type === "wb_shape" || a.type === "wb_line")) y += 500;
    if (skel.length === 1) sc.actions.filter((a) => a.type === "speech").forEach((a) => { skel.push({ type: "text", x: 0, y, text: flat(a.text).replace(/(.{1,70})(\s|$)/g, "$1\n").trim(), fontSize: 18 }); y += 30 * Math.ceil(flat(a.text).length / 70) + 20; });
    try {
      ex.updateScene({ elements: [...old, ...Lib.convertToExcalidrawElements(skel)] });
      ex.scrollToContent?.(undefined, { fitToContent: true });
    } catch (e) { /* the old skeleton API: leave the board as it is */ }
  }
  async function closeWb() { $(".fl-lwb").hidden = true; await wb?.destroy?.(); wb = null; $(".fl-lwbhost").innerHTML = ""; }

  // ------------------------------------------------ Make a lesson (AI): grounded in the lecture pages, quote-checked
  function makeButton(job) {
    const close_ = $('.fl-lhead [data-l="close"]');
    let b = $(".fl-lmake");
    if (!b) { close_.insertAdjacentHTML("beforebegin", `<span class="fl-lmake"></span>`); b = $(".fl-lmake"); }
    const st = job.status || "none";
    if (st === "making") {
      b.innerHTML = `<span class="fl-pulse fl-hint">making the lesson… (about a minute a scene)</span>`;
      clearTimeout(L.poll);
      L.poll = setTimeout(async () => {
        if (L.closed) return;
        const j = await window.api(`/api/flow/lesson/status?module=${encodeURIComponent(module)}&topic=${encodeURIComponent(topic)}`).catch(() => ({}));
        if (j.status === "ready") { b.innerHTML = `<button class="fl-btn primary" data-l="reload">Lesson ready: play it</button>`; b.querySelector("button").onclick = () => { const n = L.engine?.scene || 0; close(); openLesson({ module, topic, scene: n }); }; }
        else makeButton(j);
      }, 5000);
      return;
    }
    const why = st === "refused" || st === "error" ? `<span class="fl-hint" title="${esc(job.error || "")}">${esc((job.error || "").slice(0, 90))}</span>` : "";
    b.innerHTML = `${why}<button class="fl-btn" data-l="make" title="Write a narrated lesson with board work from your lecture pages (Sonnet, about 1 + one call a scene; every quote is checked word for word)">Make a lesson (AI)</button>`;
    b.querySelector("button").onclick = async () => {   // the scene plan first (one call), reviewed, then the scenes
      L.engine?.pause();
      b.innerHTML = `<span class="fl-pulse fl-hint">planning the scenes…</span>`;
      const p = await window.api("/api/flow/lesson/plan", { module, topic }).catch((e) => ({ error: String(e.message || e) }));
      if (p.error) return makeButton({ status: "error", error: p.error });
      b.innerHTML = "";
      const sheet = document.createElement("div"); sheet.className = "fl-lplan";
      root.appendChild(sheet);
      const lab = Object.fromEntries(p.ideas.map((i) => [i.id, i.label]));
      const start = async (scenes) => {
        sheet.remove();
        b.innerHTML = `<span class="fl-pulse fl-hint">starting…</span>`;
        const r = await window.api("/api/flow/lesson/build", { module, topic, scenes }).catch((e) => ({ status: "error", error: String(e.message || e) }));
        makeButton(r);
      };
      window.outlineReview.mount(sheet, {
        title: `Lesson plan: ${topic}`, purposeKey: "kind", showN: false, editableLabel: "title", buildLabel: "Write these scenes",
        purposes: [{ id: "explain", why: "explain the idea(s)" }, { id: "worked", why: "step through an example" }],
        note: "Each scene teaches the ideas under it. Drop or reorder scenes, retitle them, switch explain/worked, then write them (about a minute a scene).",
        rows: p.scenes.map((s) => ({ ...s, sub: s.ideas.map((x) => lab[x]).join(" · ").slice(0, 160) })),
        addOptions: p.ideas.map((i) => ({ label: `Scene on: ${i.label.slice(0, 70)}`, row: { title: i.label.slice(0, 60), kind: "explain", target: "note_block", ideas: [i.id], sub: i.label, __key: "add:" + i.id } })),
        onBuild: (rows) => start(rows), onSkip: () => start(p.scenes),
      });
    };
  }

  // ------------------------------------------------ load
  const api = { close, get engine() { return L.engine; }, root };
  (async () => {
    let les;
    try { les = await window.api(`/api/flow/lesson?module=${encodeURIComponent(module)}&topic=${encodeURIComponent(topic)}`); }
    catch (e) { $(".fl-lcap").textContent = "This topic has no lesson yet: " + (e.message || e); return; }
    if (L.closed) return;
    L.lesson = les;
    const vs = les.voices || [], sel = $('[data-l="voice"]');
    sel.innerHTML = vs.map((v) => `<option value="${esc(v)}">${esc(v[0].toUpperCase() + v.slice(1))}</option>`).join("")
      + (synth ? `<option value="browser">Browser voice</option>` : "") + `<option value="off">Off (captions)</option>`;
    if (!L.vmode || (custom() && !vs.includes(L.vmode)) || (L.vmode === "browser" && !synth)) L.vmode = (les.voice && les.voice.voice) || vs[0] || "off";
    sel.value = L.vmode;
    $(".fl-lmade").dataset.made = les.made_by;
    $('.fl-lhead [data-l="close"]').insertAdjacentHTML("beforebegin", `<span class="fl-hint fl-lby">${les.made_by === "ai" ? "lesson" : "walkthrough of your note"}</span>`);
    if (les.made_by === "note" && les.can_make !== false) makeButton(les.job || {});
    noteEl.innerHTML = (les.blocks || []).map((b) => `<div class="fl-lblock" data-el="${esc(b.id)}"></div>`).join("");
    (les.blocks || []).forEach((b) => { const el = noteEl.querySelector(`[data-el="${CSS.escape(b.id)}"]`); window.renderMd?.(b.md, el); sanitize(el); });
    $(".fl-lrail").innerHTML = les.scenes.map((s, i) => `<button data-n="${i}" title="${esc(spoken(s.title || ""))}"><i>${i + 1}</i><span>${inline(s.title || s.kind)}</span></button>`).join("");
    $(".fl-lrail").querySelectorAll("button").forEach((b) => (b.onclick = () => L.engine.seek(+b.dataset.n, { autoplay: true })));
    L.engine = createEngine(les, {
      onAction: (a, at) => act(a, at),
      onScene: (n) => { drawScene(n); ensureVoice(n); },
      onMode: (m, why) => {
        playLabel(m, why);
        if (m !== "playing") hush();
        if (why === "seek") drawScene(L.engine.scene, true);   // jumped while paused: show the scene's board, not a blank
        if (why === "ended" && only) setTimeout(close, 400);
      },
      onCheck: (a, n) => onCheckAction(a, n),
      onEnd: () => { $(".fl-lcap").insertAdjacentHTML("beforeend", ` <span class="fl-hint">· end of the lesson</span>`); },
    });
    L.engine.setSpeed(L.speed);
    tick();
    let n = startScene ?? 0;
    if (idea) { const k = les.scenes.findIndex((s) => s.idea === idea); if (k >= 0) n = k; }
    L.engine.play(n, { only: only && (idea ? les.scenes.some((s) => s.idea === idea) : startScene != null) });
  })();
  return api;
}

// for the topic page (app.js) and anything else outside Flow
window.flowLesson = { open: openLesson, sanitize, inline };
