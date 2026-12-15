// Source drawer (O): the exact lines of my note an idea comes from (highlighted, with a line either side) and the
// lecturers' slide pages it matches, rendered as images. Ctrl-click a page for the raw PDF.
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

export function createSource({ onRead }) {
  const el = document.createElement("aside");
  el.className = "fl-drawer fl-source"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Source");
  el.innerHTML = `<div class="fl-tophead"><b>Source</b><span class="fl-hint fl-srclabel"></span><button class="fl-iconbtn" data-x>Close <kbd>Esc</kbd></button></div><div class="fl-sbody">Loading…</div>`;
  const body = el.querySelector(".fl-sbody");
  let back = null, last = null;
  async function open(q) {
    back = document.activeElement; last = q;
    el.classList.add("open");
    body.textContent = "Loading…";
    const p = new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== ""));
    const d = await window.api("/api/flow/source?" + p).catch((e) => ({ error: e.message }));
    if (d.error) { body.textContent = d.error; return; }
    el.querySelector(".fl-srclabel").textContent = d.topic ? `${d.topic}` : "";   // a topic name: plain text
    const note = d.note ? `<h3>Your note <span class="fl-hint">${esc(d.note.path.split("/").pop())}</span></h3>
      <div class="fl-snote">${d.note.spans.map((s) => `<div class="${s.highlight ? "hl" : "ctx"}" data-md="${esc(s.md)}"></div>`).join("")}</div>
      <div class="fl-actions"><button class="fl-btn" data-read>Read the whole note</button></div>` : "";
    const unmapped = !d.mapped ? `<p class="fl-hint">This page isn't mapped to an idea yet. Fix it from Topics (G) → problems → Catch up, or press below.</p>
      <div class="fl-actions"><button class="fl-btn" data-gen>Not mapped yet – make it an idea</button></div>` : "";
    const slides = (d.slides || []).map((s) => `<figure><a href="${s.pdf}" target="_blank" rel="noopener" title="Ctrl-click: the PDF"><img loading="lazy" alt="${esc(s.path.split("/").pop())} page ${s.page}" src="${s.png}"></a>
      <figcaption>${esc(s.path.split("/").pop())} p.${s.page}</figcaption></figure>`).join("");
    body.innerHTML = `<div class="fl-slabel" data-md="${esc((d.label || "").replace(/\*\*/g, ""))}"></div>${note}${unmapped}${slides ? `<h3>Slides</h3><div class="fl-sslides">${slides}</div>` : ""}`;
    body.querySelectorAll("[data-md]").forEach((x) => window.renderMd(x.dataset.md, x));
    body.querySelector("[data-read]")?.addEventListener("click", () => { close(); onRead(q.module, d.topic); });
    body.querySelector("[data-gen]")?.addEventListener("click", async () => {
      const topic = prompt ? null : null; void topic;
      window.toast?.("Use Topics (G) → problems → Catch up to add this page as an idea.", 6000);
    });
    body.querySelectorAll("img").forEach((img) => (img.onerror = () => { img.replaceWith(Object.assign(document.createElement("span"), { className: "fl-hint", textContent: "Page image unavailable – open the PDF." })); }));
    el.querySelector("[data-x]").focus();
  }
  function close() { el.classList.remove("open"); back?.focus?.(); }
  el.querySelector("[data-x]").onclick = close;
  document.body.appendChild(el);
  return { open, close, isOpen: () => el.classList.contains("open"), el, reopen: () => last && open(last) };
}
