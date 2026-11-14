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
// cal.box (since 2026-11-16) = {yaw: [lo, hi], pitch: [lo, hi], eyeSide, eyeDown}: the whole screen, from looking at its
// top-left and bottom-right corners. Anywhere inside it is "screen", so reading the far side of a wide monitor is
// not looking away; offsets are then measured from the screen's EDGE (cfg.edge_deg), not from one centre pose.
// cfg.writing says whether this session allows looking down at the desk to write by hand. When it doesn't (the
// default), looking down is a distraction: from head pose alone, writing and scrolling a phone on the desk look the same.
(function (root) {
  const DEFAULT_EDGE = 6;         // with the screen's corners calibrated: degrees past its edge that still count as the screen
  const DEFAULT_DESK_DROP = 30;   // with no desk pose calibrated, looking this far below the screen pose is writing
  const EYE_DEG = 30;             // eyes fully turned is worth about this many degrees of head turn

  // how far from the screen pose this reading is, in degrees, eyes included
  function offsets(s, cal) {
    const b = cal && cal.box;
    if (b) {
      const side = Math.max(0, b.yaw[0] - s.yaw, s.yaw - b.yaw[1]) + EYE_DEG * Math.max(0, (s.eyeSide || 0) - b.eyeSide);
      const below = Math.max(0, s.pitch - b.pitch[1]) + EYE_DEG * Math.max(0, (s.eyeDown || 0) - b.eyeDown);
      return { side, down: below > 0 ? below : -Math.max(0, b.pitch[0] - s.pitch) };
    }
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
    const edge = cfg.edge_deg === undefined ? DEFAULT_EDGE : cfg.edge_deg;
    const lim = cal && cal.box ? { side: edge, down: edge } : { side: cfg.yaw_deg, down: cfg.pitch_deg };
    if (o.side > lim.side) return "looking_away";
    if (Math.abs(o.down) <= lim.down) return "screen";
    if (o.down < 0) return "looking_away";                      // well above the screen
    if (!cfg.writing) return "looking_down";
    const desk = cal && cal.desk ? offsets(cal.desk, cal).down : DEFAULT_DESK_DROP;
    return o.down <= Math.max(desk, lim.down) + cfg.desk_margin_deg ? "writing" : "looking_down";
  }

  // The screen as a box, from the poses captured while looking at its top-left and bottom-right corners. Which way
  // "down" is for this camera comes from the corners themselves (the bottom one is lower): flip says to negate pitch.
  // same = the two poses are too alike to be two corners.
  function boxFromCorners(tl, br) {
    const flip = br.pitch < tl.pitch;
    const p = (c) => (flip ? -c.pitch : c.pitch);
    const box = { yaw: [Math.min(tl.yaw, br.yaw), Math.max(tl.yaw, br.yaw)], pitch: [p(tl), p(br)],
      eyeSide: Math.max(tl.eyeSide || 0, br.eyeSide || 0), eyeDown: Math.max(tl.eyeDown || 0, br.eyeDown || 0) };
    const moved = (box.yaw[1] - box.yaw[0]) + (box.pitch[1] - box.pitch[0])
      + EYE_DEG * (Math.abs((tl.eyeSide || 0) - (br.eyeSide || 0)) + Math.abs((tl.eyeDown || 0) - (br.eyeDown || 0)));
    const screen = { yaw: (box.yaw[0] + box.yaw[1]) / 2, pitch: (box.pitch[0] + box.pitch[1]) / 2, eyeDown: box.eyeDown, eyeSide: box.eyeSide };
    return { box, flip, screen, same: moved < 6 };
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
    constructor(cfg) { this.cfg = cfg; this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = null; this.lastBad = null; this.phones = 0; }
    feed(t, state) {
      if (this.lastScreen === null) this.lastScreen = t;
      if (state === "screen") this.lastScreen = t;
      if (state === "writing" && this.cfg.glance_min > 0 && t - this.lastScreen > this.cfg.glance_min * 60) state = "looking_down";
      const ok = state === "screen" || state === "writing";
      let ended = null;
      if (ok) {
        if (this.alarm) ended = { kind: this.kind, seconds: Math.round(t - this.badSince) };
        else if (this.badSince !== null && this.lastBad - this.badSince >= GLANCE) ended = { kind: "glance", seconds: Math.round(t - this.badSince) };
        this.badSince = null; this.kind = null; this.alarm = false; this.phones = 0;
      } else {
        if (this.badSince === null) { this.badSince = t; this.kind = state; this.phones = 0; }
        this.lastBad = t;
        // the most specific reason wins until the alarm starts, but a lapse that began as something else is only
        // called "phone" once a phone has been read twice in it (one stray detection must not rename it)
        if (state === "phone") this.phones += 1;
        if (!this.alarm && state === "phone" && this.phones >= 2) this.kind = "phone";
        if (!this.alarm && t - this.badSince >= this.cfg.grace_s) this.alarm = true;
      }
      return { alarm: this.alarm, kind: this.kind, ended };
    }
    reset(t) { this.badSince = null; this.kind = null; this.alarm = false; this.lastScreen = t; this.phones = 0; }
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

  // Smooth a stream of readings: the median of the last n poses, and the k-th highest phone score of the last
  // phoneN frames (so a phone has to show in k of them), so one odd frame neither starts nor stops anything.
  class Smoother {
    constructor(n = 5, phoneN = n, k = 2) { this.n = n; this.phoneN = phoneN; this.k = k; this.buf = []; this.ph = []; }
    push(s) {
      this.buf.push(s);
      if (this.buf.length > this.n) this.buf.shift();
      this.ph.push(s.phone || 0);
      if (this.ph.length > this.phoneN) this.ph.shift();
      const faces = this.buf.filter((b) => b.face);
      const med = (k) => { const v = faces.map((b) => b[k] || 0).sort((a, b) => a - b); return v[Math.floor(v.length / 2)]; };
      const face = faces.length * 2 > this.buf.length;
      const out = { face, yaw: 0, pitch: 0, eyeDown: 0, eyeSide: 0 };
      if (face) for (const k of ["yaw", "pitch", "eyeDown", "eyeSide"]) out[k] = med(k);
      out.phone = this.ph.slice().sort((a, b) => b - a)[Math.min(this.k - 1, this.ph.length - 1)];
      return out;
    }
  }

  const api = { classify, offsets, boxFromCorners, Monitor, Smoother, poseFromMatrix, eyesFromBlendshapes, DEFAULT_DESK_DROP, DEFAULT_EDGE, EYE_DEG, GLANCE };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.FocusLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
