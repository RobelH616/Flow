// Study Mode: a committed focus session. While it runs the hub stays full screen, leaving the window or the desk
// sets off an alarm after a grace period, and breaks come round on a timer. The decisions are in focus_logic.js
// (tested against recorded cases); the session, exits and stats are kept by the hub (tools/focus.py).
// The camera check runs entirely in this page (MediaPipe, saved in static/vendor/): frames are analysed and dropped,
// nothing is recorded or sent anywhere. Only counts and durations reach the hub. Loaded before app.js.

const FOCUS = { page: Math.random().toString(36).slice(2, 10), run: null, info: null };
const FOCUS_SAY = {
  left_app: "Back to the Study Hub", left_fullscreen: "Go back to full screen", no_face: "Back to your desk",
  looking_away: "Eyes back on your work", looking_down: "Eyes up: back to the screen", phone: "Put the phone down", late_from_break: "Break's over", camera_lost: "The camera check has lost the camera",
};
const FOCUS_KIND = { left_app: "left the app", left_fullscreen: "left full screen", no_face: "away from desk", looking_away: "looking away", looking_down: "looking down", phone: "phone", late_from_break: "late back from a break", camera_lost: "camera lost", glance: "short glances (no alarm)" };
const focusClock = (s) => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60); return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s % 60).padStart(2, "0"); };

// ---------------------------------------------------------------- alarm: made in the browser, no sound files
const focusAlarm = {
  ctx: null, nodes: [], timer: null,
  start(sound, volume) {
    this.stop();
    this.ctx = this.ctx || new (window.AudioContext || window.webkitAudioContext)();
    this.ctx.resume();
    const gain = this.ctx.createGain();
    gain.gain.value = Math.max(0, Math.min(1, volume)) * 0.6;
    gain.connect(this.ctx.destination);
    const osc = this.ctx.createOscillator();
    osc.connect(gain);
    const t = () => this.ctx.currentTime;
    if (sound === "buzzer") { osc.type = "sawtooth"; osc.frequency.value = 140; this.timer = setInterval(() => gain.gain.setValueAtTime(gain.gain.value ? 0 : volume * 0.6, t()), 220); }
    else if (sound === "alarm") { osc.type = "square"; let hi = true; osc.frequency.value = 880; this.timer = setInterval(() => { hi = !hi; osc.frequency.setValueAtTime(hi ? 880 : 660, t()); }, 300); }
    else if (sound === "beep") { osc.type = "square"; osc.frequency.value = 1000; this.timer = setInterval(() => gain.gain.setValueAtTime(gain.gain.value ? 0 : volume * 0.6, t()), 150); }
    else { osc.type = "sawtooth"; osc.frequency.value = 600; let up = true; this.timer = setInterval(() => { osc.frequency.linearRampToValueAtTime(up ? 1250 : 600, t() + 0.45); up = !up; }, 450); }
    osc.start();
    this.nodes = [osc, gain];
  },
  stop() { clearInterval(this.timer); this.timer = null; this.nodes.forEach((n) => { try { n.stop && n.stop(); n.disconnect(); } catch {} }); this.nodes = []; },
  chime() {   // a short friendly tone for "break" and "back to work"
    this.ctx = this.ctx || new (window.AudioContext || window.webkitAudioContext)();
    const o = this.ctx.createOscillator(), g = this.ctx.createGain();
    o.frequency.value = 660; g.gain.value = 0.2; o.connect(g); g.connect(this.ctx.destination); o.start(); o.stop(this.ctx.currentTime + 0.35);
  },
};

// ---------------------------------------------------------------- camera (loaded only when a session wants it)
const focusCam = {
  video: null, stream: null, face: null, det: null, smooth: null, last: null, n: 0, error: "",
  async start() {
    this.error = "";
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
    } catch (e) { this.error = "The camera was refused or isn't available."; return false; }
    try {
      // The video the check reads stays in the page, out of sight, for the whole session. (A video taken out of the
      // page is paused by the browser: the check then re-read one frozen frame and never saw anything change.)
      this.video = document.createElement("video");
      this.video.muted = true; this.video.playsInline = true; this.video.srcObject = this.stream;
      this.video.style.cssText = "position:fixed;left:0;bottom:0;width:2px;height:2px;opacity:0;pointer-events:none";
      document.body.appendChild(this.video);
      await this.video.play();
      this.lastCt = -1; this.freshAt = performance.now(); this.errs = 0;
      if (!this.face) {
        // the code editor's loader leaves a global `define` that the vision library's own loader trips over: hide it while loading
        const amd = window.define;
        window.define = undefined;
        try { await this.load(); } finally { window.define = amd; }
      }
    } catch (e) { this.stop(); this.error = "The camera check couldn't load (" + String(e.message || e).slice(0, 80) + ")."; return false; }
    this.smooth = new FocusLogic.Smoother(5, 8, 3);   // poses: median of 5 frames; phone: in 3 of the last 8
    this.last = null; this.n = 0; this.idle = false;
    clearInterval(this.pump);
    this.pump = setInterval(() => { if (!this.idle) this.sample(); }, 250);
    return true;
  },
  async load() {
    {
      {
        const v = await import("/static/vendor/mediapipe/vision_bundle.mjs");
        const files = await v.FilesetResolver.forVisionTasks("/static/vendor/mediapipe/wasm");
        this.face = await v.FaceLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: "/static/vendor/mediapipe/face_landmarker.task" },
          runningMode: "VIDEO", numFaces: 1, outputFacialTransformationMatrixes: true, outputFaceBlendshapes: true });
        this.det = await v.ObjectDetector.createFromOptions(files, { baseOptions: { modelAssetPath: "/static/vendor/mediapipe/efficientdet_lite0.tflite" },
          runningMode: "VIDEO", scoreThreshold: 0.2, categoryAllowlist: ["cell phone"] });
      }
    }
  },
  // one reading: {face, yaw, pitch, phone}, smoothed over the last few frames. The frame itself is not kept.
  // a second, visible copy of the picture for the calibration dialog; removing it does not touch the one being read
  preview() {
    const v = document.createElement("video");
    v.muted = true; v.playsInline = true; v.autoplay = true; v.srcObject = this.stream;
    v.play().catch(() => {});
    return v;
  },
  // The latest smoothed reading (the camera is sampled four times a second by its own timer).
  read() { return this.last; },
  // If no new picture has arrived for 3 seconds (camera unplugged, taken by another app, video paused) or the check
  // keeps failing, say so instead of repeating the last good reading: {stalled: true}.
  sample() {
    if (!this.video) return this.last;
    const now = performance.now();
    const ct = this.video.currentTime;
    const track = this.stream && this.stream.getVideoTracks()[0];
    if (ct !== this.lastCt && track && track.readyState === "live") { this.lastCt = ct; this.freshAt = now; }
    else if (now - this.freshAt > 3000 || this.errs > 6) {
      if (this.video.paused) this.video.play().catch(() => {});
      return (this.last = { stalled: true, face: false, yaw: 0, pitch: 0, eyeDown: 0, eyeSide: 0, phone: 0, rawPhone: 0 });
    }
    if (this.video.readyState < 2) return this.last;
    let s = { face: false, yaw: 0, pitch: 0, eyeDown: 0, eyeSide: 0, phone: 0 };
    try {
      const r = this.face.detectForVideo(this.video, now);
      const m = r.facialTransformationMatrixes && r.facialTransformationMatrixes[0];
      if (r.faceLandmarks && r.faceLandmarks.length && m) {
        const shapes = r.faceBlendshapes && r.faceBlendshapes[0] ? Object.fromEntries(r.faceBlendshapes[0].categories.map((c) => [c.categoryName, c.score])) : {};
        s = { ...s, face: true, ...FocusLogic.poseFromMatrix(m.data), ...FocusLogic.eyesFromBlendshapes(shapes) };
      }
      const d = this.det.detectForVideo(this.video, now + 1);
      // a phone is a small-to-medium box: something filling a third of the picture, or a speck, is not one
      const frame = (this.video.videoWidth || 640) * (this.video.videoHeight || 480);
      const sized = d.detections.filter((x) => { const b = x.boundingBox, a = b ? (b.width * b.height) / frame : 0.05; return a >= 0.003 && a <= 0.35; });
      s.phone = Math.max(0, ...sized.map((x) => (x.categories[0] || {}).score || 0));
    } catch (e) { this.errs++; return this.last; }
    this.errs = 0;
    this.last = { ...this.smooth.push(s), rawPhone: s.phone };
    return this.last;
  },
  stop() { clearInterval(this.pump); this.pump = null; if (this.stream) this.stream.getTracks().forEach((t) => t.stop()); if (this.video) this.video.remove(); this.stream = null; this.video = null; this.last = null; },
};

// ---------------------------------------------------------------- start dialog
function focusOverlay(html) {
  focusCloseOverlay();
  const o = document.createElement("div");
  o.id = "focus-overlay";
  o.style.cssText = "position:fixed;inset:0;z-index:9000;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;padding:20px;overflow:auto";
  o.innerHTML = `<div class="card" style="max-width:560px;width:100%;max-height:92vh;overflow:auto">${html}</div>`;
  document.body.appendChild(o);
  return o;
}
function focusCloseOverlay() { const o = document.getElementById("focus-overlay"); if (o) o.remove(); }

async function focusStartDialog() {
  const info = FOCUS.info = await api("/api/focus?page=" + FOCUS.page);
  if (info.current) { toast("A Study Mode session is already running."); return focusResume(info); }
  const s = info.settings;
  const num = (k, label, step = 1, unit = "") => `<label class="small" style="display:flex;justify-content:space-between;gap:10px;align-items:center;margin:4px 0">${label}<span><input data-set="${k}" type="number" step="${step}" value="${s[k]}" style="width:74px"> ${unit}</span></label>`;
  const o = focusOverlay(`<h2 style="margin-top:0">Study Mode</h2>
    <p class="small muted">You commit to a session and the hub holds you to it: it stays full screen, and leaving the window${info.camera_ready ? ", leaving your desk or picking up your phone" : ""} sets off an alarm after ${s.grace_s} seconds. Breaks come round on a timer. You have <b>${info.exits.left} of ${info.exits.limit}</b> emergency exits left this month.</p>
    <div class="seg" id="fs-end"><button data-e="duration" class="on">For a set time</button><button data-e="tasks">Until a checklist is done</button></div>
    <div id="fs-dur" style="margin:12px 0"><label>Focus for <input id="fs-min" type="number" min="5" max="600" value="${store.get("focus-minutes", 100)}" style="width:80px"> minutes <span class="small faint">(breaks are extra)</span></label></div>
    <div id="fs-tasks" style="margin:12px 0"><div class="small faint" style="margin-bottom:4px">Tasks <span id="fs-tasks-hint">(optional)</span></div>
      ${info.plan_tasks.map((t, i) => `<label class="small" style="display:block;margin:3px 0"><input type="checkbox" data-plan="${i}"> ${esc(t.text)}</label>`).join("") || '<div class="small faint">Nothing left on today\'s plan.</div>'}
      <input id="fs-own" placeholder="Add your own task, then Enter" style="width:100%;margin-top:6px"><div id="fs-own-list" class="small"></div></div>
    <div class="row" style="gap:14px;flex-wrap:wrap"><label class="small">Focus <input data-set="focus_min" type="number" value="${s.focus_min}" style="width:64px"> min</label>
      <label class="small">Break <input data-set="break_min" type="number" value="${s.break_min}" style="width:64px"> min</label>
      <label class="small" title="${info.camera_ready ? "Runs on this PC only. No picture is ever saved or sent. The numbers it reads (angles, phone score) are kept on this PC for your last 10 sessions, so the check can be tuned." : "The camera library isn't installed: run python tools/hub/fetch_vendor.py"}"><input type="checkbox" id="fs-cam" ${s.camera && info.camera_ready ? "checked" : ""} ${info.camera_ready ? "" : "disabled"}> Camera check</label>
      <label class="small" title="Leave this off unless you really are writing on paper: from a camera, writing and scrolling a phone on the desk look the same, so with it off, looking down counts as a lapse."><input type="checkbox" data-set="writing" ${s.writing ? "checked" : ""}> I'll be writing by hand</label></div>
    <details style="margin-top:10px"><summary class="small">Alarm and sensitivity</summary><div style="margin-top:8px">
      <label class="small" style="display:flex;justify-content:space-between;align-items:center;margin:4px 0">Alarm sound<span><select data-set="alarm_sound">${info.sounds.map((x) => `<option ${x === s.alarm_sound ? "selected" : ""}>${x}</option>`).join("")}</select> <button class="ghost small" id="fs-test">Test</button></span></label>
      <label class="small" style="display:flex;justify-content:space-between;align-items:center;margin:4px 0">Volume<input data-set="volume" type="range" min="0" max="1" step="0.05" value="${s.volume}"></label>
      ${num("grace_s", "Seconds before the alarm", 1, "s")}${num("back_grace_s", "Seconds allowed after a break ends", 5, "s")}
      ${num("edge_deg", "How far past the edge of your screen still counts as the screen", 1, "°")}
      ${num("desk_margin_deg", "How far below your writing pose is still writing", 1, "°")}${num("phone_score", "Phone detector confidence needed", 0.05)}
      ${num("glance_min", "While writing, require a look at the screen every (0 = off)", 1, "min")}
      <label class="small" style="display:block;margin:6px 0"><input type="checkbox" data-set="show_readings" ${s.show_readings ? "checked" : ""}> Show what the camera check is reading (numbers only) during the session</label>
      <label class="small" style="display:block;margin:6px 0"><input type="checkbox" data-set="block_keys" ${s.block_keys ? "checked" : ""}> Keep the window on top and block Alt+Tab / Windows key during focus (AutoHotkey)</label></div></details>
    <div class="row" style="justify-content:flex-end;gap:8px;margin-top:14px"><button id="fs-cancel">Cancel</button><button class="primary" id="fs-go">Start</button></div>`);
  let end = "duration";
  const own = [];
  const q = (sel) => o.querySelector(sel);
  o.querySelectorAll("[data-e]").forEach((b) => (b.onclick = () => { end = b.dataset.e; o.querySelectorAll("[data-e]").forEach((x) => x.classList.toggle("on", x === b)); q("#fs-dur").style.display = end === "duration" ? "" : "none"; q("#fs-tasks-hint").textContent = end === "tasks" ? "(tick at least one)" : "(optional)"; }));
  q("#fs-own").onkeydown = (e) => { if (e.key === "Enter" && e.target.value.trim()) { own.push(e.target.value.trim()); e.target.value = ""; q("#fs-own-list").innerHTML = own.map((t) => `<div>• ${esc(t)}</div>`).join(""); } };
  q("#fs-cancel").onclick = focusCloseOverlay;
  const collect = () => { const c = {}; o.querySelectorAll("[data-set]").forEach((el) => (c[el.dataset.set] = el.type === "checkbox" ? el.checked : el.value)); c.camera = q("#fs-cam").checked; return c; };
  q("#fs-test").onclick = () => { const c = collect(); focusAlarm.start(c.alarm_sound, +c.volume); setTimeout(() => focusAlarm.stop(), 1500); };
  q("#fs-go").onclick = async () => {
    const tasks = [...o.querySelectorAll("[data-plan]:checked")].map((el) => info.plan_tasks[+el.dataset.plan]).concat(own.map((text) => ({ text })));
    if (end === "tasks" && !tasks.length) return toast("Tick or add at least one task.");
    const minutes = +q("#fs-min").value || 50;
    store.set("focus-minutes", minutes);
    const settings = await api("/api/focus/settings", collect());
    const wantCam = settings.camera && info.camera_ready;
    try { await document.documentElement.requestFullscreen(); } catch {}
    const begin = async (calibration, camera) => {
      try {
        const cur = await api("/api/focus/start", { end: end === "tasks" ? { type: "tasks" } : { type: "duration", minutes }, tasks, page: FOCUS.page, calibration, camera });
        focusCloseOverlay();
        focusRun(cur, settings, { camera, calibration });
      } catch (e) { toast(e.message.replace(/^\d+ /, ""), 6000); }
    };
    if (!wantCam) return begin({}, false);
    focusCalibrate(settings, begin);
  };
}

// Calibration: capture the poses for the top-left and bottom-right corners of the screen (everything between them is
// "the screen", so reading its far side is fine), and "writing at the desk" for a writing session. No picture is
// shown or kept beyond the live preview.
async function focusCalibrate(settings, begin) {
  const o = focusOverlay(`<h2 style="margin-top:0">Camera check</h2><p class="small muted" id="fc-msg">Starting the camera…</p>
    <div id="fc-prev" style="width:240px;height:180px;margin:8px auto;border-radius:10px;overflow:hidden;background:#000"></div>
    <p class="small" id="fc-read" style="text-align:center;min-height:1.2em"></p>
    <div class="row" style="justify-content:flex-end;gap:8px"><button id="fc-skip">Start without the camera</button><button class="primary" id="fc-cap" disabled>Capture</button></div>`);
  const q = (sel) => o.querySelector(sel);
  const cal = {};
  let step = "tl", timer = null;
  const STEPS = settings.writing ? 3 : 2;
  const pose = (r) => ({ yaw: Math.round(r.yaw * 10) / 10, pitch: Math.round(r.pitch * 10) / 10, eyeDown: Math.round(r.eyeDown * 100) / 100, eyeSide: Math.round(r.eyeSide * 100) / 100 });
  const stopLoop = () => clearInterval(timer);
  q("#fc-skip").onclick = () => { stopLoop(); focusCam.stop(); begin({}, false); };
  if (!(await focusCam.start())) { q("#fc-msg").innerHTML = `<b>${esc(focusCam.error)}</b> Study Mode will still run with the in-app checks, but nothing will watch for your phone or for you leaving the desk.`; return; }
  const pv = focusCam.preview();
  pv.style.cssText = "width:100%;height:100%;object-fit:cover;transform:scaleX(-1)";
  q("#fc-prev").appendChild(pv);
  q("#fc-msg").innerHTML = `<b>1 of ${STEPS}.</b> Sit as you do when working. Look at the <b>top-left corner</b> of your screen, the way you naturally would when reading there, and press Capture.`;
  timer = setInterval(() => {
    const r = focusCam.read();
    q("#fc-cap").disabled = !(r && r.face) || !!r.stalled;
    q("#fc-read").textContent = !r ? "" : r.stalled ? "The camera isn't sending pictures" : r.face
      ? `Face found · phone reading ${(r.phone || 0).toFixed(2)} (counts as a phone at ${(+settings.phone_score).toFixed(2)}; hold your phone up to see what it reads)${r.phone >= settings.phone_score ? " · PHONE IN VIEW" : ""}`
      : "No face in view: check the camera can see you";
  }, 300);
  q("#fc-cap").onclick = () => {
    const r = focusCam.read();
    if (!r || !r.face) return;
    if (step === "tl") {
      cal.tl = pose(r); step = "br";
      q("#fc-msg").innerHTML = `<b>2 of ${STEPS}.</b> Now look at the <b>bottom-right corner</b> of your screen and press Capture.`;
      return;
    }
    if (step === "br") {
      const c = FocusLogic.boxFromCorners(cal.tl, pose(r));
      if (c.same) { toast("Those two looked the same to the camera. Look right at each corner (turn your head as you normally would) and capture again.", 6000); step = "tl"; q("#fc-msg").innerHTML = `<b>1 of ${STEPS}.</b> Look at the <b>top-left corner</b> of your screen and press Capture.`; return; }
      // the corners also tell us which way "down" is for this camera, whatever sign the library uses
      Object.assign(cal, { screen: c.screen, box: c.box, flip: c.flip, desk: null });
      delete cal.tl;
      if (!settings.writing) { stopLoop(); return begin(cal, true); }
      step = "desk";
      q("#fc-msg").innerHTML = "<b>3 of 3.</b> Now look down at your desk as if writing by hand, and press Capture. (This is what lets it tell writing from looking at a phone.)";
      q("#fc-skip").textContent = "Skip this step";
      q("#fc-skip").onclick = () => { stopLoop(); begin(cal, true); };
      return;
    }
    const d = pose(r);
    if (cal.flip) d.pitch = -d.pitch;
    if (FocusLogic.offsets(d, cal).down < 8) return toast("That looks like the bottom of your screen. Look further down for the writing pose.", 5000);
    cal.desk = d;
    stopLoop();
    begin(cal, true);
  };
}

// ---------------------------------------------------------------- the session
function focusRun(cur, settings, opts) {
  const run = FOCUS.run = {
    cur, settings, camera: !!opts.camera, cal: opts.calibration || {}, phase: "focus", focus_s: cur.focus_s || 0, break_s: cur.break_s || 0,
    block_s: 0, break_left: 0, trace: [], t0: Date.now() / 1000, monitor: new FocusLogic.Monitor(settings), back_by: null, last: Date.now(), ending: false, alarmOn: false, camNote: opts.camNote || "",
  };
  const bar = document.createElement("div");
  bar.id = "focus-bar";
  bar.style.cssText = "position:fixed;top:10px;right:14px;z-index:8000;background:var(--primary);color:var(--primary-ink);border-radius:12px;padding:8px 12px;box-shadow:0 4px 18px rgba(0,0,0,.25);font-size:13px;min-width:230px";
  document.body.appendChild(bar);
  const flash = document.createElement("div");
  flash.id = "focus-flash";
  flash.style.cssText = "position:fixed;inset:0;z-index:8500;display:none;align-items:center;justify-content:center;font-size:42px;font-weight:700;color:#fff;text-align:center;pointer-events:none";
  document.body.appendChild(flash);
  let flashOn = false;
  run.flashTimer = setInterval(() => { flashOn = !flashOn; flash.style.background = flashOn ? "rgba(214,69,69,.88)" : "rgba(23,23,23,.88)"; }, 350);

  const draw = () => {
    const c = run.cur, total = c.end.type === "duration" ? c.end.minutes * 60 : 0;
    const left = run.phase === "break" ? run.break_left : Math.min(settings.focus_min * 60 - run.block_s, total ? total - run.focus_s : Infinity);
    const tasks = c.tasks.map((t, i) => `<label style="display:block;margin:2px 0;cursor:pointer;opacity:${t.done ? 0.6 : 1}"><input type="checkbox" data-ft="${i}" ${t.done ? "checked" : ""}> ${esc(t.text)}</label>`).join("");
    bar.innerHTML = `<div style="display:flex;align-items:center;gap:8px;justify-content:space-between">
        <span><b>${run.phase === "break" ? "Break" : "Focus"}</b> ${focusClock(left)}${run.phase === "focus" && settings.break_min > 0 && left === settings.focus_min * 60 - run.block_s ? " to break" : ""}</span>
        <span title="${run.camera ? "Camera check is on. Nothing is recorded." : "Camera check is off"}" style="display:inline-flex;align-items:center;gap:4px;opacity:.85"><span style="width:8px;height:8px;border-radius:50%;background:${run.camera && run.phase === "focus" ? "#e5484d" : "#777"}"></span>${run.camera ? (run.phase === "focus" ? "camera on" : "camera paused") : "no camera"}</span>
        <button id="focus-exit" style="background:transparent;color:inherit;border:1px solid rgba(255,255,255,.35);padding:2px 8px;border-radius:7px">Exit</button></div>
      <div style="opacity:.75;margin-top:3px">${total ? `${focusClock(run.focus_s)} of ${focusClock(total)} focused` : `${c.tasks.filter((t) => t.done).length} of ${c.tasks.length} tasks · ${focusClock(run.focus_s)} focused`}${run.camNote ? ` · ${esc(run.camNote)}` : ""}</div>
      ${tasks ? `<div style="margin-top:6px;border-top:1px solid rgba(255,255,255,.2);padding-top:5px">${tasks}</div>` : ""}
      ${run.camera && settings.show_readings && run.phase === "focus" && run.seen ? `<div style="opacity:.7;margin-top:3px;font-family:var(--mono);font-size:11px">${esc(run.seen)}</div>` : ""}
      ${run.phase === "focus" && !document.fullscreenElement ? `<button id="focus-fs" class="primary" style="margin-top:6px;width:100%;background:#fff;color:#111">Back to full screen</button>` : ""}`;
    const ex = bar.querySelector("#focus-exit"); if (ex) ex.onclick = focusExitDialog;
    const fs = bar.querySelector("#focus-fs"); if (fs) fs.onclick = () => document.documentElement.requestFullscreen().catch(() => {});
    bar.querySelectorAll("[data-ft]").forEach((el) => (el.onchange = async () => {
      const r = await api("/api/focus/tick", { index: +el.dataset.ft, done: el.checked });
      if (r.current) run.cur.tasks = r.current.tasks;
      if (run.cur.end.type === "tasks" && run.cur.tasks.every((t) => t.done)) focusEnd("complete");
    }));
  };

  const setAlarm = (on, kind) => {
    if (on === run.alarmOn) { if (on) flash.textContent = FOCUS_SAY[kind] || "Back to work"; return; }
    run.alarmOn = on;
    flash.style.display = on ? "flex" : "none";
    if (on) { flash.textContent = FOCUS_SAY[kind] || "Back to work"; focusAlarm.start(settings.alarm_sound, settings.volume); }
    else focusAlarm.stop();
  };

  const toBreak = () => {
    run.phase = "break"; run.break_left = settings.break_min * 60; run.block_s = 0; run.monitor.reset(Date.now() / 1000); setAlarm(false);
    focusCam.idle = true;   // nothing is read during a break
    focusAlarm.chime();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    toast(`Break: ${settings.break_min} minutes. You can leave the hub; it starts again by itself.`, 8000);
  };
  const toFocus = () => {
    run.phase = "focus"; run.block_s = 0; run.back_by = Date.now() / 1000 + settings.back_grace_s; run.monitor.reset(Date.now() / 1000);
    focusCam.idle = false; focusCam.freshAt = performance.now();
    focusAlarm.chime();
    toast("Break's over. Back to full screen and carry on.", 6000);
  };

  // what is happening right now, in the logic's terms
  const state = (nowS) => {
    if (document.hidden || !document.hasFocus()) return run.back_by && nowS > run.back_by ? "late_from_break" : run.back_by ? "screen" : "left_app";
    if (run.back_by) {   // just back from a break: any sign of life in the window ends the waiting
      if (run.sawInput || document.fullscreenElement) { run.back_by = null; run.sawInput = false; }
      else return nowS > run.back_by ? "late_from_break" : "screen";
    }
    if (!document.fullscreenElement && !run.noFullscreen) return "left_fullscreen";
    if (run.camera) {
      const r = focusCam.read();
      if (r && r.stalled) { run.seen = "the camera has stopped sending pictures"; return "camera_lost"; }
      if (r) {
        const s = run.cal.flip ? { ...r, pitch: -r.pitch } : r;
        const cal = run.cal.screen ? run.cal : null, got = FocusLogic.classify(s, cal, settings), o = FocusLogic.offsets(s, cal);
        run.seen = `${got.replace("_", " ")}${r.face ? ` · ${run.cal.box ? "past the edge" : "side"} ${Math.round(o.side)}° · down ${Math.round(o.down)}°` : ""} · phone ${r.phone.toFixed(2)}`;
        run.trace.push([Math.round((nowS - run.t0) * 10) / 10, got, r.face ? Math.round(o.side * 10) / 10 : "", r.face ? Math.round(o.down * 10) / 10 : "", Math.round(r.phone * 100) / 100, Math.round((r.rawPhone || 0) * 100) / 100]);
        return got;
      }
    }
    return "screen";
  };

  const tick = () => {
    const now = Date.now(), dt = Math.min(5, (now - run.last) / 1000), nowS = now / 1000;
    run.last = now;
    if (run.ending) return;
    if (run.phase === "break") {
      run.break_s += dt; run.break_left -= dt;
      if (run.break_left <= 0) toFocus();
    } else {
      const r = run.monitor.feed(nowS, state(nowS));
      setAlarm(r.alarm, r.kind);
      if (r.ended) api("/api/focus/distraction", r.ended).catch(() => {});
      if (!r.alarm) { run.focus_s += dt; run.block_s += dt; }     // time under the alarm is not focus time
      const c = run.cur;
      if (c.end.type === "duration" && run.focus_s >= c.end.minutes * 60) return focusEnd("complete");
      if (settings.break_min > 0 && run.block_s >= settings.focus_min * 60) toBreak();
    }
    draw();
  };
  run.timer = setInterval(tick, 500);
  run.beatTimer = setInterval(() => {
    api("/api/focus/beat", { page: FOCUS.page, focus_s: run.focus_s, break_s: run.break_s, phase: run.phase }).catch(() => {});
    // what the check read (numbers only, never a picture), kept on this PC for the last few sessions so it can be tuned
    if (run.trace.length) api("/api/focus/trace", { rows: run.trace.splice(0) }).catch(() => {});
  }, 5000);
  run.onInput = () => { run.sawInput = true; };
  ["pointerdown", "keydown"].forEach((e) => addEventListener(e, run.onInput, { passive: true }));
  run.onUnload = (e) => { if (run.phase === "focus" && !run.ending) { e.preventDefault(); e.returnValue = ""; } };
  addEventListener("beforeunload", run.onUnload);
  if (!document.fullscreenEnabled) run.noFullscreen = true;
  draw();
}

async function focusEnd(how, reason = "") {
  const run = FOCUS.run;
  if (!run || run.ending) return;
  run.ending = true;
  try { await api("/api/focus/beat", { page: FOCUS.page, focus_s: run.focus_s, break_s: run.break_s, phase: run.phase }); } catch {}
  let out;
  try { out = await api("/api/focus/finish", { how, reason }); }
  catch (e) { run.ending = false; toast(e.message.replace(/^\d+ /, ""), 6000); return; }
  focusTeardown();
  const s = out.session, n = Object.values(s.distractions).reduce((a, b) => a + b, 0);
  const o = focusOverlay(`<h2 style="margin-top:0">${s.end === "complete" ? "Session complete" : s.end === "over_limit" ? "Session ended (over your monthly exits)" : "Session ended (emergency exit)"}</h2>
    <p><b>${s.focus_min}</b> minutes focused${s.planned_min ? ` of ${s.planned_min} planned` : ""}${s.tasks.length ? ` · ${s.tasks_done} of ${s.tasks.length} tasks done` : ""}.</p>
    <p class="small">${n ? `${n} distraction${n > 1 ? "s" : ""}: ` + Object.entries(s.distractions).map(([k, v]) => `${FOCUS_KIND[k] || k} ×${v}`).join(", ") + ` (${s.distracted_s}s in total).` : "No distractions recorded."}</p>
    <p class="small muted">Emergency exits left this month: ${out.exits.left} of ${out.exits.limit}${out.exits.over_limit ? ` · ${out.exits.over_limit} over the limit` : ""}.</p>
    <div class="row" style="justify-content:flex-end"><button class="primary" id="fe-ok">Done</button></div>`);
  o.querySelector("#fe-ok").onclick = () => { focusCloseOverlay(); if (typeof route === "function") route(); };
}

function focusTeardown() {
  const run = FOCUS.run;
  if (!run) return;
  clearInterval(run.timer); clearInterval(run.beatTimer); clearInterval(run.flashTimer);
  focusAlarm.stop(); focusCam.stop();
  ["pointerdown", "keydown"].forEach((e) => removeEventListener(e, run.onInput));
  removeEventListener("beforeunload", run.onUnload);
  ["focus-bar", "focus-flash"].forEach((id) => { const el = document.getElementById(id); if (el) el.remove(); });
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  FOCUS.run = null;
}

// Emergency exit: a deliberate act (hold for three seconds, with a reason), always possible.
async function focusExitDialog() {
  const ex = (await api("/api/focus?page=" + FOCUS.page)).exits;
  const o = focusOverlay(`<h2 style="margin-top:0">Emergency exit</h2>
    <p class="small">${ex.left ? `This uses <b>1 of your ${ex.left}</b> remaining emergency exits for ${new Date().toLocaleString("en-GB", { month: "long" })}.` : `<b>You have no emergency exits left this month.</b> You can still leave, and it will be recorded as an exit over the limit and shown in your stats.`}</p>
    <input id="fx-why" placeholder="Why are you leaving?" style="width:100%" maxlength="200">
    <div class="row" style="justify-content:space-between;gap:8px;margin-top:12px"><button id="fx-back" class="primary">Keep going</button>
      <button id="fx-hold" disabled style="position:relative;overflow:hidden;min-width:170px"><span style="position:relative;z-index:1">Hold for 3 seconds to exit</span><i id="fx-bar" style="position:absolute;left:0;top:0;bottom:0;width:0;background:var(--weak);opacity:.35"></i></button></div>`);
  const q = (s) => o.querySelector(s);
  q("#fx-back").onclick = focusCloseOverlay;
  q("#fx-why").oninput = () => { q("#fx-hold").disabled = q("#fx-why").value.trim().length < 3; };
  let t0 = 0, timer = null;
  const cancel = () => { clearInterval(timer); timer = null; q("#fx-bar").style.width = "0"; };
  q("#fx-hold").onpointerdown = () => {
    if (q("#fx-hold").disabled) return;
    t0 = Date.now();
    timer = setInterval(() => {
      const p = (Date.now() - t0) / 3000;
      q("#fx-bar").style.width = Math.min(100, p * 100) + "%";
      if (p >= 1) { cancel(); const why = q("#fx-why").value.trim(); focusCloseOverlay(); focusEnd("emergency", why); }
    }, 50);
  };
  ["pointerup", "pointerleave", "pointercancel"].forEach((e) => q("#fx-hold").addEventListener(e, cancel));
}

// A reload during a session (the heartbeat is still fresh): carry on where it was, without the camera's calibration
// being lost. The camera has to be started again by the browser, so it is re-opened quietly if it was on.
async function focusResume(info) {
  const cur = info.current, cal = cur.calibration || {};
  let camera = false, camNote = "";
  if (cur.camera && info.camera_ready) { camera = await focusCam.start(); if (!camera) camNote = "camera off"; }
  focusRun(cur, info.settings, { camera, calibration: cal, camNote });
  toast("Study Mode carried on after the reload. Go back to full screen.", 6000);
}

async function focusBoot() {
  let info;
  try { info = FOCUS.info = await api("/api/focus?page=" + FOCUS.page); } catch { return; }
  if (info.recovered) {
    const r = info.recovered;
    toast(r.end === "interrupted" ? "Your last Study Mode session was interrupted. It doesn't count against you."
      : r.end === "force_quit" ? `Your last Study Mode session was closed mid-session: that used an emergency exit (${info.exits.left} left this month).`
      : "Your last Study Mode session was closed mid-session with no exits left: it is logged as over the limit.", 12000);
  }
  if (info.current && !FOCUS.run) focusResume(info);
}
addEventListener("load", () => setTimeout(focusBoot, 800));

// ---------------------------------------------------------------- on Today and on Progress
async function focusAfterRoute(name) {
  if (name === "home") {
    let st; try { st = await api("/api/focus/stats"); } catch { return; }
    if (!location.hash.replace(/^#\//, "").startsWith("home") && location.hash !== "" && location.hash !== "#/") return;
    document.getElementById("focus-home")?.remove();
    const card = document.createElement("div");
    card.id = "focus-home"; card.className = "card"; card.style.cssText = "margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap";
    const today = st.per_day[new Date().toLocaleDateString("en-CA")] || 0;
    card.innerHTML = `<div><b>Study Mode</b><div class="small muted">${today ? `${Math.round(today)} min focused today` : "No focus session yet today"} · ${st.exits.left} of ${st.exits.limit} emergency exits left this month${st.exits.over_limit ? ` · <b style="color:var(--weak)">${st.exits.over_limit} over the limit</b>` : ""}${st.typical_day_min ? ` · about ${st.typical_day_min} focused minutes on a study day this week: plan around that` : ""}</div></div>
      <button class="primary" id="focus-start">${FOCUS.run ? "Session running" : "Start a session"}</button>`;
    const head = view.querySelector(".head");
    head ? head.after(card) : view.prepend(card);
    card.querySelector("#focus-start").onclick = () => { if (!FOCUS.run) focusStartDialog(); };
  }
  if (name === "progress") {
    let st; try { st = await api("/api/focus/stats"); } catch { return; }
    document.getElementById("focus-stats")?.remove();
    if (!st.sessions || !location.hash.includes("progress")) return;
    const card = document.createElement("div");
    card.id = "focus-stats"; card.className = "card"; card.style.marginBottom = "14px";
    const days = Object.entries(st.per_day).slice(-14), max = Math.max(1, ...days.map(([, v]) => v));
    const d = Object.entries(st.distractions);
    card.innerHTML = `<h2>Study Mode (last ${st.days} days)</h2>
      <div class="small"><b>${Math.round(st.focus_min / 6) / 10} h</b> focused over ${st.sessions} session${st.sessions > 1 ? "s" : ""}${st.kept_pct !== null ? ` · <b>${st.kept_pct}%</b> of planned time kept` : ""} · ${st.completed} finished · ${st.tasks_done} task${st.tasks_done !== 1 ? "s" : ""} done${st.typical_day_min ? ` · about ${st.typical_day_min} min on a study day this week` : ""}</div>
      <div style="display:flex;align-items:flex-end;gap:4px;height:60px;margin:10px 0">${days.map(([day, v]) => `<div title="${day}: ${Math.round(v)} min" style="flex:1;max-width:28px;height:${Math.max(4, (60 * v) / max)}px;background:var(--strong);border-radius:3px"></div>`).join("")}</div>
      <div class="small">${d.length ? `Distractions: ${d.map(([k, v]) => `${FOCUS_KIND[k] || k} ×${v}`).join(", ")}${st.per_hour !== null ? ` (${st.per_hour} an hour)` : ""}.` : "No distractions recorded."}
        Emergency exits this month: ${st.exits.used} of ${st.exits.limit} used${st.exits.over_limit ? `, <b style="color:var(--weak)">${st.exits.over_limit} over the limit</b>` : ""}.</div>
      <details style="margin-top:8px"><summary class="small">Recent sessions</summary>${st.recent.map((s) => `<div class="small" style="margin:4px 0">${s.ended.slice(0, 16).replace("T", " ")} · ${s.focus_min} min${s.planned_min ? " of " + s.planned_min : ""} · ${s.end.replace(/_/g, " ")}${s.reason ? ` (“${esc(s.reason)}”)` : ""}</div>`).join("")}</details>`;
    const anchor = document.getElementById("p-body");
    if (anchor) anchor.before(card);
  }
}
