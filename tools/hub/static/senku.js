// Senku: clap twice and the study assistant opens, listening. You speak, it answers on screen and out loud.
// It is the hub's own tutor (Claude, with your vault, learner model and history) under a name; nothing new is
// sent anywhere: speech is turned into text on this PC (tools/voice.py), and the reply is spoken either in your
// own cloned voice by the hub (/api/senku/speak, when that is set up) or by a voice installed on this PC.
// The microphone is only analysed for claps (clap_logic.js); nothing is recorded until Senku is open and listening.
// Loaded before app.js.

const SENKU = { on: false, stream: null, ctx: null, analyser: null, timer: null, det: null, open: false, busy: false, chat: null, level: 0, audio: null };
const senkuEnabled = () => store.get("senku-clap", true);

async function senkuListenForClaps() {
  if (SENKU.on || !senkuEnabled() || !MIC_OK) return;
  try { SENKU.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } }); }
  catch { senkuBadge("mic blocked"); return; }
  SENKU.ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = SENKU.ctx.createMediaStreamSource(SENKU.stream);
  SENKU.analyser = SENKU.ctx.createAnalyser();
  SENKU.analyser.fftSize = 512;                    // about 11 ms of sound per look at 44.1 kHz
  src.connect(SENKU.analyser);
  SENKU.det = new ClapLogic.Detector();
  SENKU.analyser.smoothingTimeConstant = 0;
  const buf = new Float32Array(SENKU.analyser.fftSize), spec = new Float32Array(SENKU.analyser.frequencyBinCount);
  const hz = SENKU.ctx.sampleRate / SENKU.analyser.fftSize, lo = Math.ceil(500 / hz), hi = Math.min(spec.length - 1, Math.floor(8000 / hz));
  SENKU.timer = setInterval(() => {
    SENKU.analyser.getFloatTimeDomainData(buf);
    let peak = 0;
    for (let i = 0; i < buf.length; i++) { const a = Math.abs(buf[i]); if (a > peak) peak = a; }
    SENKU.level = peak;
    // a clap is noise across the whole spectrum; a beep or a note is one spike. Flatness (geometric / arithmetic mean
    // of the spectrum between 500 Hz and 8 kHz) is near 0 for a tone and well above 0.1 for a clap.
    let broad = true;
    if (peak >= ClapLogic.CFG.min_peak) {
      SENKU.analyser.getFloatFrequencyData(spec);
      let logSum = 0, sum = 0;
      for (let i = lo; i <= hi; i++) { const m = Math.pow(10, spec[i] / 20); logSum += Math.log(m + 1e-12); sum += m; }
      const n = hi - lo + 1;
      SENKU.flatness = Math.exp(logSum / n) / (sum / n + 1e-12);
      broad = SENKU.flatness >= 0.12;
    }
    if (SENKU.det.feed(performance.now(), peak, broad) && !SENKU.open && !SENKU.speaking) senkuOpen(true);
  }, 10);
  SENKU.on = true;
  senkuBadge("clap twice");
  if (SENKU.ctx.state === "suspended") { const wake = () => { SENKU.ctx.resume(); removeEventListener("pointerdown", wake); removeEventListener("keydown", wake); }; addEventListener("pointerdown", wake); addEventListener("keydown", wake); }
}

function senkuStopListening() {
  clearInterval(SENKU.timer);
  if (SENKU.stream) SENKU.stream.getTracks().forEach((t) => t.stop());
  if (SENKU.ctx) SENKU.ctx.close().catch(() => {});
  Object.assign(SENKU, { on: false, stream: null, ctx: null, analyser: null, timer: null });
  senkuBadge("off");
}

// the small entry at the foot of the side menu: shows whether clapping works, opens Senku on a click, and turns it off
function senkuBadge(state) {
  let a = document.getElementById("senku-badge");
  if (!a) {
    const foot = document.querySelector(".nav-foot");
    if (!foot) return;
    a = document.createElement("a");
    a.id = "senku-badge"; a.href = "javascript:void 0";
    foot.prepend(a);
    a.onclick = (e) => { if (e.target.closest("[data-senku-toggle]")) return; senkuOpen(false); };
  }
  a.title = "Senku, your study assistant. Clap twice to open it and speak; click here to open it without clapping.";
  a.innerHTML = `${icon("mic", 17)}Senku <span class="small faint" style="margin-left:auto">${esc(state)}</span>
    <span data-senku-toggle title="${senkuEnabled() ? "Stop listening for claps" : "Listen for claps"}" style="margin-left:6px;opacity:.6">${senkuEnabled() ? "◉" : "○"}</span>`;
  a.querySelector("[data-senku-toggle]").onclick = (e) => {
    e.preventDefault(); e.stopPropagation();
    store.set("senku-clap", !senkuEnabled());
    document.body.classList.toggle("senku-on", senkuEnabled());
    senkuEnabled() ? senkuListenForClaps() : senkuStopListening();
  };
}

// ---------------------------------------------------------------- the panel
function senkuOpen(listen) {
  if (SENKU.open) return;
  SENKU.open = true;
  const p = document.createElement("div");
  p.id = "senku";
  p.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:7000;width:min(420px,calc(100vw - 36px));max-height:70vh;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.22)";
  p.innerHTML = `<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid var(--line)"><b>Senku</b>
      <span class="small faint" id="sk-state"></span><button id="sk-close" class="ghost small" title="Close (Esc)">Close</button></div>
    <div id="sk-log" style="padding:12px 14px;overflow:auto;flex:1;min-height:60px"></div>
    <div style="display:flex;gap:8px;padding:10px 14px;border-top:1px solid var(--line)"><input id="sk-in" placeholder="Speak, or type here" style="flex:1"><button id="sk-talk" title="Speak">${icon("mic", 16)}</button></div>`;
  document.body.appendChild(p);
  p.querySelector("#sk-close").onclick = senkuClose;
  p.querySelector("#sk-talk").onclick = () => senkuHear();
  p.querySelector("#sk-in").onkeydown = (e) => { if (e.key === "Enter" && e.target.value.trim()) { const m = e.target.value.trim(); e.target.value = ""; senkuAsk(m); } };
  SENKU.onKey = (e) => { if (e.key === "Escape") senkuClose(); };
  addEventListener("keydown", SENKU.onKey);
  senkuChime();
  fetch("/api/senku/warm", { method: "POST" }).catch(() => {});   // the voice takes a few seconds to load: start now
  if (listen) senkuHear(); else p.querySelector("#sk-in").focus();
}

function senkuClose() {
  SENKU.open = false;
  senkuQuiet();
  if (SENKU.rec && SENKU.rec.state !== "inactive") { SENKU.cancelled = true; SENKU.rec.stop(); }
  removeEventListener("keydown", SENKU.onKey);
  document.getElementById("senku")?.remove();
}

const senkuState = (t) => { const el = document.getElementById("sk-state"); if (el) el.textContent = t; };
function senkuSay(who, text) {
  const log = document.getElementById("sk-log");
  if (!log) return null;
  const d = document.createElement("div");
  d.style.cssText = `margin:0 0 10px;${who === "you" ? "color:var(--muted)" : ""}`;
  if (who === "you") d.textContent = text; else renderMd(text, d);
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
  return d;
}
function senkuChime() {
  try {
    const ctx = SENKU.ctx || new (window.AudioContext || window.webkitAudioContext)();
    [[660, 0], [880, 0.12]].forEach(([f, at]) => { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = f; g.gain.value = 0.12; o.connect(g); g.connect(ctx.destination); o.start(ctx.currentTime + at); o.stop(ctx.currentTime + at + 0.1); });
  } catch {}
}

// listen until you stop talking (1.6 s of quiet after speech, or 30 s), then turn it into text on this PC
async function senkuHear() {
  if (SENKU.busy || !SENKU.open) return;
  senkuQuiet();
  let stream = SENKU.stream, own = false;
  if (!stream) { try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); own = true; } catch { senkuState("mic blocked: type instead"); return; } }
  SENKU.busy = true; SENKU.cancelled = false;
  const rec = SENKU.rec = new MediaRecorder(stream);
  const chunks = [];
  rec.ondataavailable = (e) => chunks.push(e.data);
  const t0 = performance.now();
  let spoke = 0, quietSince = t0;
  senkuState("listening…");
  const watch = setInterval(() => {
    const now = performance.now(), loud = SENKU.level > 0.06 || own;
    if (loud && now - t0 > 400) { spoke = spoke || now; quietSince = now; }
    if ((spoke && now - quietSince > 1600) || now - t0 > 30000 || (!spoke && now - t0 > 7000)) rec.state !== "inactive" && rec.stop();
  }, 100);
  rec.onstop = async () => {
    clearInterval(watch);
    if (own) stream.getTracks().forEach((t) => t.stop());
    SENKU.busy = false;
    if (SENKU.cancelled || !SENKU.open) return;
    if (!spoke) { senkuState("didn't hear anything"); return; }
    senkuState("working out what you said…");
    const fd = new FormData();
    fd.append("audio", new Blob(chunks, { type: rec.mimeType || "audio/webm" }), "senku.webm");
    fd.append("hint", store.get("progress-mod", "") || "");
    try {
      const r = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
      const j = await r.json();
      if (!j.text) { senkuState("didn't catch that"); return; }
      senkuAsk(j.text);
    } catch (e) { senkuState("couldn't transcribe that"); }
  };
  rec.start();
}

async function senkuAsk(message) {
  if (!SENKU.open) return;
  senkuSay("you", message);
  senkuState("thinking…");
  const about = "You are Senku, the student's study assistant in their Study Hub, and they are talking to you out loud. Your manner is Jarvis from Iron Man: calm, precise, quietly witty, unflappable, always a step ahead, and you call them 'boss' now and then. You are also a Londoner, so your English has a light London flavour: a natural 'right then', 'sorted', 'easy one, that', 'fair enough', 'no stress', 'mate', 'innit' or 'proper' here and there, at most one or two such touches in a reply and none at all when explaining something technical precisely. Never a caricature, never forced, no roadman slang, no Cockney rhyming slang. Answer the way a good tutor speaks: the direct answer first, in two to five short sentences of plain spoken English, no headings, tables or bullet lists, and say formulas in words. If it needs working or a diagram, give the short answer and say you have put the detail on screen, then add it after a line containing only ---. Everything before that line is read aloud; the part after it is written normally, without the slang. Keep every rule you normally follow about lecture accuracy, the student's own attempt first, and assessed coursework: the voice changes, the standards do not.";
  try {
    const r = await api("/api/chat", { message, chat_id: SENKU.chat || undefined, module: "", mode: "auto", about, deep: false });
    SENKU.chat = r.chat_id;
    let job;
    for (let i = 0; i < 400 && SENKU.open; i++) {
      job = await api(`/api/job/${r.job}`).catch(() => null);
      if (job && job.status !== "running") break;
      await new Promise((ok) => setTimeout(ok, 1200));
    }
    if (!SENKU.open) return;
    const text = (job && (job.result || "")).trim() || "I couldn't get an answer just now. Try again in a moment.";
    senkuSay("senku", text.replace(/^\s*---\s*$/m, ""));
    senkuState("");
    senkuSpeak(text.split(/^\s*---\s*$/m)[0]);
  } catch (e) { senkuState(e.message.replace(/^\d+ /, "").slice(0, 80)); }
}

// what gets read aloud: the words, without markdown, links, code or LaTeX markup
function senkuPlain(md) {
  return md.replace(/```[\s\S]*?```/g, " (code on screen) ").replace(/\$\$[\s\S]*?\$\$/g, " (formula on screen) ").replace(/\$([^$\n]+)\$/g, "$1")
    .replace(/\[\[([^\]|]+\|)?([^\]]+)\]\]/g, "$2").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/[`*_#>]/g, "").replace(/\\[a-zA-Z]+/g, " ").replace(/[{}\\]/g, "")
    .replace(/\s+/g, " ").trim().slice(0, 1200);
}

function senkuQuiet() {
  SENKU.speaking = false;
  try { speechSynthesis.cancel(); } catch {}
  if (SENKU.audio) { SENKU.audio.pause(); SENKU.audio = null; }
}

// Speak in your own voice if the hub has it set up; otherwise with a voice installed on this PC (never an online one:
// those would send the text to another company).
async function senkuSpeak(md) {
  const text = senkuPlain(md);
  if (!text || store.get("senku-mute", false)) return;
  SENKU.speaking = true;
  const done = () => { SENKU.speaking = false; if (SENKU.det) SENKU.det = new ClapLogic.Detector(); };
  try {
    const r = await fetch("/api/senku/speak", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    if (r.ok && (r.headers.get("Content-Type") || "").startsWith("audio/")) {
      SENKU.audio = new Audio(URL.createObjectURL(await r.blob()));
      SENKU.audio.onended = done;
      await SENKU.audio.play();
      return;
    }
  } catch {}
  try {
    const u = new SpeechSynthesisUtterance(text);
    const local = speechSynthesis.getVoices().filter((v) => v.localService && v.lang.startsWith("en"));
    u.voice = local.find((v) => v.lang === "en-GB") || local[0] || null;
    if (!u.voice && speechSynthesis.getVoices().length) return done();   // only online voices here: stay silent rather than send text out
    u.rate = 1.05; u.onend = done; u.onerror = done;
    speechSynthesis.speak(u);
  } catch { done(); }
}

addEventListener("load", () => setTimeout(() => {
  document.body.classList.toggle("senku-on", senkuEnabled());
  senkuBadge(senkuEnabled() ? "starting…" : "off");
  if (senkuEnabled()) senkuListenForClaps();
}, 1200));
