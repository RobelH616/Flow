// Drill (#/drill): multiple-choice questions from the verified question bank, chosen by the learner model and
// marked instantly on the server (tools/learner/bank.py). No Claude call, so it costs no usage. Answers and
// explanations never reach the page before you submit. Every answer goes to the results log, a wrong one to the
// mistake log with the misconception its option was written to catch. Loaded before app.js.

const drTopic = (name) => { const c = CONCEPTS.find((x) => x.name === name); return c ? `<a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(name)}</a>` : esc(name); };

async function pageDrill() {
  const mixed = +qs().get("mixed") || 0;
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
  if (mixed) drillRun("", "drill", { n: mixed, onDone: (got, n) => { $("#dr-q").innerHTML = `<div class="card"><h2>${got} of ${n}</h2><div class="row" style="gap:8px"><a class="btn primary" href="#/session">Back to today's session</a></div></div>`; } });
  $("#dr-mod").onchange = (e) => { mod = e.target.value; store.set("drill-mod", mod); };
  $("#dr-go").onclick = () => drillRun(mod, "drill");
  $("#dr-diag").onclick = () => drillRun(mod, "diagnostic");
}

async function drillRun(module, mode, opts = {}) {
  const box = $("#dr-q");
  box.innerHTML = `<div class="card"><p class="small faint">Choosing questions…</p></div>`;
  let qs;
  try { qs = (await api("/api/drill/start", { module, mode, n: opts.n || 10, topic: opts.topic || "", topics: opts.topics || null })).questions; } catch (e) { box.innerHTML = `<div class="card"><p class="small" style="color:var(--weak)">${esc(e.message)}</p></div>`; return; }
  if (!qs.length) { box.innerHTML = `<div class="card"><p>${opts.topic ? "You've answered every question on this topic today. Come back tomorrow: an answer on a different day is what shows it has stuck." : mode === "diagnostic" ? "Every topic that has questions has been tested at least once: use Drill from here." : "Nothing useful to ask right now: you've answered these recently. Come back tomorrow, or add questions to the bank."}</p></div>`; return; }
  let i = 0, got = 0;
  const wrong = [];
  const show = () => {
    const q = qs[i];
    const t0 = Date.now();
    let pick = "", conf = "";
    box.innerHTML = `<div class="card"><div class="small faint">${opts.topic ? esc(opts.topic) : mode === "diagnostic" ? "Placement test" : "Drill"} · question ${i + 1} of ${qs.length} · ${esc(q.module)}</div>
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
      try { r = await api("/api/drill/answer", { module: q.module, id: q.id, choice: pick, confidence: conf, seconds: (Date.now() - t0) / 1000, mode }); }
      catch (e) { $("#dr-res").innerHTML = `<p class="small" style="color:var(--weak)">${esc(e.message)}</p>`; return; }
      got += r.correct ? 1 : 0;
      if (!r.correct) wrong.push(r.concepts[0]);
      $$(".dr-opt", box).forEach((b) => { if (b.dataset.k === r.answer) b.style.outline = "2px solid var(--strong)"; else if (b.dataset.k === pick) b.style.outline = "2px solid var(--weak)"; });
      const src = r.source && r.source.path ? `<a href="${fileUrl(r.source.path)}#page=${r.source.page}">${esc(r.source.file)} p.${r.source.page}</a>` : "";
      const res = $("#dr-res");
      res.innerHTML = `<p><b style="color:var(--${r.correct ? "strong" : "weak"})">${r.correct ? "Correct" : `Not quite: the answer is ${r.answer}`}</b>${r.correct && conf === "guess" ? " (a guess, so it will come back)" : ""}${!r.correct && conf === "sure" ? " — and you were sure, so this one matters" : ""}</p>
        ${r.diagnosis ? `<p class="small"><b>What probably happened:</b> ${esc(r.diagnosis)}${r.relapse ? " <b>You had fixed this one before; it has come back.</b>" : r.repeat ? " <b>You've made this mistake before.</b>" : ""}</p>` : ""}
        <div id="dr-exp" class="small"></div>
        <p class="small faint">${r.concepts.map(drTopic).join(", ")}${src ? " · " + src : ""}${r.origin === "lecturer" ? " · your lecturers' own question" : ""}${r.estimate != null ? ` · your estimate on this topic is now about ${r.estimate}% (likely ${r.low}-${r.high}%)` : ""}</p>
        <button class="primary" id="dr-next">${i + 1 < qs.length ? "Next question" : "Finish"}</button>`;
      renderMd(r.explain, $("#dr-exp"));
      $("#dr-next").onclick = () => { i += 1; i < qs.length ? show() : done(); };
      $("#dr-next").focus();
    };
  };
  const done = () => {
    if (opts.onDone) return opts.onDone(got, qs.length);
    const topics = [...new Set(wrong)];
    box.innerHTML = `<div class="card"><h2>${got} of ${qs.length}</h2>
      <p class="small">${topics.length ? "Lost marks on: " + topics.map(drTopic).join(", ") + ". Each wrong answer is in your <a href=\"#/mistakes\">mistake log</a> and will come back on a later day." : "Nothing wrong this time. These topics will come back when they're due, to check they have stuck."}</p>
      <div class="row" style="gap:8px"><button class="primary" id="dr-again">Another 10</button><a class="btn ghost" href="#/progress">Progress</a></div></div>`;
    $("#dr-again").onclick = () => drillRun(module, "drill");
  };
  show();
}

// ---------------------------------------------------------------- Learn path (#/path)
// A module's topics in teaching order, each behind a gate that only your own unaided answers open (tools/learner/path.py).
const PATH_STATE = { new: ["Not started", "var(--faint, #888)"], started: ["In progress", "var(--shaky)"], cleared: ["Cleared", "var(--strong)"],
  secured: ["Secured", "var(--strong)"], slipping: ["Slipping", "var(--weak)"] };

async function pagePath() {
  const mods = MODULES.map((m) => m.name);
  let mod = store.get("path-mod", "");
  if (!mods.includes(mod)) mod = mods[0];
  view.innerHTML = `<div class="head"><h1>Topics</h1><div class="row">${topicsViewToggle("path")}<select id="lp-mod">${mods.map((m) => `<option ${m === mod ? "selected" : ""}>${esc(m)}</option>`).join("")}</select></div></div><div id="lp-body"></div><div id="dr-q"></div>`;
  $("#lp-mod").onchange = (e) => { store.set("path-mod", e.target.value); pagePath(); };
  wireTopicsView();
  const p = await api("/api/path?module=" + encodeURIComponent(mod));
  const by = Object.fromEntries(p.topics.map((t) => [t.name, t]));
  const nxt = by[p.next];
  const gate = (t) => t.questions
    ? `<button class="primary" data-gate="${esc(t.name)}">${t.state === "slipping" ? "Review it" : t.answered ? "Keep going" : "Take the gate questions"}</button>`
    : p.preparing.includes(t.name) ? `<span class="small faint">Questions are being written and checked…</span>`
    : `<button data-prep="${esc(t.name)}" title="Claude writes questions from your lecture pages, then each one is solved a second time and checked before it is kept. Uses your Claude usage.">Write questions for this topic</button>`;
  const lectures = [];
  p.topics.forEach((t) => { const l = lectures[lectures.length - 1]; if (l && l.name === t.lecture) l.topics.push(t); else lectures.push({ name: t.lecture, topics: [t] }); });
  $("#lp-body").innerHTML = `<div class="card">
      <p class="small muted" style="margin-top:0">Work through the topics in the order they were taught. Each topic has a level from 0 to 5, worked out from your marked answers (hover it to see what the next level needs): 4 needs good answers on two separate days with one from memory, 5 an edge case and a teach-back as well. A topic is <b>cleared</b> when at least 3 of your own unaided answers average 80% over your last five, and <b>secured</b> once you've also got it right on a second day. Answers given in a tutor chat don't count: the gate only opens on what you can do alone.</p>
      <div style="height:10px;border-radius:5px;background:var(--line, #ddd);overflow:hidden"><div style="height:100%;width:${p.total ? (100 * p.cleared) / p.total : 0}%;background:var(--strong)"></div></div>
      <p class="small" style="margin-bottom:0"><b>${p.cleared}</b> of ${p.total} topics cleared, ${p.secured} secured${p.reviews.length ? `, <b style="color:var(--weak)">${p.reviews.length} slipping</b>` : ""}. ${p.no_questions.length ? `${p.no_questions.length} topics have no verified questions yet.` : ""}</p>
      ${p.pace ? `<p class="small" style="margin-bottom:0"><b>${esc(p.exam.name)}</b>, ${p.pace.days} days: ${esc(p.pace.say)} <a href="#/schedule">Schedule</a></p>` : ""}</div>
    ${p.reviews.length ? `<div class="card"><h3 style="margin-top:0">Review before you forget</h3>${p.reviews.map((n) => `<div class="row" style="justify-content:space-between;margin:6px 0"><span>${drTopic(n)} <span class="small faint">cleared, not seen for a while</span></span>${gate(by[n])}</div>`).join("")}</div>` : ""}
    ${nxt ? `<div class="card"><div class="small faint">Next up</div><h2 style="margin:4px 0">${esc(nxt.name)}</h2>
        <p class="small">${nxt.answered ? `${nxt.right} of ${nxt.answered} right so far. To clear it: ${esc(nxt.need)}.` : "Read the topic first, then answer its gate questions without help."}</p>
        <div class="row" style="gap:8px;flex-wrap:wrap"><a class="btn ghost" href="#/topic?path=${encodeURIComponent(nxt.path)}">Read the topic</a>${gate(nxt)}</div></div>`
      : `<div class="card"><b>Every topic that can be tested is cleared.</b> Keep them secured with Drill.</div>`}
    ${lectures.map((l) => `<div class="card"><h3 style="margin-top:0">${esc(l.name || "Other topics")}</h3>${l.topics.map((t) => `<div class="row" style="justify-content:space-between;gap:8px;margin:5px 0;flex-wrap:wrap">
        <span><span title="${PATH_STATE[t.state][0]}" style="display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:8px;background:${t.state === "new" ? "transparent" : PATH_STATE[t.state][1]};border:1.5px solid ${PATH_STATE[t.state][1]}"></span>${drTopic(t.name)}
          <span class="small faint">${t.skill ? `<span title="${esc(t.skill.name + ": " + t.skill.why + ". Next: " + t.skill.need)}" style="font-family:var(--mono);letter-spacing:-1px;margin-right:6px">${"█".repeat(t.skill.level)}${"░".repeat(5 - t.skill.level)}</span>${t.skill.level}/5 · ` : ""}${PATH_STATE[t.state][0]}${t.answered ? ` · ${t.right}/${t.answered} right` : ""}${!t.answered && t.practised ? ` · ${t.practised} tutor answer${t.practised > 1 ? "s" : ""} (drill questions clear it)` : ""}${t.blocked_by.length ? ` · first clear ${esc(t.blocked_by[0])}` : ""}${t.questions ? "" : " · no questions yet"}</span></span>
        ${t.name === p.next || t.blocked_by.length ? "" : t.questions ? `<button class="ghost small" data-gate="${esc(t.name)}">${t.state === "new" ? "Test out" : "Practise"}</button>` : ""}</div>`).join("")}
        ${(p.sheets[l.name] || []).map((w) => `<div class="row" style="gap:8px;margin:8px 0 0;padding-top:8px;border-top:1px solid var(--line, #ddd);flex-wrap:wrap"><span class="small faint">Then do</span>
          <a href="#/worksheet?path=${encodeURIComponent(w.path)}"><b>${esc(w.name)}</b></a><span class="small faint">${w.kind === "worksheet" ? "the lecturers' worksheet" : "lab / problem sheet"}${w.solutions ? " · solutions unlock after you try it" : ""}</span></div>`).join("")}</div>`).join("")}`;
  $$("[data-gate]").forEach((b) => (b.onclick = () => {
    $("#lp-body").style.display = "none";
    drillRun(mod, "drill", { topic: b.dataset.gate, n: 3, onDone: () => pagePath() });
  }));
  $$("[data-prep]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    const want = [b.dataset.prep, ...p.no_questions.filter((n) => n !== b.dataset.prep && !by[n].blocked_by.length)].slice(0, 4);
    try { await api("/api/path/prepare", { module: mod, topics: want }); toast(`Writing and checking questions for ${want.length} topic${want.length > 1 ? "s" : ""}. This takes a few minutes; reload this page after.`, 7000); b.outerHTML = `<span class="small faint">Questions are being written and checked…</span>`; }
    catch (e) { b.disabled = false; toast(e.message, 6000); }
  }));
}
