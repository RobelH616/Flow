// node tools/hub/focus_cases_run.js : runs static/focus_logic.js against the recorded cases; exits 1 on any failure.
const fs = require("fs");
const path = require("path");
const L = require(path.join(__dirname, "static", "focus_logic.js"));
const C = JSON.parse(fs.readFileSync(path.join(__dirname, "focus_cases.json"), "utf8"));
let failed = 0;
const fail = (name, msg) => { failed += 1; console.log(`FAIL ${name}: ${msg}`); };

C.classify.forEach(([s, want, note, cfg], i) => {
  const got = L.classify({ ...s, face: !!s.face }, C.cal, { ...C.cfg, ...(cfg || {}) });
  if (got !== want) fail(`classify #${i + 1} ${note || ""}`, `${JSON.stringify(s)} -> ${got}, expected ${want}`);
});
// what the real pipeline measured on real photographs, against a frontal portrait as the screen pose
C.photos.cases.forEach(([name, s, want]) => {
  const got = L.classify({ yaw: 0, pitch: 0, ...s, face: !!s.face }, C.photos.cal, C.cfg);
  if (got !== want) fail(`photo: ${name}`, `-> ${got}, expected ${want}`);
});

for (const run of C.runs) {
  const cfg = { ...C.cfg, ...(run.cfg || {}) };
  const m = new L.Monitor(cfg);
  const on = [], recorded = [];
  for (const [t, face, yaw, pitch, phone, eyeDown, eyeSide] of run.readings) {
    const r = m.feed(t, L.classify({ face: !!face, yaw, pitch, phone, eyeDown: eyeDown ?? C.cal.screen.eyeDown, eyeSide: eyeSide ?? C.cal.screen.eyeSide }, C.cal, cfg));
    if (r.alarm) on.push(t);
    if (r.ended) recorded.push([r.ended.kind, r.ended.seconds]);
  }
  if (JSON.stringify(on) !== JSON.stringify(run.alarm_on)) fail(run.name, `alarm on at ${JSON.stringify(on)}, expected ${JSON.stringify(run.alarm_on)}`);
  if (JSON.stringify(recorded) !== JSON.stringify(run.recorded)) fail(run.name, `recorded ${JSON.stringify(recorded)}, expected ${JSON.stringify(run.recorded)}`);
}

// head pose from a face transform: facing the camera, turned 30 degrees, and tipped 40 degrees down
const rad = Math.PI / 180;
const turned = (yaw, down) => { const m = new Array(16).fill(0); m[8] = Math.sin(yaw * rad) * Math.cos(down * rad); m[9] = -Math.sin(down * rad); m[10] = Math.cos(yaw * rad) * Math.cos(down * rad); return m; };
for (const [yaw, down] of [[0, 0], [30, 0], [-25, 10], [0, 40], [15, 35]]) {
  const p = L.poseFromMatrix(turned(yaw, down));
  if (Math.abs(p.yaw - yaw) > 0.01 || Math.abs(p.pitch - down) > 0.01) fail("poseFromMatrix", `${yaw},${down} -> ${p.yaw.toFixed(2)},${p.pitch.toFixed(2)}`);
}

// smoothing: one stray frame changes nothing; a phone must show in two of the last five frames
const sm = new L.Smoother(5);
let out;
for (const s of [{ face: true, yaw: 2, pitch: 8, eyeDown: 0.1 }, { face: true, yaw: 3, pitch: 9, eyeDown: 0.1 }, { face: false }, { face: true, yaw: 80, pitch: 8, eyeDown: 0.9, phone: 0.9 }, { face: true, yaw: 2, pitch: 8, eyeDown: 0.1 }]) out = sm.push(s);
if (!out.face || out.yaw > 5 || out.eyeDown > 0.2 || out.phone !== 0) fail("Smoother", `one stray frame leaked: ${JSON.stringify(out)}`);
const eyes = L.eyesFromBlendshapes({ eyeLookDownLeft: 0.8, eyeLookDownRight: 0.6, eyeLookOutLeft: 0.9, eyeLookInRight: 0.7, eyeLookInLeft: 0.1 });
if (Math.abs(eyes.eyeDown - 0.7) > 1e-9 || Math.abs(eyes.eyeSide - 0.8) > 1e-9) fail("eyesFromBlendshapes", JSON.stringify(eyes));
out = sm.push({ face: true, yaw: 2, pitch: 8, phone: 0.8 });
if (out.phone < 0.8) fail("Smoother", `a phone seen twice was missed: ${JSON.stringify(out)}`);

console.log(failed ? `${failed} failed` : `ok: ${C.classify.length} readings, ${C.photos.cases.length} photos, ${C.runs.length} runs`);
process.exit(failed ? 1 : 0);
