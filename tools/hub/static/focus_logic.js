// Study Mode's decisions, with no camera, DOM or clock in them, so they can be tested against recorded readings
// (tools/hub/focus_cases.json, run by tools/hub/test_focus_logic.py through node).
//
//   classify(sample, cal, cfg)   one reading -> "screen" | "writing" | "no_face" | "looking_away" | "phone"
//   new Monitor(cfg)             readings over time -> when the alarm sounds and what each distraction was
//   poseFromMatrix(m)            MediaPipe's 4x4 face transform -> {yaw, pitch} in degrees
//
// A reading is {face: bool, yaw, pitch, phone}: yaw is degrees turned left/right, pitch is degrees looking DOWN
// (negative = up), phone is the detector's confidence (0..1) that a phone is in frame.
// cal = {screen: {yaw, pitch}, desk: {yaw, pitch} | null}: the poses captured at the start of the session.
(function (root) {
  const DEFAULT_DESK_DROP = 30;   // with no desk pose calibrated, looking this far below the screen pose is writing

  function classify(s, cal, cfg) {
    if ((s.phone || 0) >= cfg.phone_score) return "phone";      // a phone in frame is a phone, whatever the head is doing
    if (!s.face) return "no_face";
    const screen = (cal && cal.screen) || { yaw: 0, pitch: 0 };
    const yaw = Math.abs(s.yaw - screen.yaw);
    const down = s.pitch - screen.pitch;
    if (yaw > cfg.yaw_deg) return "looking_away";
    if (Math.abs(down) <= cfg.pitch_deg) return "screen";
    if (down < 0) return "looking_away";                        // well above the screen
    const desk = cal && cal.desk ? cal.desk.pitch - screen.pitch : DEFAULT_DESK_DROP;
    return down <= Math.max(desk, cfg.pitch_deg) + cfg.desk_margin_deg ? "writing" : "looking_away";
  }

  // Feed it one state per reading with the time in seconds. It answers {alarm, kind, ended}:
  //   alarm  true while the alarm should be sounding (the bad state has lasted longer than the grace period)
  //   kind   what the current distraction is
  //   ended  set once, when a distraction that reached the alarm is over: {kind, seconds}
  // Short lapses inside the grace period never alarm and are never recorded. A change from one kind of distraction
  // to another does not restart the grace period (looking away and then picking up a phone is one lapse).
  // If cfg.glance_min > 0, "writing" for that long without a look at the screen becomes "looking_away".
  class Monitor {
    constructor(cfg) { this.cfg = cfg; this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = null; this.counts = {}; }
    feed(t, state) {
      if (this.lastScreen === null) this.lastScreen = t;
      if (state === "screen") this.lastScreen = t;
      if (state === "writing" && this.cfg.glance_min > 0 && t - this.lastScreen > this.cfg.glance_min * 60) state = "looking_away";
      const ok = state === "screen" || state === "writing";
      let ended = null;
      if (ok) {
        if (this.alarm) ended = { kind: this.kind, seconds: Math.round(t - this.badSince) };
        this.badSince = null; this.kind = null; this.alarm = false;
      } else {
        if (this.badSince === null) { this.badSince = t; this.kind = state; }
        if (!this.alarm && state === "phone") this.kind = "phone";   // the most specific reason wins until the alarm starts
        if (!this.alarm && t - this.badSince >= this.cfg.grace_s) { this.alarm = true; this.counts[this.kind] = (this.counts[this.kind] || 0) + 1; }
      }
      return { alarm: this.alarm, kind: this.kind, ended };
    }
    reset(t) { this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = t; }
  }

  // MediaPipe gives a column-major 4x4 matrix taking the canonical face to the camera. Its third column is the way
  // the face points. Yaw is that direction's left/right angle, pitch its angle below the horizontal.
  function poseFromMatrix(m) {
    const x = m[8], y = m[9], z = m[10];
    const deg = 180 / Math.PI;
    return { yaw: Math.atan2(x, z) * deg, pitch: -Math.atan2(y, Math.hypot(x, z)) * deg };
  }

  // Smooth a stream of readings: the median of the last few poses and the highest recent phone score, so one odd
  // frame neither starts nor stops anything.
  class Smoother {
    constructor(n = 5) { this.n = n; this.buf = []; }
    push(s) {
      this.buf.push(s);
      if (this.buf.length > this.n) this.buf.shift();
      const faces = this.buf.filter((b) => b.face);
      const med = (k) => { const v = faces.map((b) => b[k]).sort((a, b) => a - b); return v[Math.floor(v.length / 2)]; };
      const face = faces.length * 2 > this.buf.length;
      return { face, yaw: face ? med("yaw") : 0, pitch: face ? med("pitch") : 0,
               phone: this.buf.map((b) => b.phone || 0).sort((a, b) => b - a)[Math.min(1, this.buf.length - 1)] };
    }
  }

  const api = { classify, Monitor, Smoother, poseFromMatrix, DEFAULT_DESK_DROP };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.FocusLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
