// Drill (#/drill): multiple-choice questions from the verified question bank, chosen by the learner model and
// marked instantly on the server (tools/learner/bank.py). No Claude call, so it costs no usage. Answers and
// explanations never reach the page before you submit. Every answer goes to the results log, a wrong one to the
// mistake log with the misconception its option was written to catch. Loaded before app.js.

const drTopic = (name) => { const c = CONCEPTS.find((x) => x.name === name); return c ? `<a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(name)}</a>` : esc(name); };

async function pageDrill() {
  const st = await api("/api/drill/status");
  const mods = st.modules.filter((m) => m.questions);
  let mod = store.get("drill-mod", "");
  if (!mods.find((m) => m.module === mod)) mod = mods[0]?.module || "";
  const row = (m) => `<tr><td>${esc(m.module)}</td><td>${m.questions}</td><td>${m.covered} of ${m.topics}</td><td>${m.untested}</td></tr>`;
  view.innerHTML = `<div class="head"><h1>Drill</h1></div>
    <div class="card"><p class="small muted" style="margin-top:0">Exam-style multiple choice from your verified question bank, picked for you: weak and fading topics first, questions that catch the mistakes you still make, and a few on topics you know so the picture stays honest. Marked instantly; every answer updates your learner model.</p>
      ${mods.length ? `<div class="row" style="gap:10px;flex-wrap:wrap">
          <select id="dr-mod">${mods.map((m) => `<option ${m.module === mod ? "selected" : ""}>${esc(m.module)}</option>`).join("")}</select>
          <button class="primary" id="dr-go">Drill 10 questions</button>
          <button id="dr-diag" title="One question on each topic you haven't been tested on yet, foundations first">Placement test</button></div>` : ""}
      <table class="small" style="margin-top:14px;width:100%"><tr><th align="left">Module</th><th align="left">Verified questions</th><th align="left">Topics covered</th><th align="left">Covered topics not yet tested</th></tr>${st.modules.map(row).join("")}</table>
      ${mods.length ? "" : `<p class="small" style="margin-top:12px">No verified questions yet. Build the bank with <code>python tools/learner/generate.py --module "Mathematics A"</code> (it uses your Claude usage, so run it when you aren't studying).</p>`}</div>
    <div id="dr-q"></div>`;
  if (!mods.length) return;
  $("#dr-mod").onchange = (e) => { mod = e.target.value; store.set("drill-mod", mod); };
  $("#dr-go").onclick = () => drillRun(mod, "drill");
  $("#dr-diag").onclick = () => drillRun(mod, "diagnostic");
}

async function drillRun(module, mode) {
  const box = $("#dr-q");
  box.innerHTML = `<div class="card"><p class="small faint">Choosing questions…</p></div>`;
  let qs;
  try { qs = (await api("/api/drill/start", { module, mode, n: 10 })).questions; } catch (e) { box.innerHTML = `<div class="card"><p class="small" style="color:var(--weak)">${esc(e.message)}</p></div>`; return; }
  if (!qs.length) { box.innerHTML = `<div class="card"><p>${mode === "diagnostic" ? "Every topic that has questions has been tested at least once: use Drill from here." : "Nothing useful to ask right now: you've answered these recently. Come back tomorrow, or add questions to the bank."}</p></div>`; return; }
  let i = 0, got = 0;
  const wrong = [];
  const show = () => {
    const q = qs[i];
    const t0 = Date.now();
    let pick = "", conf = "";
    box.innerHTML = `<div class="card"><div class="small faint">${mode === "diagnostic" ? "Placement test" : "Drill"} · question ${i + 1} of ${qs.length} · ${esc(module)}</div>
      <div id="dr-stem" style="margin:10px 0 14px"></div>
      <div id="dr-opts" style="display:grid;gap:8px">${Object.keys(q.options).map((k) => `<button class="dr-opt" data-k="${k}" style="text-align:left;white-space:normal;height:auto;padding:10px 12px"><b>${k}.</b> <span></span></button>`).join("")}</div>
      <div class="row" style="margin-top:12px;gap:8px;flex-wrap:wrap"><span class="small faint">How sure are you?</span>
        <div class="seg" id="dr-conf">${["guess", "unsure", "sure"].map((c) => `<button data-c="${c}">${c}</button>`).join("")}</div>
        <button class="primary" id="dr-check" disabled>Check</button></div>
      <div id="dr-res" style="margin-top:12px"></div></div>`;
    renderMd(q.stem, $("#dr-stem"));
    $$(".dr-opt", box).forEach((b) => {
      renderMd(q.options[b.dataset.k], $("span", b));
      const p = $("span p", b); if (p) p.style.display = "inline";
      b.onclick = () => { pick = b.dataset.k; $$(".dr-opt", box).forEach((x) => x.classList.toggle("primary", x === b)); ready(); };
    });
    const ready = () => { $("#dr-check").disabled = !pick || !conf; };
    $$("#dr-conf button", box).forEach((b) => (b.onclick = () => { conf = b.dataset.c; $$("#dr-conf button", box).forEach((x) => x.classList.toggle("on", x === b)); ready(); }));
    $("#dr-check").onclick = async () => {
      $("#dr-check").disabled = true;
      $$(".dr-opt, #dr-conf button", box).forEach((b) => (b.disabled = true));
      let r;
      try { r = await api("/api/drill/answer", { module, id: q.id, choice: pick, confidence: conf, seconds: (Date.now() - t0) / 1000, mode }); }
      catch (e) { $("#dr-res").innerHTML = `<p class="small" style="color:var(--weak)">${esc(e.message)}</p>`; return; }
      got += r.correct ? 1 : 0;
      if (!r.correct) wrong.push(r.concepts[0]);
      $$(".dr-opt", box).forEach((b) => { if (b.dataset.k === r.answer) b.style.outline = "2px solid var(--strong)"; else if (b.dataset.k === pick) b.style.outline = "2px solid var(--weak)"; });
      const src = r.source && r.source.path ? `<a href="${fileUrl(r.source.path)}#page=${r.source.page}">${esc(r.source.file)} p.${r.source.page}</a>` : "";
      const res = $("#dr-res");
      res.innerHTML = `<p><b style="color:var(--${r.correct ? "strong" : "weak"})">${r.correct ? "Correct" : `Not quite: the answer is ${r.answer}`}</b>${r.correct && conf === "guess" ? " (a guess, so it will come back)" : ""}${!r.correct && conf === "sure" ? " — and you were sure, so this one matters" : ""}</p>
        ${r.diagnosis ? `<p class="small"><b>What probably happened:</b> ${esc(r.diagnosis)}${r.relapse ? " <b>You had fixed this one before; it has come back.</b>" : r.repeat ? " <b>You've made this mistake before.</b>" : ""}</p>` : ""}
        <div id="dr-exp" class="small"></div>
        <p class="small faint">${r.concepts.map(drTopic).join(", ")}${src ? " · " + src : ""}${r.estimate != null ? ` · your estimate on this topic is now about ${r.estimate}% (likely ${r.low}-${r.high}%)` : ""}</p>
        <button class="primary" id="dr-next">${i + 1 < qs.length ? "Next question" : "Finish"}</button>`;
      renderMd(r.explain, $("#dr-exp"));
      $("#dr-next").onclick = () => { i += 1; i < qs.length ? show() : done(); };
      $("#dr-next").focus();
    };
  };
  const done = () => {
    const topics = [...new Set(wrong)];
    box.innerHTML = `<div class="card"><h2>${got} of ${qs.length}</h2>
      <p class="small">${topics.length ? "Lost marks on: " + topics.map(drTopic).join(", ") + ". Each wrong answer is in your <a href=\"#/mistakes\">mistake log</a> and will come back on a later day." : "Nothing wrong this time. These topics will come back when they're due, to check they have stuck."}</p>
      <div class="row" style="gap:8px"><button class="primary" id="dr-again">Another 10</button><a class="btn ghost" href="#/progress">Progress</a></div></div>`;
    $("#dr-again").onclick = () => drillRun(module, "drill");
  };
  show();
}
