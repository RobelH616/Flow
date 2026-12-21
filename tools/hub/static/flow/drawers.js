// The Materials drawer (course material status, sign-in, "Check for new slides", running jobs with Cancel) and the
// Exam drawer (each module's personal mock: Generate once unlocked, Start when ready). Both stay inside Flow.
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function drawer(name) {
  const el = document.createElement("aside");
  el.className = "fl-drawer fl-xdrawer"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", name);
  el.innerHTML = `<div class="fl-tophead"><b>${name}</b><button class="fl-iconbtn" data-x>Close <kbd>Esc</kbd></button></div><div class="fl-xbody">Loading…</div>`;
  document.body.appendChild(el);
  let back = null;
  const api = {
    el, body: el.querySelector(".fl-xbody"),
    open() { back = document.activeElement; el.classList.add("open"); el.querySelector("[data-x]").focus(); api.load(); },
    close() { el.classList.remove("open"); clearTimeout(api.timer); back?.focus?.(); },
    isOpen: () => el.classList.contains("open"),
    load() {},
  };
  el.querySelector("[data-x]").onclick = () => api.close();
  return api;
}

export function createMaterials() {
  const d = drawer("Materials");
  d.load = async () => {
    const [ms, jobs] = await Promise.all([window.api("/api/material-status").catch(() => null), window.api("/api/jobs").catch(() => [])]);
    const mods = (ms && ms.modules) || [];
    const signin = mods.some((m) => m.status === "signin");
    const running = (jobs || []).filter((j) => j.status === "running");
    d.body.innerHTML = `<div class="fl-actions"><button class="fl-btn" data-sync>Check for new slides</button> <button class="fl-btn" data-sync-ai title="Writes notes for new lectures, deepens them and re-verifies queued answers: calls Claude">Write notes + re-verify (uses AI)</button>
        ${signin && ms.can_sign_in ? `<button class="fl-btn" data-signin>Sign in again</button>` : ""}</div>
      <h3>Course material</h3>${ms ? `<p class="fl-hint">Last checked ${esc((ms.last_run || "–").slice(0, 16))}${ms.running ? " · checking now…" : ""} · teaching week ${esc(ms.week)}</p>
      <ul>${mods.map((m) => `<li><b>${esc(m.module)}</b> <span class="fl-chip ${m.status === "ok" ? "" : "warn"}">${esc(m.status)}</span>
        <span class="fl-hint">${esc(m.problem || `newest: ${m.newest || "–"}${m.held ? ` · ${m.held} file(s) held until their week` : ""}`)}</span>
        ${m.recent.length ? `<div class="fl-hint">new: ${m.recent.map((r) => esc(r.file + (r.updated ? " (updated)" : ""))).join(", ")}</div>` : ""}</li>`).join("")}</ul>` : "<p>–</p>"}
      <h3>Running jobs</h3><ul>${running.map((j) => `<li>${esc(j.title)} <span class="fl-hint">${esc((j.last || "").slice(0, 80))}</span> <button class="fl-btn" data-cancel="${esc(j.id)}">Cancel</button></li>`).join("") || "<li class='fl-hint'>None.</li>"}</ul>
      <p class="fl-hint">Usage, vault health and the schedule are in Settings → Old pages.</p>`;
    d.body.querySelector("[data-sync-ai]").onclick = async () => { await window.api("/api/sync", { ai: true }); window.toast?.("Writing notes and re-verifying (uses AI)…", 4000); d.load(); };
    d.body.querySelector("[data-sync]").onclick = async () => { await window.api("/api/sync", {}); window.toast?.("Checking for new slides…", 4000); d.load(); };
    d.body.querySelector("[data-signin]")?.addEventListener("click", async () => { await window.api("/api/sign-in", {}); window.toast?.("A sign-in window opened on the PC.", 6000); });
    d.body.querySelectorAll("[data-cancel]").forEach((b) => (b.onclick = async () => { await window.api(`/api/job/${b.dataset.cancel}/cancel`, {}); d.load(); }));
    clearTimeout(d.timer);
    if (running.length && d.isOpen()) d.timer = setTimeout(d.load, 4000);
  };
  return d;
}

export function createExam() {
  const d = drawer("Exam");
  d.load = async () => {
    const xs = await window.api("/api/flow/exam").catch(() => []);
    d.body.innerHTML = `<p class="fl-hint">A personal mock is written only when you press Generate, once every lecture of that module is learnt.</p>` +
      xs.map((x) => {
        const s = x.state || {};
        const b = s.build || {};
        return `<section><h3>${esc(x.module)}</h3><p class="fl-hint">${s.ready ? "a mock is ready" : s.building ? `writing: ${esc((b.steps || []).slice(-1)[0] || "")}` : b.state === "failed" ? `last build failed: ${esc(b.error || "")}` : "no mock yet"}${x.total ? ` · lectures learnt ${x.studied}/${x.total}` : ""}</p>
          <div class="fl-actions">${s.ready ? `<button class="fl-btn primary" data-start="${esc(x.module)}">Start the mock</button>` : ""}
          <button class="fl-btn" data-gen="${esc(x.module)}" ${x.unlocked && !s.building ? "" : "disabled"}>${s.building ? "Writing…" : "Generate"}</button></div></section>`;
      }).join("");
    d.body.querySelectorAll("[data-gen]").forEach((b) => (b.onclick = () => {   // the plan first (drop / reorder / add, or Just build it)
      let host = b.closest("section").querySelector(".ol-host");
      if (!host) { host = document.createElement("div"); host.className = "ol-host"; b.closest("section").appendChild(host); }
      window.outlineReview.review({ host, kind: "mock", module: b.dataset.gen, title: "The mock's plan", buildLabel: "Write this mock",
        build: async (outline) => { await window.api("/api/mockgen", { module: b.dataset.gen, ...(outline ? { outline } : {}) }).catch((e) => window.toast?.(e.message, 6000)); d.load(); } });
    }));
    d.body.querySelectorAll("[data-start]").forEach((b) => (b.onclick = async () => {
      const r = await window.api("/api/mock/start", { module: b.dataset.start }).catch((e) => ({ error: e.message }));
      if (r.path) location.hash = `#/legacy/paper?path=${encodeURIComponent(r.path)}`;   // the paper page stays as it is for now
      else window.toast?.(r.error || "No mock ready.", 6000);
    }));
  };
  return d;
}
