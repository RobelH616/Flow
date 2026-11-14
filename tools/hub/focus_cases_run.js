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

// the screen as a box (2026-11-16): anywhere between the calibrated corners is the screen; past an edge is not
{
  const tl = { yaw: -22, pitch: -4, eyeDown: 0.05, eyeSide: 0.45 }, br = { yaw: 24, pitch: 16, eyeDown: 0.5, eyeSide: 0.5 };
  const c = L.boxFromCorners(tl, br), cal = { screen: c.screen, box: c.box, desk: null }, cfg = { ...C.cfg, edge_deg: 6 };
  const at = (s, want, note, extra) => { const got = L.classify({ face: true, eyeDown: 0.1, eyeSide: 0.1, phone: 0, ...s }, cal, { ...cfg, ...(extra || {}) }); if (got !== want) fail("box: " + note, `-> ${got}, expected ${want}`); };
  if (c.flip || c.same) fail("boxFromCorners", JSON.stringify(c));
  at({ yaw: 0, pitch: 6 }, "screen", "the middle");
  at({ yaw: 23, pitch: 5, eyeSide: 0.5 }, "screen", "reading the far right side, head and eyes turned");
  at({ yaw: -21, pitch: -3, eyeSide: 0.45 }, "screen", "the far left top corner");
  at({ yaw: 5, pitch: 15, eyeDown: 0.5 }, "screen", "the bottom line of the screen");
  at({ yaw: 28, pitch: 5 }, "screen", "just past the edge, inside the margin");
  at({ yaw: 38, pitch: 5 }, "looking_away", "well past the right edge");
  at({ yaw: 24, pitch: 5, eyeSide: 0.95 }, "looking_away", "at the edge with the eyes turned much further");
  at({ yaw: 0, pitch: 30 }, "looking_down", "below the screen");
  at({ yaw: 0, pitch: 16, eyeDown: 0.9 }, "looking_down", "head on the screen, eyes dropped to a phone in the lap");
  at({ yaw: 0, pitch: -20 }, "looking_away", "above the screen");
  at({ yaw: 0, pitch: 30 }, "writing", "below the screen in a writing session", { writing: true });
  at({ yaw: 0, pitch: 70 }, "looking_down", "far below even for writing", { writing: true });
  at({ yaw: 0, pitch: 6, phone: 0.5 }, "phone", "a phone in view");
  const up = L.boxFromCorners({ yaw: -10, pitch: 5 }, { yaw: 10, pitch: -9 });   // a camera whose pitch runs the other way
  if (!up.flip || up.box.pitch[0] !== -5 || up.box.pitch[1] !== 9) fail("boxFromCorners flip", JSON.stringify(up));
  if (!L.boxFromCorners({ yaw: 1, pitch: 2, eyeSide: 0.1 }, { yaw: 2, pitch: 3, eyeSide: 0.12 }).same) fail("boxFromCorners", "two identical poses accepted as corners");
}
// a phone has to show in 3 of the last 8 frames (4 a second), and the poses still use the last 5
{
  const s8 = new L.Smoother(5, 8, 3);
  let o;
  for (const p of [0, 0.9, 0, 0, 0.8, 0, 0, 0]) o = s8.push({ face: true, yaw: 0, pitch: 0, phone: p });
  if (o.phone !== 0) fail("Smoother(5,8,3)", `two stray frames counted as a phone: ${o.phone}`);
  for (const p of [0.6, 0.1, 0.7, 0.65]) o = s8.push({ face: true, yaw: 0, pitch: 0, phone: p });
  if (o.phone < 0.6) fail("Smoother(5,8,3)", `a phone seen in three frames was missed: ${o.phone}`);
}
// a lapse that began as looking away is renamed "phone" only after a phone is read twice in it
{
  const m = new L.Monitor(C.cfg);
  let r;
  for (const [t, st] of [[0, "screen"], [1, "looking_away"], [2, "phone"], [3, "looking_away"], [7, "looking_away"]]) r = m.feed(t, st);
  if (!r.alarm || r.kind !== "looking_away") fail("Monitor", `one stray phone reading renamed the lapse: ${JSON.stringify(r)}`);
  const m2 = new L.Monitor(C.cfg);
  for (const [t, st] of [[0, "screen"], [1, "looking_away"], [2, "phone"], [3, "phone"], [7, "phone"]]) r = m2.feed(t, st);
  if (!r.alarm || r.kind !== "phone") fail("Monitor", `a real phone lapse was not called phone: ${JSON.stringify(r)}`);
}

console.log(failed ? `${failed} failed` : `ok: ${C.classify.length} readings, ${C.photos.cases.length} photos, ${C.runs.length} runs`);
process.exit(failed ? 1 : 0);
