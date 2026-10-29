// Algorithms practice (Code → Algorithms): trace the lecture's sorting/searching code step by step, and say the
// complexity class. Answers are computed by running the lecture code on the server (tools/algo_check.py) and never
// reach the page before you submit; every attempt is saved to Obsidian (Practice/Algorithms/Trace log.md), the
// results log and, when wrong, the mistake log. Loaded before app.js.

const ALGO_NAMES = [["", "Any"], ["selection", "Selection sort"], ["insertion", "Insertion sort"], ["quick", "Quick sort"], ["merge", "Merge sort"], ["binary", "Binary search"], ["linear", "Linear search"]];

function algoPanel(box) {
  const cfg = Object.assign({ kind: "trace", alg: "" }, store.get("algo-cfg", {}));
  box.innerHTML = `<div class="card"><h2>Algorithms</h2>
      <p class="small muted" style="margin-top:-4px">Trace the lecture's own code (IFP lecture 17 <code>sort.c</code>, lectures 8–9 <code>search.c</code>) or name the complexity class. Marked by running that code, step by step: the first wrong step is what to fix. Everything is saved in Obsidian.</p>
      <div class="row" style="gap:10px;flex-wrap:wrap">
        <div class="seg">${[["trace", "Trace it"], ["growth", "Complexity"]].map(([k, n]) => `<button data-ak="${k}" class="${k === cfg.kind ? "on" : ""}">${n}</button>`).join("")}</div>
        <select id="al-alg">${ALGO_NAMES.filter(([k]) => cfg.kind === "growth" || k !== "linear").map(([k, n]) => `<option value="${k}" ${k === cfg.alg ? "selected" : ""}>${n}</option>`).join("")}</select>
        <button class="primary" id="al-new">New question</button></div>
      <div id="al-q" style="margin-top:14px"></div></div>`;
  $$("[data-ak]", box).forEach((b) => (b.onclick = () => { cfg.kind = b.dataset.ak; store.set("algo-cfg", cfg); algoPanel(box); }));
  $("#al-alg", box).onchange = (e) => { cfg.alg = e.target.value; store.set("algo-cfg", cfg); };
  $("#al-new", box).onclick = () => algoQuestion($("#al-q", box), cfg);
  algoQuestion($("#al-q", box), cfg);
}

async function algoQuestion(box, cfg) {
  box.innerHTML = `<p class="small faint">Making a question…</p>`;
  let q;
  try { q = await api("/api/algo/new", { kind: cfg.kind, alg: cfg.alg }); } catch (e) { box.innerHTML = `<p class="small" style="color:var(--weak)">${esc(e.message)}</p>`; return; }
  const t0 = Date.now();
  let conf = "";
  const answerBox = q.kind === "trace"
    ? `<p class="small muted">One step per line: ${esc(q.step_help)}. This one has <b>${q.steps_expected}</b> step${q.steps_expected === 1 ? "" : "s"}. Separate values with commas or spaces.</p>
       <textarea id="al-steps" rows="${Math.min(12, q.steps_expected + 1)}" spellcheck="false" style="width:100%;font-family:var(--mono, monospace)" placeholder="${q.alg === "binary" ? "0, 14, 7" : "4, 5, 3, 1, 7"}"></textarea>`
    : `<div class="seg" id="al-opts" style="flex-wrap:wrap;height:auto">${q.options.map((o) => `<button data-opt="${esc(o)}">${esc(o)}</button>`).join("")}</div>`;
  box.innerHTML = `<div class="iv-q" style="font-weight:600">${esc(q.text)}</div>${answerBox}
    <div class="row" style="margin-top:10px;gap:8px;flex-wrap:wrap"><span class="small faint">How sure are you?</span>
      <div class="seg" id="al-conf">${["guess", "unsure", "sure"].map((c) => `<button data-c="${c}">${c}</button>`).join("")}</div>
      <button class="primary" id="al-check" disabled>Check</button></div>
    <div id="al-res" style="margin-top:12px"></div>`;
  let pick = "";
  const ready = () => { $("#al-check", box).disabled = !conf || (q.kind === "growth" ? !pick : !$("#al-steps", box).value.trim()); };
  $$("#al-conf button", box).forEach((b) => (b.onclick = () => { conf = b.dataset.c; $$("#al-conf button", box).forEach((x) => x.classList.toggle("on", x === b)); ready(); }));
  if (q.kind === "growth") $$("#al-opts button", box).forEach((b) => (b.onclick = () => { pick = b.dataset.opt; $$("#al-opts button", box).forEach((x) => x.classList.toggle("on", x === b)); ready(); }));
  else $("#al-steps", box).oninput = ready;
  $("#al-check", box).onclick = async () => {
    $("#al-check", box).disabled = true;
    let r;
    try {
      r = await api("/api/algo/check", { id: q.id, steps: q.kind === "trace" ? $("#al-steps", box).value : "", answer: pick, confidence: conf, seconds: Math.round((Date.now() - t0) / 1000) });
    } catch (e) { $("#al-res", box).innerHTML = `<p class="small" style="color:var(--weak)">${esc(e.message.replace(/^\d+ /, ""))}</p>`; return; }
    $$("textarea, #al-opts button, #al-conf button", box).forEach((x) => (x.disabled = true));
    const cite = `<p class="small faint">Marked by running: ${esc(r.source)}. Saved to <a href="#/note?path=${encodeURIComponent("Practice/Algorithms/Trace log.md")}">Trace log</a>.</p>`;
    if (q.kind === "trace") {
      const fmt = (v) => (v ? esc(v.join(", ")) : '<span class="faint">(none)</span>');
      $("#al-res", box).innerHTML = `<h3>${r.all_correct ? "All steps right" : `${r.correct_steps}/${r.total_steps} steps right · first wrong at step ${r.first_wrong}`}</h3>
        <table class="small" style="width:100%;border-collapse:collapse"><tr><th align="left">Step</th><th align="left">You wrote</th><th align="left">The code gives</th></tr>
        ${r.rows.map((x) => `<tr style="${x.step === r.first_wrong ? "background:color-mix(in srgb, var(--weak) 14%, transparent)" : ""}"><td>${x.ok ? "✓" : "✗"} ${x.step}</td><td><code>${fmt(x.given)}</code></td><td><code>${fmt(x.expected)}</code></td></tr>`).join("")}</table>
        ${r.all_correct ? "" : `<p class="small">Start from step ${r.first_wrong}: the steps after it follow from that one. Ask the Tutor <i>why</i> the code does that there, or retest it from Mistakes.</p>`}${cite}`;
    } else {
      $("#al-res", box).innerHTML = `<h3>${r.correct ? "Right" : `Not quite: it's ${esc(r.answer)}`}</h3>
        <p class="small">Steps counted when the lecture code ran (the lectures measure runtime in steps, not seconds):</p>
        <table class="small"><tr><th align="left">n</th>${r.points.map(([n]) => `<td>${n}</td>`).join("")}</tr><tr><th align="left">steps</th>${r.points.map(([, s]) => `<td>${Math.round(s)}</td>`).join("")}</tr></table>
        <p class="small muted">Double n and look at what happens to the steps: same (O(1)), +a constant (O(log n)), ×2 (O(n)), a bit over ×2 (O(n log n)), ×4 (O(n²)).</p>${cite}`;
    }
    $("#al-res", box).insertAdjacentHTML("beforeend", `<button class="primary" id="al-next">Next question</button>`);
    $("#al-next", box).onclick = () => algoQuestion(box, cfg);
  };
}
