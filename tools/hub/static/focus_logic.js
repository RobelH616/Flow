// Study Mode's decisions, with no camera, DOM or clock in them, so they can be tested against recorded readings
// (tools/hub/focus_cases.json, run by tools/hub/test_focus_logic.py through node).
//
//   classify(sample, cal, cfg)   one reading -> "screen" | "writing" | "no_face" | "looking_away" | "looking_down" | "phone"
//   new Monitor(cfg)             readings over time -> when the alarm sounds and what each distraction was
//   poseFromMatrix(m)            MediaPipe's 4x4 face transform -> {yaw, pitch} in degrees
//
// A reading is {face, yaw, pitch, eyeDown, eyeSide, phone}: yaw is degrees the head is turned left/right, pitch is
// degrees the head points DOWN (negative = up), eyeDown and eyeSide are 0..1 for how far the EYES are turned down or
// sideways within the head (so a glance at a phone with the head still counts), phone is the detector's confidence
// (0..1) that a phone is in frame.
// cal = {screen: {yaw, pitch, eyeDown, eyeSide}, desk: {...} | null}: the poses captured at the start of the session.
// cfg.writing says whether this session allows looking down at the desk to write by hand. When it doesn't (the
// default), looking down is a distraction: from head pose alone, writing and scrolling a phone on the desk look the same.
(function (root) {
  const DEFAULT_DESK_DROP = 30;   // with no desk pose calibrated, looking this far below the screen pose is writing
  const EYE_DEG = 30;             // eyes fully turned is worth about this many degrees of head turn

  // how far from the screen pose this reading is, in degrees, eyes included
  function offsets(s, cal) {
    const sc = (cal && cal.screen) || {};
    return {
      side: Math.abs(s.yaw - (sc.yaw || 0)) + EYE_DEG * Math.max(0, (s.eyeSide || 0) - (sc.eyeSide || 0)),
      down: (s.pitch - (sc.pitch || 0)) + EYE_DEG * Math.max(0, (s.eyeDown || 0) - (sc.eyeDown || 0)),
    };
  }

  function classify(s, cal, cfg) {
    if ((s.phone || 0) >= cfg.phone_score) return "phone";      // a phone in frame is a phone, whatever the head is doing
    if (!s.face) return "no_face";
    const o = offsets(s, cal);
    if (o.side > cfg.yaw_deg) return "looking_away";
    if (Math.abs(o.down) <= cfg.pitch_deg) return "screen";
    if (o.down < 0) return "looking_away";                      // well above the screen
    if (!cfg.writing) return "looking_down";
    const desk = cal && cal.desk ? offsets(cal.desk, cal).down : DEFAULT_DESK_DROP;
    return o.down <= Math.max(desk, cfg.pitch_deg) + cfg.desk_margin_deg ? "writing" : "looking_down";
  }

  // Feed it one state per reading with the time in seconds. It answers {alarm, kind, ended}:
  //   alarm  true while the alarm should be sounding (the bad state has lasted longer than the grace period)
  //   kind   what the current distraction is
  //   ended  set once when a lapse is over: {kind, seconds} if it reached the alarm, or {kind: "glance", seconds}
  //          if it lasted at least GLANCE seconds but ended inside the grace period (counted, never alarmed)
  // A change from one kind of distraction to another does not restart the grace period (looking away and then
  // picking up a phone is one lapse). If cfg.glance_min > 0, "writing" for that long without a look at the screen
  // becomes "looking_down".
  const GLANCE = 1.5;
  class Monitor {
    constructor(cfg) { this.cfg = cfg; this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = null; this.lastBad = null; }
    feed(t, state) {
      if (this.lastScreen === null) this.lastScreen = t;
      if (state === "screen") this.lastScreen = t;
      if (state === "writing" && this.cfg.glance_min > 0 && t - this.lastScreen > this.cfg.glance_min * 60) state = "looking_down";
      const ok = state === "screen" || state === "writing";
      let ended = null;
      if (ok) {
        if (this.alarm) ended = { kind: this.kind, seconds: Math.round(t - this.badSince) };
        else if (this.badSince !== null && this.lastBad - this.badSince >= GLANCE) ended = { kind: "glance", seconds: Math.round(t - this.badSince) };
        this.badSince = null; this.kind = null; this.alarm = false;
      } else {
        if (this.badSince === null) { this.badSince = t; this.kind = state; }
        this.lastBad = t;
        if (!this.alarm && state === "phone") this.kind = "phone";   // the most specific reason wins until the alarm starts
        if (!this.alarm && t - this.badSince >= this.cfg.grace_s) this.alarm = true;
      }
      return { alarm: this.alarm, kind: this.kind, ended };
    }
    reset(t) { this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = t; }
  }

  // MediaPipe gives a column-major 4x4 matrix taking the canonical face to the camera. Its third column is the way
  // the face points. Yaw is that direction's left/right angle, pitch its angle below the horizontal. (Checked on real
  // photographs: a frontal portrait reads about 2 degrees, profiles 46 and -64, people looking down 23 to 37.)
  function poseFromMatrix(m) {
    const x = m[8], y = m[9], z = m[10];
    const deg = 180 / Math.PI;
    return { yaw: Math.atan2(x, z) * deg, pitch: -Math.atan2(y, Math.hypot(x, z)) * deg };
  }

  // Eye direction from MediaPipe's face blendshapes ({name: score}): how far the eyes are turned down, and sideways
  // (whichever side), each 0..1.
  function eyesFromBlendshapes(b) {
    const g = (k) => b[k] || 0;
    const left = (g("eyeLookOutLeft") + g("eyeLookInRight")) / 2, right = (g("eyeLookInLeft") + g("eyeLookOutRight")) / 2;
    return { eyeDown: (g("eyeLookDownLeft") + g("eyeLookDownRight")) / 2, eyeSide: Math.max(left, right) };
  }

  // Smooth a stream of readings: the median of the last few poses and the second-highest recent phone score, so one
  // odd frame neither starts nor stops anything.
  class Smoother {
    constructor(n = 5) { this.n = n; this.buf = []; }
    push(s) {
      this.buf.push(s);
      if (this.buf.length > this.n) this.buf.shift();
      const faces = this.buf.filter((b) => b.face);
      const med = (k) => { const v = faces.map((b) => b[k] || 0).sort((a, b) => a - b); return v[Math.floor(v.length / 2)]; };
      const face = faces.length * 2 > this.buf.length;
      const out = { face, yaw: 0, pitch: 0, eyeDown: 0, eyeSide: 0 };
      if (face) for (const k of ["yaw", "pitch", "eyeDown", "eyeSide"]) out[k] = med(k);
      out.phone = this.buf.map((b) => b.phone || 0).sort((a, b) => b - a)[Math.min(1, this.buf.length - 1)];
      return out;
    }
  }

  const api = { classify, offsets, Monitor, Smoother, poseFromMatrix, eyesFromBlendshapes, DEFAULT_DESK_DROP, EYE_DEG, GLANCE };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.FocusLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
