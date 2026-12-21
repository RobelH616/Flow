// Chrome transitions (Web Animations API) on the hub's chrome: panels, the tutor bubble, outline sheets. Same curve
// and length as OpenMAIC's CHROME_EASE / CHROME_DURATION (lib/edit/transitions.ts, MIT @36aa75eb;
// THIRD_PARTY/OpenMAIC-LICENSE), read from the --chrome-ease / --f-chrome-ease custom properties (WAAPI can't take
// var()). Nothing moves with prefers-reduced-motion or with Flow's "Motion" setting off.
(function () {
  "use strict";
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || localStorage.getItem("flow-motion") === "false";
  const ease = () => { const cs = getComputedStyle(document.body);
    return (cs.getPropertyValue("--f-chrome-ease") || cs.getPropertyValue("--chrome-ease")).trim() || "cubic-bezier(0.22, 1, 0.36, 1)"; };
  const FROM = { up: "translateY(8px)", down: "translateY(-8px)", right: "translateX(16px)", scale: "scale(.92)" };
  function enter(el, from = "up", ms = 280) {
    if (!el || calm() || !el.animate) return null;
    try { return el.animate([{ opacity: 0, transform: FROM[from] || FROM.up }, { opacity: 1, transform: "none" }], { duration: ms, easing: ease() }); }
    catch (e) { return null; }
  }
  function leave(el, to = "up", ms = 200) {   // resolves when done (at once when calm)
    if (!el || calm() || !el.animate) return Promise.resolve();
    try { const a = el.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: FROM[to] || FROM.up }], { duration: ms, easing: ease() }); return a.finished.catch(() => {}); }
    catch (e) { return Promise.resolve(); }
  }
  window.uiMotion = { enter, leave, calm };
})();
