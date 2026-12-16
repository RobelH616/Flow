// Topics drawer (G): every topic of each exam module in course order, with its status, why it's where it is,
// Study / Catch up / Skip, and the guard's problems at the top. Nothing is ever skipped silently.
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const SHORT = { "Mathematics A": "Maths A", "Imperative and Functional Programming": "IFP" };
const CODE = { DONE_UNCHECKED: "learned without a check", ZERO_IDEAS: "no ideas in the note", NOT_ON_PATH: "not on the course path", UNCOVERED_AT_STOP: "never taught" };

export function createTopics({ onStudy }) {
  const el = document.createElement("aside");
  el.className = "fl-drawer fl-topics"; el.setAttribute("aria-label", "Topics"); el.setAttribute("role", "dialog");
  el.innerHTML = `<div class="fl-tophead"><b>Topics</b><input class="fl-in fl-tsearch" placeholder="Search topics and ideas" aria-label="Search topics">
    <button class="fl-iconbtn" data-x>Close <kbd>Esc</kbd></button></div><div class="fl-tbody">Loading…</div>`;
  let data = null;
  const body = el.querySelector(".fl-tbody");
  const render = () => {
    if (!data) return;
    const q = el.querySelector(".fl-tsearch").value.trim().toLowerCase();
    const hit = (t) => !q || t.topic.toLowerCase().includes(q) || t.idea_list.some((i) => i.label.toLowerCase().includes(q));
    const probs = data.items.filter((v) => v.code !== "NOT_ON_PATH" || !q);
    body.innerHTML = (probs.length ? `<div class="fl-tprob"><b>${probs.length} problem${probs.length === 1 ? "" : "s"}</b><ul>${probs.slice(0, 12).map((v) =>
      `<li>${esc(SHORT[v.module] || v.module)} · ${esc(v.topic)}: ${esc(CODE[v.code] || v.code)} <button class="fl-btn" data-catch="${esc(v.module)}|${esc(v.topic)}">Catch up</button></li>`).join("")}</ul></div>` : `<div class="fl-tok">No skipped or unchecked topics.</div>`)
      + data.modules.map((m) => {
        const b = m.bar, pct = (n) => (b.ideas ? (100 * n) / b.ideas : 0);
        return `<section><h3>${esc(SHORT[m.module] || m.module)} <span class="fl-hint">${b.learned}/${b.ideas} ideas learned · ${b.taught} taught</span></h3>
        <div class="fl-tbar"><i style="width:${pct(b.retired)}%" class="r"></i><i style="width:${pct(b.learned - b.retired)}%" class="l"></i><i style="width:${pct(b.taught - b.learned)}%" class="t"></i></div>
        ${m.lectures.map((L) => {
          const ts = L.topics.filter(hit);
          if (!ts.length) return "";
          const U = L.unit, W = U?.ws;
          return `<h4>${esc(L.lecture)}${U ? ` <span class="fl-hint">${U.ideas} ideas${U.merged ? ` · ${U.merged} duplicate note${U.merged > 1 ? "s" : ""} merged` : ""} · learn ${U.learn_done ? "✓" : `~${U.spoon_min} min`} · quiz ${U.quiz_done ? esc(U.quiz) : "–"}${U.flag ? " ⚑ review session" : ""}${W ? ` · worksheet ${W.finished ? "✓ " : ""}${W.done}/${W.total}${W.parked ? " (parked)" : ""} <button class="fl-btn" data-ws="${esc(m.module)}|${esc(W.id)}">${W.finished ? "Redo" : W.done ? "Resume" : "Open"}</button>` : ""}</span>` : ""}</h4><ul class="fl-tlist">${ts.map((t) => `<li class="st-${t.status.replace(/ /g, "-")}">
            <details><summary><span class="fl-tname">${esc(t.display || t.topic)}</span> <span class="fl-chip">${esc(t.status)}</span>${t.flag ? `<span class="fl-chip warn">${esc(CODE[t.flag] || t.flag)}</span>` : ""}
            <span class="fl-hint" title="${esc(t.stages?.header || "")}">${t.stages?.dot || ""} ${t.ideas.learned}/${t.ideas.total}${t.pct != null && t.pct < 100 ? ` · ${t.pct}% mapped` : ""}</span>
            <span class="fl-tact"><button class="fl-btn" data-study="${esc(m.module)}|${esc(t.topic)}">Study</button>
            ${t.skip ? `<button class="fl-btn" data-unskip="${esc(m.module)}|${esc(t.topic)}">Unskip</button>` : `<button class="fl-btn" data-skip="${esc(m.module)}|${esc(t.topic)}">Skip</button>`}</span></summary>
            <div class="fl-why">ⓘ ${esc(t.why)}${t.stages ? ` · ${esc(t.stages.header)}` : ""} · <a href="${t.links.read}">Read the note</a></div>
            ${t.gaps?.length ? `<div class="fl-tgaps"><b>Not yet an idea:</b> ${t.gaps.map((g) => `<button class="fl-btn" data-fix="${esc(m.module)}|${esc(t.topic)}|${esc(g)}">${esc(g.includes("#p=") ? g.split("/").pop().replace("#p=", " p.") : "note line")}</button>`).join(" ")}</div>` : ""}
            <ol class="fl-tideas">${t.idea_list.map((i) => `<li class="s-${i.state}"><span data-md="${esc(i.label.replace(/\*\*/g, ""))}"></span></li>`).join("")}</ol>
            ${t.deferred?.length ? `<div class="fl-tdef"><b>Deferred, low weight (${t.deferred.length}):</b> <ul>${t.deferred.map((i) => `<li><span data-md="${esc(i.label.replace(/\*\*/g, ""))}"></span> <button class="fl-btn" data-undefer="${esc(m.module)}|${esc(t.topic)}|${esc(i.id)}">Bring back</button></li>`).join("")}</ul></div>` : ""}</details></li>`).join("")}</ul>`;
        }).join("")}${m.worksheets?.filter((w) => !w.picks).length ? `<h4>Worksheets</h4><ul class="fl-tlist">${m.worksheets.filter((w) => !w.picks).map((w) => `<li><span class="fl-tname">${esc(w.name)}</span> <span class="fl-chip">${w.done ? "done" : w.answered ? `${w.answered} answered` : w.ready ? "ready" : "waits for its lecture"}</span>${w.answered ? ` <span class="fl-hint">${w.right} right</span>` : ""} <span class="fl-hint">core ~${w.core_min} min${w.optional_min ? `, optional ~${w.optional_min} min` : ""}</span> <button class="fl-btn" data-ws="${esc(m.module)}|${esc(w.id)}">${w.done || w.answered ? "Redo" : "Open"}</button></li>`).join("")}</ul>` : ""}</section>`;
      }).join("");
    body.querySelectorAll("[data-md]").forEach((x) => window.renderMd(x.dataset.md, x));   // idea labels: maths rendered, never cut
    const pair = (s) => s.split("|");
    body.querySelectorAll("[data-study]").forEach((b) => (b.onclick = (e) => { e.preventDefault(); const [m, t] = pair(b.dataset.study); close(); onStudy(m, t); }));
    body.querySelectorAll("[data-catch]").forEach((b) => (b.onclick = async () => { const [m, t] = pair(b.dataset.catch); await window.api("/api/flow/topics/catchup", { module: m, topic: t }); close(); onStudy(m, t); }));
    body.querySelectorAll("[data-skip]").forEach((b) => (b.onclick = async (e) => {
      e.preventDefault(); const [m, t] = pair(b.dataset.skip);
      await window.api("/api/flow/topics/skip", { module: m, topic: t, reason: "skipped by you" });
      window.toast?.(`Skipped ${t}. Undo: Unskip in Topics (G).`, 10000); load();
    }));
    body.querySelectorAll("[data-ws]").forEach((b) => (b.onclick = async () => { const [m, id] = pair(b.dataset.ws); await window.api("/api/flow/study/worksheet-open", { module: m, sheet: id, redo: /^Redo/.test(b.textContent.trim()) }); close(); onStudy(m, ""); }));
    body.querySelectorAll("[data-undefer]").forEach((b) => (b.onclick = async (e) => {
      e.preventDefault(); const [m, t, iid] = b.dataset.undefer.split("|");
      await window.api("/api/flow/study/undefer", { module: m, topic: t, iid });
      window.toast?.("Brought back: Study will teach it.", 4000); load();
    }));
    body.querySelectorAll("[data-fix]").forEach((b) => (b.onclick = async (e) => {
      e.preventDefault(); const [m, t, ref] = b.dataset.fix.split("|");
      const r = await window.api("/api/flow/fix", { module: m, topic: t, kind: "gap", ref });
      window.toast?.(r.ok ? "Added as an idea: it'll be explained and checked like the rest." : (r.error || "Couldn't fix it."), 5000);
      b.remove();
    }));
    body.querySelectorAll("[data-unskip]").forEach((b) => (b.onclick = async (e) => { e.preventDefault(); const [m, t] = pair(b.dataset.unskip); await window.api("/api/flow/topics/unskip", { module: m, topic: t }); load(); }));
  };
  const load = async () => { data = await window.api("/api/flow/topics?module=*").catch((e) => { body.textContent = e.message; return null; }); render(); };
  el.querySelector(".fl-tsearch").oninput = render;
  el.querySelector("[data-x]").onclick = () => close();
  let back = null;
  function open() { back = document.activeElement; el.classList.add("open"); load(); el.querySelector(".fl-tsearch").focus(); }
  function close() { el.classList.remove("open"); back?.focus?.(); }
  document.body.appendChild(el);
  return { open, close, toggle: () => (el.classList.contains("open") ? close() : open()), isOpen: () => el.classList.contains("open"), el };
}
