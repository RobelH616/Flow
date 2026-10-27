// The growing world: a quiet monochrome landscape in the site's own colours (tones mixed from --ink into --panel, so it
// follows light and dark mode). Layered hills for depth, silhouettes in front, and still water that mirrors them.
// It grows with the level (tools/game.py): seed → sprout → sapling → tree → grove → forest → village → town → city →
// civilisation → space age. The layout is seeded, so what was there yesterday is still there today.
(function () {
  const W = 1200, H = 240, G = 182;   // G: the shoreline; below it is water with the reflection

  function rng(seed) {   // mulberry32: deterministic layout
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const f = (n) => n.toFixed(1);
  let uid = 0;

  // tone classes (style.css): t1 faintest … t3 strongest, k = full ink, hole/lit = the panel colour (windows)
  const sway = (x, body, r) => `<g class="w-sway" style="transform-origin:${f(x)}px ${G}px;animation-delay:${f(-r() * 7)}s">${body}</g>`;
  const tree = (x, s, r, tone = "k") => {
    const h = 46 * s, c = G - h;
    const blobs = [[0, -10, 17], [-12, -2, 13], [12, -1, 13], [-6, -19, 12], [7, -18, 12], [0, 4, 11]]
      .map(([dx, dy, rad]) => `<circle cx="${f(x + dx * s)}" cy="${f(c + dy * s)}" r="${f(rad * s)}"/>`).join("");
    return sway(x, `<g class="${tone}"><path d="M${f(x - 1.6 * s)},${G} L${f(x - 0.8 * s)},${f(c)} L${f(x + 0.8 * s)},${f(c)} L${f(x + 1.6 * s)},${G}Z"/>${blobs}</g>`, r);
  };
  const pine = (x, s, r, tone = "k") => sway(x, `<g class="${tone}"><rect x="${f(x - 1.2 * s)}" y="${f(G - 8 * s)}" width="${f(2.4 * s)}" height="${f(8 * s)}"/>
      <path d="M${f(x)},${f(G - 62 * s)} L${f(x + 9 * s)},${f(G - 40 * s)} L${f(x + 5 * s)},${f(G - 40 * s)} L${f(x + 14 * s)},${f(G - 22 * s)} L${f(x + 8 * s)},${f(G - 22 * s)} L${f(x + 17 * s)},${f(G - 6 * s)} L${f(x - 17 * s)},${f(G - 6 * s)} L${f(x - 8 * s)},${f(G - 22 * s)} L${f(x - 14 * s)},${f(G - 22 * s)} L${f(x - 5 * s)},${f(G - 40 * s)} L${f(x - 9 * s)},${f(G - 40 * s)}Z"/></g>`, r);
  const house = (x, s, night, r, tone = "k") => {
    const w = 26 * s, h = 17 * s, lit = night ? r() > 0.25 : false;
    return `<g class="${tone}"><path d="M${f(x - w / 2)},${G} V${f(G - h)} L${f(x)},${f(G - h - 13 * s)} L${f(x + w / 2)},${f(G - h)} V${G}Z"/>
      <rect x="${f(x + w * 0.18)}" y="${f(G - h - 12 * s)}" width="${f(3.5 * s)}" height="${f(8 * s)}"/></g>
      <rect class="${lit ? "lit" : "hole"}" x="${f(x - 3 * s)}" y="${f(G - h + 4 * s)}" width="${f(6 * s)}" height="${f(5 * s)}"/>`;
  };
  const tower = (x, w, h, night, r, tone, top) => {
    let wins = "";
    if (tone === "k") for (let y = G - h + 7; y < G - 6; y += 9) for (let wx = x + 4; wx < x + w - 5; wx += 6)
      if (r() > (night ? 0.55 : 0.8)) wins += `<rect class="${night ? "lit" : "hole"}" x="${f(wx)}" y="${f(y)}" width="2.4" height="3.6"/>`;
    const cap = top === "spire" ? `<path d="M${f(x + w / 2 - 1.5)},${f(G - h)} L${f(x + w / 2)},${f(G - h - h * 0.3)} L${f(x + w / 2 + 1.5)},${f(G - h)}Z"/>`
      : top === "dome" ? `<path d="M${f(x)},${f(G - h)} a${f(w / 2)},${f(w / 2.2)} 0 0 1 ${f(w)},0Z"/>`
      : top === "step" ? `<rect x="${f(x + w * 0.2)}" y="${f(G - h - 8)}" width="${f(w * 0.6)}" height="8"/>` : "";
    return `<g class="${tone}">${cap}<rect x="${f(x)}" y="${f(G - h)}" width="${f(w)}" height="${f(h)}"/></g>${wins}`;
  };
  const ridge = (r, base, amp, n, cls) => {   // a smooth hill line, filled down to the shore
    const pts = Array.from({ length: n + 1 }, (_, i) => [i * W / n, base - amp * (0.35 + r() * 0.65)]);
    let d = `M0,${G} L0,${f(pts[0][1])}`;
    for (let i = 1; i < pts.length; i++) { const [px, py] = pts[i - 1], [x, y] = pts[i]; d += ` C${f(px + (x - px) / 2)},${f(py)} ${f(px + (x - px) / 2)},${f(y)} ${f(x)},${f(y)}`; }
    return `<path class="${cls}" d="${d} L${W},${G}Z"/>`;
  };

  function scene(g, hour) {
    const stage = g.stage, p = Math.max(0, Math.min(1, g.stage_progress)), r = rng(20261027), id = `w${++uid}`;
    const night = hour < 6.5 || hour >= 19.5;
    const sky = [], land = [], obj = [];
    // sky: sun (a soft disc) or a crescent moon on its arc; stars at night; a few birds by day once there are trees
    const t = night ? ((hour + 24 - 19.5) % 24) / 11 : (hour - 6.5) / 13;
    const sx = 90 + t * (W - 180), sy = 112 - Math.sin(Math.PI * t) * 66;
    const stars = Array.from({ length: 70 }, () => [r() * W, 8 + r() * 120, 0.4 + r() * 0.9, r() * 5, 0.25 + r() * 0.6]);
    if (night) {
      stars.forEach(([x, y, rad, d, o]) => sky.push(`<circle class="k w-twinkle" cx="${f(x)}" cy="${f(y)}" r="${f(rad)}" style="animation-delay:${f(-d)}s;opacity:${f(o)}"/>`));
      sky.push(`<circle class="t1" cx="${f(sx)}" cy="${f(sy)}" r="30"/><path class="moon" d="M${f(sx + 4)},${f(sy - 13)} a13,13 0 1,0 9,22 a10,10 0 1,1 -9,-22Z"/>`);
    } else {
      sky.push(`<circle class="t1" cx="${f(sx)}" cy="${f(sy)}" r="34"/><circle class="t2" cx="${f(sx)}" cy="${f(sy)}" r="19"/><circle class="k" cx="${f(sx)}" cy="${f(sy)}" r="12"/>`);
      if (stage >= 3) for (let k = 0; k < 3; k++) { const bx = 200 + r() * 700, by = 30 + r() * 50;
        sky.push(`<path class="ks w-bird" style="animation-delay:${f(-k * 9)}s" d="M${f(bx)},${f(by)} q4,-4 8,0 q4,-4 8,0"/>`); }
    }
    if (stage >= 10) { const rx = 330 + p * 140;
      sky.push(`<ellipse class="ts" cx="${W / 2}" cy="58" rx="${f(rx)}" ry="16"/>
      <circle class="k" r="3"><animateMotion dur="36s" repeatCount="indefinite" path="M${f(W / 2 - rx)},58 a${f(rx)},16 0 1,0 ${f(2 * rx)},0 a${f(rx)},16 0 1,0 ${f(-2 * rx)},0"/></circle>`); }
    // land: far ridge, near ridge
    land.push(ridge(r, G - 48, 52, 5, "t1"), ridge(r, G - 14, 30, 7, "t2"));

    const cx = W / 2;
    if (stage === 0) {
      obj.push(`<path class="t3" d="M${cx - 70},${G} C${cx - 40},${G - 16} ${cx + 40},${G - 16} ${cx + 70},${G}Z"/><ellipse class="k w-pulse" cx="${cx}" cy="${G - 13}" rx="${f(7 + p * 3)}" ry="${f(5 + p * 2)}"/>`);
      if (p > 0.3) obj.push(`<path class="ks" d="M${cx + 3},${G - 17} q2,${f(-6 - p * 10)} 9,${f(-9 - p * 12)}"/>`);
    } else if (stage === 1) {
      const s = 1.1 + p * 0.9;
      obj.push(`<path class="t3" d="M${cx - 60},${G} C${cx - 30},${G - 10} ${cx + 30},${G - 10} ${cx + 60},${G}Z"/>`
        + sway(cx, `<path class="ks" d="M${cx},${G - 4} C${cx - 2},${f(G - 20 * s)} ${cx + 2},${f(G - 28 * s)} ${cx},${f(G - 38 * s)}"/>
        <path class="k" d="M${cx},${f(G - 26 * s)} c${f(-14 * s)},${f(-12 * s)} ${f(-26 * s)},${f(-3 * s)} ${f(-28 * s)},${f(2 * s)} c${f(10 * s)},${f(5 * s)} ${f(22 * s)},${f(2 * s)} ${f(28 * s)},${f(-2 * s)}Z"/>
        <path class="k" d="M${cx},${f(G - 35 * s)} c${f(14 * s)},${f(-12 * s)} ${f(26 * s)},${f(-3 * s)} ${f(28 * s)},${f(2 * s)} c${f(-10 * s)},${f(5 * s)} ${f(-22 * s)},${f(2 * s)} ${f(-28 * s)},${f(-2 * s)}Z"/>`, r));
    } else if (stage <= 3) {
      if (stage === 3) obj.push(tree(cx - 210, 0.45, r, "t3"), pine(cx + 230, 0.55, r, "t3"));
      obj.push(tree(cx, stage === 2 ? 0.75 + p * 0.3 : 1.2 + p * 0.45, r));
    } else if (stage <= 5) {
      const n = stage === 4 ? Math.round(4 + p * 6) : Math.round(14 + p * 20), back = [], front = [];
      for (let k = 0; k < n; k++) {
        const side = k % 2 ? 1 : -1, x = cx + side * (60 + r() * (stage === 4 ? 330 : 560)), s = 0.45 + r() * 0.65, far = s < 0.75;
        (far ? back : front).push(r() > 0.5 ? tree(x, s, r, far ? "t3" : "k") : pine(x, s, r, far ? "t3" : "k"));
      }
      obj.push(...back, tree(cx, 1.45, r), ...front);
    } else if (stage <= 7) {
      for (let k = 0; k < 12; k++) { const x = k < 6 ? 15 + r() * 230 : W - 15 - r() * 230; obj.push(pine(x, 0.5 + r() * 0.55, r, r() > 0.5 ? "t3" : "k")); }
      if (stage === 7) obj.push(tower(cx + 140, 30, 34, night, r, "t3", "dome"), tower(cx - 9, 18, 84, night, r, "k", "spire"));
      const n = stage === 6 ? Math.round(4 + p * 6) : Math.round(11 + p * 9);
      for (let k = 0; k < n; k++) { const x = cx - 320 + (k % 11) * 60 + r() * 12; if (Math.abs(x - cx) > 14) obj.push(house(x, 0.85 + r() * 0.45, night, r, k % 3 === 2 ? "t3" : "k")); }
    } else {
      const big = stage - 8, maxH = [92, 118, 130][big], nb = Math.round(16 + p * 8 + big * 6), nf = Math.round(10 + p * 6 + big * 4);
      for (let k = 0; k < nb; k++) { const w = 18 + r() * 24, x = k * (W / nb) - 6 + r() * 12; obj.push(tower(x, w, (40 + r() * (maxH + 20)) * (0.8 + p * 0.2), night, r, "t3", big >= 1 && r() > 0.7 ? "spire" : "")); }
      for (let k = 0; k < nf; k++) { const w = 22 + r() * 26, x = 20 + k * ((W - 60) / nf) + r() * 18;
        obj.push(tower(x, w, (28 + r() * maxH * 0.75) * (0.8 + p * 0.2), night, r, "k", big >= 1 ? ["spire", "dome", "step", ""][Math.floor(r() * 4)] : r() > 0.7 ? "step" : "")); }
      if (big >= 2) obj.push(`<g class="w-rocket" style="transform-origin:${W - 70}px ${G}px"><path class="k" d="M${W - 76},${G} v-34 q6,-22 12,0 v34z M${W - 76},${G - 10} l-7,10 h7z M${W - 64},${G - 10} l7,10 h-7z"/></g>`);
    }
    // water: the land and everything on it, mirrored and faded below the shoreline, with a few ripples
    const ripples = Array.from({ length: 9 }, () => { const x = r() * W, y = G + 8 + r() * (H - G - 12), w = 30 + r() * 120;
      return `<path class="rip" d="M${f(x)},${f(y)} h${f(w)}"/>`; }).join("");
    return `<defs><clipPath id="${id}w"><rect x="0" y="${G}" width="${W}" height="${H - G}"/></clipPath>
        <linearGradient id="${id}f" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".3"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
        <mask id="${id}m"><rect x="0" y="${G}" width="${W}" height="${H - G}" fill="url(#${id}f)"/></mask></defs>
      <g>${sky.join("")}</g><g>${land.join("")}${obj.join("")}</g>
      <g clip-path="url(#${id}w)" mask="url(#${id}m)"><g transform="translate(0 ${2 * G}) scale(1 -1)">${land.join("")}${obj.join("")}</g></g>
      <path class="shore" d="M0,${G} H${W}"/>${ripples}`;
  }

  window.worldSVG = function (g, { hour = new Date().getHours() + new Date().getMinutes() / 60, cls = "" } = {}) {
    return `<svg class="world ${cls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMax slice" role="img" aria-label="Your world: ${g.stage_name}, level ${g.level}">${scene(g, hour)}</svg>`;
  };
})();
