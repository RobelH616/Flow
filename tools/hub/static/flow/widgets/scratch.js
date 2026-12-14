// A scratch whiteboard under a card: pen, eraser, undo, clear (mouse, touch, stylus). Its strokes are saved per key on
// the server (.hub/flow/boards/<key>.json) and come back when the card is seen again (back / peek / later).
// open=true: always visible (worksheet questions); otherwise collapsed and toggled with B (Maths A cards).
import { mount } from "./whiteboard.js";

export async function mountScratch(host, key, { open = false, renderMd = () => {} } = {}) {
  host.innerHTML = `<div class="fl-scratch${open ? " open" : ""}">
    ${open ? "" : `<button class="fl-btn" data-sc="toggle">Scratch board <kbd>B</kbd></button>`}
    <div class="fl-scratchbody" ${open ? "" : "hidden"}></div></div>`;
  const box = host.querySelector(".fl-scratchbody"), wrap = host.querySelector(".fl-scratch");
  let loaded = false, w = null, timer = null, strokes = [];
  const save = () => { clearTimeout(timer); timer = setTimeout(() => window.api("/api/flow/board/save", { key, strokes }).catch(() => {}), 400); };
  const ensure = async () => {
    if (loaded) return;
    loaded = true;
    try { strokes = (await window.api(`/api/flow/board?key=${encodeURIComponent(key)}`)).strokes || []; } catch (e) { strokes = []; }
    w = mount(box, { prompt: "" }, { renderMd, changed: () => {}, submit: () => {}, strokes, height: 320, onStrokes: save });
    box.querySelector(".fl-tag")?.remove();
    const grip = document.createElement("div");   // drag to grow
    grip.className = "fl-grip"; grip.title = "Drag to make the board taller";
    box.appendChild(grip);
    grip.onpointerdown = (e) => {
      const cv = box.querySelector("canvas"), y0 = e.clientY, h0 = cv.getBoundingClientRect().height;
      grip.setPointerCapture(e.pointerId);
      grip.onpointermove = (m) => { cv.style.aspectRatio = "auto"; cv.style.height = `${Math.max(160, h0 + m.clientY - y0)}px`; };
      grip.onpointerup = () => { grip.onpointermove = null; };
    };
  };
  const toggle = async (force) => {
    const show = force ?? box.hidden;
    if (show) await ensure();
    box.hidden = !show; wrap.classList.toggle("open", show);
    if (show) box.querySelector("canvas")?.focus();
  };
  if (open) await ensure();
  host.querySelector('[data-sc="toggle"]')?.addEventListener("click", () => toggle());
  return { toggle, strokes: () => strokes, isOpen: () => !box.hidden };
}
