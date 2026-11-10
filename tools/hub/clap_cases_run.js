// node tools/hub/clap_cases_run.js : level traces (one peak per 10 ms frame) through static/clap_logic.js.
const path = require("path");
const { Detector } = require(path.join(__dirname, "static", "clap_logic.js"));
let failed = 0;

// building blocks, 10 ms frames
const quiet = (ms, level = 0.01) => Array(Math.round(ms / 10)).fill(level);
const clap = (top = 0.8) => [top, top * 0.6, top * 0.25, top * 0.1, 0.03];                       // sharp, gone in 40 ms
const speech = (ms, level = 0.4) => Array(Math.round(ms / 10)).fill(0).map((_, i) => level * (0.6 + 0.4 * Math.sin(i / 3)));
const door = () => [0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6, 0.55, 0.5, 0.45, 0.4, 0.38, 0.36, 0.34, 0.3, 0.25, 0.2, 0.1, 0.05];   // loud but 180 ms long

const cases = [
  ["two claps 300 ms apart", [...quiet(500), ...clap(), ...quiet(300), ...clap(), ...quiet(500)], 1],
  ["two quieter claps in a quiet room", [...quiet(500), ...clap(0.35), ...quiet(400), ...clap(0.3), ...quiet(500)], 1],
  ["one clap alone", [...quiet(500), ...clap(), ...quiet(1500)], 0],
  ["two claps too far apart", [...quiet(500), ...clap(), ...quiet(1200), ...clap(), ...quiet(500)], 0],
  ["someone talking", [...quiet(300), ...speech(2500), ...quiet(500)], 0],
  ["talking loudly", [...quiet(300), ...speech(2500, 0.9), ...quiet(500)], 0],
  ["a door slamming twice", [...quiet(500), ...door(), ...quiet(300), ...door(), ...quiet(500)], 0],
  ["typing: small sharp clicks", [...quiet(300), ...Array(20).fill(0).flatMap(() => [0.08, 0.03, ...quiet(120)]), ...quiet(300)], 0],
  ["claps over background music need to stand out", [...quiet(1500, 0.2), ...clap(0.5), ...quiet(300, 0.2), ...clap(0.5), ...quiet(500, 0.2)], 0],
  ["loud claps over background music", [...quiet(1500, 0.1), ...clap(0.95), ...quiet(300, 0.1), ...clap(0.95), ...quiet(500, 0.1)], 1],
  ["applause fires once, not over and over", [...quiet(500), ...Array(8).fill(0).flatMap(() => [...clap(), ...quiet(250)]), ...quiet(500)], 1],
  ["two double claps, three seconds apart", [...quiet(500), ...clap(), ...quiet(300), ...clap(), ...quiet(3000), ...clap(), ...quiet(300), ...clap(), ...quiet(500)], 2],
  ["two short beeps (a notification): sharp and brief, but a single tone", [...quiet(500), ...clap().map((v) => [v, false]), ...quiet(300), ...clap().map((v) => [v, false]), ...quiet(500)], 0],
  ["two beeps whose first instant is a click", [...quiet(500), ...clap().map((v, i) => [v, i === 0]), ...quiet(300), ...clap().map((v, i) => [v, i === 0]), ...quiet(500)], 0],
  ["a clap straight after speech stops", [...speech(1500), ...quiet(600), ...clap(), ...quiet(300), ...clap(), ...quiet(400)], 1],
];
for (const [name, trace, want] of cases) {
  const d = new Detector();
  let n = 0;
  trace.forEach((p, i) => { if (Array.isArray(p) ? d.feed(i * 10, p[0], p[1]) : d.feed(i * 10, p)) n += 1; });
  if (n !== want) { failed += 1; console.log(`FAIL ${name}: fired ${n}, expected ${want}`); }
}
console.log(failed ? `${failed} failed` : `ok: ${cases.length} clap traces`);
process.exit(failed ? 1 : 0);
