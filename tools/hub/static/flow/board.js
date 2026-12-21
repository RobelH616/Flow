// The Excalidraw whiteboard under a worksheet question (factored out of the old Study Hub board, static/app.js "Whiteboard").
// ~400px tall, expandable (Shift+B), auto-saved per question (.hub/flow/boards/<key>.excalidraw via /api/flow/xboard) and
// restored when the question comes back. Excalidraw is loaded only when a board opens; if it can't load (offline) mountBoard
// returns null and the caller falls back to the stroke scratch pad.
const XL = {
  react: "https://unpkg.com/react@18.2.0/umd/react.production.min.js",
  dom: "https://unpkg.com/react-dom@18.2.0/umd/react-dom.production.min.js",
  ex: "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/excalidraw.production.min.js",
};
const loadScript = (src) => new Promise((res, rej) => {
  if (document.querySelector(`script[src="${src}"]`)) return res();
  const s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = () => rej(new Error("Couldn't load " + src)); document.head.appendChild(s);
});

export async function loadExcalidraw() {
  if (window.ExcalidrawLib && window.React && window.ReactDOM) return window.ExcalidrawLib;
  window.EXCALIDRAW_ASSET_PATH = "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/";
  const amd = window.define; window.define = undefined;   // Monaco's AMD loader would swallow the UMD bundles
  try { await loadScript(XL.react); await loadScript(XL.dom); await loadScript(XL.ex); }
  finally { window.define = amd; }
  return window.ExcalidrawLib;
}

export async function mountBoard(host, key, { height = 400, fill = false, onState = () => {} } = {}) {
  host.innerHTML = `<div class="fl-xboard${fill ? " fill" : ""}" style="--xb-h:${height}px">
    <div class="fl-xbhead"><span class="fl-hint">Whiteboard · saved per question</span><span class="fl-hint fl-xbstate">Loading…</span>
      <button class="fl-btn" data-xb="expand" title="Make the board bigger or smaller">Expand <kbd>Shift+B</kbd></button></div>
    <div class="fl-xbbody"><div class="fl-xbmount"></div></div></div>`;
  const wrap = host.querySelector(".fl-xboard"), mountEl = host.querySelector(".fl-xbmount"), state = host.querySelector(".fl-xbstate");
  let Lib, saved;
  try { [saved, Lib] = await Promise.all([window.api(`/api/flow/xboard?key=${encodeURIComponent(key)}`), loadExcalidraw()]); }
  catch (e) { host.innerHTML = ""; return null; }
  const scene = saved.scene || {};
  const dark = !document.body.classList.contains("flow-light");
  let api_, timer, lastJson = JSON.stringify(scene.elements || []), dead = false;
  const save = async () => {
    if (!api_ || dead) return;
    const elements = api_.getSceneElements(), json = JSON.stringify(elements);
    if (json === lastJson) return;
    lastJson = json; state.textContent = "Saving…";
    try {
      await window.api("/api/flow/xboard", { key, scene: { elements, files: api_.getFiles(), appState: { viewBackgroundColor: api_.getAppState().viewBackgroundColor } } });
      state.textContent = "Saved"; onState("saved");
    } catch (e) { state.textContent = "Not saved"; }
  };
  const root = window.ReactDOM.createRoot(mountEl);
  root.render(window.React.createElement(Lib.Excalidraw, {
    initialData: { elements: scene.elements || [], files: scene.files || {}, appState: { viewBackgroundColor: dark ? "#161615" : "#ffffff",
      currentItemStrokeColor: dark ? "#ecebe6" : "#1c1c1a", currentItemStrokeWidth: 1, currentItemRoughness: 0, theme: dark ? "dark" : "light" }, scrollToContent: true },
    theme: dark ? "dark" : "light",
    excalidrawAPI: (x) => { api_ = x; setTimeout(() => x.setActiveTool({ type: "freedraw" }), 50); },
    onChange: (elements) => {
      if (JSON.stringify(elements) === lastJson) return;   // Excalidraw also fires on load, zoom and selection
      clearTimeout(timer); state.textContent = "Editing…"; timer = setTimeout(save, 1200);
    },
    UIOptions: { canvasActions: { loadScene: false, saveToActiveFile: false, export: false } },
  }));
  state.textContent = saved.scene ? "Restored" : "New board";
  const expand = () => { wrap.classList.toggle("xl"); window.dispatchEvent(new Event("resize")); };
  host.querySelector('[data-xb="expand"]').onclick = expand;
  const flush = async () => { clearTimeout(timer); await save(); };
  const destroy = async () => { await flush(); dead = true; try { setTimeout(() => root.unmount(), 0); } catch (e) { /* gone */ } };
  window.addEventListener("pagehide", flush);
  const png = async () => {   // the board as a PNG data URL (its own background, so light-on-dark ink stays readable); null if empty
    if (!api_) return null;
    const elements = api_.getSceneElements().filter((e) => !e.isDeleted);
    if (!elements.length) return null;
    const blob = await Lib.exportToBlob({ elements, files: api_.getFiles(), mimeType: "image/png", maxWidthOrHeight: 1800, exportPadding: 24,
      appState: { exportBackground: true, viewBackgroundColor: api_.getAppState().viewBackgroundColor, exportWithDarkMode: false } });
    return await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(blob); });
  };
  return { expand, flush, destroy, png, toggle: expand, isOpen: () => true, api: () => api_, lib: Lib };
}
