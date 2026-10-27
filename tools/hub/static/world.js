// The growing world, drawn as monochrome line art in the site's own colours (ink on panel, so it follows light and
// dark mode). It grows with the level (tools/game.py): seed → sprout → sapling → tree → grove → forest → village →
// town → city → civilisation → space age. Same seed = same world, so what was there yesterday is still there.
(function () {
  const W = 1200, H = 240, G = 200;   // G: the ground line

  function rng(seed) {   // mulberry32: deterministic layout
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const f = (n) => n.toFixed(1);

  // classes (style.css): wo = outlined shape filled with the panel colour, ws = stroke only, wf = solid ink, wm = faint line
  const tree = (x, s, r) => {
    const h = 70 * s, rad = 24 * s;
    return `<g class="w-sway" style="transform-origin:${f(x)}px ${G}px;animation-delay:${f(-r() * 6)}s">
      <path class="ws" d="M${f(x)},${G} V${f(G - h)}"/><path class="ws" d="M${f(x)},${f(G - h * 0.55)} l${f(-10 * s)},${f(-12 * s)} M${f(x)},${f(G - h * 0.7)} l${f(9 * s)},${f(-10 * s)}"/>
      <circle class="wo" cx="${f(x)}" cy="${f(G - h - rad * 0.4)}" r="${f(rad)}"/></g>`;
  };
  const pine = (x, s, r) => `<g class="w-sway" style="transform-origin:${f(x)}px ${G}px;animation-delay:${f(-r() * 6)}s">
      <path class="ws" d="M${f(x)},${G} V${f(G - 12 * s)}"/><path class="wo" d="M${f(x - 18 * s)},${f(G - 12 * s)} L${f(x)},${f(G - 80 * s)} L${f(x + 18 * s)},${f(G - 12 * s)} Z"/></g>`;
  const house = (x, s, night, r) => {
    const w = 34 * s, h = 24 * s, lit = night && r() > 0.3;
    return `<g><rect class="wo" x="${f(x - w / 2)}" y="${f(G - h)}" width="${f(w)}" height="${f(h)}"/>
      <path class="wo" d="M${f(x - w / 2 - 4 * s)},${f(G - h)} L${f(x)},${f(G - h - 18 * s)} L${f(x + w / 2 + 4 * s)},${f(G - h)} Z"/>
      <rect class="${lit ? "wf" : "ws"}" x="${f(x - 4 * s)}" y="${f(G - h + 7 * s)}" width="${f(8 * s)}" height="${f(7 * s)}"/></g>`;
  };
  const tower = (x, w, h, night, r, top) => {
    let wins = "";
    for (let y = G - h + 10; y < G - 10; y += 14) for (let wx = x + 6; wx < x + w - 8; wx += 10)
      if (r() > 0.45) wins += `<rect class="${night && r() > 0.4 ? "wf" : "wm"}" x="${f(wx)}" y="${f(y)}" width="4" height="6"/>`;
    const cap = top === "spire" ? `<path class="ws" d="M${f(x + w / 2)},${f(G - h)} v${f(-h * 0.25)}"/>`
      : top === "dome" ? `<path class="wo" d="M${f(x)},${f(G - h)} a${f(w / 2)},${f(w / 2)} 0 0 1 ${f(w)},0 Z"/>` : "";
    return `<g>${cap}<rect class="wo" x="${f(x)}" y="${f(G - h)}" width="${f(w)}" height="${f(h)}"/>${wins}</g>`;
  };

  function scene(g, hour) {
    const stage = g.stage, p = Math.max(0, Math.min(1, g.stage_progress)), r = rng(20261027);
    const night = hour < 6.5 || hour >= 19.5;
    const out = [];
    // sky: a sun or moon on its arc, a few stars at night
    const t = night ? ((hour + 24 - 19.5) % 24) / 11 : (hour - 6.5) / 13;
    const sx = 80 + t * (W - 160), sy = 125 - Math.sin(Math.PI * t) * 65;
    out.push(night ? `<circle class="ws" cx="${f(sx)}" cy="${f(sy)}" r="13"/><circle class="wp" cx="${f(sx + 6)}" cy="${f(sy - 3)}" r="11"/>`
      : `<circle class="ws" cx="${f(sx)}" cy="${f(sy)}" r="14"/>${[0, 45, 90, 135, 180, 225, 270, 315].map((a) => { const c = Math.cos(a * Math.PI / 180), s = Math.sin(a * Math.PI / 180);
          return `<path class="ws" d="M${f(sx + c * 20)},${f(sy + s * 20)} L${f(sx + c * 26)},${f(sy + s * 26)}"/>`; }).join("")}`);
    for (let k = 0; k < 40; k++) { const x = r() * W, y = 50 + r() * 110, rad = 0.6 + r() * 0.8, d = r() * 4;
      if (night) out.push(`<circle class="wf w-twinkle" cx="${f(x)}" cy="${f(y)}" r="${f(rad)}" style="animation-delay:${f(-d)}s"/>`); }
    // distant hills as a faint line, then the ground
    out.push(`<path class="wm" d="M0,${G - 40} Q200,${G - 90} 420,${G - 50} T820,${G - 60} T1200,${G - 45}"/>`);
    out.push(`<path class="ws" d="M0,${G} H${W}"/>`);
    for (let k = 0; k < 12; k++) { const x = r() * W; out.push(`<path class="wm" d="M${f(x)},${f(G + 10 + r() * 22)} h${f(8 + r() * 10)}"/>`); }

    const cx = W / 2;
    if (stage === 0) {
      out.push(`<path class="wo" d="M${cx - 90},${G} q90,-34 180,0 Z"/><ellipse class="wo w-pulse" cx="${cx}" cy="${G - 18}" rx="${f(11 + p * 4)}" ry="${f(8 + p * 3)}"/>`);
      if (p > 0.3) out.push(`<path class="ws" d="M${cx + 4},${G - 25} q3,${f(-8 - p * 14)} 12,${f(-12 - p * 16)}"/>`);
    } else if (stage === 1) {
      const s = 1.2 + p;
      out.push(`<g class="w-sway" style="transform-origin:${cx}px ${G}px"><path class="ws" d="M${cx},${G} C${cx - 2},${f(G - 20 * s)} ${cx + 3},${f(G - 30 * s)} ${cx},${f(G - 42 * s)}"/>
        <path class="wo" d="M${cx},${f(G - 28 * s)} c${f(-16 * s)},${f(-14 * s)} ${f(-28 * s)},${f(-4 * s)} ${f(-30 * s)},${f(2 * s)} c${f(12 * s)},${f(6 * s)} ${f(24 * s)},${f(2 * s)} ${f(30 * s)},${f(-2 * s)}Z"/>
        <path class="wo" d="M${cx},${f(G - 38 * s)} c${f(16 * s)},${f(-14 * s)} ${f(28 * s)},${f(-4 * s)} ${f(30 * s)},${f(2 * s)} c${f(-12 * s)},${f(6 * s)} ${f(-24 * s)},${f(2 * s)} ${f(-30 * s)},${f(-2 * s)}Z"/></g>`);
    } else if (stage <= 3) {
      out.push(tree(cx, stage === 2 ? 0.7 + p * 0.3 : 1.1 + p * 0.4, r));
    } else if (stage <= 5) {
      const n = stage === 4 ? Math.round(3 + p * 6) : Math.round(12 + p * 18);
      const others = [];
      for (let k = 0; k < n; k++) {
        const side = k % 2 ? 1 : -1, x = cx + side * (70 + r() * (stage === 4 ? 320 : 540)), s = 0.5 + r() * 0.6;
        others.push(r() > 0.5 ? tree(x, s, r) : pine(x, s, r));
      }
      out.push(...others, tree(cx, 1.4, r));
    } else if (stage <= 7) {
      for (let k = 0; k < 10; k++) { const x = k < 5 ? 20 + r() * 220 : W - 20 - r() * 220; out.push(pine(x, 0.6 + r() * 0.5, r)); }
      if (stage === 7) out.push(tower(cx - 16, 32, 110, night, r, "spire"));
      const n = stage === 6 ? Math.round(3 + p * 6) : Math.round(10 + p * 10);
      for (let k = 0; k < n; k++) out.push(house(cx - 300 + (k % 10) * 66 + r() * 10, 0.9 + r() * 0.4, night, r));
    } else {
      const big = stage - 8, maxH = [110, 140, 150][big], n = Math.round(12 + p * 8 + big * 6);
      if (big >= 2) out.push(`<ellipse class="wm" cx="${cx}" cy="70" rx="${f(420 * (0.5 + p * 0.5))}" ry="22"/>`);
      for (let k = 0; k < n; k++) {
        const w = 28 + r() * 30, x = k * (W / n) + r() * 10, h = (50 + r() * (maxH - 40)) * (0.75 + p * 0.25);
        out.push(tower(x, w, h, night, r, big >= 1 ? (r() > 0.75 ? "spire" : r() > 0.85 ? "dome" : "") : ""));
      }
      if (big >= 2) out.push(`<g class="w-rocket" style="transform-origin:${W - 60}px ${G}px"><path class="wo" d="M${W - 68},${G} v-46 q8,-26 16,0 v46 z"/><path class="ws" d="M${W - 68},${G - 14} l-8,14 M${W - 52},${G - 14} l8,14"/></g>`);
    }
    return out.join("");
  }

  window.worldSVG = function (g, { hour = new Date().getHours() + new Date().getMinutes() / 60, cls = "" } = {}) {
    return `<svg class="world ${cls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMax slice" role="img" aria-label="Your world: ${g.stage_name}, level ${g.level}">${scene(g, hour)}</svg>`;
  };
})();
