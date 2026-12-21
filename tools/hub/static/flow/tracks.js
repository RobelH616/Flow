// Beyond uni: books, languages and coding sites as tracks, one unit at a time (flow/tracks.py).
// Every button does something: opens the reader / the workspace (editor + sandbox + coach), runs the Exercism CLI,
// copies code and opens the site (never logs in or submits for you), starts Practice, or times a session.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const post = (u, b) => window.api(u, b || {});
const KIND = { book: "Book", exercism: "Language (Exercism)", leetcode: "LeetCode", codeforces: "Codeforces" };

export function createTracks(root, shell) {
  let alive = false, tick = null, data = null;
  const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

  async function draw(focus = "") {
    alive = true;
    root.innerHTML = `<div class="fl-card"><div class="fl-hint">Loading your tracks…</div></div>`;
    data = await window.api("/api/tracks").catch((e) => ({ error: e.message }));
    if (!alive) return;
    if (data.error) { root.innerHTML = `<div class="fl-card"><div class="fl-body">${esc(data.error)}</div></div>`; return; }
    const tg = data.target, wk = data.week_minutes, ses = data.session;
    if (focus && !ses && data.tracks.some((t) => t.id === focus)) {   // from Today: the session starts with the block
      await post("/api/tracks/session", { action: "start", track: focus });
      return draw();
    }
    root.innerHTML = `<div class="fl-card fl-trackhead">
        <div class="fl-kind">Beyond uni · this week</div>
        <div class="fl-big">${wk} / ${tg.minutes} min</div>
        <div class="fl-tprog"><i style="width:${tg.minutes ? Math.min(100, (100 * wk) / tg.minutes) : 100}%"></i></div>
        <div class="fl-hint">${tg.why ? esc(tg.why) + " · " : ""}usual target <input class="fl-twk" type="number" min="0" max="1200" step="15" value="${tg.base}" aria-label="Weekly minutes"> min a week</div>
        ${ses ? `<div class="fl-actions"><span class="fl-tses">Session: ${esc((data.tracks.find((t) => t.id === ses.track) || {}).title || ses.track)} · <b class="fl-tclock">0:00</b></span>
          <button class="fl-btn primary" data-stop>Stop and log</button></div>` : ""}
        ${data.exercism_cli === false ? `<div class="fl-hint">The Exercism CLI isn't installed yet: install it from exercism.org (Working locally), then run <code>exercism configure --token …</code> once. The hub never asks for the token.</div>` : ""}
      </div>
      ${data.tracks.map((t) => `<div class="fl-card fl-track" data-t="${esc(t.id)}">
        <div class="fl-kind">${esc(KIND[t.kind] || t.kind)} · ${t.done}/${t.total} done · ${t.week_minutes} min this week</div>
        <div class="fl-ttitle">${esc(t.title)}</div>
        <div class="fl-tprog"><i style="width:${(100 * t.done) / Math.max(1, t.total)}%"></i></div>
        ${t.current ? `<div class="fl-body">Next: <b>${esc(t.current.title)}</b></div>
          <div class="fl-actions">${t.actions.map((a, i) => a.site
            ? `<span class="fl-tprob">${esc(a.label)} <button class="fl-btn" data-a="${i}" data-do="solve">Solve here</button><button class="fl-btn" data-a="${i}" data-do="copy">Copy & open</button></span>`
            : `<button class="fl-btn" data-a="${i}">${esc(a.label)}</button>`).join("")}
            ${ses ? "" : `<button class="fl-btn primary" data-start>Start a session</button>`}</div>`
          : `<div class="fl-body">Every unit done.</div>`}
        <details class="fl-tmore"><summary>More</summary><button class="fl-btn" data-remove>Remove this track</button>
          <span class="fl-hint">Its time log stays.</span></details></div>`).join("")}
      <div class="fl-card"><div class="fl-kind">Add a track</div>
        <div class="fl-actions"><select class="fl-tkind">${Object.entries(KIND).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select>
          <span class="fl-tsrc"></span><button class="fl-btn" data-add>Add</button></div>
        <div class="fl-hint">LeetCode and Codeforces: you solve in the workspace, then Copy & open puts your code on the clipboard and opens the problem; you submit on the site and press Accepted. The hub never signs in for you.</div></div>`;
    const src = root.querySelector(".fl-tsrc");
    const setSrc = async () => {
      const k = root.querySelector(".fl-tkind").value;
      if (k === "book") {
        const books = await window.api("/api/library").catch(() => []);
        src.innerHTML = books.length ? `<select class="fl-tsource">${books.map((b) => `<option value="${esc(b.file)}">${esc(b.title)}</option>`).join("")}</select>`
          : `<span class="fl-hint">Add a book in the Library first.</span>`;
      } else if (k === "exercism") src.innerHTML = `<input class="fl-tsource" placeholder="language, e.g. rust, go, haskell" aria-label="Language">`;
      else src.innerHTML = "";
    };
    root.querySelector(".fl-tkind").onchange = setSrc; setSrc();
    root.querySelector("[data-add]").onclick = async () => {
      const r = await post("/api/tracks/add", { kind: root.querySelector(".fl-tkind").value, source: root.querySelector(".fl-tsource")?.value || "" })
        .catch((e) => ({ error: e.message }));
      if (r.error) return window.toast?.(r.error, 5000);
      draw();
    };
    root.querySelector(".fl-twk").onchange = async (e) => { await post("/api/tracks/weekly", { minutes: +e.target.value }); draw(); };
    root.querySelector("[data-stop]")?.addEventListener("click", async () => {
      const r = await post("/api/tracks/session", { action: "stop" });
      window.toast?.(r.minutes ? `${r.minutes} min logged.` : "Under a minute: nothing logged.", 3000);
      draw();
    });
    clearInterval(tick);
    if (ses) { const c = root.querySelector(".fl-tclock"); const up = () => { c.textContent = mmss(Date.now() / 1000 - ses.started); }; up(); tick = setInterval(up, 1000); }
    root.querySelectorAll(".fl-track").forEach((card) => {
      const t = data.tracks.find((x) => x.id === card.dataset.t);
      card.querySelector("[data-start]")?.addEventListener("click", async () => { await post("/api/tracks/session", { action: "start", track: t.id, unit: t.current?.id || "" }); draw(); });
      card.querySelector("[data-remove]").onclick = async () => { await post("/api/tracks/remove", { track: t.id }); draw(); };
      card.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => act(t, t.actions[+b.dataset.a], b.dataset.do)));
    });
    if (focus) root.querySelector(`[data-t="${CSS.escape(focus)}"]`)?.scrollIntoView({ block: "center" });
  }

  async function act(t, a, how) {
    try {
      if (a.href) { location.hash = a.href; return; }
      if (a.lesson) { window.flowLesson?.open(a.lesson); return; }
      if (a.url && !a.site) { window.open(a.url, "_blank", "noopener"); return; }
      if (a.practice) { shell.practice(a.practice); return; }
      if (a.site) {   // a coding-site problem: the workspace first (Copy & open needs its code)
        const w = await post("/api/coding/workspace", { site: a.site, id: a.pid, title: a.label, url: a.url, language: "python" });
        if (how === "solve") { location.hash = `#/project?dir=${encodeURIComponent(w.dir)}`; return; }
        const c = await window.api(`/api/coding/code?dir=${encodeURIComponent(w.dir)}`);
        try { await navigator.clipboard.writeText(c.content || ""); window.toast?.("Your code is on the clipboard: paste it on the site and submit there, then press Accepted in the workspace.", 6000); }
        catch { window.toast?.("Couldn't copy (the browser blocked it): open the workspace and use Copy & submit.", 6000); }
        window.open(a.url, "_blank", "noopener");
        return;
      }
      if (a.api) {
        const r = await post(a.api, a.body);
        if (r.error) return window.toast?.(r.error, 7000);
        if (r.dir) { location.hash = `#/project?dir=${encodeURIComponent(r.dir)}`; return; }
        if (r.message) window.toast?.(r.message, 6000);
        draw();
      }
    } catch (e) { window.toast?.(e.message, 6000); }
  }

  return {
    start(focus = "") { draw(focus); },
    stop() { alive = false; clearInterval(tick); },
  };
}
