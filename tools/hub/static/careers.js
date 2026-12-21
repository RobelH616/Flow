// Careers: video-interview practice (HireVue-style: prep time, timed spoken answer, feedback) and online-assessment
// tests (numerical, verbal, logical, situational judgement) for spring weeks and internships. Loaded before app.js.

// a recording the page starts and stops itself (the interview timer does), turned into text on this PC
function recorder() {
  let rec = null, chunks = [], stream = null;
  return {
    async start() {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
      rec = new MediaRecorder(stream, type ? { mimeType: type } : {}); chunks = [];
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.start(250);
    },
    stop() {
      return new Promise((ok) => {
        if (!rec || rec.state !== "recording") return ok(null);
        rec.onstop = () => { stream.getTracks().forEach((t) => t.stop()); const mt = rec.mimeType || "audio/webm";
          ok({ blob: new Blob(chunks, { type: mt }), name: `answer.${mt.includes("ogg") ? "ogg" : mt.includes("mp4") ? "m4a" : "webm"}` }); };
        rec.stop();
      });
    },
  };
}
async function transcribeBlob(blob, name, fields = {}) {
  const fd = new FormData(); fd.append("audio", blob, name);
  Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
  const r = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
  if (!r.ok) throw new Error((await r.text()).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 220));
  return r.json();
}
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.max(0, Math.round(s % 60))).padStart(2, "0")}`;

async function pageCareers() {
  const tab = qs().get("tab") || store.get("careers-tab", "interview");
  store.set("careers-tab", tab);
  view.innerHTML = `<div class="head page-head"><div><div class="eyebrow">Spring weeks, internships, graduate schemes</div><h1>Careers practice</h1></div>
      <div class="seg">${[["interview", "Video interview"], ["tests", "Online tests"], ["cv", "Tailored CV"]].map(([k, n]) => `<button data-ct="${k}" class="${k === tab ? "on" : ""}">${n}</button>`).join("")}</div></div>
    <div id="car-body"></div>`;
  $$("[data-ct]").forEach((b) => (b.onclick = () => { location.hash = `#/careers?tab=${b.dataset.ct}`; }));
  if (tab === "tests") return careersTests($("#car-body"));
  if (tab === "cv") return careersCV($("#car-body"));
  return careersInterview($("#car-body"));
}

// ---------------------------------------------------------------- tailored CV (tools/cv.py): only from the evidence bank
async function careersCV(box) {
  const s = await api("/api/cv");
  const job = s.job || {};
  box.innerHTML = `<div class="cols"><div class="card"><h2>A CV for one role</h2>
      <p class="small muted" style="margin-top:-4px">Built only from what your vault records you did (${s.evidence} records: papers, lectures, reading, projects, solved problems, skills evidence) and your own <a href="#/note?path=${encodeURIComponent(s.profile)}">CV profile</a>. Nothing is invented or inflated: any line its evidence doesn't back is left out and listed at the end.</p>
      ${s.profile_filled ? "" : `<p class="small" style="color:var(--warn)">Your CV profile is empty: add your name, contact, education and experience there first (the CV copies them exactly).</p>`}
      <textarea id="cv-role" rows="7" placeholder="Paste the job advert, or describe the role (e.g. 'Software engineering spring week at a bank')" style="width:100%"></textarea>
      <div class="composer" style="margin-top:8px"><input id="cv-title" placeholder="Short title, e.g. SWE intern at Firm" style="flex:1;min-width:0"><button class="primary" id="cv-go" ${job.running ? "disabled" : ""}>${job.running ? "Making it…" : "Make the CV"}</button></div>
      ${job.error ? `<p class="small" style="color:var(--warn)">${esc(job.error)}</p>` : ""}
      ${job.path ? `<p class="small">Made: <a href="#/note?path=${encodeURIComponent(job.path)}">${esc(job.path.split("/").pop())}</a> · ${job.bullets} lines${job.dropped ? `, ${job.dropped} left out (no evidence)` : ""}</p>` : ""}</div>
    <div class="card"><h2>Your CVs</h2>${s.cvs.length ? `<ul class="list small">${s.cvs.map((c) => `<li><a href="#/note?path=${encodeURIComponent(c.path)}">${esc(c.name)}</a></li>`).join("")}</ul>` : '<p class="small muted" style="margin:0">None yet.</p>'}</div></div>`;
  $("#cv-go").onclick = async () => {
    const r = await api("/api/cv/make", { role: $("#cv-role").value, title: $("#cv-title").value });
    if (r.error) return toast(r.error, 5000);
    toast("Making it: about a minute.", 4000);
    careersCV(box);
  };
  if (job.running) setTimeout(() => { if (location.hash.includes("careers")) careersCV(box); }, 5000);
}

// ---------------------------------------------------------------- video interview
async function careersInterview(box) {
  const qsAll = await api("/api/careers/questions");
  const cats = [...new Set(qsAll.map((q) => q.category))];
  const cfg = Object.assign({ prep: 30, answer: 120, camera: true, cat: "all" }, store.get("iv-cfg", {}));
  const pick = () => { const pool = qsAll.filter((q) => cfg.cat === "all" || q.category === cfg.cat); return pool[Math.floor(Math.random() * pool.length)]; };
  box.innerHTML = `<div class="cols"><div class="card"><h2>Practise a video interview</h2>
      <p class="small muted" style="margin-top:-4px">Like HireVue and similar first-round interviews: you see the question, get ${cfg.prep} seconds to think, then answer out loud against the clock, once. Your answer is turned into text on this PC, your delivery is measured (pace, filler words, time used), and the coach gives feedback and a better outline built from your own experiences. Everything is saved in Obsidian under <code>Careers/Interview practice/</code>.</p>
      <div class="iv-set">
        <label class="small">Questions <select id="iv-cat"><option value="all">Any type</option>${cats.map((c) => `<option ${c === cfg.cat ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></label>
        <label class="small">Prep <select id="iv-prep">${[15, 30, 45, 60].map((s) => `<option value="${s}" ${s === cfg.prep ? "selected" : ""}>${s}s</option>`).join("")}</select></label>
        <label class="small">Answer <select id="iv-ans">${[60, 90, 120, 180].map((s) => `<option value="${s}" ${s === cfg.answer ? "selected" : ""}>${mmss(s)}</option>`).join("")}</select></label>
        <label class="small"><input type="checkbox" id="iv-cam" ${cfg.camera ? "checked" : ""}> camera mirror</label></div>
      <div class="row" style="margin-top:12px"><button class="primary" id="iv-random">Random question</button><span class="small faint">or pick one →</span></div>
      ${!MIC_OK ? '<p class="small" style="color:var(--weak)">Live recording needs the hub opened on this PC (localhost) or over https: on this device the timer can\'t record by itself.</p>' : ""}
      <div class="composer" style="margin-top:14px"><input id="iv-target" placeholder="Tailor questions to a firm and programme, e.g. Goldman Sachs Spring into Engineering" style="flex:1;min-width:0"><button id="iv-tailor">Tailor</button></div>
      <div id="iv-job"></div></div>
    <div class="card"><h2>Question bank</h2><ul class="list small iv-qs">${qsAll.map((q, i) => `<li><a href="javascript:void 0" data-iq="${i}">${q.tailored ? '<span class="tag strong">tailored</span> ' : ""}${esc(q.question)}</a><span class="faint">${esc(q.category)}</span></li>`).join("")}</ul></div></div>
    <div id="iv-run"></div>`;
  const saveCfg = () => { Object.assign(cfg, { cat: $("#iv-cat").value, prep: +$("#iv-prep").value, answer: +$("#iv-ans").value, camera: $("#iv-cam").checked }); store.set("iv-cfg", cfg); };
  ["#iv-cat", "#iv-prep", "#iv-ans", "#iv-cam"].forEach((s) => ($(s).onchange = saveCfg));
  restoreJob("careers", $("#iv-job"), { compact: true });
  $("#iv-tailor").onclick = async () => {
    const target = $("#iv-target").value.trim(); if (!target) return $("#iv-target").focus();
    const r = await api("/api/careers/tailor", { target }); jobCard($("#iv-job"), r.job, { compact: true, onDone: () => setTimeout(route, 800) });
  };
  $("#iv-random").onclick = () => { saveCfg(); runInterview($("#iv-run"), pick(), cfg); };
  box.onclick = (e) => { const a = e.target.closest("[data-iq]"); if (a) { saveCfg(); runInterview($("#iv-run"), qsAll[+a.dataset.iq], cfg); } };
}

async function runInterview(box, q, cfg) {
  box.innerHTML = `<div class="card iv-stage"><div class="eyebrow">${esc(q.category)} · assessing ${esc(q.assessing)}</div>
      <h2 class="iv-q">${esc(q.question)}</h2>
      <div class="iv-live"><video id="iv-cam" class="iv-cam ${cfg.camera ? "" : "hidden"}" autoplay muted playsinline></video>
        <div class="iv-clock"><div class="iv-phase" id="iv-phase">Prepare your answer</div><div class="iv-time" id="iv-time">${mmss(cfg.prep)}</div>
          <div class="iv-bar"><span id="iv-bar"></span></div>
          <div class="row" style="justify-content:center;margin-top:10px"><button class="primary" id="iv-go">Start answering now</button></div></div></div></div>`;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
  let cam = null, camOff = false;
  if (cfg.camera && navigator.mediaDevices) {   // in the background: the buttons work straight away
    navigator.mediaDevices.getUserMedia({ video: true })
      .then((s) => { if (camOff) return s.getTracks().forEach((t) => t.stop()); cam = s; if ($("#iv-cam")) $("#iv-cam").srcObject = s; })
      .catch(() => { if ($("#iv-cam")) $("#iv-cam").classList.add("hidden"); });
  }
  const stopCam = () => { camOff = true; if (cam) cam.getTracks().forEach((t) => t.stop()); };
  window.addEventListener("hashchange", stopCam, { once: true });
  const rec = recorder();
  let timer = null, phase = "prep", t0 = Date.now();
  const tick = (limit, onEnd) => {
    clearInterval(timer); t0 = Date.now();
    timer = setInterval(() => {
      const left = limit - (Date.now() - t0) / 1000;
      if (!$("#iv-time")) return clearInterval(timer);
      $("#iv-time").textContent = mmss(Math.max(0, left));
      $("#iv-bar").style.width = `${Math.min(100, 100 * (1 - left / limit))}%`;
      if (left <= 0) { clearInterval(timer); onEnd(); }
    }, 200);
  };
  const finish = async () => {
    clearInterval(timer);
    const secs = Math.min(cfg.answer, (Date.now() - t0) / 1000);
    stopCam();
    $("#iv-phase").textContent = "Turning your answer into text…"; $("#iv-go").remove();
    const got = await rec.stop();
    if (!got) return;
    let tr;
    try { tr = await transcribeBlob(got.blob, got.name, { verbatim: "1", keep: "1", label: `interview ${q.question.slice(0, 50)}`, hint: "" }); }
    catch (e) { $("#iv-phase").textContent = e.message; return; }
    const m = await api("/api/careers/metrics", { text: tr.text, seconds: tr.seconds || secs, limit: cfg.answer });
    reviewInterview(box, q, cfg, tr, m);
  };
  const answer = async () => {
    if (phase !== "prep") return;
    phase = "answer";
    try { await rec.start(); } catch { $("#iv-phase").textContent = "The microphone is blocked: allow it in the browser and try again"; return; }
    $("#iv-phase").innerHTML = '<span class="rec-dot"></span> Recording your answer';
    $("#iv-go").textContent = "Finish answer";
    $("#iv-go").onclick = finish;
    tick(cfg.answer, finish);
  };
  $("#iv-go").onclick = answer;
  tick(cfg.prep, answer);
}

function reviewInterview(box, q, cfg, tr, m) {
  const fill = Object.entries(m.fillers).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${esc(k)} ×${v}`).join(", ");
  box.innerHTML = `<div class="card"><div class="eyebrow">${esc(q.category)}</div><h2>${esc(q.question)}</h2>
      <div class="iv-metrics">
        <div><b>${mmss(m.seconds)}</b><span class="small faint">of ${mmss(cfg.answer)} (${m.used_time}%)</span></div>
        <div><b>${m.wpm}</b><span class="small faint">words / min · ${esc(m.pace)}</span></div>
        <div><b>${m.filler_count}</b><span class="small faint">filler words${m.filler_count ? ` (${m.filler_rate}%)` : ""}</span></div>
        <div><b>${m.words}</b><span class="small faint">words</span></div></div>
      ${fill ? `<p class="small muted" style="margin:6px 0 0">Fillers: ${fill}</p>` : ""}
      <label class="small" style="margin-top:12px">Your answer (fix any words it misheard; filler words are kept on purpose)</label>
      <textarea id="iv-text" rows="6">${esc(tr.text)}</textarea>
      <div class="row" style="margin-top:8px"><button class="primary" id="iv-fb">Get feedback</button><button class="ghost" id="iv-again">Try another question</button></div>
      <div id="iv-chat" style="margin-top:12px"></div></div>`;
  $("#iv-again").onclick = () => { box.innerHTML = ""; window.scrollTo({ top: 0, behavior: "smooth" }); };
  $("#iv-fb").onclick = async () => {
    $("#iv-fb").disabled = true;
    const chat = await chatPanel($("#iv-chat"), {
      key: "interview:" + Date.now(), mode: "interview", noteInterview: q.question, micKeep: true, micLabel: "interview follow-up",
      placeholder: "Answer the follow-up out loud (mic) or ask the coach something…", empty: "",
    });
    chat.send(`Question (${q.category}; assessing ${q.assessing}): ${q.question}\nTime limit: ${mmss(cfg.answer)}, prep ${cfg.prep}s.\n`
      + `Delivery: ${mmss(m.seconds)} used (${m.used_time}% of the limit), ${m.wpm} words/min (${m.pace}), ${m.filler_count} filler words${fill ? " (" + fill + ")" : ""}, ${m.words} words.\n\n`
      + `My answer (speech transcript):\n${$("#iv-text").value.trim()}${tr.audio ? `\n\n(recording: ![[${tr.audio}]])` : ""}`);
  };
}

// ---------------------------------------------------------------- online tests
async function careersTests(box) {
  const list = await api("/api/careers/tests");
  const KINDS = [["numerical", "Numerical reasoning"], ["verbal", "Verbal reasoning"], ["logical", "Logical reasoning"], ["sjt", "Situational judgement"]];
  const best = (k) => { const xs = list.filter((t) => t.kind === k && t.best !== null); return xs.length ? Math.max(...xs.map((t) => t.best)) : null; };
  box.innerHTML = `<div class="cols"><div class="card"><h2>New practice test</h2>
      <p class="small muted" style="margin-top:-4px">Timed tests in the style of SHL, Cut-e and Cappfinity assessments used for spring weeks and internships. Claude writes each one (numerical answers are computed, not guessed); you take it against the clock and it's marked instantly with explanations. Results go to <code>Careers/Tests/</code> and your journal.</p>
      <div class="iv-set"><label class="small">Type <select id="oa-kind">${KINDS.map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select></label>
        <label class="small">Questions <select id="oa-n">${[8, 12, 16, 20].map((n) => `<option ${n === 12 ? "selected" : ""}>${n}</option>`).join("")}</select></label>
        <label class="small">Minutes <select id="oa-min">${[10, 15, 20, 25, 30].map((n) => `<option ${n === 15 ? "selected" : ""}>${n}</option>`).join("")}</select></label></div>
      <div class="composer" style="margin-top:10px"><input id="oa-firm" placeholder="Firm style (optional), e.g. JP Morgan" style="flex:1;min-width:0"><button class="primary" id="oa-go">Write the test</button></div>
      <div id="oa-job"></div>
      <p class="small faint" style="margin-bottom:0">Coding assessments (HackerRank, Codility): practise timed problems on the <a href="#/code?tab=leetcode">Code page</a>.</p></div>
    <div class="card"><h2>Your best scores</h2><ul class="list small">${KINDS.map(([k, n]) => `<li><span>${n}</span><span class="${best(k) === null ? "faint" : ""}">${best(k) === null ? "not tried" : best(k) + "%"}</span></li>`).join("")}</ul></div></div>
    <div class="card"><h2>Tests</h2>${list.length ? `<ul class="list">${list.map((t) => `<li><div><b>${esc(t.title)}</b><div class="small faint">${t.n} questions · ${t.minutes} min · ${t.attempts ? `best ${t.best}% over ${t.attempts} attempt${t.attempts > 1 ? "s" : ""}` : "not taken"}</div></div>
        <div class="row"><a class="btn ghost small" href="#/note?path=${encodeURIComponent(t.path.replace(/\.json$/, ".md"))}" ${t.attempts ? "" : 'style="display:none"'}>Review</a><button class="small ${t.attempts ? "" : "primary"}" data-take="${esc(t.path)}">${t.attempts ? "Retake" : "Take it"}</button></div></li>`).join("")}</ul>`
      : '<p class="small muted" style="margin:0">None yet: write your first one.</p>'}</div>
    <div id="oa-run"></div>`;
  restoreJob("careers", $("#oa-job"), { compact: true });
  $("#oa-go").onclick = async () => {
    $("#oa-go").disabled = true;
    const r = await api("/api/careers/oa", { kind: $("#oa-kind").value, n: +$("#oa-n").value, minutes: +$("#oa-min").value, firm: $("#oa-firm").value.trim() });
    jobCard($("#oa-job"), r.job, { compact: true, onDone: () => setTimeout(route, 800) });
  };
  box.onclick = (e) => { const b = e.target.closest("[data-take]"); if (b) takeTest($("#oa-run"), b.dataset.take); };
}

async function takeTest(box, path) {
  const t = await api(`/api/careers/test?path=${encodeURIComponent(path)}`);
  const answers = new Array(t.questions.length).fill(null), flagged = new Set();
  let i = 0, done = false;
  const t0 = Date.now(), limit = t.minutes * 60;
  box.innerHTML = `<div class="card oa"><div class="head"><h2>${esc(t.title)}</h2><div class="oa-timer" id="oa-t">${mmss(limit)}</div></div>
      ${t.instructions ? `<p class="small muted" style="margin-top:-4px">${esc(t.instructions)}</p>` : ""}
      <div class="oa-nav" id="oa-nav"></div><div id="oa-q"></div>
      <div class="row" style="margin-top:12px"><button id="oa-prev">← Previous</button><button id="oa-flag" class="ghost">Flag</button><span style="flex:1"></span>
        <button id="oa-next">Next →</button><button class="primary" id="oa-submit">Submit</button></div></div>`;
  box.scrollIntoView({ behavior: "smooth", block: "start" });
  const draw = () => {
    const q = t.questions[i];
    $("#oa-nav").innerHTML = t.questions.map((_, k) => `<button class="${k === i ? "on" : ""} ${answers[k] !== null ? "ans" : ""} ${flagged.has(k) ? "flag" : ""}" data-qi="${k}">${k + 1}</button>`).join("");
    $("#oa-q").innerHTML = `<div class="small faint">Question ${i + 1} of ${t.questions.length}</div>${q.data ? '<div class="oa-data" id="oa-data"></div>' : ""}
      <div class="oa-text" id="oa-text"></div><div class="oa-opts">${q.options.map((o) => `<label class="${answers[i] === o ? "on" : ""}"><input type="radio" name="oa" value="${esc(o)}" ${answers[i] === o ? "checked" : ""}> <span>${esc(o)}</span></label>`).join("")}</div>`;
    if (q.data) renderMd(q.data, $("#oa-data"));
    renderMd(q.question, $("#oa-text"));
    $$("#oa-q input[name=oa]").forEach((r) => (r.onchange = () => { answers[i] = r.value; draw(); }));
    $$("[data-qi]").forEach((b) => (b.onclick = () => { i = +b.dataset.qi; draw(); }));
    $("#oa-prev").disabled = i === 0; $("#oa-next").disabled = i === t.questions.length - 1;
    $("#oa-flag").textContent = flagged.has(i) ? "Unflag" : "Flag";
  };
  $("#oa-prev").onclick = () => { i--; draw(); };
  $("#oa-next").onclick = () => { i++; draw(); };
  $("#oa-flag").onclick = () => { flagged.has(i) ? flagged.delete(i) : flagged.add(i); draw(); };
  const submit = async () => {
    if (done) return; done = true; clearInterval(timer);
    const r = await api("/api/careers/test/submit", { path, answers, seconds: (Date.now() - t0) / 1000 });
    box.innerHTML = `<div class="card"><div class="head"><h2>${esc(t.title)}: ${r.score}%</h2><a class="small" href="#/note?path=${encodeURIComponent(r.note)}">Saved in Obsidian</a></div>
      <p class="small muted" style="margin-top:-4px">${r.review.filter((x) => x.right).length} of ${r.review.length} right in ${mmss(r.attempt.seconds)}. Read the working for every one you missed, then retake it in a few days.</p>
      ${r.review.map((x, k) => `<div class="oa-rev ${x.right ? "ok" : "bad"}"><div><b>${k + 1}.</b> ${x.right ? "✓" : "✗"} <span class="oa-rq" data-k="${k}"></span></div>
        <div class="small">Your answer: ${esc(x.given ?? "(none)")} · Answer: <b>${esc(x.answer)}</b></div><div class="small muted oa-ex" data-e="${k}"></div></div>`).join("")}
      <button style="margin-top:10px" onclick="route()">Back to tests</button></div>`;
    r.review.forEach((x, k) => { renderMd(x.question, $(`[data-k="${k}"]`)); renderMd(x.explanation, $(`[data-e="${k}"]`)); });
  };
  $("#oa-submit").onclick = () => {
    const left = answers.filter((a) => a === null).length;
    if (left && !$("#oa-submit").dataset.sure) { $("#oa-submit").dataset.sure = "1"; $("#oa-submit").textContent = `${left} unanswered: submit anyway?`; return; }
    submit();
  };
  const timer = setInterval(() => {
    const left = limit - (Date.now() - t0) / 1000;
    if (!$("#oa-t")) return clearInterval(timer);
    $("#oa-t").textContent = mmss(Math.max(0, left));
    $("#oa-t").classList.toggle("low", left < 60);
    if (left <= 0) { toast("Time's up: submitted"); submit(); }
  }, 250);
  draw();
}
