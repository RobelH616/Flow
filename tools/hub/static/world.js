// The growing world: a hand-drawn SVG landscape that grows with the student's level (tools/game.py).
// Seed → sprout → sapling → tree → grove → forest → village → town → city → civilisation → space age.
// The sky follows the real clock (dawn, day, dusk, night with stars and lit windows). Same seed = same world,
// so what you built yesterday is still there today; new things appear as XP grows.
(function () {
  const W = 1200, H = 520, GROUND = 400;
  let NIGHT = 0;   // 0 day … 1 night, set per scene; darkens plants and walls

  function rng(seed) {   // mulberry32: deterministic, so the world doesn't reshuffle on every load
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const lerp = (a, b, t) => a + (b - a) * t;
  const mix = (c1, c2, t) => {
    const p = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
    const [a, b] = [p(c1), p(c2)];
    return "#" + a.map((v, i) => Math.round(lerp(v, b[i], t)).toString(16).padStart(2, "0")).join("");
  };

  // sky by hour: [top, horizon, ground tint, is night]
  function sky(hour) {
    const keys = [
      [0, "#0b1026", "#1d2450", "#16301f", 1], [5, "#1b1f4a", "#6b4a7a", "#1f3a26", 0.8], [6.5, "#f3a37c", "#ffd9a8", "#3f6b3a", 0.1],
      [9, "#5aa7e6", "#bfe3f7", "#4c8a43", 0], [16, "#4f9be0", "#cfeaf7", "#4c8a43", 0], [18.5, "#e9795a", "#ffc58a", "#3d6a36", 0.15],
      [20, "#3a2d63", "#a5587a", "#24452a", 0.6], [21.5, "#0e1430", "#232a58", "#16301f", 1], [24, "#0b1026", "#1d2450", "#16301f", 1]];
    let i = 0; while (keys[i + 1][0] <= hour) i++;
    const [h0, t0, z0, g0, n0] = keys[i], [h1, t1, z1, g1, n1] = keys[i + 1];
    const t = (hour - h0) / (h1 - h0);
    return { top: mix(t0, t1, t), hor: mix(z0, z1, t), grass: mix(g0, g1, t), night: lerp(n0, n1, t) };
  }

  // ------------------------------------------------------------ drawing pieces (each returns an SVG string)
  const tree = (x, y, s, r, opts = {}) => {
    const hue = opts.hue ?? (95 + r() * 40), dark = (opts.dark ?? 0) + NIGHT * 20, sway = opts.sway !== false;
    const l = (v) => `hsl(${hue},${45 + r() * 15}%,${Math.max(8, v - dark)}%)`;
    const trunk = `<path d="M${x - 4 * s},${y} Q${x - 2 * s},${y - 30 * s} ${x - 1.5 * s},${y - 55 * s} L${x + 1.5 * s},${y - 55 * s} Q${x + 2 * s},${y - 30 * s} ${x + 4 * s},${y} Z" fill="hsl(25,35%,${Math.max(8, 26 - dark)}%)"/>`;
    const blobs = [[0, -70, 26], [-18, -58, 20], [18, -58, 20], [-10, -84, 18], [12, -82, 17], [0, -96, 13]]
      .map(([dx, dy, rad], k) => `<circle cx="${x + dx * s}" cy="${y + dy * s}" r="${rad * s}" fill="${l(k % 2 ? 34 : 40)}"/>`).join("");
    const shine = `<circle cx="${x - 8 * s}" cy="${y - 80 * s}" r="${9 * s}" fill="hsl(${hue},60%,${Math.max(10, 55 - dark)}%)" opacity=".55"/>`;
    return `<g class="${sway ? "w-sway" : ""}" style="transform-origin:${x}px ${y}px;animation-delay:${(-r() * 6).toFixed(2)}s">${trunk}${blobs}${shine}</g>`;
  };
  const pine = (x, y, s, r, dark = 0) => {
    dark += NIGHT * 14;
    const c = (v) => `hsl(${140 + r() * 20},40%,${Math.max(7, v - dark)}%)`;
    return `<g class="w-sway" style="transform-origin:${x}px ${y}px;animation-delay:${(-r() * 6).toFixed(2)}s"><rect x="${x - 3 * s}" y="${y - 14 * s}" width="${6 * s}" height="${14 * s}" fill="hsl(25,30%,${Math.max(8, 22 - dark)}%)"/>
      ${[0, 1, 2].map((k) => `<path d="M${x - (26 - k * 6) * s},${y - (12 + k * 22) * s} L${x},${y - (52 + k * 22) * s} L${x + (26 - k * 6) * s},${y - (12 + k * 22) * s} Z" fill="${c(30 - k * 3)}"/>`).join("")}</g>`;
  };
  const sprout = (x, y, s) => `<g class="w-sway" style="transform-origin:${x}px ${y}px">
      <path d="M${x},${y} C${x - 2},${y - 20 * s} ${x + 3},${y - 30 * s} ${x},${y - 42 * s}" stroke="#4f9a3a" stroke-width="${3 * s}" fill="none" stroke-linecap="round"/>
      <path d="M${x},${y - 30 * s} C${x - 22 * s},${y - 44 * s} ${x - 30 * s},${y - 30 * s} ${x - 30 * s},${y - 26 * s} C${x - 18 * s},${y - 22 * s} ${x - 6 * s},${y - 26 * s} ${x},${y - 30 * s}Z" fill="#6cc04a"/>
      <path d="M${x},${y - 38 * s} C${x + 22 * s},${y - 54 * s} ${x + 32 * s},${y - 40 * s} ${x + 32 * s},${y - 36 * s} C${x + 18 * s},${y - 30 * s} ${x + 6 * s},${y - 34 * s} ${x},${y - 38 * s}Z" fill="#7fd257"/></g>`;
  const flower = (x, y, r) => { const c = ["#ff7aa8", "#ffd34d", "#b48cff", "#ff9f5a", "#ffffff"][Math.floor(r() * 5)];
    return `<g><line x1="${x}" y1="${y}" x2="${x}" y2="${y - 10}" stroke="#3f7d32" stroke-width="1.5"/><circle cx="${x}" cy="${y - 11}" r="3.2" fill="${c}"/><circle cx="${x}" cy="${y - 11}" r="1.2" fill="#ffef9a"/></g>`; };
  const house = (x, y, s, r, night, opts = {}) => {
    const wall = mix(opts.wall || ["#e8d3b0", "#d9b48a", "#f0e2c8", "#c99c74", "#e7c9a4"][Math.floor(r() * 5)], "#1a2235", NIGHT * 0.5);
    const roof = opts.roof || ["#a4473a", "#7a4b35", "#5c6f8a", "#8a3f3f", "#6b5a3a"][Math.floor(r() * 5)];
    const w = 44 * s, h = 30 * s, lit = night > 0.5 && r() > 0.25;
    const win = lit ? "#ffd66b" : "#5a6b80";
    return `<g>${opts.smoke && night < 0.9 ? `<g class="w-smoke"><circle cx="${x + w * 0.3}" cy="${y - h - 30 * s}" r="${5 * s}" fill="#ddd" opacity=".5"/><circle cx="${x + w * 0.32}" cy="${y - h - 44 * s}" r="${7 * s}" fill="#ddd" opacity=".35"/></g>` : ""}
      <rect x="${x + w * 0.22}" y="${y - h - 22 * s}" width="${6 * s}" height="${14 * s}" fill="#6b4b3a"/>
      <rect x="${x - w / 2}" y="${y - h}" width="${w}" height="${h}" fill="${wall}"/>
      <path d="M${x - w / 2 - 5 * s},${y - h} L${x},${y - h - 22 * s} L${x + w / 2 + 5 * s},${y - h} Z" fill="${roof}"/>
      <rect x="${x - 5 * s}" y="${y - 16 * s}" width="${10 * s}" height="${16 * s}" fill="#6b4b3a"/>
      <rect x="${x - w / 2 + 6 * s}" y="${y - h + 8 * s}" width="${9 * s}" height="${8 * s}" fill="${win}" ${lit ? 'class="w-glow"' : ""}/>
      <rect x="${x + w / 2 - 15 * s}" y="${y - h + 8 * s}" width="${9 * s}" height="${8 * s}" fill="${win}" ${lit ? 'class="w-glow"' : ""}/></g>`;
  };
  const building = (x, y, w, h, r, night, opts = {}) => {
    const pal = opts.warm ? ["#c9a27a", "#b98e6a", "#d8c3a5", "#a99a86", "#c7b299"] : ["#8fa3b8", "#a7b6c4", "#7d8fa3", "#b9c2cc", "#6f8196", "#9aa9a0"];
    let col = opts.color || pal[Math.floor(r() * pal.length)];
    if (opts.haze) col = mix(col, opts.sky, opts.haze);
    if (night > 0.5) col = mix(col, "#151c2e", opts.haze ? 0.55 : 0.7);
    let wins = "";
    const cols = Math.max(1, Math.floor(w / 12)), rows = Math.max(1, Math.floor(h / 16));
    for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) {
      const lit = night > 0.5 ? r() > 0.45 : false;
      wins += `<rect x="${x + 4 + i * (w - 8) / cols}" y="${y - h + 6 + j * 16}" width="${Math.max(2, (w - 8) / cols - 4)}" height="8" fill="${lit ? "#ffd66b" : night > 0.5 ? "#2b3550" : "#d9e7f2"}" opacity="${lit ? 0.95 : 0.7}"/>`;
    }
    const top = opts.dome ? `<ellipse cx="${x + w / 2}" cy="${y - h}" rx="${w / 2}" ry="${w / 3}" fill="${opts.domeColor || "#d9c27a"}"/>`
      : opts.spire ? `<path d="M${x + w / 2 - 3},${y - h} L${x + w / 2},${y - h - h * 0.35} L${x + w / 2 + 3},${y - h} Z" fill="#c9d6e3"/><circle cx="${x + w / 2}" cy="${y - h - h * 0.35}" r="2.5" fill="#ff5a5a" class="w-blink"/>` : "";
    return `<g><rect x="${x}" y="${y - h}" width="${w}" height="${h}" fill="${col}"/>${wins}${top}</g>`;
  };
  const tuft = (x, y, r) => { const c = `hsl(${100 + r() * 30},45%,${30 - NIGHT * 16}%)`;
    return `<path d="M${x - 6},${y} q2,-10 4,-14 q0,8 2,14 q2,-12 6,-16 q-2,10 0,16 q3,-8 7,-10 q-3,6 -3,10z" fill="${c}"/>`; };
  const pond = (x, y, w, night) => `<g><ellipse cx="${x}" cy="${y}" rx="${w}" ry="${w * 0.22}" fill="${night > 0.5 ? "#1c3354" : "#6fbde6"}"/>
    <ellipse cx="${x - w * 0.2}" cy="${y - w * 0.04}" rx="${w * 0.45}" ry="${w * 0.06}" fill="#fff" opacity="${night > 0.5 ? 0.15 : 0.45}"/></g>`;
  const stars = (r, n, night) => night < 0.3 ? "" : Array.from({ length: n }, () =>
    `<circle cx="${(r() * W).toFixed(1)}" cy="${(r() * 260).toFixed(1)}" r="${(0.5 + r() * 1.3).toFixed(2)}" fill="#fff" opacity="${(night * (0.4 + r() * 0.6)).toFixed(2)}" class="w-twinkle" style="animation-delay:${(-r() * 4).toFixed(2)}s"/>`).join("");
  const cloud = (x, y, s, op, k) => `<g class="w-cloud" style="animation-duration:${90 + k * 25}s;animation-delay:${-k * 37}s" opacity="${op}">
      <ellipse cx="${x}" cy="${y}" rx="${50 * s}" ry="${16 * s}" fill="#fff"/><ellipse cx="${x - 25 * s}" cy="${y + 4 * s}" rx="${30 * s}" ry="${12 * s}" fill="#fff"/><ellipse cx="${x + 18 * s}" cy="${y - 10 * s}" rx="${28 * s}" ry="${15 * s}" fill="#fff"/></g>`;
  const hills = (r, base, amp, color, n = 7) => {
    let d = `M0,${H} L0,${base}`;
    const pts = Array.from({ length: n + 1 }, (_, i) => [i * W / n, base - r() * amp]);
    pts.forEach(([x, y], i) => { if (i) { const [px, py] = pts[i - 1]; d += ` Q${px + (x - px) / 2},${Math.min(py, y) - amp * 0.3} ${x},${y}`; } });
    return `<path d="${d} L${W},${H} Z" fill="${color}"/>`;
  };

  // ------------------------------------------------------------ the scene for a stage + how far through it
  function scene(g, hour) {
    const stage = g.stage, p = Math.max(0, Math.min(1, g.stage_progress)), sk = sky(hour), night = sk.night;
    const r = rng(20261027);   // the world's seed: fixed, so it grows instead of reshuffling
    NIGHT = night;
    const parts = [];
    // sky, sun or moon on an arc across the day
    const dayT = ((hour - 6) / 13), sunX = lerp(80, W - 80, Math.max(0, Math.min(1, dayT))), sunY = 250 - Math.sin(Math.PI * Math.max(0, Math.min(1, dayT))) * 140;
    const moonT = ((hour + 24 - 19) % 24) / 11, moonX = lerp(80, W - 80, Math.max(0, Math.min(1, moonT))), moonY = 250 - Math.sin(Math.PI * Math.max(0, Math.min(1, moonT))) * 140;
    parts.push(`<defs><linearGradient id="w-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${sk.top}"/><stop offset="1" stop-color="${sk.hor}"/></linearGradient>
      <radialGradient id="w-sun"><stop offset="0" stop-color="#fff7d6"/><stop offset=".35" stop-color="#ffd66b"/><stop offset="1" stop-color="#ffd66b" stop-opacity="0"/></radialGradient>
      <radialGradient id="w-glowg"><stop offset="0" stop-color="#ffe9a0" stop-opacity=".9"/><stop offset="1" stop-color="#ffe9a0" stop-opacity="0"/></radialGradient>
      <linearGradient id="w-ground" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${sk.grass}"/><stop offset="1" stop-color="${mix(sk.grass, "#0d1a10", 0.55)}"/></linearGradient>
      <linearGradient id="w-river" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${night > 0.5 ? "#1c3354" : "#5fb0e0"}"/><stop offset="1" stop-color="${night > 0.5 ? "#2a4a74" : "#8fd0f0"}"/></linearGradient></defs>
      <rect width="${W}" height="${H}" fill="url(#w-sky)"/>`);
    parts.push(stars(r, 140, night));
    if (stage >= 10) {   // orbital ring + satellites
      parts.push(`<ellipse cx="${W / 2}" cy="120" rx="${520 * Math.min(1, 0.4 + p)}" ry="38" fill="none" stroke="${night > 0.5 ? "#9fc4ff" : "#ffffff"}" stroke-width="2.5" opacity=".55"/>
        <circle r="5" fill="#e6f0ff"><animateMotion dur="40s" repeatCount="indefinite" path="M${W / 2 - 520 * Math.min(1, 0.4 + p)},120 a${520 * Math.min(1, 0.4 + p)},38 0 1,0 ${1040 * Math.min(1, 0.4 + p)},0 a${520 * Math.min(1, 0.4 + p)},38 0 1,0 ${-1040 * Math.min(1, 0.4 + p)},0"/></circle>`);
    }
    if (night < 0.7 && dayT > -0.05 && dayT < 1.05) parts.push(`<circle cx="${sunX}" cy="${sunY}" r="90" fill="url(#w-sun)"/><circle cx="${sunX}" cy="${sunY}" r="26" fill="#fff3c4"/>`);
    if (night > 0.3) parts.push(`<g opacity="${night}"><circle cx="${moonX}" cy="${moonY}" r="22" fill="#f4f1e0"/><circle cx="${moonX + 9}" cy="${moonY - 6}" r="20" fill="${sk.top}" opacity=".9"/></g>`);
    for (let k = 0; k < 5; k++) parts.push(cloud(r() * W, 60 + r() * 120, 0.6 + r() * 0.8, night > 0.5 ? 0.12 : 0.85, k));
    // far mountains, hills
    parts.push(hills(r, 300, 110, mix(sk.hor, "#4a5a7a", 0.45), 6));
    parts.push(hills(r, 345, 60, mix(sk.grass, sk.hor, 0.45), 8));
    const far = mix(sk.grass, "#0f2414", 0.25);
    parts.push(`<path d="M0,${GROUND - 10} Q300,${GROUND - 30} 600,${GROUND - 12} T1200,${GROUND - 16} L1200,${H} L0,${H}Z" fill="${far}"/>`);
    parts.push(`<rect x="0" y="${GROUND}" width="${W}" height="${H - GROUND}" fill="url(#w-ground)"/>`);

    const cx = W / 2, back = [], mid = [], front = [];
    if (stage >= 7) {   // a river runs through towns and cities
      back.push(`<path d="M${W * 0.68},${GROUND} C${W * 0.7},${GROUND + 40} ${W * 0.6},${GROUND + 70} ${W * 0.62},${H} L${W * 0.74},${H} C${W * 0.72},${GROUND + 70} ${W * 0.8},${GROUND + 40} ${W * 0.75},${GROUND} Z" fill="url(#w-river)" opacity=".95"/>
        <path d="M${W * 0.63},${GROUND + 34} L${W * 0.79},${GROUND + 34}" stroke="#8b6a4a" stroke-width="7"/><path d="M${W * 0.63},${GROUND + 34} Q${W * 0.71},${GROUND + 14} ${W * 0.79},${GROUND + 34}" stroke="#a5825c" stroke-width="3" fill="none"/>`);
    }
    if (stage <= 5) for (let k = 0; k < 46; k++) front.push(tuft(r() * W, GROUND + 14 + r() * 100, r));
    if (stage >= 3 && stage <= 5) back.push(pond(cx - 330, GROUND + 52, 90, night));
    if (stage === 0) {
      front.push(`<ellipse cx="${cx}" cy="${GROUND + 26}" rx="130" ry="26" fill="#4a3220"/><ellipse cx="${cx}" cy="${GROUND + 18}" rx="104" ry="17" fill="#6e4b30"/>
        <circle cx="${cx}" cy="${GROUND + 6}" r="70" fill="url(#w-glowg)" opacity="${0.3 + p * 0.5}" class="w-pulse"/>
        <ellipse cx="${cx}" cy="${GROUND + 8}" rx="${16 + p * 4}" ry="${11 + p * 3}" fill="#d4a463"/><ellipse cx="${cx - 5}" cy="${GROUND + 4}" rx="5" ry="3" fill="#f1cf94"/>
        ${p > 0.25 ? `<path d="M${cx + 2},${GROUND - 2} q3,-${10 + p * 20} 12,-${14 + p * 22}" stroke="#7fd257" stroke-width="4" fill="none" stroke-linecap="round"/>` : ""}`);
    } else if (stage === 1) {
      front.push(`<ellipse cx="${cx}" cy="${GROUND + 16}" rx="110" ry="20" fill="#5a3d27" opacity=".85"/><circle cx="${cx - 70}" cy="${GROUND + 14}" r="6" fill="#8a8a8a"/><circle cx="${cx + 64}" cy="${GROUND + 18}" r="4" fill="#9a9a9a"/>`
        + sprout(cx, GROUND + 12, 2.4 + p * 1.6));
    } else if (stage === 2) {
      const s = 0.95 + p * 0.45;
      front.push(tree(cx, GROUND + 4, s, r, { hue: 110 }));
      for (let k = 0; k < 4 + p * 6; k++) front.push(flower(cx - 120 + r() * 240, GROUND + 10 + r() * 30, r));
    } else if (stage === 3) {
      front.push(tree(cx, GROUND + 10, 1.6 + p * 0.5, r, { hue: 105 }));
      for (let k = 0; k < 10; k++) front.push(flower(cx - 220 + r() * 440, GROUND + 10 + r() * 50, r));
      if (p > 0.5) front.push(`<g class="w-bird"><path d="M${cx + 150},120 q8,-8 16,0 q8,-8 16,0" stroke="#333" stroke-width="2" fill="none"/></g>`);
    } else if (stage <= 5) {
      const n = stage === 4 ? Math.round(3 + p * 7) : Math.round(12 + p * 26);
      mid.push(tree(cx, GROUND + 8, 1.5, r, { hue: 100 }));
      for (let k = 0; k < n; k++) {
        const side = k % 2 ? 1 : -1, x = cx + side * (90 + r() * (stage === 4 ? 360 : 560)), depth = r();
        (depth < 0.5 ? back : mid).push((r() > 0.45 ? tree : (x2, y2, s2, rr, o) => pine(x2, y2, s2, rr, o?.dark || 0))(x, GROUND - 6 + depth * 30, 0.55 + depth * 0.6, r, { dark: (1 - depth) * 10 }));
      }
      for (let k = 0; k < 18; k++) front.push(flower(r() * W, GROUND + 30 + r() * 70, r));
      if (stage === 5) {
        front.push(`<g class="w-deer"><path d="M${cx + 260},${GROUND + 48} l10,-18 h26 l6,-14 l4,4 l-4,12 v16 m-30,0 v-16 m22,16 v-16" stroke="#6b4a2f" stroke-width="5" fill="none" stroke-linecap="round"/></g>`);
        if (night > 0.4) for (let k = 0; k < 18; k++) front.push(`<circle cx="${r() * W}" cy="${GROUND - 40 + r() * 100}" r="2" fill="#f7ff9a" class="w-firefly" style="animation-delay:${(-r() * 5).toFixed(2)}s"/>`);
      }
    } else if (stage <= 7) {
      // forest framing on both sides, a village (then town) in the clearing
      for (let k = 0; k < 16; k++) { const x = k < 8 ? r() * 260 : W - r() * 260; back.push(pine(x, GROUND - 4 + r() * 20, 0.7 + r() * 0.5, r, 8)); }
      const n = stage === 6 ? Math.round(3 + p * 7) : Math.round(10 + p * 14);
      front.push(`<path d="M${cx - 380},${GROUND + 60} Q${cx},${GROUND + 30} ${cx + 380},${GROUND + 70}" stroke="#b8945f" stroke-width="10" fill="none" opacity=".7"/>`);
      const slots = [];
      for (let k = 0; k < n; k++) { const row = Math.floor(k / 8); slots.push([cx - 300 + (k % 8) * 86 + (row % 2) * 40 + r() * 14, GROUND + 6 + row * 40, 1.05 + row * 0.22]); }
      slots.sort((a, b) => a[1] - b[1]).forEach(([x, y, sc], k) => mid.push(house(x, y, sc + r() * 0.15, r, night, { smoke: k % 3 === 0 })));
      for (let k = 0; k < 7; k++) back.push(`<rect x="${70 + k * 14}" y="${GROUND + 20}" width="9" height="70" fill="hsl(${45 + k % 2 * 10},55%,${46 - NIGHT * 26}%)" transform="skewX(-25)"/>`);
      front.push(`<path d="M${cx + 300},${GROUND + 96} h150" stroke="#8b6a4a" stroke-width="3"/>${Array.from({ length: 8 }, (_, k) => `<rect x="${cx + 300 + k * 20}" y="${GROUND + 84}" width="4" height="18" fill="#8b6a4a"/>`).join("")}`);
      for (let k = 0; k < 24; k++) front.push(tuft(r() * W, GROUND + 70 + r() * 50, r));
      front.push(`<g><circle cx="${cx + 20}" cy="${GROUND + 92}" r="12" fill="#7a7a7a"/><rect x="${cx + 10}" y="${GROUND + 70}" width="20" height="4" fill="#6b4b3a"/></g>`);
      if (stage === 7) mid.push(building(cx - 40, GROUND + 10, 34, 90, r, night, { color: "#cbb79a", spire: true }));
    } else {
      // skyline: city, civilisation, space age (hazy back row, warm front row, the river kept clear)
      const big = stage - 8, maxH = [200, 260, 290][big];
      const nBack = Math.round(11 + p * 6 + big * 5), nFront = Math.round(8 + p * 4 + big * 3);
      for (let k = 0; k < nBack; k++) {
        const w = 30 + r() * 34, x = k * (W / nBack) + r() * 16 - 8, h = (90 + r() * (maxH - 70)) * (0.75 + p * 0.25);
        back.push(building(x, GROUND - 2, w, h, r, night, { haze: 0.42, sky: sk.hor, spire: big >= 1 && r() > 0.72, dome: big >= 1 && r() > 0.86 }));
      }
      for (let k = 0; k < nFront; k++) {
        const x = 30 + k * ((W - 70) / nFront) + r() * 12, w = 36 + r() * 26, h = 50 + r() * maxH * 0.5;
        if (x + w > W * 0.585 && x < W * 0.77) continue;
        mid.push(building(x, GROUND + 34, w, h, r, night, { warm: true, spire: big >= 1 && r() > 0.8, dome: big >= 1 && r() > 0.78, domeColor: "#e0c46c" }));
      }
      for (let k = 0; k < 12; k++) { const x = 40 + r() * (W - 80); if (x < W * 0.58 || x > W * 0.78) front.push(tree(x, GROUND + 78 + r() * 24, 0.32 + r() * 0.16, r)); }
      front.push(`<rect x="0" y="${GROUND + 48}" width="${W}" height="14" fill="${night > 0.5 ? "#2a2f3a" : "#5b6270"}"/><path d="M0,${GROUND + 55} H${W}" stroke="#ffd66b" stroke-width="1.5" stroke-dasharray="14 12" opacity=".7"/>`);
      if (night > 0.5) back.push(`<ellipse cx="${W / 2}" cy="${GROUND}" rx="${W * 0.7}" ry="140" fill="url(#w-glowg)" opacity=".22"/>`);
      if (big >= 1) {
        front.push(`<g class="w-airship"><ellipse cx="200" cy="150" rx="46" ry="14" fill="${night > 0.5 ? "#8792a6" : "#d9dee6"}"/><rect x="186" y="162" width="28" height="7" rx="2" fill="#6f7d91"/></g>`);
        const bx0 = W * 0.6, bx1 = W * 0.77, by = GROUND + 30;   // suspension bridge over the river
        mid.push(`<g stroke="${night > 0.5 ? "#c9d6e3" : "#b23b3b"}" fill="none"><path d="M${bx0},${by} H${bx1}" stroke-width="5"/><path d="M${bx0 + 30},${by} v-70 M${bx1 - 30},${by} v-70" stroke-width="5"/>
          <path d="M${bx0},${by - 10} Q${bx0 + 30},${by - 72} ${(bx0 + bx1) / 2},${by - 22} Q${bx1 - 30},${by - 72} ${bx1},${by - 10}" stroke-width="2"/></g>`);
      }
      if (big >= 2) {
        const rx = W - 70;
        front.push(`<g><path d="M${rx - 40},${GROUND + 46} h80 l-10,-12 h-60z" fill="#7d8796"/><rect x="${rx + 22}" y="${GROUND - 120}" width="6" height="154" fill="#9aa5b5"/>
          <g class="w-rocket"><path d="M${rx - 10},${GROUND + 34} v-104 q10,-40 20,0 v104 z" fill="#f2f5fa"/><path d="M${rx - 10},${GROUND + 6} l-14,28 h14z M${rx + 10},${GROUND + 6} l14,28 h-14z" fill="#d14b4b"/>
          <circle cx="${rx}" cy="${GROUND - 40}" r="5" fill="#5fb0e0"/><path d="M${rx - 8},${GROUND + 34} q8,40 16,0" fill="#ffb347" class="w-flame"/></g></g>`);
      }
    }
    parts.push(...back, ...mid, ...front);
    return parts.join("");
  }

  window.worldSVG = function (g, { hour = new Date().getHours() + new Date().getMinutes() / 60, cls = "" } = {}) {
    return `<svg class="world ${cls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMax slice" role="img" aria-label="Your world: ${g.stage_name}, level ${g.level}">${scene(g, hour)}</svg>`;
  };
})();
