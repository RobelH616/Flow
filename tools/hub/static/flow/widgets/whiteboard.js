// Draw the answer (working, a diagram, a K-map...): pen, eraser, undo, clear; mouse, touch or stylus (pressure
// thickens the line). Sent as a PNG; the server keeps it in .hub/flow/boards/ and Claude marks it from the picture
// (answer and working), so the mark comes back in the tray. Ctrl+Z undoes, Ctrl+Enter checks.
export function mount(el, card, ctx) {
  el.innerHTML = `<div class="fl-body fl-prompt"></div>
    <div class="fl-boardbar" role="toolbar" aria-label="Drawing tools">
      <button class="fl-btn on" data-t="pen">Pen</button><button class="fl-btn" data-t="eraser">Eraser</button>
      <button class="fl-btn" data-a="undo">Undo</button><button class="fl-btn" data-a="clear">Clear</button>
      <span class="fl-tag" style="margin:0 0 0 auto">Ctrl+Enter checks</span></div>
    <canvas class="fl-board" aria-label="Drawing area"></canvas>`;
  if (card.prompt) ctx.renderMd(card.prompt, el.querySelector(".fl-prompt")); else el.querySelector(".fl-prompt").remove();
  const cv = el.querySelector("canvas"), g = cv.getContext("2d");
  const W = 680, H = ctx.height ? Math.round(ctx.height * 680 / 680) : 360, dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = "100%"; cv.style.aspectRatio = `${W} / ${H}`;
  g.scale(dpr, dpr);
  let tool = "pen", strokes = ctx.strokes || [], cur = null;
  let inkC = "";   // the ink colour is read once, not on every pointer move
  const ink = () => inkC || (inkC = getComputedStyle(el).getPropertyValue("--f-text").trim() || "#e6e6e6");
  const seg = (s, i) => {   // one new segment of the stroke being drawn
    g.globalCompositeOperation = s.tool === "eraser" ? "destination-out" : "source-over";
    g.strokeStyle = ink(); g.lineCap = g.lineJoin = "round";
    const [x0, y0] = s.pts[i - 1], [x1, y1, p] = s.pts[i];
    g.lineWidth = s.tool === "eraser" ? 22 : 1.2 + 2.6 * (p || 0.5);
    g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
    g.globalCompositeOperation = "source-over";
  };
  const draw = () => {
    g.clearRect(0, 0, W, H);
    for (const s of strokes) {
      g.globalCompositeOperation = s.tool === "eraser" ? "destination-out" : "source-over";
      g.strokeStyle = ink(); g.lineCap = g.lineJoin = "round";
      for (let i = 1; i < s.pts.length; i++) {
        const [x0, y0] = s.pts[i - 1], [x1, y1, p] = s.pts[i];
        g.lineWidth = s.tool === "eraser" ? 22 : 1.2 + 2.6 * (p || 0.5);
        g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
      }
    }
    g.globalCompositeOperation = "source-over";
  };
  const at = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * H / r.height, e.pressure || 0.5]; };
  cv.onpointerdown = (e) => { cv.setPointerCapture(e.pointerId); cur = { tool, pts: [at(e)] }; strokes.push(cur); };
  cv.onpointermove = (e) => { if (cur) { cur.pts.push(at(e)); seg(cur, cur.pts.length - 1); } };
  cv.onpointerup = cv.onpointercancel = () => { cur = null; ctx.changed(); ctx.onStrokes?.(strokes); };
  cv.style.touchAction = "none";
  cv.tabIndex = 0;
  cv.onkeydown = (e) => {   // the page's key handler skips Ctrl keys, so the board handles its own
    if (e.key === "z" && e.ctrlKey) { e.preventDefault(); strokes.pop(); draw(); }
    if (e.key === "Enter" && e.ctrlKey) { e.preventDefault(); ctx.submit(); }
  };
  el.querySelectorAll("[data-t]").forEach((b) => (b.onclick = () => { tool = b.dataset.t; el.querySelectorAll("[data-t]").forEach((x) => x.classList.toggle("on", x === b)); }));
  el.querySelector('[data-a="undo"]').onclick = () => { strokes.pop(); draw(); ctx.onStrokes?.(strokes); };
  el.querySelector('[data-a="clear"]').onclick = () => { strokes.length = 0; draw(); ctx.onStrokes?.(strokes); };
  draw();
  function png() {   // dark ink on white, whatever the theme, so it reads like paper
    const out = document.createElement("canvas"); out.width = W * 2; out.height = H * 2;
    const o = out.getContext("2d"); o.fillStyle = "#fff"; o.fillRect(0, 0, out.width, out.height);
    o.filter = "invert(1) grayscale(1)";
    const light = document.body.classList.contains("flow-light");
    if (light) o.filter = "none";
    o.drawImage(cv, 0, 0, out.width, out.height);
    return out.toDataURL("image/png");
  }
  return {
    getAnswer: () => ({ drawing: png() }),
    getStrokes: () => strokes,
    ready: () => strokes.some((s) => s.tool === "pen"),
    focus: () => cv.focus(),
    key(e) {
      if (e.key === "z" && e.ctrlKey) { strokes.pop(); draw(); return true; }
      return false;
    },
    showResult() { cv.style.pointerEvents = "none"; },
  };
}
