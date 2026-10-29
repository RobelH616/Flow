// Voice: speak instead of typing (answers, explanations, chats) and teach topics back out loud. Recordings are turned
// into text on this PC (tools/voice.py, faster-whisper); nothing goes to an outside speech service. Loaded before
// app.js and uses its helpers (api, esc, icon, $, $$, qs, store, toast, view, chatPanel, CONCEPTS, MODULES).

const MIC_OK = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);

// A mic button. Click to record, click again to stop; the text arrives in opts.onText(text, {audio, seconds}).
// Browsers only allow the mic on secure pages (this PC's localhost is one); over the phone's Wi-Fi link the button
// opens the phone's recorder instead and uploads what it records.
function micButton(opts) {
  const wrap = document.createElement("span");
  wrap.className = "mic-wrap";
  const b = document.createElement("button");
  b.type = "button"; b.className = `mic ${opts.big ? "mic-big" : ""}`;
  b.title = opts.title || "Speak instead of typing (turned into text on this PC)";
  const idle = () => { b.innerHTML = icon("mic", opts.big ? 18 : 16) + (opts.big ? `<span>${esc(opts.bigLabel || "Start speaking")}</span>` : ""); b.classList.remove("rec", "busy"); b.disabled = false; };
  idle(); wrap.appendChild(b);
  const upload = async (blob, name) => {
    b.disabled = true; b.classList.remove("rec"); b.classList.add("busy"); b.innerHTML = '<span class="spinner"></span><span>Transcribing…</span>';
    const fd = new FormData();
    fd.append("audio", blob, name);
    fd.append("hint", (typeof opts.hint === "function" ? opts.hint() : opts.hint) || "");
    if (opts.keep) { fd.append("keep", "1"); fd.append("label", (typeof opts.label === "function" ? opts.label() : opts.label) || "recording"); }
    try {
      const r = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
      if (!r.ok) throw new Error((await r.text()).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 220));
      const j = await r.json();
      if (!j.text) toast("I couldn't hear any words in that recording", 4000); else opts.onText(j.text, j);
    } catch (e) { toast(e.message, 7000); }
    idle();
  };
  if (!MIC_OK) {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = "audio/*"; inp.setAttribute("capture", ""); inp.hidden = true;
    inp.onchange = () => { const f = inp.files[0]; if (f) upload(f, f.name || "recording.m4a"); inp.value = ""; };
    wrap.appendChild(inp);
    b.title += " (opens your phone's recorder)";
    b.onclick = () => inp.click();
    wrap.toggle = () => inp.click();
    return wrap;
  }
  let rec = null, chunks = [], tick = null;
  b.onclick = async () => {
    if (rec && rec.state === "recording") { rec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { return toast("The microphone is blocked: allow it in the browser (the icon in the address bar)", 7000); }
    const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
    rec = new MediaRecorder(stream, type ? { mimeType: type } : {});
    chunks = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => {
      stream.getTracks().forEach((t) => t.stop()); clearInterval(tick);
      const mt = rec.mimeType || "audio/webm", ext = mt.includes("ogg") ? "ogg" : mt.includes("mp4") ? "m4a" : "webm";
      upload(new Blob(chunks, { type: mt }), `recording.${ext}`);
    };
    rec.start(250);
    const t0 = Date.now();
    b.classList.add("rec");
    const show = () => { const s = Math.round((Date.now() - t0) / 1000); b.innerHTML = `<span class="rec-dot"></span><span class="rec-t">${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}</span><span class="rec-stop"></span>`; };
    show(); tick = setInterval(show, 500);
    if (opts.onStart) opts.onStart();
  };
  wrap.toggle = () => b.click();
  return wrap;
}

// a mic next to a textarea: what you say is added to what's there (edit it before sending)
function attachMic(slot, ta, opts = {}) {
  if (!slot || !ta) return null;
  const m = micButton({
    ...opts,
    onText: (text, meta) => {
      const add = meta.audio ? `${text}\n\n(recording: ![[${meta.audio}]])` : text;
      ta.value = (ta.value.trim() ? ta.value.trimEnd() + " " : "") + add;
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      ta.focus();
      if (opts.after) opts.after(text, meta);
    },
  });
  slot.replaceChildren(m);
  return m;
}

// ---------------------------------------------------------------- Teach-back: teach a topic out loud, get feedback
async function pageTeachback() {
  const topics = (CONCEPTS || []).slice().sort((a, b) => a.module.localeCompare(b.module) || a.name.localeCompare(b.name));
  let topic = qs().get("topic") || store.get("tb-topic", "");
  view.innerHTML = `<div class="head page-head"><div><div class="eyebrow">Learning by teaching</div><h1>Teach it back</h1></div></div>
    <p class="small muted" style="margin-top:-12px;max-width:760px">Pick a topic and explain it out loud as if you were teaching a classmate who missed the lecture: what it is, why it matters, a worked example, the traps. Explaining it yourself shows exactly what you don't yet understand. The tutor checks every claim against your lecture notes, then gives you feedback (right, wrong, missing, clarity, scores) and asks what a confused classmate would. Each session, with your recording, is saved in Obsidian under <code>Teach-backs/</code> and counts towards your Explaining skill.</p>
    <div class="card"><div class="composer" style="max-width:720px"><input id="tb-topic" list="tb-list" placeholder="Topic, e.g. Karnaugh Maps" value="${esc(topic)}" style="flex:1;min-width:0">
      <datalist id="tb-list">${topics.map((c) => `<option value="${esc(c.name)}">${esc(c.module)}${c.mastery !== null ? " · " + c.mastery + "%" : ""}</option>`).join("")}</datalist>
      <button class="primary" id="tb-go">Teach this</button></div>
      ${!MIC_OK ? '<p class="small faint" style="margin:8px 0 0">On this device the mic button opens your recorder app (browsers only allow live recording on the PC, or over https).</p>' : ""}</div>
    <div id="tb-body"></div>`;
  const start = async () => {
    topic = $("#tb-topic").value.trim(); if (!topic) return $("#tb-topic").focus();
    store.set("tb-topic", topic);
    const c = topics.find((x) => x.name.toLowerCase() === topic.toLowerCase());
    $("#tb-body").innerHTML = `<div class="cols"><div class="card"><div class="head"><h2>Teach: ${esc(c ? c.name : topic)}</h2>
        ${c ? `<a class="small" href="#/topic?path=${encodeURIComponent(c.path)}">topic note</a>` : ""}</div>
        <ol class="small muted" style="padding-left:18px;margin-top:0"><li>Press the mic and teach it: definition, why it matters, one worked example, a common mistake.</li>
        <li>Stop, read the transcript (fix any words it misheard), then send it for feedback.</li>
        <li>Answer the classmate's questions out loud too: the mic is in the reply box.</li></ol>
        <div id="tb-chat"></div></div>
      <div class="card"><h2>Tips</h2><ul class="small muted" style="padding-left:18px;margin:0">
        <li>No notes: teaching from memory is what makes it stick.</li><li>Aim for 2–4 minutes.</li>
        <li>Use the lecture's words and notation; the feedback holds you to them.</li>
        <li>Past sessions on this topic: <a href="#/note?path=${encodeURIComponent(`Teach-backs/${(c ? c.name : topic).replace(/[\\/:*?"<>|#^\[\]]/g, "").trim()}.md`)}">Teach-backs/${esc(c ? c.name : topic)}</a></li></ul></div></div>`;
    chatPanel($("#tb-chat"), {
      key: "teachback:" + (c ? c.name : topic), mode: "teachback", module: c ? c.module : "", noteTeachback: c ? c.name : topic,
      micKeep: true, micLabel: `teach-back ${c ? c.name : topic}`, micHint: c ? c.name : topic, micBig: true,
      placeholder: "Your explanation appears here when you stop recording (or type it)…",
      empty: `Teach ${c ? c.name : topic} as if to a classmate. Press the mic to start.`,
    });
  };
  $("#tb-go").onclick = start;
  $("#tb-topic").onkeydown = (e) => { if (e.key === "Enter") start(); };
  if (topic && qs().get("topic")) start();
}

// the quick check of a spoken flashcard answer
function checkHtml(k) {
  const tag = { correct: "strong", partly: "shaky", wrong: "weak" }[k.verdict];
  return `${tag ? `<span class="tag ${tag}">${esc(k.verdict)}</span> ` : ""}${esc(k.feedback || "")}`
    + (k.missing ? `<div class="muted">Missing: ${esc(k.missing)}</div>` : "")
    + (k.grade ? `<div class="faint">Suggested grade: <b>${esc(k.grade)}</b> (highlighted below; your call)</div>` : "");
}
