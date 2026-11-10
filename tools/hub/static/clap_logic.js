// Hearing a double clap, with no microphone or clock in it, so it can be tested on recorded level traces
// (tools/hub/clap_cases.json, run by tools/hub/test_focus_logic.py through node).
//
// Feed it the loudest sample (0..1) of each short frame of audio, with the time in milliseconds:
//   const d = new ClapLogic.Detector(); if (d.feed(tMs, peak)) { ...two claps... }
// A clap is a sudden jump (from under a third of its height in one frame) well above the room's recent level that
// dies away within about 80 ms.
// Speech, music, typing and a slammed door are all either too quiet, too gradual or too long, and beeps are a single tone. Two claps between
// 150 and 700 ms apart fire it once; then it rests for a second and a half so applause or its own chime can't re-fire it.
(function (root) {
  const CFG = { min_peak: 0.25, over_floor: 6, attack: 0.3, decay_ms: 80, decay_to: 0.35, gap_min: 150, gap_max: 700, rest_ms: 1500, floor_half_ms: 1500 };

  class Detector {
    constructor(cfg) {
      this.cfg = { ...CFG, ...(cfg || {}) };
      this.floor = 0.01; this.last = null; this.prev = 0; this.rising = null; this.claps = []; this.restUntil = 0;
    }
    // broad: is this frame's sound spread across the spectrum (a clap) rather than a pure tone (a beep, a notification)?
    feed(t, peak, broad = true) {
      const c = this.cfg;
      const dt = this.last === null ? 10 : Math.max(1, t - this.last);
      this.last = t;
      let fired = false;
      if (this.rising) {
        // a burst is under way: it is a clap only if it has died away quickly
        const r = this.rising;
        r.top = Math.max(r.top, peak);
        if (peak > r.top * c.decay_to && !broad) r.tonal = true;     // a beep starts with a click but then rings as one tone
        if (peak <= r.top * c.decay_to) {
          if (t - r.t <= c.decay_ms && !r.tonal) {
            if (t < this.restUntil) this.restUntil = t + c.rest_ms;     // still clapping after it fired (applause): keep resting
            else {
              this.claps = this.claps.filter((x) => r.t - x <= c.gap_max);
              if (this.claps.length && r.t - this.claps[this.claps.length - 1] >= c.gap_min) { fired = true; this.claps = []; this.restUntil = t + c.rest_ms; }
              else this.claps.push(r.t);
            }
          }
          this.rising = null;
        } else if (t - r.t > c.decay_ms) { this.rising = null; this.claps = []; this.sustained = true; }   // too long: speech, music, a door
      } else if (this.sustained) {
        if (peak < Math.max(c.min_peak * 0.5, this.floor * 2)) this.sustained = false;       // wait for the noise to end
      } else if (peak >= c.min_peak && peak >= this.floor * c.over_floor && this.prev <= peak * c.attack && broad) {
        this.rising = { t, top: peak };
      }
      // the room's level: follows quiet quickly and loud slowly, and ignores the burst being judged
      if (!this.rising) { const k = Math.pow(0.5, dt / c.floor_half_ms); this.floor = Math.max(0.003, peak < this.floor ? peak * 0.3 + this.floor * 0.7 : this.floor * k + peak * (1 - k)); }
      this.prev = peak;
      return fired;
    }
  }

  const api = { Detector, CFG };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ClapLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
