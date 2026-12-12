// Feedback you can feel, all switchable off in Settings (and off by itself under prefers-reduced-motion):
//   sound    short tones made with WebAudio (no files): right, wrong, idea cleared, topic cleared
//   confetti a 1-second burst on "topic cleared" (canvas, ~60 particles, no library)
const get = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

let ac = null;
function tone(freqs, dur = 0.09, gap = 0.07, vol = 0.05) {
  if (!get("flow-sound", false)) return;
  try {
    ac = ac || new (window.AudioContext || window.webkitAudioContext)();
    const t0 = ac.currentTime;
    freqs.forEach((f, i) => {
      const o = ac.createOscillator(), g = ac.createGain();
      o.type = "sine"; o.frequency.value = f;
      const t = t0 + i * gap;
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(vol, t + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      o.connect(g).connect(ac.destination);
      o.start(t); o.stop(t + dur + 0.02);
    });
  } catch { /* no audio: silently nothing */ }
}

export const sound = {
  right: () => tone([660, 880]),
  wrong: () => tone([220], 0.14, 0, 0.04),
  idea: () => tone([660, 880, 1100]),
  topic: () => tone([523, 659, 784, 1047], 0.16, 0.09, 0.06),
};

export function confetti() {
  if (!get("flow-motion", true) || calm()) return;
  const cv = document.createElement("canvas");
  cv.className = "fl-confetti"; cv.setAttribute("aria-hidden", "true");
  cv.width = innerWidth; cv.height = innerHeight;
  document.body.appendChild(cv);
  const g = cv.getContext("2d");
  const css = getComputedStyle(document.body);
  const cols = ["--f-accent", "--f-good", "--f-warn"].map((v) => css.getPropertyValue(v).trim() || "#7aa2ff");
  const ps = Array.from({ length: 60 }, () => ({
    x: innerWidth / 2 + (Math.random() - 0.5) * 120, y: innerHeight * 0.35,
    vx: (Math.random() - 0.5) * 9, vy: -Math.random() * 9 - 3, r: Math.random() * Math.PI,
    vr: (Math.random() - 0.5) * 0.3, c: cols[Math.floor(Math.random() * cols.length)], s: 4 + Math.random() * 5,
  }));
  const t0 = performance.now();
  (function frame(t) {
    const k = (t - t0) / 1000;
    g.clearRect(0, 0, cv.width, cv.height);
    for (const p of ps) {
      p.vy += 0.35; p.x += p.vx; p.y += p.vy; p.r += p.vr;
      g.save(); g.globalAlpha = Math.max(0, 1 - k); g.translate(p.x, p.y); g.rotate(p.r);
      g.fillStyle = p.c; g.fillRect(-p.s / 2, -p.s / 4, p.s, p.s / 2); g.restore();
    }
    if (k < 1.1) requestAnimationFrame(frame); else cv.remove();
  })(t0);
}
