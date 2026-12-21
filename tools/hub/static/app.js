// Study Hub front end: plain JS, hash routing, talks to hub.py.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $("#view");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const VAULT_NAME = "Uni Vault";
let CONCEPTS = [];
let MODULES = [];
let VAULT_ABS = "";   // for vscode:// links (set from /api/overview)

async function api(path, body) {
  const opts = body instanceof FormData ? { method: "POST", body }
    : body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opts);
  if (!r.ok) {   // Flask's error pages are HTML: keep just the message
    const t = await r.text();
    const msg = t.trimStart().startsWith("<") ? (new DOMParser().parseFromString(t, "text/html").querySelector("p")?.textContent || r.statusText) : t;
    throw new Error(`${r.status} ${msg}`);
  }
  return r.json();
}
function toast(msg, ms = 2800) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), ms);
}
const obsidianLink = (path) => `obsidian://open?vault=${encodeURIComponent(VAULT_NAME)}&file=${encodeURIComponent(path.replace(/\.md$/, ""))}`;
// obsidian:// and vscode:// links only work on this PC (with the app installed), never on the phone
const ON_PC = window.HUB_ON_PC ?? ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);   // set by the server
// a hub page for any vault file (Obsidian can't open code or data files, so those links used to do nothing)
const hubLink = (path) => {
  const proj = path.match(/^(Projects\/[^/]+)\//), prob = path.match(/^(Practice\/[^/]+\/[^/]+)\//);
  if (proj) return `#/project?dir=${encodeURIComponent(proj[1])}&file=${encodeURIComponent(path.slice(proj[1].length + 1))}`;
  if (prob && !path.includes("/.tests/")) return `#/problem?dir=${encodeURIComponent(prob[1])}`;
  if (path.endsWith(".md")) return `#/note?path=${encodeURIComponent(path)}`;
  if (/(^|\/)(Sources|working|Library)\//.test(path)) return "/file/" + path.split("/").map(encodeURIComponent).join("/");
  return ON_PC && VAULT_ABS ? `vscode://file/${encodeURI(VAULT_ABS + "/" + path)}` : `#/note?path=${encodeURIComponent(path)}`;
};
const pct = (v) => (v === null || v === undefined ? "–" : Math.round(v) + "%");
const qs = () => new URLSearchParams(location.hash.split("?")[1] || "");
const store = { get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
                set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
let alive = 0;
// ---------------------------------------------------------------- icons: one consistent line set (Lucide-style paths)
const ICON_PATHS = {
  home: '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
  calendar: '<rect x="3" y="4.5" width="18" height="16.5" rx="2"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4"/>',
  briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
  mic: '<rect x="9" y="2.5" width="6" height="11.5" rx="3"/><path d="M18.5 10.5a6.5 6.5 0 0 1-13 0M12 17v4.5"/>',
  topics: '<circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="19" r="2.2"/><circle cx="19" cy="19" r="2.2"/><path d="M12 7.2v3.3M10.6 12.4 6.4 17M13.4 12.4l4.2 4.6"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
  papers: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
  code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
  tutor: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  cards: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  mistakes: '<circle cx="12" cy="12" r="9.5"/><path d="M12 7.5v5M12 16h.01"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  pencil: '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  minus: '<path d="M5 12h14"/>',
  refresh: '<path d="M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M21 12a9 9 0 0 1-15 6.7L3 16M8 16H3v5"/>',
  play: '<path d="m7 4 13 8-13 8z"/>',
  bulb: '<path d="M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V16h8v-1.3A7 7 0 0 0 12 2z"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-1"/>',
  flag: '<path d="M4 22V4a1 1 0 0 1 1-1h12l-3 5 3 5H5"/>',
  clock: '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2"/>',
  alert: '<path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3z"/><path d="M12 9v4M12 17h.01"/>',
  back: '<path d="m12 19-7-7 7-7M19 12H5"/>',
  external: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  panel: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',
  info: '<circle cx="12" cy="12" r="9.5"/><path d="M12 16v-4M12 8h.01"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  map: '<path d="M14.1 6.3 9.9 3.7a2 2 0 0 0-1.8 0L3.6 6A1 1 0 0 0 3 7v13a1 1 0 0 0 1.4.9l4.7-2.3a2 2 0 0 1 1.8 0l4.2 2.6a2 2 0 0 0 1.8 0l4.5-2.3A1 1 0 0 0 21 18V5a1 1 0 0 0-1.4-.9l-4.7 2.3a2 2 0 0 1-1.8-.1z"/><path d="M15 5.8v15M9 3.2v15"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/>',
  book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
  tree: '<path d="M12 22v-7"/><path d="M8 15h8l-2.5-3.5H16L12 5l-4 6.5h2.5z"/><path d="M12 5 9 2.5M12 5l3-2.5"/>',
  trophy: '<path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M17 5h3v2a3 3 0 0 1-3 3M7 5H4v2a3 3 0 0 0 3 3"/>',
  branch: '<circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="7" r="2"/><path d="M6 7v10M18 9a6 6 0 0 1-6 6H6"/>',
  flame: '<path d="M12 22c4 0 7-3 7-7 0-4-3-6-4-9-1 2-2 3-4 3 0-2-1-4-2-6-2 3-4 6-4 12 0 4 3 7 7 7z"/>',
};
const icon = (name, size = 16) => `<svg class="i" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`; // bumps on every navigation so stale pollers stop

// ---------------------------------------------------------------- markdown
marked.setOptions({ breaks: true });
function renderMd(md, el) {
  md = String(md || "");
  md = md.replace(/^(> \[!(\w+)\]([-+]?) ?(.*)\n(?:>.*\n?)*)/gm, (block, _h, type, fold, title) => {
    const body = block.split("\n").slice(1).map((l) => l.replace(/^> ?/, "")).join("\n");
    return `<details${fold === "-" ? "" : " open"}><summary>${esc(title || type)}</summary>\n\n${body}\n\n</details>\n`;
  });
  md = md.replace(/!\[\[([^\]]+)\]\]/g, "");
  md = md.replace(/\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]/g, (_, target, alias) => {
    const name = target.split("/").pop().trim();
    const c = CONCEPTS.find((x) => x.name === name);
    const href = c ? `#/topic?path=${encodeURIComponent(c.path)}` : obsidianLink(target);
    return `<a class="wl${c ? "" : " missing"}" href="${href}">${esc(alias || name)}</a>`;
  });
  md = md.replace(/<!--[\s\S]*?-->/g, "");
  // Maths must be lifted out BEFORE markdown runs, otherwise `_` and `*` inside formulas become italics
  // (\hat{x}_{n-1} → \hat{x}{n-1}) and KaTeX gets garbage. Code is protected first so `$1` in shell code isn't maths.
  const code = [], maths = [];
  md = md.replace(/```[\s\S]*?```|`[^`\n]+`/g, (m) => `CODEPH${code.push(m) - 1}X`);
  md = md.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (m, d1, d2, i1, i2) => {
    maths.push({ tex: d1 ?? d2 ?? i1 ?? i2, display: d1 !== undefined || d2 !== undefined });
    return `MATHPH${maths.length - 1}X`;
  });
  md = bareTex(md, maths);
  md = subSup(md);
  md = md.replace(/CODEPH(\d+)X/g, (_, i) => code[+i]);
  let html = marked.parse(md);
  html = html.replace(/MATHPH(\d+)X/g, (_, i) => {
    const m = maths[+i];
    try { return katex.renderToString(m.tex, { displayMode: m.display, throwOnError: false, strict: "ignore" }); }
    catch { return esc(m.display ? `$$${m.tex}$$` : `$${m.tex}$`); }
  });
  el.innerHTML = sourceChips(html);
  el.classList.add("md");
  linkTimestamps(el);
  drawDiagrams(el);
}

// Bare LaTeX with no $ around it ("\\neg x \\wedge y"): a run of maths tokens holding a known command becomes inline
// KaTeX. Prose words (2+ letters) end the run, so only the formula is taken; unknown commands (paths) are left.
const TEX_CMDS = new Set(("neg lnot wedge land vee lor to rightarrow Rightarrow leftarrow Leftarrow leftrightarrow Leftrightarrow iff implies " +
  "forall exists nexists in notin ni subseteq subset supseteq supset cup cap bigcup bigcap emptyset varnothing setminus times cdot " +
  "leq le geq ge neq ne equiv approx sim cong oplus otimes overline bar hat frac sqrt sum prod mathbb mathcal mathrm text top bot " +
  "models vdash mid nmid ldots dots cdots infty alpha beta gamma delta epsilon theta lambda mu sigma pi phi psi omega Sigma Pi " +
  "circ langle rangle lfloor rfloor lceil rceil pmod bmod mod uparrow downarrow mapsto oplus binom choose pm div ast star").split(" "));
const TEX_TOK = /\\{1,2}[A-Za-z]+|\{[^{}\n]*\}|[A-Za-z]+|\d+(?:\.\d+)?|[()\[\]=+\-/<>|,'^_¬∧∨→↔⇒⇔∈∉⊆∪∩]|[ \t]+|[\s\S]/g;
function bareTex(md, maths) {
  if (!/\\[A-Za-z]/.test(md)) return md;
  const toks = md.match(TEX_TOK) || [];
  const isCmd = (t) => /^\\{1,2}[A-Za-z]+$/.test(t) && TEX_CMDS.has(t.replace(/^\\+/, ""));
  const mathy = (t) => isCmd(t) || /^(\{[^{}\n]*\}|[A-Za-z]|\d+(?:\.\d+)?|[()\[\]=+\-/<>|,'^_¬∧∨→↔⇒⇔∈∉⊆∪∩]|[ \t]+)$/.test(t);
  let out = "", i = 0;
  while (i < toks.length) {
    if (!isCmd(toks[i])) { out += toks[i++]; continue; }
    let a = i, b = i + 1;
    while (a > 0 && mathy(toks[a - 1])) a--;
    while (b < toks.length && mathy(toks[b])) b++;
    while (a < i && /^([ \t]+|,|a|I)$/.test(toks[a])) a++;   // edges: spaces, commas, the words "a" / "I"
    while (b > i + 1 && /^([ \t]+|,|\.|a|I)$/.test(toks[b - 1])) b--;
    out = out.slice(0, out.length - toks.slice(a, i).join("").length);
    const tex = toks.slice(a, b).join("").replace(/\\\\([A-Za-z])/g, "\\$1");
    maths.push({ tex, display: false });
    out += `MATHPH${maths.length - 1}X`;
    i = b;
  }
  return out;
}

// Plain-text maths from the question bank (µ_{A ∪ B^C}, ⋂_{i=1}^{3} A_i, B^C, x^2): real sub/superscripts, so the
// underscores don't show (or turn into italics). Only after a lone letter/symbol, never inside words (snake_case),
// HTML tags, URLs, code or $maths$ (already lifted out).
const SUBSUP_RE = /((?<![\w\\/.=%-])[A-Za-z0-9µμΣΠ⋂⋃∑∏∩∪]|\))((?:[_^](?:\{[^{}]*\}|[A-Za-z0-9](?![\w])))+)/g;
function subSup(md) {
  const one = (t) => t.replace(SUBSUP_RE, (m, base, tail) => base + tail.replace(/([_^])(\{([^{}]*)\}|([A-Za-z0-9]))/g,
    (_, op, _b, inner, ch) => { const x = inner !== undefined ? one(esc(inner)) : esc(ch); return op === "_" ? `<sub>${x}</sub>` : `<sup>${x}</sup>`; }));
  return md.split(/(<[^>]+>|https?:\/\/\S+)/).map((part, i) => (i % 2 ? part : one(part))).join("");
}

// A sentence with {{1}}, {{2}} gaps: rendered as markdown + maths, then each gap replaced by make(index) (an input or a
// reveal button). Paragraph wrappers are made inline so the gaps sit in the flow of the text.
function blanksOutOfMaths(text) {   // "$\\neg x {{1}} \\neg y$" -> "$\\neg x$ {{1}} $\\neg y$": a gap can't live inside KaTeX
  return String(text || "").replace(/\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g, (m, d, i) => {
    const inner = d ?? i;
    if (!/\{\{\d+\}\}/.test(inner)) return m;
    const q = d !== undefined ? "$$" : "$";
    return inner.split(/(\{\{\d+\}\})/).map((p) => (/^\{\{\d+\}\}$/.test(p) ? p : p.trim() ? `${q}${p.trim()}${q}` : "")).join(" ");
  });
}
function renderBlanks(text, el, make) {
  renderMd(blanksOutOfMaths(text).replace(/\{\{(\d+)\}\}/g, (_, n) => `BLANKPH${n}X`), el);
  el.innerHTML = el.innerHTML.replace(/BLANKPH(\d+)X/g, (_, n) => make(+n - 1));
  el.querySelectorAll("p").forEach((p) => (p.style.display = "inline"));
}
window.renderBlanks = renderBlanks;

// Source tags (tools/source_tags.py): where each point of an answer comes from. The hub has already checked every
// course tag against the page index, so "course ✓" = quote-checked this conversation, "course" = a real page.
function sourceChips(html) {
  // a tag written inside code is an example of the notation, not a claim: leave code alone
  return html.split(/(<pre[\s\S]*?<\/pre>|<code[\s\S]*?<\/code>)/).map((part, i) => (i % 2 ? part : sourceChipsIn(part))).join("");
}
function sourceChipsIn(html) {
  return html.replace(/\[(course ✓|course|added|generated)(?::\s*([^\]<]*))?\]/g, (_, kind, body) => {
    if (kind === "added") return `<span class="src added" title="Background the AI added: it is not in your lecture files, and may differ from how your lecturer does it">AI-added</span>`;
    if (kind === "generated") return `<span class="src gen" title="${esc(body || "Made by the AI (an example, question or model answer): not from your lecturer")}">AI-generated${body ? " ⚠" : ""}</span>`;
    const refs = (body || "").split(/\s*;\s*/).filter(Boolean).map((r) => {
      const m = r.match(/^(.+?) (p\.|line )(\d+)(?:, (.*))?$/);
      if (!m) return esc(r);
      const href = `/file/Modules/_/Sources/${encodeURIComponent(m[1])}${m[2] === "p." ? "#page=" + m[3] : ""}`;
      return `<a href="${href}" title="${esc(m[4] || "Open this page")}">${esc(m[1])} ${m[2]}${m[3]}</a>`;
    }).join("; ");
    return kind === "course ✓"
      ? `<span class="src ok" title="From your lecture files: a quote from this page was checked word-for-word">Your materials ✓ ${refs}</span>`
      : `<span class="src cited" title="This page exists in your lecture files, but nothing from it was quote-checked in this conversation">Cited ${refs}</span>`;
  });
}

// ```mermaid blocks in tutor answers and notes become diagrams. The library (MIT, pinned) is fetched only the first
// time a page actually contains one; if it can't load or a diagram doesn't parse, the code block stays as it is.
let mermaidLoading = null;
function drawDiagrams(el) {
  const blocks = [...el.querySelectorAll("pre > code.language-mermaid")];
  if (!blocks.length) return;
  mermaidLoading = mermaidLoading || new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = "https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js";
    // an AMD loader on the page (Monaco's `define`) would swallow the library instead of it setting window.mermaid
    const amd = window.define; window.define = undefined;
    s.onload = () => { window.define = amd; if (!window.mermaid) return fail(new Error("mermaid did not load"));
      window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "neutral" }); ok(); };
    s.onerror = (e) => { window.define = amd; fail(e); };
    document.head.appendChild(s);
  });
  mermaidLoading.then(async () => {
    for (const code of blocks) {
      try {
        const { svg } = await window.mermaid.render("mmd" + Math.random().toString(36).slice(2), code.textContent);
        const box = document.createElement("div");
        box.className = "diagram"; box.style.cssText = "overflow-x:auto;margin:10px 0";
        box.innerHTML = svg;
        code.parentElement.replaceWith(box);
      } catch { /* leave the code block */ }
    }
  }).catch(() => { mermaidLoading = null; });
}

// ---------------------------------------------------------------- YouTube: jump straight to the suggested moment
const ytId = (u) => (u.match(/(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/)|youtu\.be\/)([\w-]{11})/) || [])[1];
function ytStart(u) {
  const m = u.match(/[?&#](?:t|start)=(\d+h)?(\d+m)?(\d+)s?/);
  return m ? (parseInt(m[1]) || 0) * 3600 + (parseInt(m[2]) || 0) * 60 + +m[3] : 0;
}
function openVideo(id, start = 0, title = "") {
  $("#video-modal")?.remove();
  document.body.insertAdjacentHTML("beforeend", `<div id="video-modal" class="video-modal" role="dialog" aria-label="Video">
    <div class="video-box"><div class="row" style="justify-content:space-between;margin-bottom:8px"><span class="small muted">${esc(title)} · from ${Math.floor(start / 60)}:${String(start % 60).padStart(2, "0")}</span>
      <span class="row"><a class="btn ghost" href="https://www.youtube.com/watch?v=${id}&t=${start}s" target="_blank" rel="noopener">${icon("external", 14)} YouTube</a><button class="ghost" id="vm-close">${icon("x", 14)} Close</button></span></div>
    <div class="video-frame"><iframe src="https://www.youtube-nocookie.com/embed/${id}?start=${start}&autoplay=1&rel=0" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen></iframe></div></div></div>`);
  const close = () => { $("#video-modal")?.remove(); document.removeEventListener("keydown", esc_); };
  const esc_ = (e) => e.key === "Escape" && close();
  document.addEventListener("keydown", esc_);
  $("#vm-close").onclick = close;
  $("#video-modal").onclick = (e) => e.target.id === "video-modal" && close();
}
function linkTimestamps(root) {
  // 1) YouTube links open in the in-page player at their timestamp
  $$("a[href]", root).forEach((a) => {
    const id = ytId(a.href);
    if (id) a.onclick = (e) => { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); openVideo(id, ytStart(a.href), a.textContent.trim()); };
  });
  // (bare times like "13:32" are NOT turned into jumps: in explainer tables they're video lengths)
}

// ---------------------------------------------------------------- jobs (shown where they were started)
const running = new Set();
function updateBadge() { const b = $("#running-badge"); b.textContent = running.size; b.classList.toggle("hidden", !running.size); }
async function saveToVault(content, source, title) {
  const r = await api("/api/save", { content, source, title });
  toast(`Saved to Obsidian: ${r.path}`);
}
function changedLinks(changed) {
  return (changed || []).filter((p) => !p.startsWith("Chats/")).slice(0, 6).map((p) => {
    const name = p.split("/").pop().replace(/\.md$/, "");
    let href = hubLink(p);
    if (p.startsWith("Papers/") && !p.includes("/.schemes/")) href = p.endsWith(" - Marked.md") ? `#/note?path=${encodeURIComponent(p)}` : `#/paper?path=${encodeURIComponent(p)}`;
    else if (p.startsWith("Practice/") && p.endsWith("README.md")) href = `#/problem?dir=${encodeURIComponent(p.replace(/\/README\.md$/, ""))}`;
    else if (p.includes("/Concepts/")) href = `#/topic?path=${encodeURIComponent(p)}`;
    else if (p.includes("/.schemes/")) return "";
    return `<a class="btn" href="${href}">${icon(p.startsWith("Papers/") ? "papers" : p.startsWith("Practice/") ? "code" : "file")} ${esc(name)}</a>`;
  }).join("");
}
// Was this answer checked against the lecturers' material (tools/ask_course.py → local page index)?
const COURSE_KINDS = ["chat", "mark", "paper_full", "paper_targeted", "paper_topic", "paper_quick", "check", "hint", "teach", "problem"];
function checkBadge(j) {
  const cs = j.checks || [];
  if (!COURSE_KINDS.includes(j.kind) && !cs.length) return "";
  const bad = cs.filter((c) => !c.ok).length, good = cs.filter((c) => c.ok).length;
  const s = j.sources, n = s ? [[s.verified, "from your materials ✓"], [s.unchecked, "cited, not quote-checked"], [s.added, "AI-added"], [(s.generated || 0) + (s.missing || 0), "AI-generated"]].filter((x) => x[0]).map((x) => `${x[0]} ${x[1]}`).join(" · ") : "";
  const src = n ? `<div class="small muted check-badge">Points: ${n}${s.missing ? ` · <b style="color:var(--weak)">${s.missing} cited a page that isn't in your files (relabelled AI-generated)</b>` : ""}</div>` : "";
  if (src) return (bad ? `<div class="tag shaky check-badge">${icon("alert", 13)} ${bad} fact check${bad > 1 ? "s" : ""} couldn't be checked against your lecture notes yet (queued)</div>` : "") + src;
  if (bad) return `<div class="tag shaky check-badge">${icon("alert", 13)} ${bad} fact check${bad > 1 ? "s" : ""} couldn't be checked against your lecture notes yet (queued)</div>`;
  if (good) return `<div class="tag strong check-badge">${icon("check", 13)} Checked against your lecture notes (${good} lookup${good > 1 ? "s" : ""})</div>`;
  return `<div class="tag untested check-badge">${icon("info", 13)} Not checked against lecture notes</div>`;
}
// Undo a finished job: restores the files it changed (files you edited since are kept and listed)
function addUndo(el, j) {
  const links = $(".links", el);
  if (!links || j.kind === "chat" || j.kind === "sync" || !(j.changed || []).length) return;
  if (j.undone) { links.insertAdjacentHTML("beforeend", `<span class="small faint">Undone</span>`); return; }
  links.insertAdjacentHTML("beforeend", `<button class="ghost undo-job">${icon("undo", 14)} Undo</button>`);
  $(".undo-job", links).onclick = async (e) => {
    const files = j.changed.map((p) => "• " + p.split("/").pop().replace(/\.md$/, "")).join("\n");
    if (!confirm(`Undo "${j.title}"?\n\nThis puts these back to how they were before it ran:\n${files}\n\nFiles you've edited since are kept.`)) return;
    try {
      const r = await api(`/api/job/${j.id}/undo`, {});
      e.target.closest("button").outerHTML = `<span class="small faint">Undone (${r.restored.length} file${r.restored.length === 1 ? "" : "s"} restored${r.skipped.length ? `, ${r.skipped.length} kept because you edited them` : ""})</span>`;
      toast("Undone");
    } catch (err) { toast(err.message.replace(/^\d+ /, "").slice(0, 140), 6000); }
  };
}
// Reply chips: a tutor turn may end with "**Reply:** a | b | c" (TUTOR_PROMPT rule 3c); shown as buttons that send
// that text as the student's message (the cue_user pattern from OpenMAIC, MIT @36aa75eb). Only on the latest turn.
function cueChips(root, onChip) {
  const ps = [...root.querySelectorAll("p")].filter((p) => /^\s*Reply:/.test(p.textContent) && p.querySelector("strong"));
  const p = ps[ps.length - 1];
  if (!p) return;
  const opts = p.textContent.replace(/^\s*Reply:\s*/, "").split("|").map((x) => x.trim()).filter(Boolean).slice(0, 4);
  if (opts.length < 2 || !onChip) { p.remove(); return; }
  const box = document.createElement("div");
  box.className = "cue-chips"; box.setAttribute("role", "group"); box.setAttribute("aria-label", "Quick replies");
  opts.forEach((o) => { const c = document.createElement("button"); c.className = "ghost small cue-chip"; c.textContent = o;
    c.onclick = () => { box.querySelectorAll("button").forEach((x) => (x.disabled = true)); c.classList.add("on"); onChip(o); };
    box.appendChild(c); });
  p.replaceWith(box);
}
// Render a live job card into `el`. Resolves when the job finishes.
function jobCard(el, id, { onDone, compact, onCancel, dismiss, onChip } = {}) {
  const token = alive;
  running.add(id); updateBadge();
  el.innerHTML = `<div class="job"><div class="title"><span class="spinner"></span><span class="t">Working…</span><button class="ghost small job-stop" title="Stop this (e.g. a message sent by mistake)">Cancel</button></div>
    <ul class="steps"></ul><div class="live"></div><div class="result"></div><div class="links"></div></div>`;
  $(".job-stop", el).onclick = async (e) => {
    e.stopPropagation(); e.target.disabled = true; e.target.textContent = "Cancelling…";
    await api(`/api/job/${id}/cancel`, {}).catch(() => {});
    if (onCancel) onCancel();
  };
  let shownStream = "";
  return new Promise((resolve) => {
    const tick = async () => {
      let j; try { j = await api(`/api/job/${id}`); } catch { return setTimeout(tick, 3000); }
      if (token !== alive || !document.body.contains(el)) { if (j.status === "running") setTimeout(tick, 4000); else { running.delete(id); updateBadge(); } return; }
      $(".t", el).textContent = j.title;
      $(".steps", el).innerHTML = (j.log || []).slice(-5).map((s) => `<li>${esc(s)}</li>`).join("");
      if (j.status === "running") {
        if (!compact && j.stream && j.stream !== shownStream) { shownStream = j.stream; renderMd(j.stream, $(".live", el)); }
        return setTimeout(tick, 900);
      }
      running.delete(id); updateBadge(); loadUsage();
      $(".job-stop", el)?.remove();
      if (dismiss) {   // a summary that shouldn't hang around (Home): × closes it for good
        $(".title", el).insertAdjacentHTML("beforeend", `<button class="ghost small job-x" title="Close this summary" aria-label="Close">${icon("x", 14)}</button>`);
        $(".job-x", el).onclick = () => { const d = store.get("dismissed-jobs", []); store.set("dismissed-jobs", [...d.slice(-50), id]); el.innerHTML = ""; };
      }
      if (j.status === "cancelled") { $(".spinner", el).outerHTML = `<span class="faint">${icon("x", 14)}</span>`; $(".steps", el).remove(); $(".result", el).textContent = "Cancelled."; return resolve(j); }
      if (j.status === "done") $(".steps", el).remove();  // the step trail is only progress; once done, show just the answer
      $(".spinner", el).outerHTML = j.status === "done" ? `<span class="ok">${icon("check")}</span>` : `<span class="bad">${icon("alert")}</span>`;
      $(".live", el).innerHTML = "";
      if (j.status !== "done" && j.kind !== "sync" && !j.retried_as) {
        $(".links", el).insertAdjacentHTML("beforeend", `<button class="primary retry">${icon("refresh", 14)} Retry</button>`);
        setTimeout(() => { const b = $(".retry", el); if (b) b.onclick = async () => { const r = await api(`/api/job/${id}/retry`, {}); jobCard(el, r.job, { onDone, compact }); }; });
      }
      if (j.result) {
        if (dismiss && j.status === "done") {   // Home: a one-line "done" with the summary folded away
          $(".result", el).innerHTML = `<details class="job-sum"><summary class="small muted">Show what it did</summary><div></div></details>`;
          renderMd(j.result, $(".job-sum div", el));
        } else renderMd(j.result, $(".result", el));
        if (j.kind === "chat") cueChips($(".result", el), onChip);
        $(".result", el).insertAdjacentHTML("afterbegin", checkBadge(j));
        $(".links", el).insertAdjacentHTML("afterbegin", changedLinks(j.changed) + (j.saved_to
          ? `<a class="btn ghost" href="${hubLink(j.saved_to)}" title="${esc(j.saved_to)}">${icon("check", 14)} Saved in Obsidian</a>`
          : j.status === "done" && j.kind !== "chat" ? `<button class="ghost save">Save to Obsidian</button>` : ""));
        if ($(".save", el)) $(".save", el).onclick = () => saveToVault(j.result, "claude", j.title);
        addUndo(el, j);
        if (j.user_message && j.kind === "followup") $(".result", el).insertAdjacentHTML("afterbegin", `<div class="fu-q small muted">You asked: ${esc(j.user_message)}</div>`);
        if (j.status === "done" && FOLLOWUPS[j.kind]) followUpBox(el, j, { onDone, compact });
      }
      resolve(j); onDone && onDone(j);
    };
    tick();
  });
}
// Follow-up questions on feedback: they resume the same Claude session, so it builds on what it already said
const CODE_FU = ["Why is that wrong?", "Give me a smaller hint", "Explain that tool finding in plain words", "What edge case should I test?", "Is my approach right, just buggy?"];
const FOLLOWUPS = { check: CODE_FU, hint: CODE_FU, followup: CODE_FU, problem: ["What should I read first?", "Explain the spec in simpler words"],
  mark: ["Why did I lose those marks?", "Show a full-marks answer for the part I lost most on", "Give me a similar question to try"],
  teach: ["Explain that differently", "Give me a question on it"] };
function followUpBox(el, j, opts) {
  const chips = FOLLOWUPS[j.kind === "followup" ? (JOBS_KIND[j.id] || "check") : j.kind] || CODE_FU;
  const card = $(".job", el) || el;
  card.insertAdjacentHTML("beforeend", `<div class="fu"><div class="fu-chips">${chips.map((c) => `<button class="ghost small" data-fu="${esc(c)}">${esc(c)}</button>`).join("")}</div>
    <div class="fu-row"><input placeholder="Ask a follow-up about this feedback…" aria-label="Follow-up question"><button class="primary">Ask</button></div></div>`);
  const box = card.lastElementChild, input = $("input", box);
  const ask = async (q) => {
    q = q.trim(); if (!q) return;
    box.querySelectorAll("button, input").forEach((x) => (x.disabled = true));
    try {
      const { job } = await api(`/api/job/${j.id}/followup`, { question: q });
      JOBS_KIND[job] = j.kind === "followup" ? JOBS_KIND[j.id] || "check" : j.kind;
      box.remove();
      const next = document.createElement("div"); next.className = "fu-thread"; el.after(next);
      jobCard(next, job, opts);
    } catch (e) { toast(e.message.slice(0, 140)); box.querySelectorAll("button, input").forEach((x) => (x.disabled = false)); }
  };
  $$("[data-fu]", box).forEach((b) => (b.onclick = () => ask(b.dataset.fu)));
  $(".fu-row button", box).onclick = () => ask(input.value);
  input.onkeydown = (e) => { if (e.key === "Enter") ask(input.value); };
}
const JOBS_KIND = {};   // follow-up job id → the kind of feedback it follows (for its suggested questions)
async function startAction(payload, el, opts) {
  const { job } = await api("/api/action", payload);
  return jobCard(el, job, opts);
}
// Re-attach the most recent job for this page (so results don't vanish when you navigate away and back).
async function restoreJob(context, el, opts = {}) {
  const js = await api(`/api/jobs?context=${encodeURIComponent(context)}`);
  const j = js[0];
  if (!j || store.get("dismissed-jobs", []).includes(j.id)) return;
  if (j.status === "running" || Date.now() / 1000 - (j.finished || 0) < (opts.maxAge || 86400)) jobCard(el, j.id, opts);
}

// ---------------------------------------------------------------- shared UI
const moduleOptions = (sel = "", all = true) => (all ? '<option value="">All modules</option>' : "") +
  MODULES.map((m) => `<option ${m.name === sel ? "selected" : ""}>${esc(m.name)}</option>`).join("");
function bandBar(b) {
  const total = Object.values(b).reduce((a, c) => a + c, 0) || 1;
  return `<div class="bar">${["strong", "shaky", "weak", "untested"].map((k) => `<span style="width:${(100 * b[k]) / total}%;background:var(--${k})"></span>`).join("")}</div>`;
}
// Topic suggestions for one module only ("" = every module)
function topicOptions(module) {
  return CONCEPTS.filter((c) => !module || c.module === module).map((c) => `<option>${esc(c.name)}</option>`).join("");
}
function linkTopicList(moduleSelect, input, datalist) {
  const fill = () => {
    datalist.innerHTML = topicOptions(moduleSelect.value);
    if (input.value && !CONCEPTS.some((c) => c.name === input.value && (!moduleSelect.value || c.module === moduleSelect.value))) input.value = "";
    input.placeholder = moduleSelect.value ? `Any ${moduleSelect.value} topic` : "Any topic";
  };
  moduleSelect.addEventListener("change", fill); fill();
}
const chip = (c) => `<a class="chip ${c.band}" href="#/topic?path=${encodeURIComponent(c.path)}" title="${esc(c.module)}">${esc(c.name)}<span class="pct">${(c.est ?? c.mastery) === null ? "" : pct(c.est ?? c.mastery)}</span></a>`;

// ---------------------------------------------------------------- Home
// Today's plan: a few sessions that fit the time you have, each with the reason it was picked (tools/hub/planner.py)
const PLAN_PROMPTS = {
  learn: (s) => `Teach me ${s.concept} from the start, using my course's notation, then check I've understood with a question.`,
  practise: (s) => `Exam practice on ${s.concept}: set me exam-style questions one at a time and mark them strictly.`,
  recall: (s) => `Quick retrieval practice on ${s.concept}: 3 short questions of different types, one at a time, no notes.`,
};
// ---------------------------------------------------------------- Daily session: cards → 5 interleaved questions → 1 problem
const todayKey = () => new Date().toISOString().slice(0, 10);
const sessionState = () => store.get("session", {});
function setSession(patch) { const s = sessionState(); store.set("session", { ...(s.date === todayKey() ? s : { date: todayKey() }), ...patch }); }
async function pageSession() {
  setSession({ active: true });
  const s = await api("/api/session");
  const st = sessionState();
  const step = (n, title, sub, href, done, ready = true) => `<div class="card sess-step ${done ? "done" : ""}">
    <div class="sess-n">${done ? icon("check", 16) : n}</div><div style="flex:1"><b>${title}</b><div class="small muted">${sub}</div></div>
    ${ready ? `<a class="btn ${done ? "ghost" : "primary"}" href="${href}" data-step="${n}">${done ? "Again" : "Go"}</a>` : `<span class="small faint">preparing…</span>`}</div>`;
  const t = s.today;
  view.innerHTML = `<div class="head"><div><div class="eyebrow">About 30 minutes</div><h1>Today's session</h1></div></div>
    ${step(1, `Flashcards (${s.cards_due} due)`, "Spaced repetition: a few minutes keeps everything you've learned.", "#/cards", st.cards || !s.cards_due)}
    ${s.drill ? step(2, "5 mixed questions", "From your verified question bank, across modules: weak and fading topics first. Marked instantly.", "#/drill?mixed=5", st.questions)
      : step(2, "5 mixed questions", s.set ? "Interleaved across modules, weighted to your weak and due topics. Marked instantly." : "Being written now from your weak and due topics (a couple of minutes); do the cards first.",
      s.set ? `#/paper?path=${encodeURIComponent(s.set.path)}` : "#/session", st.questions || (s.set && s.set.status === "marked"), !!s.set)}
    ${step(3, "One coding problem", s.problem ? `${esc(s.problem.name)} · ${esc(s.problem.module)} (write it yourself, then run the tests)` : "No open problem: set one on the Code page.",
      s.problem ? `#/problem?dir=${encodeURIComponent(s.problem.dir)}` : "#/code", st.problem)}
    <div class="card"><h2>What changed today</h2><ul class="list small">
      <li><span>Flashcards reviewed</span><b>${t.cards}</b></li>
      <li><span>Exam-style questions answered</span><b>${t.questions ? `${t.questions} (${t.marks}/${t.of})` : 0}</b></li>
      <li><span>Coding test runs</span><b>${t.test_runs}</b></li>
      ${t.topics.length ? `<li><span>Topics practised</span><span>${t.topics.slice(0, 8).map(esc).join(", ")}</span></li>` : ""}</ul>
      <p class="small faint" style="margin-bottom:0">Mastery changes are on each topic and in Progress.</p></div>`;
  $$("[data-step]").forEach((a) => a.addEventListener("click", () => setSession({ current: +a.dataset.step, [["", "cards", "questions", "problem"][+a.dataset.step]]: true })));
  if (!s.set && !s.drill) setTimeout(() => { if (location.hash.startsWith("#/session")) pageSession(); }, 30000);
}
// study-time heartbeat: one ping a minute while the page is visible and you've interacted in the last 2 minutes
let lastActive = Date.now();
["pointerdown", "keydown", "scroll", "touchstart"].forEach((e) => addEventListener(e, () => (lastActive = Date.now()), { passive: true }));
setInterval(() => {
  if (document.visibilityState !== "visible" || Date.now() - lastActive > 120000) return;
  const page = (location.hash.replace(/^#\//, "").split("?")[0]) || "home";
  api("/api/activity", { page }).catch(() => {});
}, 60000);
// a slim bar on the cards/paper/problem pages while a session is running, so it's one tap back
function sessionBar() {
  const s = sessionState();
  if (!(s.active && s.date === todayKey()) || location.hash.startsWith("#/session") || location.hash.startsWith("#/home") || location.hash === "") return;
  view.insertAdjacentHTML("afterbegin", `<a class="sess-bar small" href="#/session">${icon("arrow", 13)} Today's session · step ${s.current || 1} of 3 · back to the session</a>`);
}

// ---------------------------------------------------------------- Vault health: a read-only check of the notes (tools/vault_lint.py)
async function pageHealth() {
  const days = store.get("health-stale", 120);
  view.innerHTML = `<div class="head"><h1>Vault health</h1><div class="row"><label class="small">Stale after <select id="vh-days">${[30, 60, 120, 240].map((d) => `<option ${d === days ? "selected" : ""}>${d}</option>`).join("")}</select> days</label><button id="vh-again" class="ghost">Check again</button></div></div>
    <p class="small muted" style="margin-top:-12px">A check of your Obsidian notes. It only reports: <b>nothing here changes a note</b>, so what to do about each item is yours to decide (open it in Obsidian and fix, link or leave it).</p><div id="vh-body"><div class="card empty">Reading every note…</div></div>`;
  const load = async (fresh) => {
    const h = await api(`/api/vault-health?stale_days=${store.get("health-stale", 120)}${fresh ? "&fresh=1" : ""}`);
    const open = (p) => `<a href="${hubLink(p)}">${esc(p.replace(/\.md$/, ""))}</a>${ON_PC ? ` <a class="small faint" href="${obsidianLink(p)}">Obsidian</a>` : ""}`;
    const folder = (p) => p.split("/").slice(0, p.startsWith("Modules/") ? 2 : 1).join("/");
    const byFolder = {};
    h.broken.forEach((b) => (byFolder[folder(b.note)] ||= []).push(b));
    $("#vh-body").innerHTML = `<div class="card"><b>${h.notes}</b> notes checked on ${esc(h.checked)}: <b>${h.broken_total}</b> broken link${h.broken_total === 1 ? "" : "s"} in ${h.broken.length} note${h.broken.length === 1 ? "" : "s"}, <b>${h.orphans.length}</b> orphan${h.orphans.length === 1 ? "" : "s"}, <b>${h.stale.length}</b> not touched for ${h.stale_days}+ days.</div>
      <div class="card"><h2>Broken links</h2><p class="small muted" style="margin-top:-4px">A link to a note or file that doesn't exist: usually a topic that was renamed, or one the notes mention but that was never written.</p>
        ${h.broken.length ? Object.entries(byFolder).sort((a, b) => b[1].length - a[1].length).map(([f, notes]) => `<details${Object.keys(byFolder).length === 1 ? " open" : ""}><summary><b>${esc(f)}</b> <span class="small faint">${notes.reduce((n, b) => n + b.links.length, 0)} in ${notes.length} note${notes.length === 1 ? "" : "s"}</span></summary>
          <ul class="list small">${notes.map((b) => `<li><div>${open(b.note)}<div class="faint">${b.links.slice(0, 8).map((l) => `line ${l.line}: <code>${esc(l.link)}</code>`).join(" · ")}${b.links.length > 8 ? ` · and ${b.links.length - 8} more` : ""}</div></div></li>`).join("")}</ul></details>`).join("") : '<p class="small muted">None.</p>'}</div>
      <div class="cols"><div class="card"><h2>Orphan notes</h2><p class="small muted" style="margin-top:-4px">Topic, lecture, book and explanation notes that nothing links to, so you won't come across them.</p>
        ${h.orphans.length ? `<ul class="list small">${h.orphans.map((o) => `<li><span>${open(o.note)}</span></li>`).join("")}</ul>` : '<p class="small muted">None.</p>'}</div>
      <div class="card"><h2>Not touched for a long time</h2><p class="small muted" style="margin-top:-4px">Topic and lecture notes with no change, test or study date in ${h.stale_days} days, oldest first.</p>
        ${h.stale.length ? `<ul class="list small">${h.stale.slice(0, 60).map((o) => `<li><span>${open(o.note)}</span><span class="faint">${o.days} days (${esc(o.updated)})</span></li>`).join("")}</ul>${h.stale.length > 60 ? `<p class="small faint">and ${h.stale.length - 60} more</p>` : ""}` : '<p class="small muted">None.</p>'}</div></div>`;
  };
  $("#vh-days").onchange = (e) => { store.set("health-stale", +e.target.value); load(); };
  $("#vh-again").onclick = () => load(true);
  load();
}

// ---------------------------------------------------------------- Exam notes sheets (Maths A, IFP): advice from evidence; the student writes it
async function pageNotesSheet() {
  const mod = qs().get("module") || store.get("sheet-mod", "Mathematics A");
  const s = await api(`/api/notes-sheet?module=${encodeURIComponent(mod)}`);
  store.set("sheet-mod", s.module);
  const sheetLink = s.sheet.exists ? `<a class="btn" href="#/note?path=${encodeURIComponent(s.sheet.path)}">Open my sheet (${s.sheet.words} words)</a>` : "";
  view.innerHTML = `<div class="seg" style="margin-bottom:14px">${s.modules.map((m) => `<button data-sm="${esc(m)}" class="${m === s.module ? "on" : ""}">${esc(cramShort(m))}</button>`).join("")}</div>
    <div class="head"><div><div class="eyebrow">${esc(s.module)} exam</div><h1>Notes sheet</h1></div><div class="row">${sheetLink}
      ${ON_PC ? `<a class="btn ghost" href="${obsidianLink(s.sheet.path)}">${s.sheet.exists ? "Edit" : "Start it"} in Obsidian</a>` : ""}</div></div>
    <p class="small muted" style="margin-top:-12px">The exam allows ${esc(s.sides)}. <b>You write it</b>: deciding what goes on it is revision in itself. This page shows what your own results say deserves the space. Write it in Obsidian at <code>${esc(s.sheet.path)}</code> (then copy it by hand or print it); every saved version is kept.</p>
    <div class="cols"><div class="stack">
      ${(s.traps || []).length ? `<div class="card"><h2>Candidates from your top traps</h2><p class="small muted" style="margin-top:-4px">Your own "what will I check next time" lines and the wrong ideas you've had more than once or confidently. The strongest case for a line on the sheet.</p><ul class="list small">${s.traps.map((t) => `<li><div><b>${esc(t.check)}</b>${t.hc ? ` <span class="tag weak">confident error</span>` : ""}${t.open ? "" : ` <span class="tag">fixed</span>`}<div class="faint">${t.concepts.map(esc).join(", ")} · ×${t.count}${t.source === "reflection" ? " · your words" : ""}</div></div></li>`).join("")}</ul></div>` : ""}
      <div class="card"><h2>Mistakes you're still making</h2>${s.mistakes.length ? `<ul class="list small">${s.mistakes.map((m) => `<li><div><b>${esc(m.concept)}</b>${m.repeats ? ` <span class="tag weak">repeated</span>` : ""}<div class="faint">${esc(m.question)}: you put ${esc(m.mine)}, answer ${esc(m.expected)}${m.why ? ` · ${esc(m.why)}` : ""}</div></div></li>`).join("")}</ul>` : '<p class="small muted">None recorded yet. Do Maths A mocks and worksheets: the mistakes they reveal are the best candidates for the sheet.</p>'}</div>
      <div class="card"><h2>Flashcards you keep missing</h2>${s.misses.length ? `<ul class="list small">${s.misses.map(([q, n]) => `<li><span>${esc(q)}</span><b>${n}×</b></li>`).join("")}</ul>` : '<p class="small muted">None yet.</p>'}</div>
    </div><div class="stack">
      ${(s.fading || []).length ? `<div class="card"><h2>Fading</h2><p class="small muted" style="margin-top:-4px">You knew these, and haven't been tested on them since: a line on the sheet is cheap insurance.</p><ul class="list small">${s.fading.map((c) => `<li><a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.name)}</a><span class="faint">${c.was}% on ${esc(c.last)}, about ${c.now}% now</span></li>`).join("")}</ul></div>` : ""}
      ${(s.patterns || []).length ? `<div class="card"><h2>Mistakes you repeat across topics</h2><ul class="list small">${s.patterns.map((p) => `<li><div><b>${esc(p.name)}</b> ×${p.count}${p.open ? ` <span class="tag weak">${p.open} open</span>` : ""}<div class="faint">${esc(p.what)} · ${p.topics.map(esc).join(", ")}</div></div></li>`).join("")}</ul></div>` : ""}
      <div class="card"><h2>Weakest topics</h2>${s.weak.length ? `<ul class="list small">${s.weak.map((c) => `<li><a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.name)}</a><b>${Math.round(c.mastery)}%</b></li>`).join("")}</ul>` : '<p class="small muted">No Maths A topic tested yet.</p>'}</div>
      <div class="card"><h2>Draft to start from</h2><p class="small muted">Short on time? Claude writes a dense, cited draft of the highest-yield facts for this multiple-choice exam plus your own weak spots, in <code>${esc(s.draft.path)}</code>. Edit it into your own sheet; run it again as your weak spots change (it replaces the old draft, never your sheet).</p>
        <div class="row">${s.draft.exists ? `<a class="btn" href="#/note?path=${encodeURIComponent(s.draft.path)}">Open the draft</a>` : ""}<button id="ns-draft">${s.draft.exists ? "Redo the draft" : "Write a draft"}</button></div><div id="ns-djob" style="margin-top:10px"></div></div>
      <div class="card"><h2>Cited advice</h2><p class="small muted">Claude ranks what to include by marks at stake, checks the wording against the lecture notes (file + page), and says what to leave off. It doesn't write the sheet.</p><button id="ns-ask">Get advice</button><div id="ns-job" style="margin-top:10px"></div></div>
      <div class="card"><h2>Versions</h2>${s.versions.length ? `<ul class="list small">${s.versions.map((v) => `<li><span>${esc(v.date)}</span><span class="faint">${esc(v.msg)}</span></li>`).join("")}</ul>` : '<p class="small muted">No versions yet: they appear as you edit the sheet.</p>'}</div>
    </div></div>`;
  restoreJob(`notes-sheet:${s.module}`, $("#ns-job"));
  restoreJob(`notes-sheet-draft:${s.module}`, $("#ns-djob"));
  $$("[data-sm]").forEach((b) => (b.onclick = () => { location.hash = `#/notes-sheet?module=${encodeURIComponent(b.dataset.sm)}`; }));
  $("#ns-ask").onclick = () => startAction({ action: "notes_sheet", module: s.module, context: `notes-sheet:${s.module}` }, $("#ns-job"));
  $("#ns-draft").onclick = () => startAction({ action: "notes_sheet_draft", module: s.module, context: `notes-sheet-draft:${s.module}` }, $("#ns-djob"), { onDone: () => pageNotesSheet() });
}

// One assessment: days left, then readiness from unseen first attempts only (never fake precision)
function readinessRow(d) {
  const r = d.readiness || {};
  const examLike = !/coursework|assignment/i.test(d.name || "");   // coursework is yours alone: no readiness for it
  return `<div class="deadline"><div class="days ${d.days <= 7 ? "soon" : ""}">${d.days <= 0 ? "today" : d.days + "d"}</div>
    <div style="flex:1;min-width:0"><div class="small" style="font-weight:500">${esc(d.name.replace(/\s*\([^)]*\)\s*$/, ""))}</div>
      <div class="small faint">${esc(d.module)} · ${esc(d.date)}${d.weight ? " · " + esc(d.weight) : ""}${examLike && r.enough ? ` · predicted <b>${r.predicted}%</b>` : ""}</div></div></div>`;
}

// Mock exams: one tap per module; a fresh unseen mock is kept ready in the background
// Personal mocks (tools/mock_design.py): only written when you press Generate, once every lecture of the module is
// learnt; designed from your results (fix weak spots, probe untested topics, maintain fading ones, sharpen strong ones).
function mockBtn(m, small = false) {
  if (!m) return "";
  const name = esc(small ? "" : cramShort(m.module)), cls = small ? "small " : "";
  if (m.ready) return `<button class="${cls}primary" data-mock="${esc(m.module)}" title="${esc(m.ready.name)}">${name}<span class="small">Start mock</span></button>`;
  if (m.building) return `<button class="${cls}" disabled title="${esc((m.build.steps || []).slice(-1)[0] || "")}">${name}<span class="small">building…</span></button>`;
  if (m.can_generate) return `<button class="${cls}" data-mockgen="${esc(m.module)}" title="Write a mock designed from your strengths and weaknesses (uses Claude for any questions the verified bank doesn't have yet)">${name}<span class="small">Generate mock</span></button>`;
  return `<button class="${cls}" disabled title="Mocks are written after you've learnt every lecture of this module (cram plan)">${name}<span class="small">${m.learnt.studied}/${m.learnt.total} learnt</span></button>`;
}
let mockPoll = null;
function wireMocks(el, redraw) {
  $$("[data-mock]", el).forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    const r = await api("/api/mock/start", { module: b.dataset.mock }).catch((e) => ({ error: e.message }));
    if (r.path) { location.hash = `#/paper?path=${encodeURIComponent(r.path)}`; return; }
    toast((r.error || "Couldn't start it").replace(/^\d+ /, "").slice(0, 160)); b.disabled = false;
  }));
  $$("[data-mockgen]", el).forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    let host = b.closest("li, .card, section")?.querySelector(".ol-host");
    if (!host) { host = document.createElement("div"); host.className = "ol-host"; b.after(host); }
    window.outlineReview.review({ host, kind: "mock", module: b.dataset.mockgen, title: `${b.dataset.mockgen} mock: the plan`, buildLabel: "Write this mock",
      build: async (outline) => {
        try { await api("/api/mockgen", { module: b.dataset.mockgen, ...(outline ? { outline } : {}) }); toast("Building your mock: it takes a few minutes, longer if new questions have to be written and checked"); }
        catch (e) { toast(e.message.replace(/^\d+ /, "").slice(0, 160)); }
        redraw();
      } });
  }));
}
function pollMocks(ms, redraw) {   // while a mock is being built, refresh every few seconds (stops when you leave)
  clearTimeout(mockPoll);
  if (ms.some((m) => m.building)) mockPoll = setTimeout(() => { if (document.body.contains($("#mocks")) || location.hash.startsWith("#/cram")) redraw(); }, 6000);
}
async function drawMocks() {
  const el = $("#mocks"); if (!el) return;
  const ms = await api("/api/mocks").catch(() => []);
  if (!el.isConnected) return;
  const info = ms.map((m) => m.building ? `<div><b>${esc(cramShort(m.module))}</b>: ${esc((m.build.steps || []).slice(-1)[0] || "starting…")}</div>`
    : m.build && m.build.state === "failed" ? `<div style="color:var(--weak)"><b>${esc(cramShort(m.module))}</b>: the last build failed (${esc((m.build.error || "").slice(0, 140))}). Press Generate to try again.</div>`
    : m.build && m.build.state === "done" && m.ready && m.build.short ? `<div><b>${esc(cramShort(m.module))}</b>: ready, ${m.build.short} question${m.build.short > 1 ? "s" : ""} short of the real length.</div>` : "").join("");
  el.innerHTML = `<div class="head"><h2>Mock exam</h2><span class="small muted">built for you, real format, marked instantly</span></div>
    <div class="mock-row">${ms.map((m) => mockBtn(m)).join("")}</div>
    <div class="small muted" style="margin-top:8px">${info || "Each mock is written when you press Generate, after you've learnt every lecture of that module: it aims at your weak spots and open mistakes, checks topics you've never been tested on, and keeps your strong topics sharp."}</div>`;
  wireMocks(el, drawMocks);
  pollMocks(ms, drawMocks);
}
async function drawPlan() {
  const el = $("#plan"); if (!el) return;
  const p = await api("/api/plan").catch(() => null);
  if (!document.body.contains(el)) return;   // left the page while the plan was loading
  if (!p) { el.innerHTML = '<h2>Today\'s plan</h2><div class="small faint">Couldn\'t build a plan.</div>'; return; }
  const left = p.sessions.filter((s) => !s.done && !s.skipped).reduce((a, s) => a + s.minutes, 0);
  el.innerHTML = `<div class="head"><h2>Today's plan</h2><label class="small muted">I have <input id="plan-min" type="number" min="15" max="600" step="15" value="${p.minutes}" style="width:64px"> min today</label></div>
    <ul class="list plan">${p.sessions.map((s) => `<li class="${s.done ? "done" : ""} ${s.skipped ? "skipped" : ""}" data-id="${esc(s.id)}">
      <input type="checkbox" ${s.done ? "checked" : ""} aria-label="Done">
      <div style="flex:1"><div><b title="${esc(s.title)}">${esc(s.title.replace(/\s*\([^)]*\)/g, ""))}</b> <span class="small faint">${s.minutes} min${s.module ? " · " + esc(s.module) : ""}</span></div>
        <div class="small faint plan-why" title="${esc(s.why)}">${esc(s.why)}</div></div>
      <div class="row">${s.skipped ? '<button class="ghost" data-undo>Put back</button>' : `${s.href ? `<a class="btn" href="${s.href}">Start</a>` : '<button class="primary" data-start>Start</button>'}<button class="ghost" data-skip title="Not today">✕</button>`}</div></li>`).join("")
      || '<li class="empty">Nothing planned: you\'re up to date.</li>'}</ul>
    <div class="small faint" style="margin-top:8px">${left} min left of ${p.minutes}.</div>`;
  const mark = async (id, state) => { await api("/api/plan/mark", { id, state }); drawPlan(); };
  $$("#plan li[data-id]").forEach((li) => {
    const s = p.sessions.find((x) => x.id === li.dataset.id);
    $("input[type=checkbox]", li).onchange = (e) => mark(s.id, e.target.checked ? "done" : "undo");
    $("[data-skip]", li)?.addEventListener("click", () => mark(s.id, "skipped"));
    $("[data-undo]", li)?.addEventListener("click", () => mark(s.id, "undo"));
    $("[data-start]", li)?.addEventListener("click", () => {
      sessionStorage.setItem("tutor-prefill", PLAN_PROMPTS[s.kind](s)); sessionStorage.setItem("tutor-module", s.module || "");
      store.set("tutor-mode", s.mode); store.set("chat-id", null); location.hash = "#/tutor";
    });
  });
  $("#plan-min").onchange = async (e) => { await api("/api/plan/settings", { minutes: +e.target.value }); drawPlan(); };
}

async function pageHome() {
  const o = await api("/api/overview");
  MODULES = o.modules; VAULT_ABS = o.vault_path || VAULT_ABS;
  const today = new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  document.body.classList.add("home-page");
  window.addEventListener("hashchange", function off() { document.body.classList.remove("home-page"); window.removeEventListener("hashchange", off); });
  view.innerHTML = `
  <div class="head page-head"><div><div class="eyebrow">${esc(today)}</div><h1>Today</h1></div>
    <a class="btn primary" href="#/session">${icon("play", 13)} Start session</a></div>
  <div id="home-job"></div>
  ${o.sync_notes.length ? `<div class="notice">${o.sync_notes.map((n) => `<div class="row">${icon("alert", 15)} <span>${esc(n.replace(/,? ?(so )?double-click 'Download Uni Files\.bat'[^.]*\.?/i, "."))}</span>${/sign-in|sign in/i.test(n) && ON_PC ? `<button class="small" data-signin>Sign in again</button>` : ""}${/sign-in|sign in/i.test(n) && "Notification" in window && Notification.permission === "default" ? `<button class="ghost small" data-notify>Notify me when it expires</button>` : ""}</div>`).join("")}</div>` : ""}
  <div id="home-world"></div>
  <div class="home-grid">
      <div class="card" id="cram-today"><h2>Cram plan</h2><div class="small faint">Working out today's part…</div></div>
      <div class="card" id="plan"><h2>Today's plan</h2><div class="small faint">Working out what to do…</div></div>
      <div class="card" id="upto"><h2>Lectures</h2><div class="small faint">Checking the schedule…</div></div>
      <div class="card"><h2>Coming up</h2>${o.deadlines.map((d) => readinessRow(d)).join("") || '<div class="empty">None recorded.</div>'}
        ${["Mathematics A", "Imperative and Functional Programming"].filter((m) => o.deadlines.some((d) => d.module === m)).map((m) => `<a class="small" href="#/notes-sheet?module=${encodeURIComponent(m)}">${cramShort(m)} notes sheet ${icon("arrow", 11)}</a>`).join(" · ")}</div>
      <div class="card" id="mocks"><h2>Mock exam</h2><div class="small faint">Checking…</div></div>
      ${o.papers.length || o.problems.length ? `<div class="card"><h2>Open work</h2><ul class="list">
        ${o.papers.map((p) => `<li><a href="#/paper?path=${encodeURIComponent(p.path)}">${icon("papers", 15)} ${esc(p.name)}</a><span class="small faint">${esc(p.module)}</span></li>`).join("")}
        ${o.problems.map((p) => `<li><a href="#/problem?dir=${encodeURIComponent(p.dir)}">${icon("code", 15)} ${esc(p.name)}</a><span class="small faint">L${esc(p.level)}</span></li>`).join("")}</ul></div>` : ""}
      <div class="card" id="reading"><h2>Reading and your record</h2><div class="small faint">Loading…</div></div>
      <div class="card" id="material"><div class="head"><h2>Course material</h2><button class="ghost small" id="b-sync" title="Check every unit site now for new or changed slides, labs and sheets">${icon("refresh", 13)} Check now</button></div>
        <div id="mat-body"><div class="small faint">Checking…</div></div>
        <div class="drop small" id="drop" style="margin-top:10px">Drop slides or photos of answers here</div>
        ${o.inbox.length ? `<button id="b-inbox" style="margin-top:8px">Process ${o.inbox.length} new file${o.inbox.length === 1 ? "" : "s"}</button>` : ""}</div>
  </div>`;
  restoreJob("home", $("#home-job"), { compact: true, dismiss: true, maxAge: 600 });   // Home: only a recent one, and closable
  loadGame().then((g) => { if (g && $("#home-world")) $("#home-world").innerHTML = homeWorld(g); });
  drawMocks();
  drawCramToday($("#cram-today"));
  drawPlan();
  drawUpTo($("#upto"));
  drawReading($("#reading"));
  drawMaterial($("#mat-body"));
  $$("[data-signin]").forEach((b) => (b.onclick = signIn));
  $$("[data-notify]").forEach((b) => (b.onclick = async () => { await Notification.requestPermission(); b.remove(); toast(Notification.permission === "granted" ? "You'll get a notification when the sign-in needs renewing" : "Notifications are blocked in this browser: the banner will still show"); }));
  masonry($(".home-grid"));
  $("#b-sync").onclick = async () => {
    const r = await api("/api/sync", {});
    if (r.running) return toast("Already checking…");
    jobCard($("#home-job"), r.job, { compact: true, dismiss: true, onDone: () => setTimeout(route, 800) });
  };
  if ($("#b-inbox")) $("#b-inbox").onclick = () => startAction({ action: "inbox", context: "home" }, $("#home-job"), { compact: true, dismiss: true, onDone: () => setTimeout(route, 1500) });
  setupDrop($("#drop"));
}
// Labs in the Code section: every released lab / problem sheet, made into a problem with a starter and tests
const LAB_STATE = { ready: ["strong", "ready"], running: ["shaky", "setting up…"], queued: ["untested", "queued"], todo: ["untested", "not set up"],
  paper: ["untested", "on paper"], assessed: ["weak", "assessed: not here"] };
async function drawLabs(el, again) {
  const r = await api("/api/labs").catch(() => null);
  if (!r || !el.isConnected) return;
  const todo = r.labs.filter((l) => l.state === "todo"), busy = r.labs.some((l) => l.state === "running" || l.state === "queued");
  const mods = [...new Set(r.labs.map((l) => l.module))];
  const row = (l) => { const [cls, txt] = LAB_STATE[l.state] || ["untested", l.state];
    const act = l.state === "ready" ? l.problems.map((p) => `<a class="btn small ${p.status === "solved" ? "ghost" : "primary"}" href="#/problem?dir=${encodeURIComponent(p.dir)}">${icon("code", 12)} ${p.status === "solved" ? "Done: open" : "Do it"}</a>`).join("")
      : l.state === "todo" ? `<button class="small" data-lab-make="${esc(l.path)}">Set up</button>`
      : l.state === "paper" && !/maths/.test(l.why) ? `<button class="ghost small" data-lab-retry="${esc(l.path)}" title="It does have code in it">It has code</button>` : "";
    return `<li><div style="min-width:0"><a href="#/worksheet?path=${encodeURIComponent(l.path)}"><b>${esc(l.name)}</b></a>
      <div class="small faint">after ${esc(l.lecture)}${l.why ? " · " + esc(l.why) : ""}</div></div>
      <div class="row"><span class="tag ${cls}">${txt}</span>${act}</div></li>`; };
  el.innerHTML = `<div class="card"><div class="head"><div><h2 style="margin:0">Labs and problem sheets</h2>
      <div class="small faint">The lecturers' own sheets, made doable here: every programming question with a starter file and tests you run in the sandbox. Only released weeks; new labs appear as their week arrives.</div></div>
      ${todo.length ? `<button class="primary" id="lab-all">Set up all ${todo.length}</button>` : ""}</div>
      ${busy ? `<p class="small muted" style="margin:6px 0 0"><span class="spinner"></span> Setting them up one at a time (a few minutes each). You can leave this page.</p>` : ""}</div>
    ${mods.map((m) => `<div class="card"><h2>${esc(m)}</h2><ul class="list trk">${r.labs.filter((l) => l.module === m).map(row).join("")}</ul></div>`).join("")}`;
  const go = async (body) => { await api("/api/labs/prepare", body); drawLabs(el, true); };
  if ($("#lab-all")) $("#lab-all").onclick = () => go({ all: true });
  $$("[data-lab-make]", el).forEach((b) => (b.onclick = () => go({ paths: [b.dataset.labMake] })));
  $$("[data-lab-retry]", el).forEach((b) => (b.onclick = () => go({ paths: [b.dataset.labRetry], retry: true })));
  if (busy) setTimeout(() => { if (el.isConnected) drawLabs(el, true); }, 8000);
}
// Course material: when each unit site was last checked, what came in or changed, what's waiting for its week
async function drawMaterial(el) {
  const s = await api("/api/material-status").catch(() => null);
  if (!s || !el.isConnected) return;
  const ago = (t) => { if (!t) return "never"; const m = Math.round((Date.now() - new Date(t.replace(" ", "T"))) / 60000);
    return m < 2 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
  const day = new Date(s.next_release + "T00:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  const badge = (m) => m.status === "ok" ? `<span class="mat-ok">${icon("check", 12)} up to date</span>`
    : m.status === "signin" ? `<span class="mat-bad">sign-in needed</span>` : m.status === "error" ? `<span class="mat-bad">couldn't check</span>` : `<span class="faint">not checked yet</span>`;
  el.innerHTML = `<p class="small muted" style="margin:0 0 8px">Checked ${esc(ago(s.last_run))}${s.running ? " (checking now…)" : ""} · straight from each unit's site, every ${esc(s.every)}. Changed slides are re-downloaded.
      Weeks up to <b>${s.week}</b> are in; week ${s.week + 1} arrives ${esc(day)}.</p>
    ${s.modules.map((m) => `<details class="mat-mod"><summary><span class="mat-name">${esc(m.module)}</span>${badge(m)}</summary>
      <div class="small">
        ${m.problem ? `<p class="mat-bad" style="margin:4px 0">${esc(m.problem.replace(/^[^:]+: /, "").replace(/,? ?(so )?double-click 'Download Uni Files\.bat'[^.]*\.?/i, "."))}</p>${m.status === "signin" && s.can_sign_in && ON_PC ? `<button class="small" data-signin>Sign in again</button>` : ""}` : ""}
        <div class="faint">From: ${m.url ? `<a href="${esc(m.url)}" target="_blank" rel="noopener">${esc(m.source)}</a>` : esc(m.source)} · newest lecture: ${esc(m.newest || "none")}</div>
        ${(m.ready || []).map((r) => `<div class="${r.notice ? "mat-ok" : "faint"}">${r.notice ? `${icon("check", 12)} ${esc(r.notice)}` : `${esc(r.lecture)}: getting practice ready${r.waiting ? ` (${esc(r.waiting.split(":").slice(0, 2).join(":"))})` : ""}`}</div>`).join("")}
        ${m.held ? `<div class="faint">${m.held} file${m.held === 1 ? "" : "s"} from later weeks waiting${m.held_next.length ? ` (next: ${m.held_next.map(esc).join(", ")})` : ""}</div>` : ""}
        ${m.recent.length ? `<ul class="list small" style="margin-top:6px">${m.recent.map((a) => `<li><span>${esc(a.file)}${a.updated ? "" : ' <span class="tag">new</span>'}</span><span class="faint">${esc(a.date.slice(5, 10))}</span></li>`).join("")}</ul>` : ""}
      </div></details>`).join("")}`;
  $$("[data-signin]", el).forEach((b) => (b.onclick = signIn));
}
// Bristol sign-in expired: a banner on every page (Home has its own notice) and a desktop notification once a day,
// so material keeps coming in. Checked at most every 5 minutes.
let SIGNIN = { at: 0, mods: [] };
async function signinBanner(name) {
  if (Date.now() - SIGNIN.at > 300000) {
    const s = await api("/api/material-status").catch(() => null);
    if (s) SIGNIN = { at: Date.now(), mods: s.modules.filter((m) => m.status === "signin").map((m) => m.module) };
  }
  $("#signin-bar")?.remove();
  if (!SIGNIN.mods.length) return;
  const what = `Your Bristol sign-in has expired, so ${SIGNIN.mods.join(" and ")} can't get new lectures.`;
  try {
    const day = new Date().toISOString().slice(0, 10);
    if ("Notification" in window && Notification.permission === "granted" && store.get("signin-notified") !== day) {
      store.set("signin-notified", day);
      const n = new Notification("Study Hub: sign in to Bristol", { body: what + " Click to sign in again." });
      n.onclick = () => { window.focus(); signIn(); n.close(); };
    }
  } catch { /* notifications blocked: the banner still shows */ }
  if (name === "home") return;
  const bar = document.createElement("div");
  bar.id = "signin-bar"; bar.className = "notice";
  bar.innerHTML = `<div class="row">${icon("alert", 15)} <span>${esc(what)}</span>${ON_PC ? `<button class="small" data-signin>Sign in again</button>` : '<span class="small faint">Sign in from your PC.</span>'}
    ${"Notification" in window && Notification.permission === "default" ? `<button class="ghost small" id="signin-notify">Notify me</button>` : ""}</div>`;
  view.prepend(bar);
  $("[data-signin]", bar)?.addEventListener("click", signIn);
  $("#signin-notify", bar)?.addEventListener("click", async () => { await Notification.requestPermission(); SIGNIN.at = 0; signinBanner(name); });
}
async function signIn() {
  const r = await api("/api/sign-in", {}).catch((e) => ({ error: String(e) }));
  toast(r.error || "A browser window is opening on this PC: sign in to Bristol there. It downloads the files, then re-checks every module.", 8000);
  SIGNIN.at = 0;
}
// Home cards packed into columns, each card going to the shortest column (in priority order), re-packed as cards load
function masonry(grid) {
  if (!grid) return;
  const cards = [...grid.children].filter((c) => c.classList.contains("card"));
  let last = "", timer;
  const pack = () => {
    if (!grid.isConnected) return ro.disconnect();
    const w = grid.clientWidth, n = w >= 1150 ? 3 : w >= 700 ? 2 : 1;
    grid.classList.add("measuring");   // natural heights, not the stretched last card of each column
    const hs = cards.map((c) => c.offsetHeight || 200);
    grid.classList.remove("measuring");
    // try every way of sharing the cards between the columns (7 cards: at most 3^7) and keep the most even one;
    // ties go to the arrangement that keeps the important cards (plan, lectures) nearest the top-left
    let where = [], best = Infinity;
    const gap = 24, total = n ** cards.length;
    for (let code = 0; code < total; code++) {
      const h = new Array(n).fill(0), w = [];
      let x = code, pos = 0;
      for (let k = 0; k < cards.length; k++) { const i = x % n; x = Math.floor(x / n); w.push(i); h[i] += hs[k] + (h[i] ? gap : 0); pos += i * (cards.length - k); }
      if (w[0] !== 0 || (h.some((v) => !v) && cards.length >= n)) continue;   // today's plan always top-left
      const cost = Math.max(...h) - Math.min(...h) + pos * 0.5;
      if (cost < best) { best = cost; where = w; }
    }
    if (where.join() + "|" + n === last) return;   // same arrangement: leave it alone (no jumping about)
    last = where.join() + "|" + n;
    const colsEl = Array.from({ length: n }, () => Object.assign(document.createElement("div"), { className: "hg-col" }));
    cards.forEach((c, k) => colsEl[where[k]].appendChild(c));
    grid.replaceChildren(...colsEl); grid.style.setProperty("--hg-cols", n);
  };
  // re-pack while the cards fill in (first few seconds) and when the window changes width, not when you open something
  const t0 = Date.now(); let width = grid.clientWidth;
  const ro = new ResizeObserver(() => {
    if (Date.now() - t0 > 5000 && grid.clientWidth === width) return;
    width = grid.clientWidth; clearTimeout(timer); timer = setTimeout(pack, 120);
  });
  pack(); cards.forEach((c) => ro.observe(c)); ro.observe(grid);
}
function setupDrop(el) {
  const send = async (files) => { const fd = new FormData(); [...files].forEach((f) => fd.append("files", f));
    const r = await api("/api/upload", fd); toast(`Added ${r.saved.length} file${r.saved.length === 1 ? "" : "s"}: ${r.waiting} waiting to be processed`); route(); };
  el.ondragover = (e) => { e.preventDefault(); el.classList.add("over"); };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = (e) => { e.preventDefault(); el.classList.remove("over"); send(e.dataTransfer.files); };
  el.onclick = () => { const i = document.createElement("input"); i.type = "file"; i.multiple = true; i.onchange = () => send(i.files); i.click(); };
}

// ---------------------------------------------------------------- Topics
// Topics has two views of the same topics: the path (teaching order, gates, what's next) and everything (list / graph).
const topicsViewToggle = (cur) => `<div class="seg" id="tv">${[["path", "Path"], ["all", "All topics"]].map(([k, n]) => `<button data-tv="${k}" class="${k === cur ? "on" : ""}">${n}</button>`).join("")}</div>`;
function wireTopicsView() {
  $$("[data-tv]").forEach((b) => (b.onclick = () => { store.set("topics-view", b.dataset.tv); location.hash === "#/topics" ? route() : (location.hash = "#/topics"); }));
}

async function pageTopics() {
  if (store.get("topics-view", "path") === "path" && !qs().get("module")) return pagePath();
  const mod = qs().get("module") || store.get("topics-mod", MODULES[0]?.name || "");
  const mode = store.get("topics-mode", "list");
  view.innerHTML = `<div class="head"><h1>Topics</h1>
    <div class="row">${topicsViewToggle("all")}<label class="search" style="margin:0">${icon("topics", 15)}<input id="t-q" type="search" placeholder="Search all topics…  /" aria-label="Search topics"></label>
    <select id="t-mod">${moduleOptions(mod, false)}</select>
    <div class="seg"><button data-f="all">All</button><button data-f="weak">Needs work</button><button data-f="untested">Untested</button></div>
    <div class="seg"><button data-m="list">List</button><button data-m="graph">Graph</button></div></div></div>
    <div class="legend" style="margin-bottom:16px"><span><i class="dot weak"></i>weak &lt;50%</span><span><i class="dot shaky"></i>shaky 50–79%</span><span><i class="dot strong"></i>strong 80%+</span><span><i class="dot untested"></i>untested</span></div>
    <div id="t-body"></div>`;
  wireTopicsView();
  let filter = store.get("topics-filter", "all"), m = mode;
  const draw = async () => {
    const module = $("#t-mod").value; store.set("topics-mod", module); store.set("topics-filter", filter); store.set("topics-mode", m);
    $$("[data-f]").forEach((b) => b.classList.toggle("on", b.dataset.f === filter));
    $$("[data-m]").forEach((b) => b.classList.toggle("on", b.dataset.m === m));
    const keep = (c) => filter === "weak" ? (c.band === "weak" || c.band === "shaky" || c.gaps.length) : filter === "untested" ? c.band === "untested" : true;
    let cs = CONCEPTS.filter((c) => c.module === module && keep(c));
    const body = $("#t-body");
    if (m === "graph") return drawGraph(body, cs);
    const lecs = await api(`/api/lectures?module=${encodeURIComponent(module)}&detail=1`);
    const order = lecs.map((l) => l.name), byName = Object.fromEntries(lecs.map((l) => [l.name, l]));
    const groups = {};
    cs.forEach((c) => (groups[c.lecture || "Other"] ||= []).push(c));
    // topics a lecture teaches whose note lives in another module (shared, e.g. Truth Tables: Maths A and Comp Arch)
    const byConcept = Object.fromEntries(CONCEPTS.map((c) => [c.name, c]));
    lecs.forEach((l) => l.concepts.forEach((n) => { const c = byConcept[n];
      if (c && c.module !== module && keep(c) && !(groups[l.name] || []).some((x) => x.name === n)) (groups[l.name] ||= []).push(c); }));
    // lectures in the order they were released, including ones whose topics are all filtered out
    if (filter === "all") lecs.forEach((l) => (groups[l.name] ||= []));
    const keys = Object.keys(groups).sort((a, b) => (order.indexOf(a) + 1 || 999) - (order.indexOf(b) + 1 || 999));
    // within a lecture, topics in the order the lecture teaches them (its "Concepts covered" list), not A-Z
    const taught = (k, n) => { const i = (byName[k]?.concepts || []).indexOf(n); return i < 0 ? 999 : i; };
    keys.forEach((k) => groups[k].sort((a, b) => taught(k, a.name) - taught(k, b.name) || a.name.localeCompare(b.name)));
    const head = (k) => {
      const l = byName[k];
      if (!l) return `<h3>${esc(k)}</h3>`;
      const when = [l.week !== null && l.week !== undefined ? `week ${l.week}` : "", l.released].filter(Boolean).join(" · ");
      return `<h3><a href="#/note?path=${encodeURIComponent(l.path)}">${esc(k)}</a>${when ? ` <span class="small faint">${esc(when)}</span>` : ""}</h3>`;
    };
    body.innerHTML = (lecs.length ? `<div class="row" style="margin-bottom:12px"><a class="btn" href="#/note?path=${encodeURIComponent(lecs[0].path)}">${icon("play", 14)} Read the module in order, from ${esc(lecs[0].name)}</a></div>` : "")
      + (keys.map((k) => `<div class="lecture-group">${head(k)}<div class="chips">${groups[k].map(chip).join("") || '<span class="small faint">No topic notes yet</span>'}${sheetChips(byName[k])}</div></div>`).join("")
      || '<div class="card empty">No topics match.</div>');
  };
  $("#t-mod").onchange = draw;
  $$("[data-f]").forEach((b) => (b.onclick = () => { filter = b.dataset.f; draw(); }));
  $$("[data-m]").forEach((b) => (b.onclick = () => { m = b.dataset.m; draw(); }));
  // Search: topic names first, then anything mentioning the words inside notes (all modules)
  const q = $("#t-q");
  let t;
  q.oninput = () => { clearTimeout(t); t = setTimeout(async () => {
    const term = q.value.trim();
    if (!term) return draw();
    const rs = await api(`/api/search?q=${encodeURIComponent(term)}`);
    const mark = (s) => esc(s).replace(new RegExp(`(${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").split(/\s+/).join("|")})`, "gi"), "<mark>$1</mark>");
    $("#t-body").innerHTML = rs.length ? `<div class="card"><ul class="list">${rs.map((r) => `<li style="display:block">
        <a href="${r.kind === "topic" ? `#/topic?path=${encodeURIComponent(r.path)}` : `#/note?path=${encodeURIComponent(r.path)}`}" class="row" style="gap:8px">
          ${r.kind === "topic" ? `<span class="dot ${r.band}"></span>` : icon("file", 14)}<b style="font-weight:550">${mark(r.name)}</b></a>
        <div class="small faint">${esc(r.module)}${r.kind === "lecture" ? " · lecture" : ""}</div>
        ${r.snippet ? `<div class="small muted" style="margin-top:2px">${mark(r.snippet)}</div>` : ""}</li>`).join("")}</ul></div>`
      : `<div class="card empty">Nothing in your notes matches “${esc(term)}”. Try the Tutor, which searches every page of your lecture files.</div>`;
  }, 180); };
  document.addEventListener("keydown", function slash(e) {
    if (!document.body.contains(q)) return document.removeEventListener("keydown", slash);
    if (e.key === "/" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) { e.preventDefault(); q.focus(); }
  });
  draw();
}
function drawGraph(body, cs) {
  body.innerHTML = '<div id="graph"></div><div class="small faint" style="margin-top:8px">Arrows point from a prerequisite to what builds on it. Click a topic to open it.</div>';
  if (!window.vis) return setTimeout(() => drawGraph(body, cs), 300);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const names = new Set(cs.map((c) => c.name));
  const nodes = cs.map((c) => ({ id: c.name, label: c.name.length > 28 ? c.name.slice(0, 26) + "…" : c.name, title: `${c.name} · ${pct(c.mastery)}`,
    color: { background: css(`--${c.band}`), border: css(`--${c.band}`), highlight: { background: css("--accent"), border: css("--accent") } },
    font: { color: css("--muted"), size: 11, face: "Inter" }, size: 7 + Math.min(10, c.links.length) }));
  const edges = [];
  cs.forEach((c) => c.prereqs.filter((p) => names.has(p)).forEach((p) => edges.push({ from: p, to: c.name })));
  const net = new vis.Network($("#graph"), { nodes, edges }, {
    nodes: { shape: "dot", borderWidth: 0 },
    edges: { arrows: { to: { enabled: true, scaleFactor: .4 } }, color: { color: css("--line"), highlight: css("--accent") }, width: 1, smooth: { type: "continuous" } },
    physics: { barnesHut: { gravitationalConstant: -6000, springLength: 120, avoidOverlap: .4 }, stabilization: { iterations: 250 } },
    interaction: { hover: true, tooltipDelay: 120 } });
  net.once("stabilizationIterationsDone", () => net.setOptions({ physics: false }));
  net.on("click", (e) => { const c = cs.find((x) => x.name === e.nodes[0]); if (c) location.hash = `#/topic?path=${encodeURIComponent(c.path)}`; });
}

// a lecture's problem sheets / labs, after its topics (they practise them), opening on the worksheet page
const sheetChips = (l) => (l?.sheets || []).map((w) => `<a class="chip sheet" href="#/worksheet?path=${encodeURIComponent(w.path)}" title="Do this after the topics before it${w.solutions ? " (solutions held back until you've tried it)" : ""}">${icon("papers", 13)} ${esc(w.name)}</a>`).join("");
async function pageTopic() {
  const n = await api(`/api/note?path=${encodeURIComponent(qs().get("path"))}`);
  api("/api/topic/seen", { name: n.name }).catch(() => {});   // a record only: the cram plan counts a topic once it's ticked Done or tested
  const drawTopicDone = (on) => { const b = $("#a-done"); if (b) { b.textContent = on ? "Done ✓" : "Mark topic done"; b.classList.toggle("primary", !on); b.dataset.on = on ? 1 : ""; } };
  api(`/api/topic/done?name=${encodeURIComponent(n.name)}`).then((r) => drawTopicDone(r.done)).catch(() => {});
  const c = CONCEPTS.find((x) => x.path === n.path) || { gaps: [] };
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(c.module)}${c.lecture ? " · " + esc(c.lecture) : ""}</div><h1>${esc(n.name)}</h1></div>
      <div class="row"><button class="ghost" data-push="${esc(n.path)}">Send to NotebookLM</button>${ON_PC ? `<a class="btn ghost" href="${obsidianLink(n.path)}">Edit in Obsidian</a>` : ""}</div></div>
    <div class="row" style="margin-bottom:16px"><span class="tag ${c.band}">${esc(c.band)}</span><span class="pill">theory ${pct(c.mastery)}</span><span class="pill">code ${pct(c.code)}</span>
      <span class="pill">tested ${c.tested || 0}×</span>${c.last_tested ? `<span class="pill">last ${esc(c.last_tested)}</span>` : ""}</div>
    <div class="row" style="margin-bottom:16px">
      <button class="primary" id="a-tutor">Quiz me in the tutor</button><button id="a-explain">Explain it</button><button id="a-watch" title="Play this topic as a lesson: narration, spotlight on your note and a board (Space pauses, ← → scenes)">Watch it</button><button id="a-test3" title="When you've finished asking: 3 robust questions (~10 min) covering the whole topic and everything you needed explained, answered in one go in the tutor panel">Test me: 3 questions</button><button id="a-done" title="Finished this topic: the Cram plan counts it, and Carry on moves to the next one">Mark topic done</button>
      <button id="a-paper">Make a quick quiz paper</button><button id="a-code">Coding problem</button><button id="a-vid">Find video explainers</button><a class="btn" href="${boardHref(`topic:${n.path}`, n.name)}">${icon("pencil", 14)} Whiteboard</a>
      <button class="ghost" id="a-side" title="Show or hide the tutor beside this topic">${icon("tutor", 14)} Tutor panel</button></div>
    <div class="topic-layout ${store.get("topic-side", true) ? "side-on" : ""}" id="topic-layout"><div class="topic-main">
    <div id="topic-inline"></div>
    <div id="topic-job"></div>
    <div class="card flat hidden" id="topic-gaps" style="margin-bottom:14px;border-left:3px solid var(--shaky, #c90)"></div>
    <div class="card flat hidden" id="topic-expl" style="margin-bottom:14px"></div>
    ${c.gaps.length ? `<div class="card flat" style="margin-bottom:14px;border-left:3px solid var(--weak)"><h2>Your mistakes on this</h2><ul class="list">${c.gaps.map((g) => `<li class="small">${esc(g)}</li>`).join("")}</ul></div>` : ""}
    <div class="card flat hidden" id="topic-slides" style="margin-bottom:14px"><h2>Lecture slides</h2><div class="chips"></div></div>
    <div class="card"><div id="note"></div></div></div>
    <aside class="topic-side card" id="topic-side"><div class="side-head small faint"><span>Tutor · ask follow-ups or answer the check questions here</span><button class="ghost small" id="side-min" title="Tuck the tutor away (it keeps your place and anything half-typed)" aria-label="Tuck the tutor away">${icon("x", 13)}</button></div><div id="topic-chat"></div></aside>
    <button class="tutor-bubble" id="tutor-bubble" title="Open the tutor (it kept your place)" aria-label="Open the tutor">${icon("tutor", 20)}<i class="tb-dot" hidden></i></button></div>
    <div id="seq-bottom"></div>`;
  view.insertAdjacentHTML("afterbegin", '<div id="seq-top"></div>');
  // the tutor beside the topic: one remembered thread per topic; explanations it gives are saved to this topic
  // "Test me: 3 questions" (student, 2026-12-06): no follow-ups while they ask; once they're done they press it and get 3
  // robust questions on the whole topic plus the depth their questions needed (this thread, saved explanations, Check later lines)
  const TEST3 = "Test me: 3 questions on this";
  const test3 = async () => {
    const d = await api(`/api/cram/depth?topics=${encodeURIComponent(n.name)}`).catch(() => ({ topics: [] }));
    const t3 = d.topics[0];
    const depth = t3 ? [...t3.asked.map((q) => `they asked "${q.slice(0, 200)}"`), ...t3.check_later.map((x) => `check later: ${x}`)].join("; ") : "";
    const cover = t3 ? `\nExplained so far (test these): ${(t3.explained || []).join(" | ") || "nothing saved yet: use this thread only"}`
      + ((t3.not_explained || []).length ? `\nNOT YET EXPLAINED (teach in one short paragraph first, or leave out): ${t3.not_explained.join(" | ")}` : "") : "";
    return `\nTHIS MESSAGE IS THE END-OF-TOPIC TEST they asked for. Exactly 3 ROBUST exam-style MULTIPLE-CHOICE questions on "${n.name}" `
      + `(options a-e, the real exam's style: Modules/${c.module}/Exam blueprint.md), about 10 minutes in total. ${"ONLY TEST WHAT WAS TAUGHT (student, 2026-12-07): base the questions on the note items their saved explanations covered (listed below) and on what was explained in this thread. If an item is under NOT YET EXPLAINED, either teach it first in one short paragraph at the top of this message (tagged as usual) or leave it out: never test it cold. "}Between them they cover everything `
      + `that was taught; each needs real understanding (apply it, predict, spot the flaw), not recall of one line. Build in the extra depth `
      + `they needed: every question they asked in this thread and below, and every **Check later:** line; at least one question targets it `
      + `directly and distractors use the misconceptions they showed. Check the expected answers with ask_course.py (one --many call). Send ALL 3 `
      + `in ONE message and stop; they answer all three in one reply (e.g. "1b 2d 3a"). When they do, mark all three at once (right/wrong, why, `
      + `the idea behind it), log each with results.py (--check check --recall unprompted), record mistakes, give the score and, if any were `
      + `wrong, the exact point to re-read. No other questions.${depth ? `\nFrom their saved explanations: ${depth}` : ""}${cover}`;
  };
  let sendTest3 = false;
  const sidePanel = chatPanel($("#topic-chat"), {
    key: "topic:" + n.path, mode: "auto", module: c.module || "", topic: n.path, fold: true,
    about: async () => (sendTest3 ? (sendTest3 = false, await test3()) : "") + `The student is on the hub page for the topic "${n.name}" (${n.path}, ${c.module || ""}) and asks from the tutor beside it. `
      + `Read that concept note first. Answer their questions briefly and in the lecture's notation (check course facts with ask_course.py, citing file and page). `
      + `If they are answering a check or consolidation question (from the note, an explanation or your last message), mark it: what's right, `
      + `what's missing or wrong, and the full answer; record a mistake and log the result as the Mastery rules say. Don't end with a question or follow-up unless they ask for one: after an explanation, end with the **Check later:** line (the lecture's quick check tests it).`,
    starters: ["Give me a check question on this", "I don't get this part:", "Explain it with a different example", "Here's my answer to the check question:"],
    placeholder: "Ask about this topic, or type your answer to a check question…",
    empty: `Ask anything about ${n.name}, or answer a check question here. Explanations are saved to this topic.`,
    onReply: () => { loadExpl(); if (!$("#topic-layout")?.classList.contains("side-on")) $(".tb-dot")?.removeAttribute("hidden"); },
  });
  // docked tutor: tucked away it becomes a bubble (a dot = a reply arrived meanwhile); the chat, its scroll and the
  // half-typed text stay mounted, so opening it again is exactly where they left it
  const setSide = async (on) => {
    if (!on) await window.uiMotion?.leave($("#topic-side"), "right");
    $("#topic-layout").classList.toggle("side-on", on); store.set("topic-side", on);
    if (on) { $(".tb-dot")?.setAttribute("hidden", ""); window.uiMotion?.enter($("#topic-side"), "right"); setTimeout(() => $("#topic-chat textarea")?.focus(), 30); }
    else window.uiMotion?.enter($("#tutor-bubble"), "scale");
  };
  $("#a-side").onclick = () => setSide(!$("#topic-layout").classList.contains("side-on"));
  $("#side-min").onclick = () => setSide(false);
  $("#tutor-bubble").onclick = () => setSide(true);
  $("#a-done").onclick = async () => {
    const on = !$("#a-done").dataset.on;
    const r = await api("/api/topic/done", { name: n.name, done: on });
    drawTopicDone(r.done); toast(r.done ? `${n.name} done: Carry on in the Cram plan goes to the next topic` : `${n.name} no longer marked done`);
  };
  $("#a-test3").onclick = async () => {
    if (!$("#topic-layout").classList.contains("side-on")) { $("#topic-layout").classList.add("side-on"); store.set("topic-side", true); }
    sendTest3 = true;
    (await sidePanel).send(TEST3);
    $("#topic-side").scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  // Gaps are shown above; flashcards live on the Flashcards page, not as raw Q::A lines here
  renderMd(n.content.replace(/## Gaps[\s\S]*?(?=\n## )/, "").replace(/## Explanations\n[\s\S]*?(?=\n## |$)/, "").replace(/\n## Flashcards[\s\S]*$/, ""), $("#note"));
  seqNav(n.path);
  if (c.lecture) api(`/api/sources?module=${encodeURIComponent(c.module)}&lecture=${encodeURIComponent(c.lecture)}`).then((fs) => {
    if (!fs.length) return;
    $("#topic-slides").classList.remove("hidden");
    $("#topic-slides .chips").innerHTML = fs.map((f) => `<a class="chip" href="${fileUrl(f.path)}" target="_blank" rel="noopener">${fileIcon(f.name)} ${esc(f.name)}</a>`).join("");
  });
  const ctx = `topic:${n.path}`;
  restoreJob(ctx, $("#topic-job"));
  const base = { module: c.module, topic: n.name, context: ctx };
  // explanations and follow-ups the tutor gave on this topic (all kept in Obsidian: Saved/Explanations/<Topic>.md).
  // Folded away by default so the page stays clean; any one can be hidden here (the Obsidian note keeps it).
  const drawExpl = (ex) => {
    const gap = $("#topic-gaps");
    if (gap) { const m = ex.not_explained || []; gap.classList.toggle("hidden", !m.length);
      gap.innerHTML = m.length ? `<div class="row" style="justify-content:space-between"><b>Not yet explained</b><button class="small" id="gap-fill">Explain these now</button></div><span class="small faint">In your note but not in any explanation yet. Explain it fills these in by itself; Test me won't ask them cold.</span><ul class="list">${m.map((x) => `<li class="small">${window.marked.parseInline(x)}</li>`).join("")}</ul>` : "";
      if (m.length) $("#gap-fill", gap).onclick = () => fillGaps(m); }
    const box = $("#topic-expl"); if (!box) return;
    const shown = ex.items.filter((x) => !x.hidden), hid = ex.items.length - shown.length;
    if (!ex.items.length) return box.classList.add("hidden");
    box.classList.remove("hidden");
    const showHidden = box.dataset.showHidden === "1", open = box.dataset.open === "1";
    const list = showHidden ? ex.items : shown;
    box.innerHTML = `<details class="expl-all" ${open ? "open" : ""}><summary><b>Your explanations &amp; follow-ups</b> <span class="small faint">${shown.length}${hid ? ` · ${hid} hidden` : ""}</span></summary>
      <div class="row small" style="justify-content:space-between;margin:8px 0">
        <span class="faint">Every one stays in Obsidian; hiding only tidies this page.</span>
        <span class="row">${hid ? `<button class="ghost small" id="ex-showhid">${showHidden ? "Leave hidden ones out" : `Show ${hid} hidden`}</button>` : ""}${shown.length > 1 ? `<button class="ghost small" id="ex-hideall">Hide all</button>` : ""}<a href="#/note?path=${encodeURIComponent(ex.note)}">Open the note</a></span></div>
      ${list.map((x) => `<details class="expl ${x.hidden ? "is-hidden" : ""}" data-id="${esc(x.id)}"><summary><span class="expl-q">${esc((x.question || x.kind).slice(0, 160))}</span>
          <span class="small faint"> ${esc(x.kind)} · ${esc(x.when)}</span>
          <button class="ghost small expl-hide" data-id="${esc(x.id)}" data-h="${x.hidden ? 0 : 1}" title="${x.hidden ? "Show it on this page again" : "Hide from this page (stays in Obsidian)"}">${x.hidden ? "Show" : "Hide"}</button></summary><div class="expl-body"></div></details>`).join("")
        || '<div class="small faint">All hidden.</div>'}</details>`;
    $("details.expl-all", box).addEventListener("toggle", (e) => { box.dataset.open = e.target.open ? "1" : "0"; });
    $$("details.expl", box).forEach((d) => d.addEventListener("toggle", () => {
      const b = $(".expl-body", d); if (d.open && !b.dataset.done) { b.dataset.done = 1; renderMd(ex.items.find((x) => x.id === d.dataset.id).answer, b); }
    }));
    const hide = async (body) => { await api("/api/topic/explanations/hide", { path: n.path, ...body }); loadExpl(); };
    $$(".expl-hide", box).forEach((b) => (b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); hide({ id: b.dataset.id, hidden: b.dataset.h === "1" }); }));
    if ($("#ex-hideall", box)) $("#ex-hideall", box).onclick = () => hide({ all: true, hidden: true });
    if ($("#ex-showhid", box)) $("#ex-showhid", box).onclick = () => { box.dataset.showHidden = showHidden ? "0" : "1"; drawExpl(ex); };
  };
  const loadExpl = () => api(`/api/topic/explanations?path=${encodeURIComponent(n.path)}`).then(drawExpl).catch(() => {});
  loadExpl();
  const toTutor = (msg, mode, topic = "") => { sessionStorage.setItem("tutor-prefill", msg); sessionStorage.setItem("tutor-module", c.module || ""); if (topic) sessionStorage.setItem("tutor-topic", topic); if (mode) store.set("tutor-mode", mode); store.set("chat-id", null); location.hash = "#/tutor"; };
  $("#a-tutor").onclick = () => toTutor(`Quiz me on ${n.name}, one question at a time, focusing on my past mistakes.`, "exam");
  // Explain it: streams in right here (never leaves the page), so the scroll position, the tutor panel and any half-typed
  // answer stay put. It's still a normal tutor chat (kept in the Tutor tab's history, Chats/ and Saved/Explanations/).
  // Everything in the note must end up explained (student, 2026-12-08): items an explanation still missed (or that
  // older explanations never covered) get one follow-up that teaches exactly those, and the list refreshes after it.
  const fillGaps = (m) => inlineExplain($("#topic-inline"), {
    title: `${n.name}: the parts not explained yet`, module: c.module || "", topic: n.path, onDone: loadExpl,
    message: `Explain ONLY these items from my note on ${n.name}, which my earlier explanations didn't cover (ignore the rest of the checklist this time, but keep each one as thorough as a normal explanation, with an example):\n${m.map((x, i) => `${i + 1}. ${x}`).join("\n")}\nThe **Covered from your note:** line lists just these.` });
  const gapsAfter = async () => {
    const ex = await api(`/api/topic/explanations?path=${encodeURIComponent(n.path)}`).catch(() => null);
    if (!ex) return;
    drawExpl(ex);
    if ((ex.not_explained || []).length) fillGaps(ex.not_explained);   // once: the follow-up's own onDone only redraws
  };
  $("#a-watch").onclick = () => window.flowLesson?.open({ module: c.module, topic: n.name });
  $("#a-explain").onclick = () => inlineExplain($("#topic-inline"), {
    title: n.name, module: c.module || "", topic: n.path, onDone: (j) => (j && j.status === "done" ? gapsAfter() : loadExpl()),
    message: `Explain ${n.name} step by step using my course's notation.` });
  // expensive builds show their plan first (drop / reorder / add, or Just build it)
  const reviewed = (action, title) => window.outlineReview.review({ host: $("#topic-job"), kind: action, module: c.module, topic: n.name, title,
    build: (outline) => startAction({ ...base, action, ...(outline ? { outline } : {}) }, $("#topic-job")) });
  $("#a-paper").onclick = () => reviewed("paper_quick", "Quick quiz: the plan");
  $("#a-code").onclick = () => reviewed("problem", "Coding problem: the plan");
  $("#a-vid").onclick = () => startAction({ ...base, action: "explainers" }, $("#topic-job"));
}

async function pageNote() {
  const n = await api(`/api/note?path=${encodeURIComponent(qs().get("path"))}`);
  view.innerHTML = `<div id="seq-top"></div><div class="head"><h1>${esc(n.name)}</h1><div class="row"><button class="ghost" data-push="${esc(n.path)}">Send to NotebookLM</button>${ON_PC ? `<a class="btn ghost" href="${obsidianLink(n.path)}">Edit in Obsidian</a>` : ""}</div></div><div class="card"><div id="note"></div></div><div id="seq-bottom"></div>`;
  renderMd(n.content, $("#note"));
  seqNav(n.path);
}
// Reading order: every lecture in the order it was released, then the topics it introduced. ← / → keys move along it.
// a topic can belong to several modules, so links carry the module being read (seq=) to stay in its order
let SEQ_MODULE = "";
const seqHref = (s) => `#/${s.kind === "lecture" ? "note" : s.kind === "worksheet" ? "worksheet" : "topic"}?path=${encodeURIComponent(s.path)}${SEQ_MODULE ? "&seq=" + encodeURIComponent(SEQ_MODULE) : ""}`;
async function seqNav(path) {
  const want = qs().get("seq") || "";
  const s = await api(`/api/sequence?path=${encodeURIComponent(path)}${want ? "&module=" + encodeURIComponent(want) : ""}`).catch(() => ({}));
  SEQ_MODULE = s.module || "";
  if (!s.item || !$("#seq-top")) return;
  const when = [s.lecture.week !== null && s.lecture.week !== undefined ? `${s.lecture.term === "TB2" ? "next term, " : ""}week ${s.lecture.week}` : "", s.lecture.released].filter(Boolean).join(" · ");
  const btn = (x, dir) => x ? `<a class="btn ${dir === "next" ? "primary" : ""} seq-${dir}" href="${seqHref(x)}">${dir === "prev" ? "← " : ""}<span><span class="small faint">${dir === "prev" ? "Previous" : "Next"} ${x.kind}</span><br>${esc(x.name)}</span>${dir === "next" ? " →" : ""}</a>` : "<span></span>";
  // the lecture's worksheet, visible from the lecture and every topic in it (not just at the end of the sequence)
  const ws = s.item.kind !== "worksheet" ? (s.worksheets || []) : [];
  $("#seq-top").innerHTML = `<div class="seqbar small"><a href="#/topics?module=${encodeURIComponent(s.module)}">${esc(s.module)}</a>
    <span class="faint">· Lecture ${s.lecture_no} of ${s.lecture_total}${when ? " · " + esc(when) : ""}${s.item.kind !== "lecture" ? ` · ${s.item.kind} for ` + esc(s.lecture.name) : ""}</span>
    <span class="seqbar-btns">${s.item.kind === "lecture" ? studiedToggle(s.lecture) : ""}${s.prev ? `<a class="btn ghost" href="${seqHref(s.prev)}" title="Previous (←)">←</a>` : ""}${s.next ? `<a class="btn ghost" href="${seqHref(s.next)}" title="Next (→)">→</a>` : ""}</span></div>
    ${ws.map((w) => `<a class="ws-callout" href="${seqHref(w)}">${icon("papers", 16)}<span><b>${esc(w.name)}</b><span class="small muted"> · the lecturers' problem sheet for this lecture: do it once you've read the topics</span></span><span class="ws-go">Open →</span></a>`).join("")}`;
  if (s.item.kind === "lecture") wireStudied(s.lecture);
  $("#seq-bottom").innerHTML = `<div class="seqnav">${btn(s.prev, "prev")}${btn(s.next, "next")}</div>
    ${s.next_lecture && s.next && s.next.kind !== "lecture" ? `<div class="small faint" style="text-align:right;margin-top:6px">or skip to the next lecture: <a href="${seqHref(s.next_lecture)}">${esc(s.next_lecture.name)}</a></div>` : ""}`;
  document.onkeydown = (e) => {
    if (e.target.closest("input, textarea, select, [contenteditable], .monaco-editor") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (!location.hash.startsWith("#/note") && !location.hash.startsWith("#/topic?") && !location.hash.startsWith("#/worksheet")) return;
    if (e.key === "ArrowRight" && s.next) location.hash = seqHref(s.next).slice(1);
    if (e.key === "ArrowLeft" && s.prev) location.hash = seqHref(s.prev).slice(1);
  };
}

// A lecturers' worksheet in the reading sequence: the PDF in the page, solutions held back until you've tried it
async function pageWorksheet() {
  const path = qs().get("path");
  const s = await api(`/api/sequence?path=${encodeURIComponent(path)}`).catch(() => ({}));
  const w = s.item || { name: path.split("/").pop(), path };
  view.innerHTML = `<div id="seq-top"></div><div class="head"><h1>${esc(w.name)}</h1><div class="row">
      <a class="btn ghost" id="ws-open" href="${fileUrl(path)}" target="_blank" rel="noopener">${icon("external", 14)} Open PDF</a>
      <span id="ws-code"></span>${w.solutions ? `<button id="ws-sol">Show solutions</button>` : ""}</div></div>
    <p class="small muted" style="margin-top:-8px">Do the questions on paper or the <a href="${boardHref(`worksheet:${path}`, w.name)}">whiteboard</a> before looking at the solutions: retrieving it yourself is what makes it stick. Stuck? Ask the Tutor for one hint at a time.</p>
    ${/\.md$/i.test(path) ? `<div class="card ws-md" id="ws-md"></div>` : `<iframe class="ws-frame" id="ws-frame" src="${fileUrl(path)}" title="${esc(w.name)}"></iframe>`}<div id="seq-bottom"></div>`;
  api("/api/labs").then((r) => { const l = r.labs.find((x) => x.path === path), el = $("#ws-code"); if (!l || !el) return;
    el.innerHTML = l.state === "ready" ? l.problems.map((p) => `<a class="btn primary" href="#/problem?dir=${encodeURIComponent(p.dir)}">${icon("code", 14)} Do it in Code</a>`).join("")
      : l.state === "todo" ? `<button class="primary" id="ws-make">${icon("code", 14)} Make it doable in Code</button>`
      : l.state === "running" || l.state === "queued" ? `<a class="btn ghost" href="#/code?tab=labs">Setting up in Code…</a>` : "";
    if ($("#ws-make")) $("#ws-make").onclick = async () => { await api("/api/labs/prepare", { paths: [path] }); toast("Setting it up: it'll be under Code → Labs in a few minutes"); el.innerHTML = `<a class="btn ghost" href="#/code?tab=labs">Setting up in Code…</a>`; };
  }).catch(() => {});
  if (/\.md$/i.test(path)) {   // Software Tools labs are written in Markdown: show them as a page, not raw text
    $("#ws-open").innerHTML = `${icon("external", 14)} Open file`;
    fetch(fileUrl(path)).then((r) => r.text()).then((t) => renderMd(t, $("#ws-md"))).catch(() => { $("#ws-md").textContent = "Couldn't open this lab."; });
  }
  if (w.solutions) {
    let showing = false;
    $("#ws-sol").onclick = () => {
      if (!showing && !$("#ws-sol").dataset.armed) { $("#ws-sol").dataset.armed = 1; $("#ws-sol").textContent = "Tried them all? Click again"; return; }
      showing = !showing;
      $("#ws-frame").src = fileUrl(showing ? w.solutions : path);
      $("#ws-open").href = fileUrl(showing ? w.solutions : path);
      $("#ws-sol").textContent = showing ? "Back to questions" : "Show solutions";
    };
  }
  seqNav(path);
}

// ---------------------------------------------------------------- Slides (the lecturers' original files)
const fileIcon = (n) => icon(/\.(c|hs)$/.test(n) ? "code" : /\.(png|jpg)$/.test(n) ? "image" : "file", 15);
const fileUrl = (path) => "/file/" + path.split("/").map(encodeURIComponent).join("/");
// lecture PDFs open in the hub's reader (flip through, notes, drawing, Ask AI), wherever they're linked from: topic pages,
// Slides, Find, links inside tutor answers. Ctrl/Cmd-click (or a data-raw link) still opens the raw PDF.
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[href^='/file/Modules/']");
  if (!a || a.dataset.raw !== undefined || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
  const m = a.getAttribute("href").match(/^\/file\/(Modules\/[^#?]+\.pdf)(?:#page=(\d+))?$/i);
  if (!m) return;
  e.preventDefault();
  location.hash = `#/read?path=${encodeURIComponent(decodeURIComponent(m[1]))}${m[2] ? "&page=" + m[2] : ""}`;
}, true);
const prettySize = (b) => (b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB");
async function pageSlides() {
  const mod = qs().get("module") || store.get("slides-mod", MODULES[0]?.name || "");
  view.innerHTML = `<div class="head"><h1>Slides & course files</h1><div class="row"><input id="s-q" placeholder="Filter, e.g. lec-03 or lab"><select id="s-mod">${moduleOptions(mod, false)}</select></div></div>
    <p class="small muted" style="margin-top:-6px">The lecturers' original files. Every page is searchable by the Tutor and the fact checks, and the files are in Obsidian (<em>Modules/…/Sources</em>). New ones are added automatically.</p>
    <div id="s-body"></div>`;
  const draw = async () => {
    const m = $("#s-mod").value; store.set("slides-mod", m);
    const files = await api(`/api/sources?module=${encodeURIComponent(m)}`);
    const q = $("#s-q").value.toLowerCase();
    const groups = {};
    files.filter((f) => !q || f.name.toLowerCase().includes(q)).forEach((f) => (groups[f.folder || "Other"] ||= []).push(f));
    $("#s-body").innerHTML = Object.entries(groups).map(([g, fs]) => `<div class="card" style="margin-bottom:14px"><div class="head"><h2>${esc(g)}</h2><span class="pill">${fs.length}</span></div>
      <ul class="list">${fs.map((f) => `<li><a href="${fileUrl(f.path)}" target="_blank" rel="noopener">${fileIcon(f.name)} ${esc(f.name)}</a>
        <span class="row small faint">${f.new ? `<span class="tag strong">new ${esc(f.added.slice(5, 10))}</span>` : ""}${prettySize(f.size)}</span></li>`).join("")}</ul></div>`).join("")
      || `<div class="card empty">${MODULES.find((x) => x.name === m && x.concepts === 0) ? "No files yet. This module needs the one-time Bristol sign-in (Download Uni Files.bat)." : "No files match."}</div>`;
  };
  $("#s-mod").onchange = draw;
  let t; $("#s-q").oninput = () => { clearTimeout(t); t = setTimeout(draw, 200); };
  draw();
}

// ---------------------------------------------------------------- Whiteboard (Excalidraw, loaded only when a board opens)
const XL = { react: "https://unpkg.com/react@18.2.0/umd/react.production.min.js",
  dom: "https://unpkg.com/react-dom@18.2.0/umd/react-dom.production.min.js",
  ex: "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/excalidraw.production.min.js" };
const loadScript = (src) => new Promise((res, rej) => { if ($(`script[src="${src}"]`)) return res();
  const s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = () => rej(new Error("Couldn't load " + src)); document.head.appendChild(s); });
async function loadExcalidraw() {
  if (window.ExcalidrawLib) return window.ExcalidrawLib;
  window.EXCALIDRAW_ASSET_PATH = "https://unpkg.com/@excalidraw/excalidraw@0.17.6/dist/";
  // Monaco's AMD loader defines window.define; UMD bundles would then register as AMD modules instead of
  // globals (→ "ReactDOM is not defined"). Hide it while these load.
  const amd = window.define; window.define = undefined;
  try { await loadScript(XL.react); await loadScript(XL.dom); await loadScript(XL.ex); }
  finally { window.define = amd; }
  return window.ExcalidrawLib;
}
// key = what the board belongs to (a paper question, problem, topic, card…); back = where "Done" returns to
const boardHref = (key, title, back, extra = {}) => `#/board?${new URLSearchParams({ key, title, back: back || location.hash, ...extra })}`;
// What the board is for, shown beside it: the paper question, the problem statement, the card or the topic.
async function boardContext(key, q) {
  try {
    if (key.startsWith("paper:")) {
      const qid = key.slice(key.lastIndexOf(":") + 1), path = key.slice(6, key.lastIndexOf(":"));
      const p = await api(`/api/paper?path=${encodeURIComponent(path)}`);
      const i = p.parts.findIndex((x) => x.answer === qid);
      let md = i > 0 ? p.parts[i - 1].md : "";
      const cut = Math.max(md.lastIndexOf("\n### "), md.lastIndexOf("\n## Q"));
      if (cut > 0) md = md.slice(cut);
      return { title: `${p.name} · ${qid}`, md: md.replace(/\*\*Answer:\*\*\s*$/, "").trim(), link: `#/paper?path=${encodeURIComponent(path)}` };
    }
    if (key.startsWith("problem:")) {
      const dir = key.slice(8);
      const pr = (await api("/api/problems")).find((x) => x.dir === dir);
      const n = pr && (await api(`/api/note?path=${encodeURIComponent(pr.readme)}`));
      return n ? { title: pr.name, md: n.content, link: `#/problem?dir=${encodeURIComponent(dir)}` } : null;
    }
    if (key.startsWith("topic:")) {
      const n = await api(`/api/note?path=${encodeURIComponent(key.slice(6))}`);
      return { title: n.name, md: n.content.split(/\n## (Gaps|Flashcards)/)[0], link: `#/topic?path=${encodeURIComponent(key.slice(6))}` };
    }
    if (q) return { title: "Flashcard", md: q };
  } catch {}
  return null;
}

async function pageBoard() {
  const qp = qs(); const key = qp.get("key"), title = qp.get("title") || "Working out", back = qp.get("back") || "#/home";
  const paper = qp.get("paper"), qid = qp.get("qid");
  const panelOpen = store.get("board-panel", true);
  view.innerHTML = `<div class="board-head"><a class="btn" href="${esc(back)}">${icon("back", 14)} Done</a>
      <button class="ghost" id="b-panel" title="Show or hide the question">${icon("panel", 15)} Question</button>
      <div class="board-title"><div class="eyebrow">Whiteboard · private</div><b>${esc(title)}</b></div>
      <span class="small faint" id="b-state">Loading…</span>
      <button class="ghost" id="b-undo-clear" title="Bring back the previous saved version">Restore previous</button>
      <button id="b-png">${icon("image", 14)} Save image</button>${paper ? '<button class="primary" id="b-attach">Attach to my answer</button>' : ""}</div>
    <div class="board-wrap ${panelOpen ? "" : "panel-closed"}" id="b-wrap">
      <aside class="q-panel" id="q-panel"><div class="empty">Loading question…</div></aside>
      <div id="board" class="board"><div class="empty" style="padding:30px">Loading whiteboard…</div></div>
    </div>
    <details class="small muted" style="margin-top:8px"><summary>Can't draw here? Type your working instead</summary><textarea id="b-text" placeholder="Plain-text working (saved with the board)"></textarea></details>`;
  document.body.classList.add("wide");
  $("#b-panel").onclick = () => { const open = $("#b-wrap").classList.toggle("panel-closed"); store.set("board-panel", !open); };
  const token = alive;
  boardContext(key, qp.get("q")).then((ctx) => {
    if (token !== alive) return;
    const panel = $("#q-panel");
    if (!ctx) { $("#b-wrap").classList.add("no-panel"); $("#b-panel").classList.add("hidden"); return; }
    panel.innerHTML = `<div class="eyebrow">${esc(ctx.title)}</div><div class="q-body"></div>${ctx.link ? `<a class="small" href="${ctx.link}">Open the full page ${icon("arrow", 12)}</a>` : ""}`;
    renderMd(ctx.md, $(".q-body", panel));
  });
  let saved, Lib;
  try { [saved, Lib] = await Promise.all([api(`/api/board?key=${encodeURIComponent(key)}`), loadExcalidraw()]); }
  catch (e) { $("#board").innerHTML = `<div class="card">The whiteboard couldn't load (are you offline?). Use the text box below instead.<pre>${esc(e.message)}</pre></div>`; return; }
  if (token !== alive) return;
  if (saved.error) toast(saved.error, 5000);
  const scene = saved.scene || {};
  $("#b-text").value = scene.notes || "";
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  let api_, timer, lastJson = JSON.stringify(scene.elements || []);
  const save = async () => {
    if (!api_) return;
    const elements = api_.getSceneElements(), json = JSON.stringify(elements);
    const notes = $("#b-text").value;
    if (json === lastJson && notes === (scene.notes || "")) return;
    lastJson = json; scene.notes = notes;
    $("#b-state").textContent = "Saving…";
    try { await api("/api/board", { key, title, scene: { elements, files: api_.getFiles(), appState: { viewBackgroundColor: api_.getAppState().viewBackgroundColor }, notes } });
      $("#b-state").textContent = "Saved " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); }
    catch (e) { $("#b-state").textContent = "Not saved: " + e.message.slice(0, 60); }
  };
  const root = ReactDOM.createRoot($("#board"));
  root.render(React.createElement(Lib.Excalidraw, {
    initialData: { elements: scene.elements || [], files: scene.files || {}, appState: { viewBackgroundColor: dark ? "#161615" : "#ffffff",
      currentItemStrokeColor: dark ? "#ecebe6" : "#1c1c1a", currentItemStrokeWidth: 1, currentItemRoughness: 0, theme: dark ? "dark" : "light" }, scrollToContent: true },
    theme: dark ? "dark" : "light",
    excalidrawAPI: (x) => { api_ = x; setTimeout(() => x.setActiveTool({ type: "freedraw" }), 50); },
    onChange: (elements) => {
      if (JSON.stringify(elements) === lastJson) return;   // Excalidraw also fires on load, zoom and selection
      clearTimeout(timer); $("#b-state").textContent = "Editing…"; timer = setTimeout(save, 1200); },
    UIOptions: { canvasActions: { loadScene: false, saveToActiveFile: false, export: { saveFileToDisk: true } } },
  }));
  $("#b-state").textContent = saved.scene ? "Saved" : "New board";
  $("#b-text").oninput = () => { clearTimeout(timer); timer = setTimeout(save, 1200); };
  const toPng = async () => {
    const blob = await Lib.exportToBlob({ elements: api_.getSceneElements(), files: api_.getFiles(), mimeType: "image/png",
      appState: { exportBackground: true, viewBackgroundColor: "#ffffff", exportWithDarkMode: false } });
    return new Promise((r) => { const fr = new FileReader(); fr.onload = () => r(fr.result); fr.readAsDataURL(blob); });
  };
  $("#b-png").onclick = async () => { const el = document.createElement("a"); el.href = await toPng(); el.download = `${title}.png`; el.click(); };
  $("#b-undo-clear").onclick = async () => { if (!confirm("Replace this board with the previously saved version?")) return;
    try { await api("/api/board/restore", { key }); route(); } catch { toast("No earlier version yet"); } };
  if (paper) $("#b-attach").onclick = async () => {
    if (!api_.getSceneElements().length) return toast("Draw your working first");
    await save(); await api("/api/board/attach", { paper, qid, png: await toPng() });
    toast("Attached: the marker will see this working"); };
  const leave = () => { save(); window.removeEventListener("hashchange", leave); document.body.classList.remove("wide"); try { setTimeout(() => root.unmount(), 0); } catch {} };
  window.addEventListener("hashchange", leave);
}

// ---------------------------------------------------------------- Mistakes
async function pageMistakes() {
  const data = await api("/api/mistakes");
  const cats = data.categories;
  const mod = store.get("mistakes-mod", "");
  let show = store.get("mistakes-show", "open");
  view.innerHTML = `<div class="head"><h1>Mistakes</h1><div class="row"><select id="m-mod">${moduleOptions(mod)}</select>
    <div class="seg"><button data-s="open">Still to fix</button><button data-s="repeat">Repeated</button><button data-s="all">All</button></div></div></div>
    <p class="muted small">Every mistake from marked papers, code reviews, the tutor and missed flashcards. Each one is retested with a fresh question; it counts as fixed once you get it right on two separate days (twice in one sitting doesn't count). They're also in each topic's <em>Gaps</em> in Obsidian, so papers and the tutor target them.</p>
    <div id="m-pattern"></div><div class="stack" id="m-list"></div><div id="m-legacy"></div>`;
  const draw = () => {
    const m = $("#m-mod").value; store.set("mistakes-mod", m); store.set("mistakes-show", show);
    $$("[data-s]").forEach((b) => b.classList.toggle("on", b.dataset.s === show));
    const all = data.records.filter((r) => !m || r.module === m);
    const rs = all.filter((r) => show === "all" || (show === "open" ? r.status !== "fixed" : r.repeats > 0));
    // error patterns: which kinds of mistake keep happening (only once there's enough to say anything)
    const counts = {};
    all.filter((r) => r.status !== "fixed").forEach((r) => (counts[r.category] = (counts[r.category] || 0) + 1));
    const top = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 4);
    $("#m-pattern").innerHTML = all.length >= 3 && top.length ? `<div class="card flat" style="margin-bottom:14px"><h2>Your most common kinds of mistake</h2>
      <div class="row">${top.map(([k, n]) => `<span class="pill">${esc(cats[k] || k)}: ${n}</span>`).join("")}</div></div>` : "";
    $("#m-list").innerHTML = rs.map((r) => `<div class="card" data-id="${r.id}">
        <div class="row" style="justify-content:space-between"><div class="row"><span class="tag ${r.status === "fixed" ? "strong" : r.status === "improving" ? "shaky" : "weak"}">${r.status === "fixed" ? "fixed" : r.status === "improving" ? "1 of 2 retests right" : "to fix"}</span>
          <span class="pill">${esc(cats[r.category] || r.category)}</span>${r.repeats ? `<span class="tag weak">${icon("alert", 12)} made ${r.repeats + 1}×</span>` : ""}</div>
          <a class="chip" href="#/topic?path=${encodeURIComponent(r.note)}">${esc(r.concept)}</a></div>
        <div style="margin-top:10px"><b>Q:</b> ${esc(r.question)}</div>
        <div class="small" style="margin-top:6px"><span class="faint">You:</span> ${esc(r.mine)}</div>
        <details style="margin-top:6px"><summary class="small">Correct answer and why</summary><div class="small" style="margin-top:6px"><b>${esc(r.expected)}</b>${r.why ? `<div class="muted" style="margin-top:4px">${esc(r.why)}</div>` : ""}</div></details>
        <div class="small faint" style="margin-top:6px">${esc(r.date)} · ${esc(r.module)}${r.source ? " · " + esc(r.source.replace(/\[\[|\]\]/g, "")) : ""}</div>
        ${r.status !== "fixed" ? `<div class="row" style="margin-top:10px"><button class="primary" data-retest>Retest me</button>${r.card ? '<span class="small ok">Flashcard made</span>' : '<button data-card>Make it a flashcard</button>'}</div>` : ""}
      </div>`).join("") || `<div class="card empty">${show === "open" ? "Nothing left to fix." : "No mistakes recorded yet."}</div>`;
    const legacy = data.legacy.filter((r) => !m || r.module === m);
    $("#m-legacy").innerHTML = legacy.length ? `<div class="card" style="margin-top:14px"><h2>Other notes in your Gaps</h2><ul class="list">${legacy.map((r) => `<li><div><div class="small">${esc(r.text)}</div><div class="small faint">${esc(r.date)} · ${esc(r.module)}</div></div>
      <a class="chip" href="#/topic?path=${encodeURIComponent(r.path)}">${esc(r.concept)}</a></li>`).join("")}</ul></div>` : "";
    $$("[data-card]").forEach((b) => (b.onclick = async () => {
      await api(`/api/mistakes/${b.closest("[data-id]").dataset.id}/card`, {}); b.outerHTML = '<span class="small ok">Flashcard made</span>'; toast("Added to your flashcards");
    }));
    $$("[data-retest]").forEach((b) => (b.onclick = () => {
      const r = data.records.find((x) => x.id === b.closest("[data-id]").dataset.id);
      sessionStorage.setItem("tutor-prefill", `Retest me on a mistake I made (id ${r.id}) on ${r.concept}. Original question: "${r.question}". `
        + `My wrong answer was: "${r.mine}". ${r.followup ? `Suggested follow-up: "${r.followup}". ` : ""}Ask me ONE fresh question that tests the same idea (not the original), `
        + `wait for my answer, mark it, then record the outcome with: python tools/mistakes.py result ${r.id} correct|wrong`);
      sessionStorage.setItem("tutor-module", r.module || ""); store.set("tutor-mode", "exam"); store.set("chat-id", null); location.hash = "#/tutor";
    }));
  };
  $("#m-mod").onchange = draw;
  $$("[data-s]").forEach((b) => (b.onclick = () => { show = b.dataset.s; draw(); }));
  draw();
}

// ---------------------------------------------------------------- Progress (exam analytics from marked answers only)
const FEW = 5;   // below this many answers a percentage is shown but flagged as a small sample
// Where you'd land today, per module, as a range (tools/learner/forecast.py), with the mistakes you repeat across topics.
async function drawForecast(mod) {
  let box = $("#p-forecast");
  if (!box) { box = document.createElement("div"); box.id = "p-forecast"; $("#p-body").before(box); }
  let f;
  try { f = await api("/api/forecast"); } catch { return; }
  const mods = f.modules.filter((x) => !mod || x.module === mod);
  const one = (x) => {
    const fc = x.forecast;
    const range = fc.tested ? `<div style="position:relative;height:10px;border-radius:5px;background:var(--line, #ddd);margin:8px 0">
        <div style="position:absolute;left:${fc.low}%;width:${Math.max(1, fc.high - fc.low)}%;height:100%;border-radius:5px;background:var(--${fc.mid >= 70 ? "strong" : fc.mid >= 50 ? "shaky" : "weak"})"></div>
        <div title="70%: a First" style="position:absolute;left:70%;top:-3px;width:2px;height:16px;background:currentColor;opacity:.5"></div></div>` : "";
    return `<div class="card"><div class="row" style="justify-content:space-between"><b>${esc(x.module)}</b><a class="small" href="#/path" onclick="store.set('path-mod', ${esc(JSON.stringify(x.module))})">Learn path</a></div>
      ${fc.tested ? `<div class="stat" style="margin-top:6px">${fc.low}–${fc.high}%</div>${range}
          <div class="small ${fc.enough ? "" : "muted"}">If the exam were today. ${fc.enough ? "" : `<b>Too little tested to trust this</b>: `}${fc.tested} of ${fc.topics} topics have evidence (${fc.on_tested}% on those). The low end assumes untested topics score at chance.</div>`
        : `<div class="small muted" style="margin-top:6px">Nothing tested yet, so there is no forecast. Take the placement test on the Drill page.</div>`}
      <div class="small" style="margin-top:6px">${x.cleared} of ${x.total} topics cleared, ${x.secured} secured.${x.pace ? ` ${esc(x.pace.say)}` : " No exam date recorded."}</div>
      ${(fc.costing || []).length ? `<div class="small faint" style="margin-top:4px">Costing most: ${fc.costing.map(esc).join(", ")}</div>` : ""}</div>`;
  };
  const pats = f.patterns.filter((p) => !mod || p.modules.includes(mod));
  box.innerHTML = `<div class="grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin-bottom:14px">${mods.map(one).join("")}</div>
    ${pats.length ? `<div class="card" style="margin-bottom:14px"><h2>Mistakes you repeat across topics</h2>${pats.map((p) => `<div class="small" style="margin:6px 0"><b>${esc(p.name)}</b> (${esc(p.what)}): ${p.count} times, ${p.open} still open. <span class="faint">${p.topics.map(esc).join(", ")}</span></div>`).join("")}
      <p class="small muted" style="margin-bottom:0">Drill questions are picked to catch these. A pattern closes when its mistakes are fixed on two separate days.</p></div>` : ""}`;
}

async function pageProgress() {
  const mod = store.get("progress-mod", "");
  view.innerHTML = `<div class="head"><h1>Progress</h1><select id="p-mod">${moduleOptions(mod)}</select></div>
    <p class="muted small">Built only from marked answers (papers, the tutor's exam practice and code checks), never from time on the site. Small samples are flagged, so don't read too much into them yet.</p><div id="p-body"></div>`;
  const draw = async () => {
    const m = $("#p-mod").value; store.set("progress-mod", m);
    const a = await api(`/api/analytics${m ? "?module=" + encodeURIComponent(m) : ""}`);
    drawForecast(m);
    if (!a.n) { $("#p-body").innerHTML = '<div class="card empty">No marked answers yet. Do a paper or exam practice in the tutor and the numbers appear here.</div>'; return; }
    const tile = (label, v, sub) => `<div class="card stat-tile"><div class="small muted">${label}</div><div class="stat">${v === null || v === undefined ? "–" : v}</div><div class="small faint">${sub}</div></div>`;
    const rows = (obj, labelFn = (k) => k) => Object.entries(obj).sort((x, y) => (x[1].pct ?? 0) - (y[1].pct ?? 0)).map(([k, v]) => `
      <div class="bar-row" title="${esc(labelFn(k))}: ${v.marks}/${v.of} marks over ${v.n} answer${v.n > 1 ? "s" : ""}">
        <div class="bar-label small">${esc(labelFn(k))}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${v.pct ?? 0}%"></div></div>
        <div class="bar-val small"><b>${v.pct ?? "–"}%</b> <span class="faint">${v.n < FEW ? `n=${v.n}, small sample` : `n=${v.n}`}</span></div></div>`).join("");
    const cal = ["guess", "unsure", "sure"].filter((c) => a.calibration[c]);
    $("#p-body").innerHTML = `
      <div class="grid stat-grid">
        ${tile("Overall", a.overall === null ? null : a.overall + "%", `${a.n} marked answer${a.n > 1 ? "s" : ""}`)}
        ${tile("First attempts", a.first_attempt.pct === null ? null : a.first_attempt.pct + "%", `${a.first_attempt.n} answers: how you'd do on an unseen paper`)}
        ${tile("Retries", a.retry.pct === null ? null : a.retry.pct + "%", a.retry.n ? `${a.retry.n} answers` : "none yet")}
        ${tile("Time per mark", a.seconds_per_mark ? Math.round(a.seconds_per_mark / 6) / 10 + " min" : null, "estimated from time in each answer box")}
      </div>
      <div class="cols" style="margin-top:14px"><div class="stack">
        <div class="card"><h2>By topic (weakest first)</h2>${rows(a.by_concept)}</div>
      </div><div class="stack">
        <div class="card"><h2>By question type</h2>${rows(a.by_type)}</div>
        ${m ? "" : `<div class="card"><h2>By module</h2>${rows(a.by_module)}</div>`}
        <div class="card"><h2>Confidence vs result</h2>${cal.length ? `${cal.map((c) => `<div class="bar-row"><div class="bar-label small">said “${c}”</div><div class="bar-track"><div class="bar-fill" style="width:${a.calibration[c].pct}%"></div></div><div class="bar-val small"><b>${a.calibration[c].pct}%</b> <span class="faint">n=${a.calibration[c].n}</span></div></div>`).join("")}
          <p class="small muted" style="margin-bottom:0">${a.calibration.sure && a.calibration.sure.pct < 80 && a.calibration.sure.n >= FEW ? "You lose marks on answers you were sure of: those are hidden misconceptions, so check them first in Mistakes." : "Well calibrated answers are right about as often as you expected."}</p>`
          : '<div class="small faint">Pick “How sure?” under each answer on a paper to see this.</div>'}</div>
      </div></div>`;
  };
  $("#p-mod").onchange = draw; draw();
}

// ---------------------------------------------------------------- Papers
async function pagePapers() {
  const [ps, bin] = await Promise.all([api("/api/papers"), api("/api/bin")]);
  view.innerHTML = `<div class="head"><h1>Papers</h1></div>
    <p class="small muted" style="margin-top:-6px">Written papers and timed mocks. Quick multiple-choice practice is on <a href="#/drill">Drill</a>, which also serves the daily session's questions.</p><div class="cols">
    <div class="stack"><div class="card"><ul class="list">${ps.map((p) => `
      <li><div><a href="#/paper?path=${encodeURIComponent(p.path)}">${esc(p.name)}</a><div class="small faint">${esc(p.module)} · ${esc(p.type)} · ${esc(p.marks ?? "?")} marks · ${esc(p.time ?? "?")}</div></div>
      <div class="row">${p.status === "marked" ? `<span class="tag ${p.score >= 70 ? "strong" : p.score >= 50 ? "shaky" : "weak"}">${esc(p.score)}%</span>` : `<span class="pill">${esc(p.status || "to do")}</span>`}
      ${p.marked ? `<a class="small" href="#/note?path=${encodeURIComponent(p.marked)}">feedback</a>` : ""}
      <button class="small" data-del="${esc(p.path)}" title="Move to the bin (can be restored)">Delete</button></div></li>`).join("") || '<li class="empty">No papers yet.</li>'}</ul></div>
    ${bin.length ? `<div class="card"><h2>Bin</h2><p class="small faint">Deleted papers, with their feedback and working. Restore puts them back exactly where they were.</p>
      <ul class="list">${bin.map((b) => `<li><div>${esc(b.name)}<div class="small faint">${esc(b.module)} · deleted ${esc(new Date(b.deleted * 1000).toLocaleString())}</div></div>
        <div class="row"><button class="small" data-restore="${esc(b.id)}">Restore</button><button class="small" data-purge="${esc(b.id)}">Delete forever</button></div></li>`).join("")}</ul></div>` : ""}</div>
    <div class="stack"><div class="card"><h2>New paper</h2>
      <label>Module</label><select id="p-mod" style="width:100%">${moduleOptions("", true)}</select>
      <label>Type</label><select id="p-type" style="width:100%"><option value="paper_targeted">Targeted: weak and overdue topics</option><option value="paper_full">Full coverage: mock exam</option><option value="paper_topic">One topic</option><option value="paper_quick">Quick quiz (15 min)</option></select>
      <label>Topic (optional)</label><input id="p-topic" list="concept-names" placeholder="e.g. Two's Complement" style="width:100%">
      <label>Anything else? (optional)</label><input id="p-notes" placeholder="e.g. weeks 1–5 only, harder" style="width:100%">
      <datalist id="concept-names"></datalist>
      <button class="primary" id="p-go" style="margin-top:14px;width:100%;justify-content:center">Generate paper</button></div>
      <div id="papers-job"></div></div></div>`;
  linkTopicList($("#p-mod"), $("#p-topic"), $("#concept-names"));
  $$("[data-del]").forEach((b) => (b.onclick = async () => { await api("/api/paper/delete", { path: b.dataset.del }); toast("Moved to the bin: restore it from there"); route(); }));
  $$("[data-restore]").forEach((b) => (b.onclick = async () => {
    try { await api("/api/bin/restore", { id: b.dataset.restore }); toast("Paper restored"); route(); }
    catch { toast("Couldn't restore: a paper with the same name exists again. Rename or delete that one first.", 5000); } }));
  $$("[data-purge]").forEach((b) => (b.onclick = async () => {
    // two clicks instead of a confirm() dialog: the first arms the button
    if (b.dataset.armed) { await api("/api/bin/purge", { id: b.dataset.purge }); toast("Deleted permanently"); route(); }
    else { b.dataset.armed = 1; b.textContent = "Click again to delete forever"; } }));
  restoreJob("papers", $("#papers-job"));
  const refreshList = () => setTimeout(() => { if (location.hash.startsWith("#/papers")) route(); }, 600);
  $("#p-go").onclick = () => {
    const body = { action: $("#p-type").value, module: $("#p-mod").value, topic: $("#p-topic").value, notes: $("#p-notes").value, context: "papers" };
    window.outlineReview.review({ host: $("#papers-job"), kind: body.action, module: body.module, topic: body.topic, title: "Your paper: the plan", buildLabel: "Write this paper",
      build: (outline) => startAction({ ...body, ...(outline ? { outline } : {}) }, $("#papers-job"), { compact: true, onDone: refreshList }) });
  };
}

// Exam wrapper: three short questions after a paper is marked (metacognition); the tutor sees your plan
async function examWrapper(path) {
  const w = await api(`/api/paper/wrapper?path=${encodeURIComponent(path)}`);
  const qs3 = [["prepare", "How did you prepare for this?"], ["lost", "Where did most of your lost marks come from (a topic, a type of question, time, misreading)?"],
    ["change", "What will you do differently next time?"]];
  $("#wrapper").innerHTML = `<h2>After the marks: 2 minutes</h2><p class="small muted" style="margin-top:0">Answering these turns feedback into a better next mark. The tutor sees your plan and holds you to it.</p>
    ${qs3.map(([k, q]) => `<label>${q}</label><textarea data-w="${k}" rows="2" style="min-height:60px">${esc(w[k] || "")}</textarea>`).join("")}
    <div class="row" style="margin-top:10px"><button class="primary" id="w-save">${w.date ? "Update" : "Save"}</button><span class="small faint" id="w-state">${w.date ? "saved " + esc(w.date) : ""}</span></div>`;
  $("#w-save").onclick = async () => {
    const body = { path }; $$("[data-w]").forEach((t) => (body[t.dataset.w] = t.value));
    if (!body.change.trim()) return toast("Say what you'll do differently: that's the part that matters");
    await api("/api/paper/wrapper", body); $("#w-state").textContent = "saved"; toast("Saved: the tutor will hold you to it");
  };
}

async function pagePaper() {
  const p = await api(`/api/paper?path=${encodeURIComponent(qs().get("path"))}`);
  const marked = p.meta.status === "marked";
  const isMock = p.meta.type === "mock";
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(p.meta.module)}</div><h1>${esc(p.name)}</h1></div>
      <div class="row">${marked ? `<span class="tag ${p.meta.score >= 70 ? "strong" : p.meta.score >= 50 ? "shaky" : "weak"}">${esc(p.meta.score)}%</span>` : ""}
      ${ON_PC ? `<a class="btn ghost" href="${obsidianLink(p.path)}">Edit in Obsidian</a>` : ""}<button id="delpaper" title="Move to the bin (can be restored)">Delete</button></div></div>
    <div class="card" id="paper"></div>
    <div class="sticky-bar"><button id="timer">${icon("clock", 14)} <span>${esc(p.meta.time_limit || "Timer")}</span></button><span class="small faint" id="savestate"></span><span style="flex:1"></span>
      <button id="save">Save</button><button class="primary" id="markit">${marked ? "Re-mark" : "Submit for marking"}</button></div>
    <div id="paper-job" style="margin-top:16px"></div>${marked ? '<div class="card" id="wrapper"></div>' : ""}`;
  if (marked) examWrapper(p.path);
  $("#delpaper").onclick = async () => { await api("/api/paper/delete", { path: p.path }); toast("Moved to the bin: restore it from Papers"); location.hash = "#/papers"; };
  const box = $("#paper");
  p.parts.forEach((part) => {
    const d = document.createElement("div");
    if (part.md !== undefined) { renderMd(part.md, d); box.appendChild(d); return; }
    d.className = "q-answer";
    const wk = `<div class="row small" style="margin-top:6px"><a href="${boardHref(`paper:${p.path}:${part.answer}`, `${p.name} · ${part.answer}`, location.hash, { paper: p.path, qid: part.answer })}">${icon("pencil", 13)} Work it out</a>
      ${(part.images || []).map((i) => `<a href="${fileUrl(i)}" target="_blank"><img src="${fileUrl(i)}" alt="attached working" class="thumb"></a>`).join("")}</div>`;
    if (part.options && part.options.length >= 2) {
      d.innerHTML = `<div class="mcq" data-id="${esc(part.answer)}">${part.options.map((o) => `<label><input type="radio" name="${esc(part.answer)}" value="${o}" ${part.text.trim().toUpperCase().slice(0, 1) === o ? "checked" : ""}><span>${o}</span></label>`).join("")}</div>${wk}`;
    } else {
      d.innerHTML = `<textarea data-id="${esc(part.answer)}" placeholder="Your answer… (or press the mic and talk through your working)">${esc(part.text)}</textarea><div class="ans-mic"></div>${wk}`;
      attachMic($(".ans-mic", d), $("textarea", d), { title: "Say your answer or talk through your working (turned into text on this PC)" });
    }
    box.appendChild(d);
  });
  // How sure are you? (asked before marking, so analytics can compare confidence with the real result)
  $$(".q-answer", box).forEach((d) => {
    const qid = $("[data-id]", d).dataset.id;
    d.insertAdjacentHTML("beforeend", `<div class="conf small" data-q="${esc(qid)}"><span class="faint">How sure?</span>${["guess", "unsure", "sure"].map((c) =>
      `<label><input type="radio" name="conf-${esc(qid)}" value="${c}"><span>${c}</span></label>`).join("")}</div>`);
  });
  // time spent on each answer: counted while its box is focused (an estimate, shown as such)
  const secs = {}; let cur = null, since = 0;
  const stop = () => { if (cur) secs[cur] = (secs[cur] || 0) + (Date.now() - since) / 1000; cur = null; };
  box.addEventListener("focusin", (e) => { const id = e.target.closest(".q-answer")?.querySelector("[data-id]")?.dataset.id; if (!id || id === cur) return; stop(); cur = id; since = Date.now(); });
  box.addEventListener("focusout", stop);
  const collect = () => {
    const a = {};
    $$("textarea[data-id]", box).forEach((t) => (a[t.dataset.id] = t.value));
    $$(".mcq", box).forEach((m) => (a[m.dataset.id] = ($("input:checked", m) || {}).value || ""));
    return a;
  };
  const meta = () => {
    if (cur) { stop(); cur = document.activeElement?.closest(".q-answer")?.querySelector("[data-id]")?.dataset.id || null; since = Date.now(); }
    const parts = {};
    $$(".conf", box).forEach((c) => { const v = ($("input:checked", c) || {}).value; if (v) (parts[c.dataset.q] ||= {}).confidence = v; });
    Object.entries(secs).forEach(([q, s]) => ((parts[q] ||= {}).seconds = Math.round(s)));
    Object.keys(secs).forEach((q) => delete secs[q]);   // sent as increments; the server adds them up
    return { parts };
  };
  const save = async () => { await api("/api/paper/answers", { path: p.path, answers: collect(), meta: meta() }); $("#savestate").textContent = "saved " + new Date().toLocaleTimeString().slice(0, 5); };
  box.addEventListener("change", save);
  let typing; box.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(save, 1500); });
  $("#save").onclick = save;
  const ctx = `paper:${p.path}`;
  const done = () => setTimeout(() => toast("Marked: mastery updated"), 100);
  restoreJob(ctx, $("#paper-job"), { onDone: done });
  $("#markit").onclick = async () => { await save(); startAction({ action: "mark", path: p.path, context: ctx }, $("#paper-job"), { onDone: done });
    $("#paper-job").scrollIntoView({ behavior: "smooth" }); };
  $("#timer").onclick = (e) => {
    const mins = parseInt(p.meta.time_limit) || 60; let left = mins * 60; const b = e.target.closest("button"); b.disabled = true;
    // a mock's clock runs from when it was opened, so leaving the page doesn't pause it
    if (isMock && p.meta.started) left = Math.max(0, Math.round(mins * 60 - (Date.now() - new Date(String(p.meta.started).replace(" ", "T"))) / 1000));
    const t = setInterval(() => { if (!document.body.contains(b)) return clearInterval(t); left--; $("span", b).textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
      if (left <= 0) { clearInterval(t); $("span", b).textContent = "Time's up"; toast(isMock ? "Time's up: submit now (real exam conditions)" : "Time's up", 8000); } }, 1000);
  };
  // ---- Mock exam mode: real conditions, no hints, answers locked once submitted, marked instantly by the hub
  if (!isMock) return;
  $(".head", view).insertAdjacentHTML("afterend", `<div class="mock-banner small"><b>Mock exam, real conditions.</b> ${esc(p.meta.time_limit || "")} · closed book (no notes, no Tutor, no Find) · no hints · say how sure you are for each answer · answers lock when you submit. This counts as an unseen first attempt.</div>`);
  if (marked) {
    $$("textarea, input", box).forEach((x) => (x.disabled = true));
    $(".sticky-bar").innerHTML = `<a class="btn primary" href="#/note?path=${encodeURIComponent(p.path.replace(/\.md$/, " - Marked.md"))}">See the marked mock</a>`;
    return;
  }
  $("#timer").click();
  $("#markit").textContent = "Submit mock (marks instantly)";
  let warned = false;
  $("#markit").onclick = async () => {
    await save();
    const a = collect();
    const missing = Object.keys(a).filter((q) => a[q].trim() && !$(`.conf[data-q="${q}"] input:checked`, box));
    const blank = Object.keys(a).filter((q) => !a[q].trim());
    if (!warned && (missing.length || blank.length)) {
      warned = true;
      toast(`${blank.length ? blank.length + " unanswered (they count as no answer). " : ""}${missing.length ? missing.length + " answers have no 'how sure'. " : ""}Press Submit again to finish.`, 8000);
      return;
    }
    $("#markit").disabled = true;
    try {
      const r = await api("/api/mock/submit", { path: p.path });
      $("#paper-job").innerHTML = `<div class="card"><h2>${r.got}/${r.total} (${r.pct}%)</h2>
        ${r.penalised !== null && r.penalised !== undefined ? `<p class="small">If wrong answers lose a mark (not confirmed yet): <b>${r.penalised}/${r.total}</b>.</p>` : ""}
        ${(r.coaching || []).length ? `<h3>When to choose E</h3><ul class="small">${r.coaching.map((c) => `<li>${window.marked.parseInline(esc(c))}</li>`).join("")}</ul>` : ""}
        ${(r.mastery || []).length ? `<p class="small muted">Mastery updated on ${r.mastery.length} topic${r.mastery.length > 1 ? "s" : ""}; ${r.wrong} mistake${r.wrong === 1 ? "" : "s"} logged for retesting.</p>` : ""}
        <a class="btn primary" href="#/note?path=${encodeURIComponent(r.marked)}">Question by question</a></div>`;
      $$("textarea, input", box).forEach((x) => (x.disabled = true));
      $("#paper-job").scrollIntoView({ behavior: "smooth" });
      loadUsage();
    } catch (e) { $("#markit").disabled = false; toast(e.message.replace(/^\d+ /, "").slice(0, 160), 8000); }
  };
}

// ---------------------------------------------------------------- Code
// ---------------------------------------------------------------- Code: course problems, LeetCode & other sites, tracker, GitHub
const LANGS = [["all", "All"], ["python", "Python"], ["c", "C"], ["haskell", "Haskell"], ["sql", "SQL"], ["bash", "Bash"]];
const LANG_NAME = Object.fromEntries(LANGS);
const SUGGESTS = ["codeforces", "exercism", "cses", "euler", "aoc", "deepml"];   // sites coding.suggest can pick from
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch {   // the phone link is plain http: fall back
    const a = document.createElement("textarea"); a.value = t; document.body.appendChild(a); a.select();
    const ok = document.execCommand("copy"); a.remove(); return ok;
  }
}
// copy the solution, then open the site's page to paste and submit it
async function copyAndSubmit(w) {
  const c = await api(`/api/coding/code?dir=${encodeURIComponent(w.dir)}`);
  if (!w.answer && c.content && await copyText(c.content)) toast(`Copied ${c.file}: paste it into ${w.site_name}'s editor and submit`, 5000);
  else if (w.answer) toast(`${w.site_name} wants the answer your program prints: run it, then paste the number`, 5000);
  window.open(w.submit || w.url, "_blank", "noopener");
}
async function acceptWorkspace(dir) {
  const r = await api("/api/coding/accept", { dir });
  toast(`Accepted: +XP${r.linked.length ? `, linked from ${r.linked.join(", ")} in Obsidian` : ""}`, 5000);
  loadGame();
}

// Every problem on a site as dropdown groups (by difficulty, rating, section, year…), with status, search and filters.
const LIST_SITES = ["leetcode", "codeforces", "cses", "exercism", "euler", "aoc", "deepml", "codingame"];
async function problemBrowser(el, site, siteName, siteLangs, lang, title = "All problems") {
  const status = () => store.get("pb-status", "all");
  const language = siteLangs.includes(lang) ? lang : siteLangs[0];
  el.innerHTML = `<div class="card"><div class="head"><h2>${esc(title)}</h2><span class="small faint" id="pb-sum"><span class="spinner"></span> loading the list…</span></div></div>`;
  let d;
  try { d = await api(`/api/coding/list?site=${site}&lang=${lang}`); }
  catch (e) { el.innerHTML = `<div class="card"><h2>${esc(title)}</h2><p class="small" style="color:var(--weak)">${esc(e.message.replace(/^\d+ /, ""))}</p></div>`; return; }
  const solvedAll = d.groups.reduce((n, g) => n + g.solved, 0);
  el.innerHTML = `<div class="card pb"><div class="head"><h2>${esc(title)}</h2><span class="small faint">${solvedAll} solved of ${d.total.toLocaleString()}</span></div>
    <div class="pb-tools"><input class="pb-q" type="search" placeholder="Search ${esc(siteName)} problems: title, number${site === "codeforces" ? ", tag (e.g. greedy)" : ""}">
      <div class="seg">${[["all", "All"], ["todo", "To do"], ["started", "Started"], ["solved", "Solved"]].map(([k, n]) => `<button data-st="${k}" class="${status() === k ? "on" : ""}">${n}</button>`).join("")}</div></div>
    <div class="pb-hits"></div>
    <div class="pb-groups">${d.groups.map((g) => `<details class="pb-g" data-g="${esc(g.key)}"><summary><b>${esc(g.name)}</b>
        <span class="pb-bar" title="${g.solved} solved of ${g.count}"><span style="width:${g.count ? Math.round(100 * g.solved / g.count) : 0}%"></span></span>
        <span class="small faint">${g.solved}/${g.count}${g.started ? ` · ${g.started} started` : ""}</span></summary><ul class="rm-list pb-rows"></ul></details>`).join("") || '<p class="small faint">Nothing for this language.</p>'}</div></div>`;
  const keep = (i) => ({ all: true, todo: !i.solved && !i.ws, started: !!i.ws && !i.solved, solved: i.solved })[status()];
  const row = (i) => `<li class="rm-row ${i.solved ? "done" : ""}"><input type="checkbox" data-pbs="${esc(i.id)}" data-title="${esc(i.title)}" ${i.solved ? "checked" : ""} aria-label="Solved">
      <div class="rm-text"><a href="${esc(i.url)}" target="_blank" rel="noopener">${esc(i.title)} ${icon("external", 11)}</a>
        <span class="small faint">${esc(i.meta)}${i.tags.length ? " · " + i.tags.slice(0, 4).map(esc).join(", ") : ""}</span></div>
      <div class="rm-acts" style="opacity:1">${i.ws ? `<a class="btn small" href="#/project?dir=${encodeURIComponent(i.ws.dir)}">${icon("code", 13)} Open</a>`
        : `<button class="ghost small" data-pbw="${esc(i.id)}" data-title="${esc(i.title)}" data-url="${esc(i.url)}" data-tags="${esc([...i.tags, i.meta].join("|"))}">${icon("code", 13)} Solve here</button>`}</div></li>`;
  const fill = (ul, items) => {
    const shown = items.filter(keep);
    let n = 100;
    const draw = () => { ul.innerHTML = shown.slice(0, n).map(row).join("") + (shown.length > n ? `<li class="pb-more"><button class="ghost small">Show ${Math.min(100, shown.length - n)} more of ${shown.length - n}</button></li>` : "")
      || '<li class="empty small">Nothing here with this filter.</li>';
      $(".pb-more button", ul) && ($(".pb-more button", ul).onclick = () => { n += 100; draw(); }); };
    draw();
  };
  const cache = {};
  const openGroup = async (det) => {
    const ul = $(".pb-rows", det);
    if (!cache[det.dataset.g]) { ul.innerHTML = '<li class="small faint"><span class="spinner"></span> loading…</li>'; cache[det.dataset.g] = (await api(`/api/coding/list?site=${site}&lang=${lang}&group=${encodeURIComponent(det.dataset.g)}`)).items; }
    fill(ul, cache[det.dataset.g]);
  };
  $$(".pb-g", el).forEach((det) => det.addEventListener("toggle", () => { if (det.open) openGroup(det); store.set(`pb-open-${site}`, det.open ? det.dataset.g : ""); }));
  const last = store.get(`pb-open-${site}`, ""), firstOpen = $$(".pb-g", el).find((x) => x.dataset.g === last);
  if (firstOpen) firstOpen.open = true;
  let t, hits = null;
  const search = async () => {
    const q = $(".pb-q", el).value.trim();
    $(".pb-groups", el).classList.toggle("hidden", !!q);
    if (!q) { $(".pb-hits", el).innerHTML = ""; hits = null; return; }
    const r = await api(`/api/coding/list?site=${site}&lang=${lang}&q=${encodeURIComponent(q)}`);
    hits = r.items;
    $(".pb-hits", el).innerHTML = `<ul class="rm-list"></ul>${r.more ? `<p class="small faint">${r.more} more: refine the search.</p>` : ""}`;
    fill($(".pb-hits ul", el), hits);
  };
  $(".pb-q", el).oninput = () => { clearTimeout(t); t = setTimeout(search, 250); };
  $$("[data-st]", el).forEach((b) => (b.onclick = () => {
    store.set("pb-status", b.dataset.st); $$("[data-st]", el).forEach((x) => x.classList.toggle("on", x === b));
    $$(".pb-g", el).forEach((det) => { if (det.open && cache[det.dataset.g]) fill($(".pb-rows", det), cache[det.dataset.g]); });
    if (hits) fill($(".pb-hits ul", el), hits);
  }));
  el.addEventListener("change", async (e) => {
    const b = e.target.closest("[data-pbs]"); if (!b) return;
    await api("/api/coding/mark", { site, id: b.dataset.pbs, title: b.dataset.title, done: b.checked });
    Object.values(cache).concat(hits ? [hits] : []).forEach((items) => items.forEach((i) => { if (i.id === b.dataset.pbs) i.solved = b.checked; }));
    b.closest("li").classList.toggle("done", b.checked); loadGame();
  });
  el.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-pbw]"); if (!b) return;
    b.disabled = true;
    try { const r = await api("/api/coding/workspace", { site, id: b.dataset.pbw, title: b.dataset.title, url: b.dataset.url, language, tags: (b.dataset.tags || "").split("|").filter(Boolean) }); location.hash = `#/project?dir=${encodeURIComponent(r.dir)}`; }
    catch (err) { toast(err.message.replace(/^\d+ /, ""), 6000); b.disabled = false; }
  });
}

async function pageCode() {
  const tab = qs().get("tab") || store.get("code-tab", "course");
  const lang = store.get("code-lang", "all");
  const fits = (langs) => lang === "all" || (langs || []).includes(lang);
  view.innerHTML = `<div class="head page-head"><div><div class="eyebrow">Course problems, LeetCode and more · accepted solves earn XP</div><h1>Code</h1></div></div><div class="card"><span class="spinner"></span> Loading…</div>`;
  const [ps, c, folders] = await Promise.all([api("/api/problems"), api("/api/coding"), api("/api/coding/folders")]);
  const mineFolders = new Set(folders.map((f) => f.slug));
  const folderProjects = (slug) => c.tracker.filter((w) => w.site === slug);
  c.tracker = c.tracker.filter((w) => !mineFolders.has(w.site));   // the tracker is for site problems; folders list their own
  const solved = (site, id) => !!(c.solved[site] || {})[id];
  const ws = new Set(c.workspaces);
  const st = c.stats;
  const diffTag = (d) => `<span class="tag ${d === "Easy" ? "strong" : d === "Medium" ? "shaky" : "weak"}">${d || "?"}</span>`;
  const topicChips = (ts) => ts.map((t) => `<a class="chip-link" href="#/topic?path=${encodeURIComponent(t.path)}" title="${esc(t.module)}">${esc(t.name)}</a>`).join("");
  const pats = c.patterns.filter((g) => fits(g.langs));
  const lcRow = (q, g) => `<li class="rm-row ${solved("leetcode", q.slug) ? "done" : ""}"><input type="checkbox" data-lc="${esc(q.slug)}" data-title="${esc(q.title)}" ${solved("leetcode", q.slug) ? "checked" : ""} aria-label="Solved on LeetCode">
      <div class="rm-text"><a href="https://leetcode.com/problems/${q.slug}/" target="_blank" rel="noopener">${q.id ? q.id + ". " : ""}${esc(q.title)} ${icon("external", 11)}</a> ${diffTag(q.diff)}${q.paid ? ' <span class="pill">Premium</span>' : ""}</div>
      <div class="rm-acts" style="opacity:1">${ws.has("leetcode/" + q.slug) ? `<a class="btn small" href="#/project?dir=${encodeURIComponent("Coding/leetcode/" + q.slug)}">${icon("code", 13)} Open</a>`
        : `<button class="ghost small" data-solve="${esc(q.slug)}" data-title="${esc(q.title)}" data-langs="${esc((g ? g.langs : ["python", "c"]).join(","))}">${icon("code", 13)} Solve here</button>`}</div></li>`;
  const lcDone = pats.reduce((n, g) => n + g.problems.filter((q) => solved("leetcode", q.slug)).length, 0), lcTotal = pats.reduce((n, g) => n + g.problems.length, 0);
  const next = pats.flatMap((g) => g.problems.map((q) => ({ ...q, pattern: g.pattern }))).find((q) => !solved("leetcode", q.slug) && !q.paid);
  const tracker = c.tracker.filter((w) => fits([w.language]));
  const statusTag = (s) => `<span class="tag ${s === "accepted" ? "strong" : s === "attempting" ? "shaky" : "untested"}">${s}</span>`;
  const SITE_BY = Object.fromEntries(c.sites.map((x) => [x.id, x]));
  const GROUPS = [["Algorithms", ["codeforces", "cses", "codingame"]], ["Course languages", ["exercism"]], ["Maths & puzzles", ["euler", "aoc"]],
    ["Unix & SQL", ["bandit", "sqlbolt"]], ["Machine learning", ["deepml", "kaggle", "huggingface", "drivendata", "numerai"]]];
  const cur = tab === "sites" ? "codeforces" : tab;   // old links to the combined sites tab
  const vsLink = (dir) => ON_PC && VAULT_ABS ? `<a class="btn ghost small" href="vscode://file/${encodeURI(VAULT_ABS + "/" + dir)}/" title="Open this problem's folder in VS Code">${icon("code", 12)} VS Code</a>` : "";
  const trkRow = (w, showSite = true) => `<li><div style="min-width:0"><a href="#/project?dir=${encodeURIComponent(w.dir)}"><b>${esc(w.title)}</b></a>
      <div class="small faint">${showSite ? esc(w.site_name) + " · " : ""}${esc(LANG_NAME[w.language] || w.language)} · ${w.runs} run${w.runs === 1 ? "" : "s"}${w.runs ? (w.last_ok ? " · last run passed" : " · last run failed") : ""} · ${agoText(w.updated)}</div></div>
    <div class="row">${statusTag(w.status)}${vsLink(w.dir)}<button class="ghost small" data-submit="${esc(w.dir)}">${w.answer ? "Open to submit" : "Copy & submit"} ${icon("external", 11)}</button>
      ${w.status === "accepted" ? "" : `<button class="small" data-accept="${esc(w.dir)}">${icon("check", 12)} Accepted</button>`}</div></li>`;
  const siteCount = (id) => { const mine = c.tracker.filter((w) => w.site === id), items = Object.keys(c.solved[id] || {}).length;
    return id === "leetcode" ? (st.leetcode ? st.leetcode.solved : items) : Math.max(items, mine.filter((w) => w.status === "accepted").length); };
  const sitePage = (x) => { const done = c.solved[x.id] || {}, mine = c.tracker.filter((w) => w.site === x.id);
    const langs = (x.langs || []).length >= 5 ? "any language" : (x.langs || []).map((l) => LANG_NAME[l]).join(" / ");
    return `<div class="card"><div class="head"><div><div class="eyebrow">${esc(x.for || "")}${x.for ? " · " : ""}${esc(langs)}</div><h2 style="margin:2px 0 0">${esc(x.name)}</h2></div>
        <a class="btn" href="${x.url}" target="_blank" rel="noopener">Open ${esc(x.name)} ${icon("external", 12)}</a></div>
      <p class="muted">${esc(x.why)}</p>
      ${x.links ? `<div class="row small" style="flex-wrap:wrap;margin-bottom:10px">${x.links.map(([n, u]) => `<a class="btn ghost small" href="${u}" target="_blank" rel="noopener">${esc(n)} ${icon("external", 11)}</a>`).join("")}</div>` : ""}
      ${!fits(x.langs) ? `<p class="small" style="color:var(--weak)">${esc(x.name)} doesn't take ${esc(LANG_NAME[lang])}.</p>` : ""}
      ${x.id === "codeforces" ? (st.codeforces ? `<p>Rating <b>${st.codeforces.rating ?? "unrated"}</b> (best ${st.codeforces.max_rating ?? "–"}${st.codeforces.rank ? ", " + esc(st.codeforces.rank) : ""}) · <b>${st.codeforces.solved}</b> solved, synced from your profile</p>` : '<p class="small faint">Add your Codeforces handle under Linked accounts and your solved problems sync by themselves.</p>') : ""}
      ${x.problem_url ? `${LIST_SITES.includes(x.id) ? `<p class="small muted" style="margin:0 0 6px">Pick from the full list below, or paste a problem's link:</p>` : `<p class="small muted" style="margin:0 0 6px">${esc(x.name)} doesn't publish a problem list: find one there, then paste its link.</p>`}
        <div class="composer" style="max-width:640px"><input data-pid="${x.id}" style="flex:1;min-width:0" placeholder="Paste the problem's link, or its id (${esc(x.id_hint || "")})"><button class="${LIST_SITES.includes(x.id) ? "" : "primary"}" data-start="${x.id}">${icon("code", 13)} Solve here</button>
        ${SUGGESTS.includes(x.id) ? `<button data-suggest="${x.id}" title="An easy one you haven't done${["exercism"].includes(x.id) ? ", in your language" : ""}">Suggest one</button>` : ""}</div>
        <p class="small faint" style="margin:6px 0 0">Solve here opens a workspace: write and run it here (or in VS Code), get hints from the coach, then <b>Copy & submit</b> to ${esc(x.name)}${x.answer ? " (it wants the answer your program prints)" : ""}.</p>` : ""}</div>
    ${LIST_SITES.includes(x.id) ? `<div id="pb"></div>` : ""}
    ${mine.length ? `<div class="card"><div class="head"><h2>Your ${esc(x.name)} problems</h2><span class="small faint">${mine.filter((w) => w.status === "accepted").length} accepted of ${mine.length}</span></div><ul class="list trk">${mine.map((w) => trkRow(w, false)).join("")}</ul></div>` : ""}
    ${x.items && !LIST_SITES.includes(x.id) ? `<div class="card"><div class="head"><h2>Progress</h2><span class="small faint">${Object.keys(done).length} of ${x.items.length} done</span></div>
      <div class="u-bar" style="margin:0 0 10px"><span style="width:${Math.round(100 * Object.keys(done).length / x.items.length)}%"></span></div>
      <ul class="cp-items wide">${x.items.map(([label, u]) => `<li><label><input type="checkbox" data-site="${x.id}" data-item="${esc(label)}" ${done[label] ? "checked" : ""}> <a href="${u}" target="_blank" rel="noopener">${esc(label)}</a></label></li>`).join("")}</ul></div>`
      : !x.problem_url && Object.keys(done).length ? `<div class="card"><h2>Done</h2><ul class="list small">${Object.entries(done).map(([k, v]) => `<li><span>${esc(v.title || k)}</span><span class="faint">${agoText(v.at)}</span></li>`).join("")}</ul></div>` : ""}`; };
  const navItem = (k, n, count, ok) => `<button class="${k === cur ? "on" : ""}${ok ? "" : " off"}" data-tab-cp="${k}">${esc(n)}${count ? `<span>${count}</span>` : ""}</button>`;
  const body = {
    labs: () => `<div id="labs-body"><div class="card"><span class="spinner"></span> Loading the labs…</div></div>`,
    algo: () => "",   // filled by algoPanel (static/algo.js)
    course: () => { const mine = ps.filter((p) => !p.lab && (lang === "all" || (p.language || "").toLowerCase().startsWith(lang)));
      return `<div class="cols"><div class="card"><h2>Your course problems</h2><ul class="list">${mine.map((p) => `
        <li><div><a href="#/problem?dir=${encodeURIComponent(p.dir)}">${esc(p.name)}</a><div class="small faint">${esc(p.module)} · ${esc(p.language)} · level ${esc(p.level)}</div></div>
        <span class="tag ${p.status === "solved" ? "strong" : "untested"}">${esc(p.status)}</span></li>`).join("") || `<li class="empty">No ${lang === "all" ? "" : esc(LANG_NAME[lang]) + " "}problems yet. Set one →</li>`}</ul></div>
      <div class="stack"><div class="card"><h2>New problem</h2>
        <label>Module</label><select id="c-mod" style="width:100%">${MODULES.filter((m) => m.language).map((m) => `<option>${esc(m.name)}</option>`).join("")}</select>
        <label>Topic (optional: default is your weakest)</label><input id="c-topic" list="cn" style="width:100%"><datalist id="cn"></datalist>
        <label>Anything else?</label><input id="c-notes" placeholder="e.g. harder, use pointers" style="width:100%">
        <div class="row" style="margin-top:14px"><button class="primary" id="c-go">Set problem</button><button id="c-teach">Teach me this topic</button></div>
        <p class="small faint" style="margin-bottom:0">Written in the lecturers' style, from your weakest topics. Levels: 1 predict · 2 fix · 3 implement · 4 apply · 5 optimise; new techniques start with a <b>reorder</b> problem.</p></div>
        <div id="code-job"></div></div></div>`; },
    leetcode: () => lang === "haskell" ? `<div class="card empty">LeetCode doesn't accept Haskell. For Haskell practice use <a href="#/code?tab=sites">Codeforces, CSES, Exercism or Advent of Code</a>.</div>`
      : `<div class="card"><div class="head"><h2>Curated problems by pattern</h2><span class="small faint">${lcDone} of ${lcTotal} solved</span></div>
        <div class="u-bar" style="margin:0 0 10px"><span style="width:${lcTotal ? Math.round(100 * lcDone / lcTotal) : 0}%"></span></div>
        <p class="small muted" style="margin-top:0">Each pattern links to the notes in your course that teach the idea. <b>Solve here</b> opens a workspace (your own tests, sandboxed runs, a coach that gives hints not answers); then copy the code to LeetCode and submit. Ticks sync from your LeetCode profile.${next ? ` Next up: <a href="https://leetcode.com/problems/${next.slug}/" target="_blank" rel="noopener">${esc(next.title)}</a> (${esc(next.pattern)}).` : ""}</p>
        <div class="composer" style="margin-bottom:10px"><input id="cp-q" placeholder="Find any LeetCode problem by number or title" style="flex:1"><button id="cp-go">Find</button></div><ul class="rm-list" id="cp-hits"></ul>
        ${pats.map((g) => { const d = g.problems.filter((q) => solved("leetcode", q.slug)).length;
          return `<details class="rm-sec" ${store.get("cp-open-" + g.pattern, g.problems.some((q) => q.slug === next?.slug)) ? "open" : ""} data-k="${esc(g.pattern)}"><summary><b>${esc(g.pattern)}</b><span class="small faint">${g.langs.map((l) => LANG_NAME[l]).join(" / ")}</span><span class="small faint">${d}/${g.problems.length}</span></summary>
            ${g.topics.length ? `<div class="chips small" style="margin:0 0 6px">${icon("topics", 12)} ${topicChips(g.topics)}</div>` : ""}
            <ul class="rm-list">${g.problems.map((q) => lcRow(q, g)).join("")}</ul></details>`; }).join("")}</div><div id="pb"></div>`,
    tracker: () => { const by = {}; c.tracker.forEach((w) => { const b = (by[w.site_name] ||= { a: 0, n: 0 }); b.n++; b.a += w.status === "accepted"; });
      return `<div class="card"><div class="head"><h2>Every problem you've worked on</h2><span class="small faint">${Object.entries(by).map(([k, v]) => `${esc(k)} ${v.a}/${v.n}`).join(" · ")}</span></div>
        <p class="small muted" style="margin-top:0">Solve it here, <b>Copy & submit</b> (copies your code and opens the site), then press <b>Accepted</b> when the site accepts it: that earns XP and links the problem from its course topics in Obsidian.</p>
        ${tracker.length ? `<ul class="list trk">${tracker.map((w) => trkRow(w)).join("")}</ul>`
          : '<p class="small faint" style="margin:0">Nothing yet: press Solve here on any LeetCode problem or site.</p>'}</div>`; },
    folders: () => `<div class="card"><h2>${icon("code", 15)} My folders</h2>
        <p class="small muted" style="margin-top:0">Your own code, in folders you name: book exercises, experiments, side projects. Each folder becomes its own GitHub repository with that name, and every project you make in it goes into that repository. Projects get the same editor, sandboxed runs, mentor and Obsidian notes as everything else. Folders made from a book's <b>Code this</b> button appear here too.</p>
        <div class="composer" style="max-width:720px"><input id="fd-name" placeholder="Folder name, e.g. ml-from-scratch" style="flex:1;min-width:0"><input id="fd-desc" placeholder="What's in it (optional)" style="flex:1.4;min-width:0"><button class="primary" id="fd-new">New folder</button></div></div>
      ${folders.map((f) => `<div class="card fd" data-folder="${esc(f.slug)}"><div class="head"><div><h2 style="margin:0">${esc(f.title || f.slug)}</h2>
          <div class="small faint">repository <b>${esc(f.repo)}</b>${f.description ? " · " + esc(f.description) : ""}${f.book ? ` · from <a ${bookAttrs(f.book, "Library/" + f.book)}>the book</a>` : ""}</div></div></div>
        <ul class="list trk">${folderProjects(f.slug).map((w) => `<li><div style="min-width:0"><a href="#/project?dir=${encodeURIComponent(w.dir)}"><b>${esc(w.title)}</b></a>
            <div class="small faint">${esc(LANG_NAME[w.language] || w.language)} · ${w.runs} run${w.runs === 1 ? "" : "s"} · ${agoText(w.updated)}</div></div>${vsLink(w.dir)}</li>`).join("")
          || '<li class="empty small">No projects yet.</li>'}</ul>
        <div class="composer" style="margin-top:8px"><input data-fp-name placeholder="New project name" style="flex:1;min-width:0">
          <select data-fp-lang>${LANGS.filter(([k]) => k !== "all").map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select><button data-fp-new>New project</button></div>
        <div class="fd-repo" id="fd-repo-${esc(f.slug)}" style="margin-top:12px"></div></div>`).join("")}`,
    github: () => `<div class="cols"><div class="stack" id="cg-repos"><div class="card"><h2>${icon("branch", 15)} Your solutions on GitHub</h2><div class="small faint">Checking…</div></div></div>
      <div class="card"><h2>Your GitHub</h2>${st.github ? `<div class="small" style="margin-bottom:8px"><a href="${st.github.url}" target="_blank" rel="noopener">${esc(st.github.login)} ${icon("external", 11)}</a> · ${st.github.public_repos} public repos</div>
        <ul class="list small">${st.github.repos.map((r) => `<li><a href="${r.url}" target="_blank" rel="noopener">${esc(r.name)}</a><span class="faint">${esc(r.lang)} · ${esc(r.pushed)}</span></li>`).join("") || '<li class="empty">No public repositories yet.</li>'}</ul>`
        : '<p class="small muted" style="margin:0">Add your GitHub username under Linked accounts (top of the page).</p>'}
        <p class="small faint" style="margin-bottom:0">Projects from the Roadmap each get their own repository, from their page.</p></div></div>`,
  };
  view.innerHTML = `<div id="cp-root"><div class="head page-head"><div><div class="eyebrow">Course problems, LeetCode and more · accepted solves earn XP</div><h1>Code</h1></div>
      <button class="ghost" id="cp-sync" title="Pull solved problems from your profiles">${icon("refresh", 14)} Sync</button></div>
    <details class="card cp-accts" ${Object.values(c.accounts).some(Boolean) ? "" : "open"}><summary><b>Linked accounts</b> <span class="small faint">${["leetcode", "codeforces", "github"].map((k) => `${k} ${c.accounts[k] ? "✓" : "–"}`).join(" · ")}${st.leetcode ? ` · LeetCode ${st.leetcode.solved} solved` : ""}</span></summary>
      <div class="cp-acct-row" style="margin-top:10px">${[["leetcode", "LeetCode", "username"], ["codeforces", "Codeforces", "handle"], ["github", "GitHub", "username"]].map(([k, l, ph]) => `<label class="small">${l}<input data-acct="${k}" value="${esc(c.accounts[k] || "")}" placeholder="${ph}" autocomplete="off" spellcheck="false"></label>`).join("")}<button class="primary" id="cp-save">Link</button></div>
      <div class="small faint" style="margin-top:6px">Only public profile data is read: no passwords or tokens.${Object.keys(c.errors || {}).length ? ` <span style="color:var(--weak)">${Object.entries(c.errors).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ")}</span>` : ""}</div></details>
    <div class="code-bar"><span class="small faint">Language</span><div class="seg" aria-label="Language">${LANGS.map(([k, n]) => `<button class="${k === lang ? "on" : ""}" data-lang="${k}">${n}</button>`).join("")}</div></div>
    <div class="code-layout">
      <nav class="code-nav" aria-label="Practice sources">
        ${[["course", "Course problems", ps.filter((p) => !p.lab).length], ["labs", "Labs", ps.filter((p) => p.lab).length || ""], ["algo", "Algorithms", ""], ["leetcode", "LeetCode", siteCount("leetcode")]].map(([k, n, x]) => navItem(k, n, x, true)).join("")}
        ${GROUPS.map(([g, ids]) => `<div class="code-nav-h">${g}</div>` + ids.filter((id) => SITE_BY[id]).map((id) => navItem(id, SITE_BY[id].name, siteCount(id), fits(SITE_BY[id].langs))).join("")).join("")}
        <div class="code-nav-h">You</div>${navItem("folders", "My folders", folders.length, true)}${navItem("tracker", "Tracker", c.tracker.length, true)}${navItem("github", "GitHub", "", true)}
      </nav>
      <div id="cp-body">${body[cur] ? body[cur]() : SITE_BY[cur] ? sitePage(SITE_BY[cur]) : body.course()}</div></div></div>`;
  const root = $("#cp-root");
  if (cur === "algo") algoPanel($("#cp-body"));
  if (cur === "labs") drawLabs($("#labs-body"));   // static/algo.js: trace + complexity questions
  $$("[data-tab-cp]").forEach((b) => (b.onclick = () => { store.set("code-tab", b.dataset.tabCp); location.hash = `#/code?tab=${b.dataset.tabCp}`; }));
  $$("[data-lang]").forEach((b) => (b.onclick = () => { store.set("code-lang", b.dataset.lang); route(); }));
  $("#cp-save").onclick = async () => {
    const accounts = {}; $$("[data-acct]").forEach((i) => (accounts[i.dataset.acct] = i.value.trim()));
    $("#cp-save").disabled = true;
    try { await api("/api/coding/accounts", accounts); toast("Linked and synced"); } catch (e) { toast(e.message.replace(/^\d+ /, ""), 5000); }
    route();
  };
  $("#cp-sync").onclick = async () => { $("#cp-sync").disabled = true; await api("/api/coding/sync", {}); route(); };
  $$("details.rm-sec").forEach((d) => d.addEventListener("toggle", () => store.set("cp-open-" + d.dataset.k, d.open)));
  const open = (r) => (location.hash = `#/project?dir=${encodeURIComponent(r.dir)}`);
  root.addEventListener("click", async (e) => {
    const sv = e.target.closest("[data-solve]"), sb = e.target.closest("[data-submit]"), ac = e.target.closest("[data-accept]"), sg = e.target.closest("[data-start]");
    if (sv) { const langs = sv.dataset.langs.split(","); const language = langs.includes(lang) ? lang : langs[0];
      open(await api("/api/coding/workspace", { site: "leetcode", id: sv.dataset.solve, title: sv.dataset.title, url: `https://leetcode.com/problems/${sv.dataset.solve}/`, language })); }
    if (sb) copyAndSubmit(c.tracker.find((w) => w.dir === sb.dataset.submit));
    if (ac) { await acceptWorkspace(ac.dataset.accept); route(); }
    if (sg) { const s = c.sites.find((x) => x.id === sg.dataset.start), inp = $(`[data-pid="${s.id}"]`), id = inp.value.trim(); if (!id) return inp.focus();
      const language = (s.langs || []).includes(lang) ? lang : (s.langs || ["python"])[0];
      try { open(await api("/api/coding/workspace", { site: s.id, id, language })); } catch (err) { toast(err.message.replace(/^\d+ /, ""), 7000); } }
    const su = e.target.closest("[data-suggest]");
    if (su) { const s = c.sites.find((x) => x.id === su.dataset.suggest), language = (s.langs || []).includes(lang) ? lang : (s.langs || ["python"])[0];
      su.disabled = true; su.textContent = "Finding one…";
      try { const r = await api("/api/coding/suggest", { site: s.id, language }); toast(`${r.title}: it's open, read it on ${s.name}`, 5000); open(r); }
      catch (err) { toast(err.message.replace(/^\d+ /, ""), 7000); su.disabled = false; su.textContent = "Suggest one"; } }
  });
  root.addEventListener("change", async (e) => {
    const lc = e.target.closest("[data-lc]"), it = e.target.closest("[data-item]");
    if (lc) { await api("/api/coding/mark", { site: "leetcode", id: lc.dataset.lc, title: lc.dataset.title, done: lc.checked }); lc.closest("li").classList.toggle("done", lc.checked); loadGame(); }
    if (it) { await api("/api/coding/mark", { site: it.dataset.site, id: it.dataset.item, title: it.dataset.item, done: it.checked }); loadGame(); }
  });
  if (cur === "course") {
    linkTopicList($("#c-mod"), $("#c-topic"), $("#cn"));
    restoreJob("code", $("#code-job"), { compact: true });
    const refreshList = () => setTimeout(() => { if (location.hash.startsWith("#/code")) route(); }, 600);
    const val = () => ({ module: $("#c-mod").value, topic: $("#c-topic").value, notes: $("#c-notes").value, context: "code" });
    $("#c-go").onclick = () => window.outlineReview.review({ host: $("#code-job"), kind: "problem", module: val().module, topic: val().topic, title: "Coding problem: the plan",
      build: (outline) => startAction({ action: "problem", ...val(), ...(outline ? { outline } : {}) }, $("#code-job"), { compact: true, onDone: refreshList }) });
    $("#c-teach").onclick = () => { if (!$("#c-topic").value) return toast("Pick a topic first"); startAction({ action: "teach", ...val() }, $("#code-job"), { compact: true }); };
  }
  if (cur === "leetcode" && $("#cp-go")) {
    const find = async () => {
      const q = $("#cp-q").value.trim(); if (!q) return;
      const hits = await api(`/api/coding/search?q=${encodeURIComponent(q)}`);
      $("#cp-hits").innerHTML = hits.map((h) => lcRow(h, null)).join("") || '<li class="empty small">No LeetCode problem matches.</li>';
    };
    $("#cp-go").onclick = find; $("#cp-q").onkeydown = (e) => { if (e.key === "Enter") find(); };
  }
  if ($("#pb")) { const sx = cur === "leetcode" ? { name: "LeetCode", langs: ["python", "c", "sql", "bash"] } : SITE_BY[cur];
    problemBrowser($("#pb"), cur, sx.name, sx.langs || ["python"], lang, cur === "leetcode" ? "All LeetCode problems" : "All problems"); }
  if (cur === "github") (async () => {   // one repository per site: leetcode-solutions, codeforces-solutions, …
    const { sites } = await api("/api/coding/git"), box = $("#cg-repos");
    if (!box) return;
    box.innerHTML = sites.length ? sites.map((s) => `<div class="card" id="cg-repo-${esc(s.site)}"><h2>${icon("branch", 15)} ${esc(s.site_name)}</h2><div class="small faint">Checking…</div></div>`).join("")
      : `<div class="card"><h2>${icon("branch", 15)} Your solutions on GitHub</h2><p class="small muted" style="margin:0">Each site gets its own repository once you've started a problem there (Solve here).</p></div>`;
    sites.forEach((s) => drawRepoPanel($(`#cg-repo-${s.site}`), `/api/coding/git?site=${s.site}`, "/api/coding/git", { site: s.site }));
  })();
  if (cur === "folders") {
    $("#fd-new").onclick = async () => {
      const name = $("#fd-name").value.trim(); if (!name) return $("#fd-name").focus();
      try { await api("/api/coding/folder", { name, description: $("#fd-desc").value.trim() }); toast(`Folder made: its repository will be called ${name}`); route(); }
      catch (e) { toast(e.message.replace(/^\d+ /, ""), 6000); }
    };
    $$(".fd").forEach((card) => {
      const slug = card.dataset.folder;
      drawRepoPanel($(`#fd-repo-${slug}`), `/api/coding/git?site=${slug}`, "/api/coding/git", { site: slug });
      $("[data-fp-new]", card).onclick = async () => {
        const inp = $("[data-fp-name]", card), name = inp.value.trim(); if (!name) return inp.focus();
        try { open(await api("/api/coding/folder/project", { folder: slug, name, language: $("[data-fp-lang]", card).value })); }
        catch (e) { toast(e.message.replace(/^\d+ /, ""), 6000); }
      };
    });
  }
}

// The GitHub steps for a repository: put it on GitHub → create the empty repo there → connect & push → commit / push
async function drawRepoPanel(box, statusUrl, actionBase, extra, { onReview, beforeCommit } = {}) {
  if (!box || !document.body.contains(box)) return;
  const g = await api(statusUrl);
  const redraw = () => drawRepoPanel(box, statusUrl, actionBase, extra, { onReview, beforeCommit });
  const act = async (a, body = {}) => { try { return await api(`${actionBase}/${a}`, { ...extra, ...body }); } catch (e) { toast(e.message.replace(/^\d+ /, ""), 8000); } };
  const head = `<h2>${icon("branch", 15)} GitHub${g.site ? ` · ${esc(g.site_name)}` : ""}</h2>${g.site ? `<p class="small faint" style="margin:-6px 0 8px">All your ${esc(g.site_name)} solutions share one repository, <b>${esc(g.repo_name)}</b>.</p>` : ""}`;
  const typed = $("#g-msg", box)?.value || "";
  if (!g.repo) {
    box.innerHTML = `${head}<p class="small muted" style="margin-top:0">Publish ${g.site ? `your ${esc(g.site_name)} solutions as one repository (with an index of every problem)` : "this as your own repository"}: commits, history and a link for your CV. ${g.site ? "Your Obsidian notes (notes.md: lessons, runs, coach chats)" : "Mentor chats (notes.md)"} and data/ stay private.</p><button class="primary small" data-g="init">Put on GitHub</button>`;
  } else if (!g.remote) {
    box.innerHTML = `${head}<ol class="small" style="padding-left:18px;margin:0 0 8px"><li><a href="${g.new_repo}" target="_blank" rel="noopener">Create the empty repository on GitHub ${icon("external", 11)}</a> (name filled in; don't add a README there).</li>
        <li>Connect and push. The first push opens a GitHub sign-in window.</li></ol>
      <div class="composer"><input id="g-user" placeholder="GitHub username" value="${esc(g.github_user || "")}"><input id="g-repo" value="${esc(g.repo_name || "")}"><button class="primary" data-g="connect">Connect & push</button></div>`;
  } else {
    box.innerHTML = `${head}<div class="small" style="margin:-4px 0 8px"><a href="${g.web}" target="_blank" rel="noopener">${esc(g.web.replace("https://github.com/", ""))} ${icon("external", 11)}</a>${g.ahead ? ` · <b>${g.ahead}</b> commit${g.ahead === 1 ? "" : "s"} to push` : g.pushed ? " · up to date" : ""}</div>
      ${g.changes.length ? `<div class="small faint">${g.changes.length} changed file${g.changes.length === 1 ? "" : "s"}: ${g.changes.slice(0, 4).map((x) => esc(x.path)).join(", ")}${g.changes.length > 4 ? "…" : ""}</div>
        ${onReview ? `<div class="row" style="margin:6px 0"><button class="ghost small" data-g="review">Review my changes</button></div>` : ""}
        <div class="composer" style="margin-top:6px"><input id="g-msg" placeholder="Commit message: what changed and why"><button data-g="commit">Commit</button></div>` : '<div class="small faint">No uncommitted changes.</div>'}
      ${g.ahead ? `<button class="primary small" data-g="push" style="margin-top:8px">Push to GitHub</button>` : ""}
      ${g.log.length ? `<ul class="list small" style="margin-top:8px">${g.log.slice(0, 3).map((l) => `<li><span>${esc(l.msg)}</span><span class="faint">${esc(l.when)}</span></li>`).join("")}</ul>` : ""}`;
    if ($("#g-msg", box)) $("#g-msg", box).value = typed;
  }
  $$("[data-g]", box).forEach((b) => (b.onclick = async () => {
    const a = b.dataset.g;
    if (a === "review") return onReview();
    if (a === "commit") { const m = $("#g-msg", box).value.trim(); if (!m) return $("#g-msg", box).focus(); if (beforeCommit) await beforeCommit(); await act("commit", { message: m }); }
    else if (a === "connect") { b.disabled = true; b.textContent = "Pushing…"; if (await act("connect", { user: $("#g-user", box).value.trim(), repo: $("#g-repo", box).value.trim() })) { if (await act("push")) toast("On GitHub"); } }
    else if (a === "push") { b.disabled = true; b.textContent = "Pushing…"; if (await act("push")) toast("Pushed"); }
    else await act(a);
    redraw();
  }));
}

const MONACO = "https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min";
function loadMonaco() {
  if (window.monaco) return Promise.resolve(window.monaco);
  return new Promise((res) => {
    const go = () => {
      window.MonacoEnvironment = { getWorkerUrl: () => `data:text/javascript;charset=utf-8,${encodeURIComponent(`self.MonacoEnvironment={baseUrl:'${MONACO}/'};importScripts('${MONACO}/vs/base/worker/workerMain.js');`)}` };
      require.config({ paths: { vs: `${MONACO}/vs` } });
      require(["vs/editor/editor.main"], () => res(window.monaco));
    };
    window.require ? go() : setTimeout(() => loadMonaco().then(res), 200);
  });
}
const LANG = { py: "python", c: "c", h: "c", hs: "haskell", java: "java", sh: "shell", sql: "sql", js: "javascript" };

// Test run → one row per test: what it fed your code, what came out, what should have come out
function testResults(r) {
  const ts = r.tests || [];
  const passed = ts.filter((t) => t.ok).length;
  const head = ts.length
    ? `<div class="res-head ${r.ok ? "ok" : "bad"}">${icon(r.ok ? "check" : "x", 15)} ${passed} of ${ts.length} tests pass</div>`
    : `<div class="res-head ${r.ok ? "ok" : "bad"}">${icon(r.ok ? "check" : "x", 15)} ${r.ok ? "All tests pass" : "Tests failed"}</div>`;
  const lines = (v) => Array.isArray(v) ? (v.length ? v.map((l) => esc(String(l))).join("\n") : "(nothing)") : esc(String(v));
  const rows = ts.map((t) => {
    const name = t.name.replace(/^test_/, "").replace(/_/g, " ");
    let detail = "";
    if (!t.ok) {
      const inp = t.input ? `<div class="small muted">Input file <code>${esc(t.input.file)}</code> containing:</div><pre>${lines(t.input.lines)}</pre>` : t.call ? `<div class="small muted">Ran <code>${esc(t.call)}</code></div>` : "";
      detail = `<div class="t-detail">${inp}${"got" in t ? `<div class="cmp"><div><div class="small muted">Your output</div><pre>${lines(t.got)}</pre></div><div><div class="small muted">Expected</div><pre>${lines(t.expected)}</pre></div></div>` : `<pre>${esc(t.error || "")}</pre>`}</div>`;
    }
    return `<li class="${t.ok ? "ok" : "bad"}"><div class="t-name">${icon(t.ok ? "check" : "x", 14)} ${esc(name)}</div>${detail}</li>`;
  }).join("");
  return `${head}${rows ? `<ul class="t-list">${rows}</ul>` : ""}
    <details class="raw" ${ts.length ? "" : "open"}><summary class="small muted">Full test output · ${r.secs}s</summary><pre>${esc(r.output)}</pre></details>`;
}

async function pageProblem() {
  const dir = qs().get("dir");
  const p = (await api("/api/problems")).find((x) => x.dir === dir);
  if (!p) { view.innerHTML = "<p>Problem not found.</p>"; return; }
  const readme = await api(`/api/note?path=${encodeURIComponent(p.readme)}`);
  const sol = p.solution ? await api(`/api/file?path=${encodeURIComponent(p.solution)}`) : null;
  const autorun = store.get("autorun-save", false);
  view.innerHTML = `<div class="head"><div><div class="small faint">${esc(p.module)} · level ${esc(p.level)} · ${esc(p.language)} · ${p.status === "solved" ? "solved" : "not solved yet"}</div><h1>${esc(p.name)}</h1></div>
      <div class="row">${sol && ON_PC ? `<a class="btn ghost" href="vscode://file/${encodeURI(sol.abs.replace(/\\/g, "/"))}" title="Opens solution file in VS Code on this PC">Edit in VS Code</a>` : ""}</div></div>
    <div class="ide">
      <div class="card"><div id="readme"></div></div>
      <div><div id="editor"></div>
        <div class="toolbar"><button class="primary" id="run">${icon("play", 13)} Run tests <kbd>Ctrl ↵</kbd></button>
          <label class="row" style="margin:0;font-size:.85em" title="Ctrl+S saves; tick this to also run the tests"><input type="checkbox" id="autorun" ${autorun ? "checked" : ""}> also run on Ctrl+S</label>
          <span style="flex:1"></span><span class="small faint" id="savestate"></span>
          <a class="btn" href="${boardHref(`problem:${p.dir}`, p.name)}">${icon("pencil", 14)} Whiteboard</a><button id="hint">${icon("bulb", 14)} Hint</button><button id="check">Review my code</button></div>
        <div class="results hidden" id="out"></div>
        <div id="problem-job" style="margin-top:12px"></div></div></div>`;
  renderMd(readme.content, $("#readme"));
  const ext = (p.solution || "").split(".").pop();
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const monaco = await loadMonaco();
  const ed = monaco.editor.create($("#editor"), { value: sol ? sol.content : "", language: LANG[ext] || "plaintext", theme: dark ? "vs-dark" : "vs",
    automaticLayout: true, fontSize: 14, fontFamily: "JetBrains Mono, Consolas, monospace", minimap: { enabled: false }, scrollBeyondLastLine: false, tabSize: 4 });
  let timer;
  const save = async () => { if (!p.solution) return; await api("/api/file", { path: p.solution, content: ed.getValue() }); $("#savestate").textContent = "saved"; };
  let busy = false;
  let run = async () => {
    if (busy) return; busy = true;
    const btn = $("#run"), out = $("#out");
    btn.disabled = true; out.classList.remove("hidden");
    out.innerHTML = `<div class="row small muted"><span class="spinner"></span> Running the tests in a sandbox (takes a few seconds)…</div>`;
    try { out.innerHTML = testResults(await api("/api/problem/test", { dir: p.dir })); }
    catch (e) { out.innerHTML = `<p class="small">Couldn't run the tests: ${esc(e.message)}</p>`; }
    finally { busy = false; btn.disabled = false; }
  };
  // autosave only: tests run when you ask (button, Ctrl+Enter, or Ctrl+S with the box ticked)
  ed.onDidChangeModelContent(() => { $("#savestate").textContent = "unsaved"; clearTimeout(timer); timer = setTimeout(save, 1200); });
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => run());
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, async () => { await save(); if ($("#autorun").checked) run(); });
  $("#autorun").onchange = (e) => store.set("autorun-save", e.target.checked);
  $("#run").onclick = run;
  const ctx = `problem:${p.dir}`;
  restoreJob(ctx, $("#problem-job"));
  $("#check").onclick = async () => { await save(); startAction({ action: "check", dir: p.dir, context: ctx }, $("#problem-job")); };
  $("#hint").onclick = async () => { await save(); startAction({ action: "hint", dir: p.dir, context: ctx }, $("#problem-job")); };
  // Solo first: no AI help until you've written some code and run the tests yourself (students who lean on AI
  // early do better in practice and worse in the exam). The README's own hints stay available.
  let solo = p.solo_done;
  const lock = () => {
    ["#hint", "#check"].forEach((s) => { $(s).disabled = !solo; $(s).title = solo ? "" : "Have a go first: write some code and run the tests once, then AI help unlocks"; });
    $("#solo-note")?.remove();
    if (!solo) $(".toolbar").insertAdjacentHTML("afterend", `<p class="small muted" id="solo-note">${icon("pencil", 13)} <b>Solo first.</b> Write your own attempt and run the tests: Hint and Review unlock after that. The hints in the problem sheet are always there.</p>`);
  };
  lock();
  const runFirst = run;
  run = async () => { await runFirst(); if (!solo && ed.getValue() !== (sol ? sol.content : "")) { solo = true; lock(); } };
  $("#run").onclick = run;
}

// ---------------------------------------------------------------- Tutor (Claude + your lecture files)
async function pageTutor() {
  let chatId = qs().get("chat") || store.get("chat-id", null);
  if (qs().get("chat")) store.set("chat-id", chatId);
  const mod = sessionStorage.getItem("tutor-module") ?? store.get("tutor-module", "");
  sessionStorage.removeItem("tutor-module");
  let topic = sessionStorage.getItem("tutor-topic") || "";   // started from a topic's page: its explanations are saved there
  sessionStorage.removeItem("tutor-topic");
  const MODES = [["auto", "Any (just ask)"], ["teach", "Teach me"], ["deep", "Deep understanding"], ["socratic", "Tutor me by questions (levels 0-5)"],
    ["worked", "Worked example"], ["exam", "Exam practice (marked)"], ["code", "Programming help"], ["misconception", "Find my misconception"], ["revise", "Revise my weak spots"], ["zpd", "Practise just past what I can do"], ["poe", "Predict, observe, explain"], ["feynman", "Feynman: explain it simply"], ["project", "Project mentor"], ["teachback", "I'll teach it to you (feedback)"]];
  const mode = store.get("tutor-mode", "auto");
  view.innerHTML = `<div class="head"><h1>Tutor</h1><div class="row"><select id="t-mode" aria-label="Tutor mode">${MODES.map(([k, l]) => `<option value="${k}" ${k === mode ? "selected" : ""}>${l}</option>`).join("")}</select><select id="t-module">${moduleOptions(mod)}</select><a class="btn ghost" href="#/teachback" title="Teach a topic out loud and get feedback">${icon("mic", 14)} Teach it back</a><button id="newchat">New chat</button></div></div>
    <p class="small muted" style="margin-top:-6px">Checks your Obsidian notes and past mistakes first, checks exact course content against your lecture files (with page numbers), then teaches and quizzes you. Every chat is saved in <em>Chats/</em> in Obsidian.</p>
    <div class="chat" id="chat"></div>
    <div class="composer"><textarea id="cmsg" rows="1" placeholder="Ask anything, e.g. 'quiz me on K-maps' or 'why is my overflow answer wrong' (or press the mic and talk it through)"></textarea><span class="mic-slot" id="t-mic"></span>${deepSwitch("t-deep")}<button class="primary" id="csend">Send</button></div>`;
  // speaking sends straight away (Cancel on the reply takes it back)
  attachMic($("#t-mic"), $("#cmsg"), { hint: () => $("#t-module").value, after: () => send() });
  const chat = $("#chat");
  const addMe = (text) => { const d = document.createElement("div"); d.className = "msg me"; d.textContent = text; chat.appendChild(d); return d; };
  const addBot = (jobId, onCancel) => {
    const d = document.createElement("div"); d.className = "msg bot"; chat.appendChild(d);
    jobCard(d, jobId, { onCancel }).then(() => window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" }));
    return d;
  };
  if (chatId) {
    const js = (await api(`/api/jobs?context=${encodeURIComponent("chat:" + chatId)}`)).reverse().filter((j) => j.status !== "cancelled");
    js.forEach((j) => { addMe(j.user_message || j.title); addBot(j.id); });
  }
  if (!chat.children.length) chat.innerHTML = '<div class="empty" id="hello">Try: “Explain two\'s complement overflow with an example”, or “Quiz me on what I got wrong this week”.</div>';
  const send = async () => {
    const m = $("#cmsg").value.trim(); if (!m) return;
    $("#cmsg").value = ""; $("#hello")?.remove();
    const module = $("#t-module").value; store.set("tutor-module", module);
    const me = addMe(m);
    const md = $("#t-mode").value; store.set("tutor-mode", md);
    const r = await api("/api/chat", { message: m, chat_id: chatId, module, mode: md, deep: deepOn("t-deep"), topic });
    topic = "";   // later messages in this chat keep it on the server
    chatId = r.chat_id; store.set("chat-id", chatId);
    const bot = addBot(r.job, () => { me.remove(); bot.remove(); $("#cmsg").value = m; $("#cmsg").focus(); toast("Cancelled: edit it and send again"); });
    window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  };
  $("#csend").onclick = send;
  $("#cmsg").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  $("#cmsg").oninput = (e) => { e.target.style.height = "auto"; e.target.style.height = e.target.scrollHeight + "px"; };
  $("#newchat").onclick = () => { store.set("chat-id", null); route(); };
  const pre = sessionStorage.getItem("tutor-prefill");
  if (pre) { sessionStorage.removeItem("tutor-prefill"); $("#cmsg").value = pre; send(); }
}

// ---------------------------------------------------------------- Flashcards (spaced repetition over the cards in your notes)
async function pageCards() {
  const mode = store.get("cards-mode", "spaced");
  view.innerHTML = `<div class="head"><h1>Flashcards</h1><div class="row"><select id="f-mod">${moduleOptions(store.get("cards-mod", ""))}</select>
    <div class="seg"><button data-mode="spaced">Review</button><button data-mode="proposals">New cards <span id="prop-n" class="badge hidden"></span></button><button data-mode="simple">Simple</button></div><a class="btn ghost" href="/api/anki" title="Download every card as an Anki deck for AnkiDroid / AnkiMobile (reviews there don't sync back)">Anki deck</a></div></div>
    <div id="f-body"></div>`;
  $$("[data-mode]").forEach((b) => { b.classList.toggle("on", b.dataset.mode === mode); b.onclick = () => { store.set("cards-mode", b.dataset.mode); route(); }; });
  $("#f-mod").onchange = () => { store.set("cards-mod", $("#f-mod").value); route(); };
  api(`/api/proposals?module=${encodeURIComponent($("#f-mod").value)}`).then((ps) => { const b = $("#prop-n"); if (b && ps.length) { b.textContent = ps.length; b.classList.remove("hidden"); } });
  return mode === "simple" ? simpleCards() : mode === "proposals" ? proposalCards() : spacedCards();
}

async function spacedCards() {
  const body = $("#f-body"), module = $("#f-mod").value, token = alive;
  let q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`);
  let shown = false, typed = store.get("cards-typed", false);
  const keyHandler = (e) => {
    if (token !== alive) return document.removeEventListener("keydown", keyHandler);
    if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) && e.key !== "Enter") return;
    const k = e.key.toLowerCase();
    if (!shown && (k === " " || k === "enter")) { e.preventDefault(); reveal(); }
    else if (shown && ["1", "2", "3", "4"].includes(k)) grade(["again", "hard", "good", "easy"][+k - 1]);
    else if (k === "z" || k === "u") undo();
    else if (k === "s") suspend();
    else if (k === "f") report();
    else if (k === "o") openSource();
    else if (k === "m" && !shown && mic) mic.toggle();
  };
  document.addEventListener("keydown", keyHandler);
  const card = () => q.cards[0];
  const draw = () => {
    const c = card();
    if (!c) return drawDone();
    body.innerHTML = `<div class="row small faint" style="margin-bottom:8px"><span>${q.due} due · ${q.new} new</span><span style="flex:1"></span>
        <a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.concept)}</a>·<span class="tag ${c.status === "new" ? "untested" : "strong"}">${esc(c.status)}</span></div>
      <div class="card flash" id="fc" tabindex="0" aria-live="polite"><div class="q" id="fq"></div>
        ${typed && !shown ? '<input id="typed" placeholder="Type your answer, then Enter" style="max-width:420px;margin:0 auto;width:100%">' : ""}
        <div class="a ${shown ? "" : "hidden"}" id="fa"></div>${shown && c._typed ? `<div class="small muted">You typed: ${esc(c._typed)}</div>` : ""}
        ${shown && c._said ? `<div class="said small"><span class="muted">You said:</span> ${esc(c._said)}</div><div id="fchk" class="fchk small">${c._check ? checkHtml(c._check) : '<span class="spinner"></span> checking your answer…'}</div>` : ""}
        ${shown ? "" : `<div class="faint small">Space to reveal · or <span id="say"></span> <kbd>M</kbd> to say it</div>`}</div>
      ${shown ? `<div class="grades">${["again", "hard", "good", "easy"].map((g, i) => `<button class="${(c._check ? c._check.grade === g : g === "good") ? "primary" : ""}${c._check && c._check.grade === g ? " suggest" : ""}" data-g="${g}"><b>${g[0].toUpperCase() + g.slice(1)}</b><span class="small">${esc(c.preview[g])} · ${i + 1}</span></button>`).join("")}</div>` : ""}
      <div class="row small" style="justify-content:center;margin-top:14px;gap:14px">
        <button class="ghost" id="k-undo">${icon("undo", 14)} Undo <kbd>Z</kbd></button><button class="ghost" id="k-sus">Suspend <kbd>S</kbd></button><button class="ghost" id="k-rep">${icon("flag", 14)} Bad card <kbd>F</kbd></button>
        <button class="ghost" id="k-src">Source <kbd>O</kbd></button><a class="btn ghost" href="${boardHref(`card:${c.concept}:${c.q.slice(0, 40)}`, c.concept, location.hash, { q: c.q })}">${icon("pencil", 14)} Work it out</a>
        <label class="row" style="margin:0"><input type="checkbox" id="k-typed" ${typed ? "checked" : ""}> type answers</label></div>`;
    renderMd(c.q, $("#fq")); renderMd(c.a, $("#fa"));
    $("#fc").onclick = () => !shown && !typed && reveal();
    $$("[data-g]").forEach((b) => (b.onclick = () => grade(b.dataset.g)));
    $("#k-undo").onclick = undo; $("#k-sus").onclick = suspend; $("#k-rep").onclick = report; $("#k-src").onclick = openSource;
    $("#k-typed").onchange = (e) => { typed = e.target.checked; store.set("cards-typed", typed); draw(); };
    if ($("#typed")) { $("#typed").focus(); $("#typed").onkeydown = (e) => { if (e.key === "Enter") { card()._typed = e.target.value; reveal(); } }; }
    // say the answer: transcribed on this PC, then a quick check against the card's own answer
    if ($("#say")) {
      mic = micButton({ hint: c.concept, title: "Say your answer (M)", onText: (text) => { c._said = text; reveal(); checkSaid(c); } });
      $("#say").replaceChildren(mic);
    }
  };
  let mic = null;
  const checkSaid = async (c) => {
    try { c._check = await api("/api/srs/check-spoken", { q: c.q, a: c.a, said: c._said }); }
    catch (e) { c._check = { verdict: "", grade: "", feedback: e.message.replace(/^\d+ /, "") }; }
    if (card() === c && shown) draw();
  };
  const reveal = () => { if (!card()) return; shown = true; draw(); };
  const busy = { v: false };
  const grade = async (g) => {
    if (busy.v || !card()) return; busy.v = true;
    const c = card();
    try {
      const r = await api("/api/srs/review", { id: c.id, grade: g, review_id: crypto.randomUUID ? crypto.randomUUID() : String(Date.now() + Math.random()) });
      if (r.leech) toast("This card keeps slipping, so it's suspended and flagged for a rewrite (see Flagged cards)", 6000);
      else toast(`${g[0].toUpperCase() + g.slice(1)}: back in ${r.next}`, 1400);
      q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`);
    } finally { busy.v = false; shown = false; draw(); }
  };
  const undo = async () => { const r = await api("/api/srs/undo", {}); toast(r.undone ? "Undid last review" : "Nothing to undo");
    q = await api(`/api/srs/queue?module=${encodeURIComponent(module)}`); if (r.card) q.cards.sort((a, b) => (b.id === r.card) - (a.id === r.card)); shown = false; draw(); };
  const suspend = async () => { if (!card()) return; await api("/api/srs/flag", { id: card().id, suspend: true }); toast("Suspended. Unsuspend from the stats below."); q.cards.shift(); shown = false; draw(); };
  const report = async () => { if (!card()) return; const why = prompt("What's wrong with this card? (wrong, vague, too long, duplicate…)"); if (!why) return;
    await api("/api/srs/flag", { id: card().id, report: why }); toast("Flagged: listed in Progress/flashcards/Flagged cards.md"); };
  const openSource = () => card() && (location.hash = `#/topic?path=${encodeURIComponent(card().path)}`);
  const drawDone = async () => {
    const s = await api("/api/srs/stats");
    const max = Math.max(1, ...s.forecast);
    body.innerHTML = `<div class="card flash" style="cursor:default"><div class="q">All done for now</div>
        <div class="muted small">${q.new_done} new and ${q.rev_done} reviews today. New cards per day: <input id="npd" type="number" min="0" max="999" value="${q.settings.new_per_day}" style="width:70px"></div></div>
      <div class="grid" style="margin-top:14px">
        <div class="card"><h2>Retention</h2><div class="stat">${s.retention === null ? "–" : s.retention + "%"}</div><div class="small faint">of review cards remembered, last 30 days (${s.retention_n} reviews)</div></div>
        <div class="card"><h2>Next 7 days</h2><div class="forecast">${s.forecast.map((n, i) => `<div title="${n} cards"><span style="height:${(100 * n) / max}%"></span><small>${i === 0 ? "today" : "+" + i}</small></div>`).join("")}</div></div>
        <div class="card"><h2>Cards</h2><div class="small">${s.total} total · ${s.new} not started · ${s.suspended} suspended</div>
          ${s.hardest.length ? `<div class="small faint" style="margin-top:8px">Most forgotten: ${s.hardest.map(([p, n]) => esc(p.split("/").pop().replace(".md", "")) + ` (${n})`).join(", ")}</div>` : ""}</div>
      </div>
      ${s.leeches.length ? `<div class="card" style="margin-top:14px"><h2>Cards to rewrite (forgotten 6+ times)</h2><ul class="list">${s.leeches.map((l) => `<li><span class="small">${esc(l.q)}</span>
        <span class="row"><a class="small" href="#/topic?path=${encodeURIComponent(l.path)}">${esc(l.concept)}</a><button class="ghost small" data-unsus="${esc(l.id)}">Unsuspend</button></span></li>`).join("")}</ul></div>` : ""}`;
    $("#npd").onchange = async (e) => { await api("/api/srs/settings", { new_per_day: e.target.value }); route(); };
    $$("[data-unsus]").forEach((b) => (b.onclick = async () => { await api("/api/srs/flag", { id: b.dataset.unsus, suspend: false }); route(); }));
  };
  draw();
}

async function proposalCards() {
  // Cards are auto-approved now. Only ones that might be wrong (evidence not found) or near-duplicates wait here.
  const body = $("#f-body");
  const items = await api(`/api/proposals?module=${encodeURIComponent($("#f-mod").value)}`);
  if (!items.length) { body.innerHTML = '<div class="card empty">Nothing to check. Cards from new lectures are added to your reviews automatically. Only cards whose evidence can’t be found in the slides, or that repeat a card you already have, wait here.</div>'; return; }
  const groups = {};
  items.forEach((i) => (groups[i.note] ||= []).push(i));
  const showRejected = store.get("show-rejected", false);
  body.innerHTML = `<p class="small muted" style="margin-top:0">Good cards are added automatically. These were held back: near-duplicates of a card you already have, or cards whose evidence wasn't found in the lecture files. Approve or reject, or ignore them.
      <b>${items.filter((i) => i.gate.verdict === "ok").length}</b> passed every check, <b>${items.filter((i) => i.gate.verdict === "warn").length}</b> need a look,
      <b>${items.filter((i) => i.gate.verdict === "reject").length}</b> were auto-rejected
      (<a href="#" id="tog-rej">${showRejected ? "hide" : "show"}</a>).</p>` +
    Object.entries(groups).map(([note, ps]) => {
      const vis = ps.filter((p) => showRejected || p.gate.verdict !== "reject");
      if (!vis.length) return "";
      const clean = vis.filter((p) => p.gate.verdict === "ok").length;
      return `<div class="card prop-group" style="margin-bottom:14px"><div class="head"><div><h2 style="margin:0">${esc(ps[0].concept)}</h2><div class="small faint">${esc(ps[0].module)} · ${esc(ps[0].lecture)}</div></div>
        ${clean ? `<button data-bulk="${esc(vis.filter((p) => p.gate.verdict === "ok").map((p) => p.id).join(","))}">Approve the ${clean} clean card${clean > 1 ? "s" : ""}</button>` : ""}</div>
        ${vis.map((p) => `<div class="prop" data-id="${esc(p.id)}">
          <div class="row" style="justify-content:space-between"><span class="tag ${p.gate.verdict === "ok" ? "strong" : p.gate.verdict === "warn" ? "shaky" : "weak"}">${p.gate.verdict === "ok" ? "Passed checks" : p.gate.verdict === "warn" ? "check this" : "auto-rejected"}</span>
            <span class="small faint">${esc(p.type)}${p.source ? " · " + esc(p.source) : ""}</span></div>
          <label>Question</label><textarea class="pq" rows="2">${esc(p.q)}</textarea>
          <label>Answer</label><textarea class="pa" rows="2">${esc(p.a)}</textarea>
          ${p.evidence ? `<blockquote class="small">“${esc(p.evidence)}”</blockquote>` : '<div class="small bad">No evidence quote: check this against the slides.</div>'}
          ${p.gate.reasons.length ? `<div class="small muted row">${icon("alert", 13)} ${p.gate.reasons.map(esc).join(" · ")}</div>` : ""}
          <div class="row" style="margin-top:8px"><button class="primary" data-act="approve">Approve</button><button data-act="reject">Reject</button>
            <a class="small" href="${hubLink(p.note)}">open note</a></div></div>`).join("")}</div>`;
    }).join("");
  $("#tog-rej").onclick = (e) => { e.preventDefault(); store.set("show-rejected", !showRejected); route(); };
  $$(".prop").forEach((el) => $$("[data-act]", el).forEach((b) => (b.onclick = async () => {
    const orig = items.find((i) => i.id === el.dataset.id);
    const q = $(".pq", el).value.trim(), a = $(".pa", el).value.trim();
    const edited = b.dataset.act === "approve" && (q !== orig.q || a !== orig.a);
    await api("/api/proposals/decide", { id: el.dataset.id, action: b.dataset.act, ...(edited ? { q, a } : {}) });
    el.outerHTML = `<div class="small ${b.dataset.act === "approve" ? "ok" : "faint"}" style="padding:8px 0">${b.dataset.act === "approve" ? "Added to your notes and reviews" : "Rejected"}${edited ? " (with your edits)" : ""}</div>`;
  })));
  $$("[data-bulk]").forEach((b) => (b.onclick = async () => {
    const r = await api("/api/proposals/bulk", { ids: b.dataset.bulk.split(",") });
    toast(`Approved ${r.approved} card(s)`); route();
  }));
}

async function simpleCards() {
  // The original mode: every card, weakest topics first, no scheduling.
  const body = $("#f-body");
  const cards = await api(`/api/flashcards?module=${encodeURIComponent($("#f-mod").value)}`);
  let i = 0, shown = false, right = 0;
  const show = () => {
    if (!cards.length) { body.innerHTML = '<div class="card empty">No flashcards yet.</div>'; return; }
    if (i >= cards.length) { body.innerHTML = `<div class="card flash"><div class="q">Done: ${right}/${cards.length}</div><div><button id="again">Again</button></div></div>`; $("#again").onclick = route; return; }
    const c = cards[i];
    body.innerHTML = `<div class="small faint row" style="margin:0 0 8px">${i + 1} / ${cards.length} · <a href="#/topic?path=${encodeURIComponent(c.path)}">${esc(c.concept)}</a></div>
      <div class="card flash" id="fc"><div class="q" id="fq"></div><div class="a ${shown ? "" : "hidden"}" id="fa"></div>${shown ? "" : '<div class="faint small">tap to reveal</div>'}</div>
      ${shown ? '<div class="row" style="justify-content:center;margin-top:14px"><button id="no">Didn\'t know</button><button class="primary" id="yes">Knew it</button></div>' : ""}`;
    renderMd(c.q, $("#fq")); renderMd(c.a, $("#fa"));
    $("#fc").onclick = () => { shown = true; show(); };
    if (shown) {
      $("#yes").onclick = () => { right++; i++; shown = false; show(); };
      $("#no").onclick = () => { api("/api/flashcards/miss", { path: c.path, q: c.q, a: c.a }); i++; shown = false; show(); };
    }
  };
  show();
}

// ---------------------------------------------------------------- Activity (a log, never re-renders under you)
// Where a job was started, as a link back to that page
function contextHref(j) {
  const c = j.context || "";
  if (c.startsWith("paper:")) return [`#/paper?path=${encodeURIComponent(c.slice(6))}`, "the paper"];
  if (c.startsWith("problem:")) return [`#/problem?dir=${encodeURIComponent(c.slice(8))}`, "the problem"];
  if (c.startsWith("topic:")) return [`#/topic?path=${encodeURIComponent(c.slice(6))}`, "the topic"];
  if (c.startsWith("chat:")) return [`#/tutor?chat=${encodeURIComponent(c.slice(5))}`, "the chat"];
  return { papers: ["#/papers", "Papers"], code: ["#/code", "Code"], home: ["#/home", "Today"], sync: ["#/slides", "Slides"] }[c] || null;
}
async function pageActivity() {
  const js = await api("/api/jobs");
  view.innerHTML = `<div class="head"><h1>Activity</h1></div><p class="small muted" style="margin-top:-12px">Everything Claude and the sync have done. Open one to see the result, jump to what it made, or <b>Undo</b> it. × removes an entry from this list.</p>
    <div class="card"><ul class="list">${js.map((j) => { const where = contextHref(j); return `<li style="display:block"><details data-id="${esc(j.id)}"><summary style="cursor:pointer;list-style:none">
      <div class="act-row"><span class="row">${j.status === "running" ? '<span class="spinner"></span>' : j.status === "done" ? `<span class="ok">${icon("check", 14)}</span>` : `<span class="bad">${icon("alert", 14)}</span>`} ${esc(j.title)}</span>
      <span class="row small faint">${where ? `<a class="where" href="${where[0]}" onclick="event.stopPropagation()">Go to ${esc(where[1])} ${icon("arrow", 12)}</a>` : ""}
      ${new Date(j.started * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}
      ${j.status !== "running" ? `<button class="ghost del-job" data-del="${esc(j.id)}" title="Remove from this list (keeps its changes)" aria-label="Remove from list">${icon("x", 13)}</button>` : ""}</span></div></summary><div class="body" style="margin-top:8px"></div></details></li>`; }).join("") || '<li class="empty">Nothing yet.</li>'}</ul></div>`;
  $$("details[data-id]").forEach((d) => d.addEventListener("toggle", () => { if (d.open && !d.dataset.loaded) { d.dataset.loaded = 1; jobCard($(".body", d), d.dataset.id); } }));
  $$("[data-del]").forEach((b) => (b.onclick = async (e) => {
    e.preventDefault(); e.stopPropagation();
    await api(`/api/job/${b.dataset.del}/delete`, {});
    b.closest("li").remove(); toast("Removed from Activity (its changes are kept)");
  }));
}

// ---------------------------------------------------------------- router
// ---------------------------------------------------------------- Find (Ctrl+K): notes, lecture pages, papers, problems, saved answers
function openFind() {
  if ($("#find")) { $("#find input").focus(); return; }
  document.body.insertAdjacentHTML("beforeend", `<div id="find" class="find-wrap" role="dialog" aria-label="Find"><div class="find">
    <div class="find-bar">${icon("search", 16)}<input placeholder="Find notes, lecture pages, papers… e.g. k-map, malloc, natural deduction" aria-label="Find"><kbd>Esc</kbd></div>
    <div class="find-body small muted">Searches every topic and lecture note, every page of the lecturers' files, your papers, problems and saved answers.</div></div></div>`);
  const wrap = $("#find"), input = $("#find input"), body = $("#find .find-body");
  const close = () => wrap.remove();
  wrap.addEventListener("click", (e) => { if (e.target === wrap || e.target.closest("a")) close(); });
  wrap.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
  let t;
  input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(async () => {
    const q = input.value.trim(); if (q.length < 2) return;
    const r = await api(`/api/find?q=${encodeURIComponent(q)}`);
    const href = { topic: (x) => `#/topic?path=${encodeURIComponent(x.path)}`, lecture: (x) => `#/note?path=${encodeURIComponent(x.path)}`,
      paper: (x) => `#/paper?path=${encodeURIComponent(x.path)}`, problem: (x) => `#/problem?dir=${encodeURIComponent(x.path)}`, saved: (x) => `#/note?path=${encodeURIComponent(x.path)}` };
    const sec = (title, items) => items.length ? `<div class="find-sec">${title}</div>${items.join("")}` : "";
    body.innerHTML = sec("Your Obsidian vault", r.notes.map((n) => `<a class="find-hit" href="${n.href}"><b>${esc(n.name)}</b> <span class="faint">${esc(n.kind)}${n.module ? " · " + esc(n.module) : ""}${n.backlinks ? ` · ${n.backlinks} backlinks` : ""}</span>${n.snippet ? `<div class="faint">${esc(n.snippet)}</div>` : ""}</a>`))
      + sec("Lecture files (opens at the page)", r.pages.map((p) => `<a class="find-hit" href="${fileUrl(p.path)}#page=${p.page}" target="_blank" rel="noopener"><b>${esc(p.file)}</b> <span class="faint">p.${p.page} · ${esc(p.module)}</span><div class="faint">${esc(p.snippet)}</div></a>`))
      + sec("Your work", r.work.map((w) => `<a class="find-hit" href="${href[w.kind](w)}"><b>${esc(w.name)}</b> <span class="faint">${w.kind}</span></a>`))
      || '<div class="faint">Nothing found. Try fewer or different words, or ask the Tutor.</div>';
  }, 180); });
  input.focus();
}
document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); window.flowFind ? window.flowFind() : openFind(); } });

// ---------------------------------------------------------------- Skills (beyond the marks; tools/skills.py)
async function pageSkills() {
  const { skills, levels, level_help } = await api("/api/skills");
  const areas = [...new Set(skills.map((s) => s.area))];
  const codeMods = MODULES.filter((m) => m.language).map((m) => m.name);
  view.innerHTML = `<div class="head"><h1>Skills</h1></div>
    <p class="small muted" style="margin-top:-12px">Marks show what you can do in an exam; these show what you can do as an engineer. Each level needs evidence of something you did yourself: Claude records it when it reviews your work. Levels: ${levels.slice(1).map((l, i) => `<b>${i + 1} ${esc(l)}</b> (${esc(level_help[i + 1])})`).join(", ")}.</p>
    ${areas.map((a) => `<h2 class="sk-area">${esc(a)}</h2><div class="grid">${skills.filter((s) => s.area === a).map((s) => `
      <div class="card sk">
        <div class="sk-top"><b>${esc(s.name)}</b><span class="small faint">${s.level ? `level ${s.level}` : ""}</span></div>
        <div class="sk-pips" aria-label="level ${s.level} of 4">${[1, 2, 3, 4].map((i) => `<span class="${i <= s.level ? "on" : ""}"></span>`).join("")}</div>
        <div class="small muted">${s.level ? `${esc(s.level_name)}${s.next ? ` · next: ${esc(s.next)}` : ""}` : "Not started"}</div>
        <p class="small">${esc(s.why)}</p>
        ${s.evidence.length ? `<ul class="sk-ev small">${s.evidence.slice(0, 2).map((e) => `<li>${esc(e.date)}: ${esc(e.what)}</li>`).join("")}</ul>` : ""}
        <div class="row">${codeMods.includes(s.unit) || s.unit === "Software Tools" ? `<button data-practise="${esc(s.id)}">Practise</button>` : `<button data-ask="${esc(s.id)}">Practise</button>`}<button class="ghost" data-project="${esc(s.id)}">Start a project</button></div>
      </div>`).join("")}</div>`).join("")}
    <div id="sk-job" style="margin-top:16px"></div>`;
  const byId = Object.fromEntries(skills.map((s) => [s.id, s]));
  const toTutor = (msg, mode, module = "") => { sessionStorage.setItem("tutor-prefill", msg); sessionStorage.setItem("tutor-module", module); store.set("tutor-mode", mode); store.set("chat-id", null); location.hash = "#/tutor"; };
  $$("[data-practise]").forEach((b) => (b.onclick = () => { const s = byId[b.dataset.practise];
    startAction({ action: "problem", module: s.unit, topic: "", notes: `This is a skill problem for '${s.name}' (skill id ${s.id}, currently level ${s.level}): pitch it one step above that level, per the code-problem skill's Skill problems rule.`, context: "skills" }, $("#sk-job"));
    $("#sk-job").scrollIntoView({ behavior: "smooth" }); }));
  $$("[data-ask]").forEach((b) => (b.onclick = () => { const s = byId[b.dataset.ask];
    toTutor(`Give me a practice exercise for the skill '${s.name}' (skill id ${s.id}, my level ${s.level}), using code or ideas from my modules. Let me attempt it first, then review what I did and record evidence.`, "code"); }));
  $$("[data-project]").forEach((b) => (b.onclick = () => { const s = byId[b.dataset.project];
    toTutor(`I want to build a small portfolio project that develops '${s.name}' (my level ${s.level}). Suggest 2-3 project ideas that fit what I've learned so far, then help me plan the one I pick.`, "project", s.unit || ""); }));
}

// ---------------------------------------------------------------- Embedded chat: one remembered thread per task/project
// opts: key (what the thread belongs to), mode (tutor mode), about() → context sent with each message, starters, placeholder,
//   noteTask (roadmap task text: the chat is also kept in that task's Obsidian note) or note (a project's notes.md)
// "Deeper answer": this message (and its lecture fact checks) on Opus instead of the faster Sonnet. Remembered.
const deepSwitch = (id) => `<label class="deep-sw" title="Deeper answer: the most capable model (Opus) answers and checks the lecture facts. Slower (roughly twice as long); best for hard questions, proofs and stubborn misconceptions">
  <input type="checkbox" class="deep-in" ${id ? `id="${id}"` : ""} ${store.get("deep-answer", false) ? "checked" : ""} onchange="store.set('deep-answer', this.checked)"><span>Deeper</span></label>`;
const deepOn = (id, scope) => !!(id ? document.getElementById(id) : $(".deep-in", scope))?.checked;

// An explanation streamed in place: a collapsible card inside `host`, so the page, its scroll position and anything
// typed elsewhere on it stay exactly where they were. It's an ordinary tutor chat (mode teach) underneath, so it
// is saved to Chats/, the topic's Saved/Explanations note and the Tutor tab's history like any other.
async function inlineExplain(host, { title, message, module = "", topic = "", mode = "teach", onDone } = {}) {
  if (!host) return;
  const y = window.scrollY;
  $$("details.inline-expl[open]", host).forEach((d) => (d.open = false));   // earlier ones fold away, newest on top
  const box = document.createElement("details");
  box.className = "card flat inline-expl"; box.open = true;
  box.innerHTML = `<summary><b>Explanation</b>: ${esc(title || "")} <span class="small faint ie-state">streaming…</span></summary>
    <div class="ie-body"></div><div class="row small ie-actions hidden" style="margin-top:8px">
    <button class="ghost small ie-again">Explain it differently</button><button class="ghost small ie-fold">Collapse and carry on</button></div>`;
  host.prepend(box);
  window.scrollTo({ top: y });   // never jump: the student keeps their place
  let r;
  try { r = await api("/api/chat", { message, chat_id: null, module, mode, topic }); }
  catch (e) { $(".ie-body", box).textContent = "Couldn't start the explanation: " + e.message; return; }
  box.dataset.chat = r.chat_id;
  const j = await jobCard($(".ie-body", box), r.job, { onCancel: () => box.remove() });
  $(".ie-state", box).textContent = j.status === "done" ? "· saved to this topic" : `· ${j.status}`;
  $(".ie-actions", box).classList.remove("hidden");
  $(".ie-fold", box).onclick = () => { box.open = false; };
  $(".ie-again", box).onclick = () => inlineExplain(host, { title, module, topic, mode, onDone,
    message: `Explain ${title} again from a different angle (new example, simpler words) than your last explanation.` });
  onDone && onDone(j);
  return j;
}

async function chatPanel(el, opts) {
  const threads = store.get("threads", {});
  let chatId = threads[opts.key] || null;
  el.innerHTML = `<div class="cp"><div class="cp-msgs"></div>
    <div class="cp-starters">${(opts.starters || []).map((s) => `<button class="ghost small" data-s="${esc(s)}">${esc(s)}</button>`).join("")}</div>
    ${opts.micBig ? '<div class="cp-bigmic"></div>' : ""}
    <div class="composer cp-comp"><textarea rows="1" placeholder="${esc(opts.placeholder || "Ask anything…")}"></textarea><span class="mic-slot"></span>${deepSwitch()}<button class="primary cp-send">Send</button></div></div>`;
  const msgs = $(".cp-msgs", el), ta = $("textarea", el);
  // speak instead of typing; with micKeep the recording is kept in Recordings/ and linked from the message
  const micOpts = { keep: !!opts.micKeep, label: opts.micLabel, hint: opts.micHint || opts.module || "" };
  const sendNow = () => send();   // speaking sends straight away (Cancel on the reply takes it back)
  attachMic($(".mic-slot", el), ta, { ...micOpts, after: sendNow });
  if (opts.micBig) attachMic($(".cp-bigmic", el), ta, { ...micOpts, big: true, bigLabel: "Start teaching", after: sendNow });
  const addMe = (t) => { const d = document.createElement("div"); d.className = "msg me"; d.textContent = t; msgs.appendChild(d); return d; };
  // only the newest reply keeps its chips: older ones are answered already
  const chip = (d) => (t) => { if (d === [...msgs.querySelectorAll(".msg.bot")].pop()) send(t); };
  const addBot = (id, onCancel, last = true) => { const d = document.createElement("div"); d.className = "msg bot"; msgs.appendChild(d);
    jobCard(d, id, { onCancel, onChip: last ? chip(d) : null }).then(() => { if (!restoreScroll()) msgs.scrollTop = msgs.scrollHeight; }); return d; };
  // a half-typed message and the scroll position survive closing the panel, leaving the page or a reload
  const draftKey = "draft:" + opts.key, scrollKey = "cp-scroll:" + opts.key;
  let scrollWanted = sessionStorage.getItem(scrollKey);
  const restoreScroll = () => { if (scrollWanted === null) return false; msgs.scrollTop = +scrollWanted; return true; };
  msgs.addEventListener("scroll", () => { scrollWanted = null; sessionStorage.setItem(scrollKey, String(msgs.scrollTop)); }, { passive: true });
  if (chatId) {
    const js = (await api(`/api/jobs?context=${encodeURIComponent("chat:" + chatId)}`)).reverse().filter((j) => j.status !== "cancelled");
    // fold: earlier questions go in a collapsed list (open one to see its answer); only the latest stays open
    const old = opts.fold ? js.slice(0, -1) : [];
    if (old.length) {
      const box = document.createElement("details"); box.className = "cp-earlier";
      box.innerHTML = `<summary>Earlier questions (${old.length})</summary>` + old.map((j) => `<details class="cp-old" data-id="${esc(j.id)}"><summary>${esc((j.user_message || j.title).slice(0, 140))}</summary><div class="msg bot"></div></details>`).join("");
      msgs.appendChild(box);
      $$("details.cp-old", box).forEach((d) => d.addEventListener("toggle", () => { const b = $(".msg", d); if (d.open && !b.dataset.done) { b.dataset.done = 1; jobCard(b, d.dataset.id); } }));
    }
    const shown = js.slice(old.length);
    shown.forEach((j, i) => { addMe(j.user_message || j.title); addBot(j.id, null, i === shown.length - 1); });
  }
  if (opts.fold) {   // start a fresh thread here; the old one stays in Obsidian (Chats/ and the topic's explanations)
    const nb = document.createElement("button"); nb.className = "ghost small cp-new"; nb.textContent = "Fresh start";
    nb.title = "Start a new thread here (the old one is kept in Obsidian)";
    nb.onclick = () => { const t = store.get("threads", {}); delete t[opts.key]; store.set("threads", t); chatPanel(el, opts); };
    $(".cp-starters", el).appendChild(nb);
  }
  if (!msgs.children.length) msgs.innerHTML = `<div class="empty small">${esc(opts.empty || "Ask a question to start.")}</div>`;
  const send = async (m) => {
    m = (m ?? ta.value).trim(); if (!m) return;
    ta.value = ""; store.set(draftKey, ""); scrollWanted = null; $(".empty", msgs)?.remove();
    const me = addMe(m);
    const about = opts.about ? await opts.about() : "";
    const r = await api("/api/chat", { message: m, chat_id: chatId, module: opts.module || "", mode: opts.mode || "project", about, note_task: opts.noteTask || "", note: opts.note || "", note_teachback: opts.noteTeachback || "", note_interview: opts.noteInterview || "", topic: opts.topic || "", deep: deepOn(null, el) });
    if (!chatId) { chatId = r.chat_id; const t = store.get("threads", {}); t[opts.key] = chatId; store.set("threads", t); }
    const bot = addBot(r.job, () => { me.remove(); bot.remove(); ta.value = m; store.set(draftKey, m); ta.focus(); toast("Stopped: edit it and send again"); });
    msgs.scrollTop = msgs.scrollHeight;
    if (opts.onReply) (async () => {   // tell the page once the reply has finished (it was saved to Obsidian by then)
      for (let k = 0; k < 120; k++) { await new Promise((ok) => setTimeout(ok, 3000));
        const jb = await api(`/api/job/${r.job}`).catch(() => null); if (jb && jb.status !== "running") return opts.onReply(jb); }
    })();
  };
  $(".cp-send", el).onclick = () => send();
  ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } };
  ta.oninput = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 180) + "px"; store.set(draftKey, ta.value); };
  if (store.get(draftKey, "")) { ta.value = store.get(draftKey, ""); ta.oninput(); }
  // Esc in the box stops a reply that's still being written (same as its Cancel: the text comes back to edit)
  ta.addEventListener("keydown", (e) => { if (e.key !== "Escape") return; const stop = [...msgs.querySelectorAll(".job-stop")].pop(); if (stop && !stop.disabled) { e.preventDefault(); e.stopPropagation(); stop.click(); } });
  $$("[data-s]", el).forEach((b) => (b.onclick = () => b.dataset.s.endsWith(":") ? (ta.value = b.dataset.s + " ", ta.focus()) : send(b.dataset.s)));
  return { send };
}

// ---------------------------------------------------------------- Master's roadmap (Progress/Roadmap.md is the source; ticks save back to it)
const rmHash = (s) => [...s].reduce((h, c) => (Math.imul(31, h) + c.charCodeAt(0)) | 0, 0).toString(36);
const rmPlain = (t) => t.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[*_`]/g, "");
const rmProjTitle = (t) => { const m = rmPlain(t).match(/^\s*\d+\s*·\s*([^(]+?)\s*(\(|$)/); return (m ? m[1] : rmPlain(t).split(/[:;(]/)[0]).trim().slice(0, 70); };
const rmIsBuild = (t) => t.h2 === "Project ladder" || t.h2 !== "Milestones" && /\b(build|project \d|from scratch|reproduce|fine-tune|kaggle|implement)\b/i.test(t.text);
const rmProjOf = (ps, t) => ps.find((p) => p.from_task && rmPlain(p.from_task) === rmPlain(t.text)) || ps.find((p) => p.title === rmProjTitle(t.text));
// the task's text as a link to its deep-dive page (inner links in the task stay clickable on that page instead)
const rmLink = (t) => `<a class="rm-link" href="#/rmtask?i=${t.i}">${window.marked.parseInline(rmPlain(t.text))}</a>`;

// The roadmap as a diagram: terms across, lanes for milestones (by date), the project ladder (one connected path) and
// each term's tasks (a dot each, filled when done). Everything clicks through to its deep dive or project.
function roadmapDiagram(r, ps, sel) {
  const terms = r.terms, n = terms.length;
  if (!n) return "";
  const t0 = new Date(terms[0].from), t1 = new Date(terms[n - 1].to + "T23:59:59");
  // position on the axis: each term gets an equal column, and a date sits proportionally inside its column
  const pos = (d) => {
    const k = terms.findIndex((t) => d >= new Date(t.from) && d <= new Date(t.to + "T23:59:59"));
    if (k < 0) return d < t0 ? 0 : 100;
    const a = new Date(terms[k].from), b = new Date(terms[k].to + "T23:59:59");
    return 100 * (k + (d - a) / (b - a)) / n;
  };
  const MON = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
  // "(Y1 spring)", "(summer 2027)", "(Y2)" → the term it belongs to
  const termOf = (text) => {
    const m = rmPlain(text).match(/\(([^)]*)\)/); if (!m) return -1;
    const w = m[1].toLowerCase(), su = w.match(/summer (\d{4})/), y = w.match(/y(\d)\s*(spring|autumn)?/);
    return terms.findIndex((t) => su ? t.heading.toLowerCase() === `summer ${su[1]}` : y ? t.heading.toLowerCase() === `year ${y[1]}, ${y[2] || "autumn"}` : false);
  };
  const now = pos(new Date());
  const ms = r.tasks.filter((t) => t.h2 === "Milestones").map((t) => {
    const m = rmPlain(t.text).match(/^(\w{3})\w*\s+(\d{4}):\s*(.*)$/);
    return m && MON[m[1].toLowerCase()] !== undefined ? { t, x: Math.min(98.5, Math.max(1.5, pos(new Date(+m[2], MON[m[1].toLowerCase()], 15)))), label: m[3] } : null;
  }).filter(Boolean);
  const ladder = r.tasks.filter((t) => t.h2 === "Project ladder").map((t) => {
    const k = termOf(t.text), num = (rmPlain(t.text).match(/^\s*(\d+)/) || [])[1];
    return k < 0 ? null : { t, k, num, name: rmProjTitle(t.text), p: rmProjOf(ps, t) };
  }).filter(Boolean);
  const perTerm = {}; ladder.forEach((l) => (perTerm[l.k] = (perTerm[l.k] || 0) + 1));
  const seen = {};
  const nodes = ladder.map((l) => { const j = (seen[l.k] = (seen[l.k] || 0) + 1);
    return { ...l, x: 100 * (l.k + j / (perTerm[l.k] + 1)) / n, up: perTerm[l.k] > 1 && j % 2 === 0 }; });
  const path = nodes.map((nd, i) => `${i ? "L" : "M"}${nd.x.toFixed(2)},50`).join(" ");
  const tasksOf = (t) => r.tasks.filter((x) => x.h2 === "Term-by-term plan" && x.h3.startsWith(t.heading));
  return `<div class="rmd" role="figure" aria-label="Roadmap diagram">
    <div class="rmd-head">${terms.map((t) => `<button class="rmd-term ${t.state}${t.heading === sel ? " here" : ""}" data-term="${esc(t.heading)}" title="${esc(t.heading)}: ${esc(t.from)} to ${esc(t.to)}">
      <b>${esc(t.label)}</b><span class="faint">${t.done}/${t.total}</span></button>`).join("")}</div>
    <div class="rmd-body">
      <div class="rmd-grid">${terms.map((t) => `<span class="${t.state}${t.heading === sel ? " here" : ""}"></span>`).join("")}</div>
      <div class="rmd-now" style="left:${now}%"><span>now</span></div>
      <div class="rmd-lane"><span class="rmd-lbl">Milestones</span>
        ${ms.map((m) => `<a class="rmd-ms ${m.t.done ? "done" : ""}" style="left:${m.x}%" href="#/rmtask?i=${m.t.i}" title="${esc(rmPlain(m.t.text))}"><i></i></a>`).join("")}</div>
      <div class="rmd-lane rmd-proj"><span class="rmd-lbl">Projects</span>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path d="${path}" vector-effect="non-scaling-stroke"/></svg>
        ${nodes.map((nd) => `<a class="rmd-node ${nd.t.done ? "done" : nd.p ? "started" : ""}${nd.up ? " up" : ""}" style="left:${nd.x}%" href="${nd.p ? `#/project?dir=${encodeURIComponent(nd.p.dir)}` : `#/rmtask?i=${nd.t.i}`}" title="${esc(rmPlain(nd.t.text))}">
          <i>${esc(nd.num || "•")}</i><span>${esc(nd.name)}</span></a>`).join("")}</div>
      <div class="rmd-lane rmd-tasks"><span class="rmd-lbl">Tasks</span>
        ${terms.map((t, k) => `<div class="rmd-cell" style="left:${100 * k / n}%;width:${100 / n}%">${tasksOf(t).map((x) => `<a class="rmd-dot ${x.done ? "done" : ""}${x.guide ? " guide" : ""}" href="#/rmtask?i=${x.i}" title="${esc(rmPlain(x.text))}"></a>`).join("")}</div>`).join("")}</div>
    </div></div>`;
}

async function pageRoadmap() {
  const hash = rmHash, plain = rmPlain, projTitle = rmProjTitle, isBuild = rmIsBuild;
  let r, ps, focus = store.get("rm-focus", null);
  const MON = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
  const days = (d) => Math.ceil((d - new Date()) / 864e5);
  const fmt = (s) => new Date(s).toLocaleDateString([], { month: "short", year: "numeric" });

  const draw = async () => {
    [r, ps] = await Promise.all([api("/api/roadmap"), api("/api/projects")]);
    if (!r.exists) { view.innerHTML = `<div class="head"><h1>Roadmap</h1></div><div class="card empty">No roadmap yet: add <code>${esc(r.path)}</code> to the vault.</div>`; return; }
    const done = r.tasks.filter((t) => t.done).length, total = r.tasks.length;
    const now = r.terms.find((t) => t.state === "now") || r.terms.find((t) => t.state === "ahead");
    const termTasks = (t) => r.tasks.filter((x) => x.h2 === "Term-by-term plan" && x.h3.startsWith(t.heading));
    // milestones and the project ladder, placed in the term they fall in
    const msAll = r.tasks.filter((t) => t.h2 === "Milestones").map((t) => {
      const m = plain(t.text).match(/^(\w{3})\w*\s+(\d{4}):\s*(.*)$/);
      return m && MON[m[1].toLowerCase()] !== undefined ? { t, date: new Date(+m[2], MON[m[1].toLowerCase()], 28), when: `${m[1]} ${m[2]}`, label: m[3] } : null;
    }).filter(Boolean);
    const termOfDate = (d) => r.terms.find((t) => d >= new Date(t.from) && d <= new Date(t.to + "T23:59:59"));
    const termOfText = (text) => { const m = plain(text).match(/\(([^)]*)\)/); if (!m) return null;
      const w = m[1].toLowerCase(), su = w.match(/summer (\d{4})/), y = w.match(/y(\d)\s*(spring|autumn)?/);
      return r.terms.find((t) => su ? t.heading.toLowerCase() === `summer ${su[1]}` : y ? t.heading.toLowerCase() === `year ${y[1]}, ${y[2] || "autumn"}` : false); };
    const ladder = r.tasks.filter((t) => t.h2 === "Project ladder").map((t) => ({ t, term: termOfText(t.text), num: (plain(t.text).match(/^\s*(\d+)/) || [])[1], name: projTitle(t.text), p: rmProjOf(ps, t),
      proves: (plain(t.text).match(/Proves ([^.]+)\./) || [])[1] || "" }));
    const nextMs = msAll.find((m) => !m.t.done && m.date >= new Date()) || msAll.find((m) => !m.t.done);
    const nextTask = now && termTasks(now).find((t) => !t.done);
    // weekly budget, from the note's own table
    const budget = (name) => { const m = r.content.match(new RegExp(`^\\|\\s*${name}[^|]*\\|([^|]*)\\|([^|]*)\\|([^|]*)\\|([^|]*)\\|`, "m"));
      return m ? { maths: m[1].trim(), code: m[2].trim(), read: m[3].trim(), total: m[4].trim() } : null; };
    const termBudget = budget("Term time"), summerBudget = budget("Summer, no internship");
    const pct = total ? Math.round(100 * done / total) : 0;
    const ring = (v, size = 64) => { const c = 2 * Math.PI * 26; return `<svg class="rm-ring" width="${size}" height="${size}" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="26"/>${v ? "" : "<!--"}<circle class="v" cx="32" cy="32" r="26" stroke-dasharray="${(c * v / 100).toFixed(1)} ${c.toFixed(1)}"/>${v ? "" : "-->"}<text x="32" y="37">${v}%</text></svg>`; };

    const taskRow = (t) => {
      const p = isBuild(t) ? rmProjOf(ps, t) : null, st = t.steps || [];
      return `<li class="rmp-task ${t.done ? "done" : ""}"><input type="checkbox" aria-label="Done" data-tick="${t.i}" ${t.done ? "checked" : ""}>
        <div class="rmp-body"><a class="rm-link" href="#/rmtask?i=${t.i}">${window.marked.parseInline(plain(t.text))}</a>
          <div class="rmp-meta">${st.length ? `<span class="rmp-steps" title="Deep-dive steps done">${st[0]}/${st[1]} steps</span>` : ""}
            ${p ? `<a href="#/project?dir=${encodeURIComponent(p.dir)}">${icon("code", 11)} ${esc(p.title)} · ${p.done}/${p.milestones}</a>` : ""}
            ${(t.books || []).map((b) => `<a ${bookAttrs(b.file, "Library/" + b.file, b.page)} title="Continue reading">${icon("book", 11)} ${esc(b.title.slice(0, 40))}${b.page ? ` · ${Math.round(100 * b.page / b.pages)}%` : " · not started"}</a>`).join("")}</div></div>
        <div class="rm-acts"><button class="ghost small" data-chat="${t.i}" title="Chat about this with the mentor">${icon("tutor", 13)}</button>
          ${isBuild(t) && !p ? `<button class="ghost small" data-build="${t.i}" title="Start this as a project">${icon("code", 13)} Build</button>` : ""}</div></li>`;
    };
    const station = (t, k) => {
      const ts = termTasks(t), ms = msAll.filter((m) => termOfDate(m.date) === t), projs = ladder.filter((l) => l.term === t);
      const summer = /summer/i.test(t.heading), b = summer ? summerBudget : termBudget;
      const left = days(new Date(t.to + "T23:59:59")), starts = days(new Date(t.from));
      const st = t.state === "now" ? `<span class="rmp-chip now">Now · ${left} days left</span>` : t.state === "past" ? `<span class="rmp-chip">Finished</span>` : `<span class="rmp-chip">${starts > 60 ? `in ${Math.round(starts / 30)} months` : `in ${starts} days`}</span>`;
      const open = store.get("rmp-open-" + t.heading, t.state === "now" || (now && r.terms.indexOf(now) + 1 === k));
      return `<li class="rmp-station ${t.state}${t.done === t.total && t.total ? " complete" : ""}">
        <div class="rmp-node">${t.done === t.total && t.total ? icon("check", 14) : k + 1}</div>
        <details class="rmp-card card" ${open ? "open" : ""} data-term-open="${esc(t.heading)}">
          <summary><div class="rmp-head"><div><div class="eyebrow">${fmt(t.from)} – ${fmt(t.to)}</div><h2>${esc(t.heading)}</h2></div>
            <div class="rmp-right">${st}<span class="rmp-prog"><span class="pb-bar"><span style="width:${t.total ? Math.round(100 * t.done / t.total) : 0}%"></span></span><span class="small faint">${t.done}/${t.total}</span></span></div></div>
            ${t.focus ? `<p class="rmp-focus">${esc(t.focus)}</p>` : ""}</summary>
          ${b ? `<div class="rmp-budget small">${icon("clock", 13)} ${summer ? "Summer" : "Term time"}: <b>${esc(b.total)}</b> on top of the degree (maths ${esc(b.maths)} · projects ${esc(b.code)} · reading ${esc(b.read)})${summer ? "" : ". Nothing extra in exam season."}</div>` : ""}
          <ol class="rmp-tasks">${ts.map(taskRow).join("")}</ol>
          ${projs.length ? `<div class="rmp-sub">Projects this term</div><div class="rmp-projs">${projs.map((l) => `<a class="rmp-proj ${l.t.done ? "done" : l.p ? "started" : ""}" href="${l.p ? `#/project?dir=${encodeURIComponent(l.p.dir)}` : `#/rmtask?i=${l.t.i}`}">
              <i>${esc(l.num || "•")}</i><span><b>${esc(l.name)}</b><span class="small faint">${l.p ? `${l.p.done}/${l.p.milestones} milestones` : esc(l.proves ? "Proves " + l.proves : "Not started")}</span></span></a>`).join("")}</div>` : ""}
          ${ms.length ? `<div class="rmp-sub">Milestones to hit</div><ul class="rmp-ms">${ms.map((m) => `<li class="${m.t.done ? "done" : ""}"><input type="checkbox" data-tick="${m.t.i}" ${m.t.done ? "checked" : ""} aria-label="Reached"><i></i><span><b>${esc(m.when)}</b> ${esc(m.label)}</span></li>`).join("")}</ul>` : ""}
        </details></li>`;
    };
    const tracks = [];
    r.tasks.forEach((t) => { if (["Term-by-term plan", "Milestones", "Project ladder"].includes(t.h2)) return;
      const k = t.h2 + (t.h3 ? " · " + t.h3 : ""); (tracks.find((g) => g.k === k) || (tracks.push({ k, ts: [] }), tracks.at(-1))).ts.push(t); });

    view.innerHTML = `<div id="rm">
      <div class="head page-head"><div><div class="eyebrow">Your master's plan</div><h1>${esc(r.title)}</h1></div>
        <div class="row">${ON_PC ? `<a class="btn ghost" href="${obsidianLink(r.path)}">Edit in Obsidian</a>` : ""}<a class="btn ghost" href="#/note?path=${encodeURIComponent(r.path)}">Full plan</a></div></div>
      <div class="rm-hero card">
        <div class="rm-hero-a">${ring(pct)}<div><div class="eyebrow">Overall</div><b>${done} of ${total}</b> done<div class="small faint">${esc(r.goal || "")}</div></div></div>
        ${now ? `<div class="rm-hero-b"><div class="eyebrow">You are here</div><b>${esc(now.heading)}</b><div class="small faint">${now.state === "now" ? `${days(new Date(now.to + "T23:59:59"))} days left · ${now.done}/${now.total} done` : `starts ${fmt(now.from)}`}</div></div>` : ""}
        ${nextTask ? `<a class="rm-hero-c" href="#/rmtask?i=${nextTask.i}"><div class="eyebrow">Next up</div><b>${esc(plain(nextTask.text).split(/[:;(]/)[0])}</b><div class="small">Continue ${icon("arrow", 12)}</div></a>` : ""}
        ${nextMs ? `<div class="rm-hero-d"><div class="eyebrow">Next milestone · ${days(nextMs.date) >= 0 ? `${days(nextMs.date)} days` : "overdue"}</div><b>${esc(nextMs.when)}</b><div class="small faint">${esc(nextMs.label)}</div></div>` : ""}
      </div>
      <p class="small muted rm-rule">${icon("flag", 13)} Degree marks come first: roadmap work fits around coursework, and stops in exam season.</p>
      ${roadmapDiagram(r, ps, now ? now.heading : "")}
      <div class="rm-grid">
        <div class="stack">
          <h2 class="rm-h">The path, term by term</h2>
          <ol class="rmp">${r.terms.map(station).join("")}<li class="rmp-station goal"><div class="rmp-node">${icon("flag", 14)}</div><div class="rmp-goal"><b>October 2029</b><div class="small faint">${esc(r.goal || "The master's place")}</div></div></li></ol>
          <h2 class="rm-h">Alongside the path</h2>
          ${tracks.map((g) => `<details class="card rm-sec" ${store.get("rm-open-" + g.k, false) ? "open" : ""} data-k="${esc(g.k)}"><summary><b>${esc(g.k)}</b>
              <span class="rmp-prog"><span class="pb-bar"><span style="width:${Math.round(100 * g.ts.filter((t) => t.done).length / g.ts.length)}%"></span></span><span class="small faint">${g.ts.filter((t) => t.done).length}/${g.ts.length}</span></span></summary>
            <ol class="rmp-tasks">${g.ts.map(taskRow).join("")}</ol></details>`).join("")}
        </div>
        <div class="stack rm-side">
          <div class="card"><div class="head"><h2>Your projects</h2><button class="ghost small" id="rm-newp">${icon("code", 13)} New</button></div>
            ${ps.length ? `<ul class="list small">${ps.map((p) => `<li><a href="#/project?dir=${encodeURIComponent(p.dir)}">${esc(p.title)}</a><span class="faint">${p.done}/${p.milestones}</span></li>`).join("")}</ul>` : '<p class="small muted" style="margin:0">None yet. Press Build on a project task to start one.</p>'}</div>
          <div class="card rm-chat"><div class="head"><h2>Mentor</h2>${focus ? `<button class="ghost small" id="rm-unfocus">General</button>` : ""}</div>
            <div class="small muted" style="margin:-6px 0 8px">${focus ? `About: ${window.marked.parseInline(plain(focus.text))}` : "Plan your week, ask about anything on the roadmap, or press a task's chat button."}</div>
            <div id="rm-chat"></div></div>
        </div>
      </div></div>`;
    const ctx = focus ? `Roadmap task (${r.path}, under "${focus.h2}${focus.h3 ? " / " + focus.h3 : ""}"): ${focus.text}` : `The student's master's roadmap is ${r.path}; current term: ${now ? now.heading : "?"}.`;
    chatPanel($("#rm-chat"), {
      noteTask: focus ? focus.text : "",
      key: focus ? "rm:" + hash(plain(focus.text)) : "rm:general", mode: "project", about: async () => ctx + " Degree marks come first: fit roadmap work around coursework and exams.",
      starters: focus ? ["How do I start this?", "Break it into steps with a 'done' test each", "What should I read or watch first?", "How does this help my master's application?"]
        : ["Plan my week around coursework and exams", "What should I do next on the roadmap?", "Am I on track for this term?"],
      empty: focus ? "Ask about this task: the mentor knows which one it is." : "Ask the mentor anything about your plan.",
    });
    $$("[data-term]").forEach((b) => (b.onclick = () => {   // the overview's term headers open that term on the path
      const d = $(`[data-term-open="${CSS.escape(b.dataset.term)}"]`); if (!d) return;
      d.open = true; store.set("rmp-open-" + b.dataset.term, true); d.scrollIntoView({ behavior: "smooth", block: "start" }); }));
    $$("[data-term-open]").forEach((d) => d.addEventListener("toggle", () => store.set("rmp-open-" + d.dataset.termOpen, d.open)));
    $$("details.rm-sec").forEach((d) => d.addEventListener("toggle", () => store.set("rm-open-" + d.dataset.k, d.open)));
    $$("[data-chat]").forEach((b) => (b.onclick = () => { focus = r.tasks[+b.dataset.chat]; store.set("rm-focus", focus); draw().then(() => { $("#rm-chat textarea")?.focus(); $(".rm-chat").scrollIntoView({ behavior: "smooth", block: "center" }); }); }));
    $("#rm-unfocus") && ($("#rm-unfocus").onclick = () => { focus = null; store.set("rm-focus", null); draw(); });
    $$("[data-build]").forEach((b) => (b.onclick = async () => {
      const t = r.tasks[+b.dataset.build];
      const p = await api("/api/project/new", { title: projTitle(t.text), from_task: t.text, language: "python" });
      location.hash = `#/project?dir=${encodeURIComponent(p.dir)}`;
    }));
    $("#rm-newp").onclick = async () => {
      const title = prompt("Project title?"); if (!title) return;
      const p = await api("/api/project/new", { title, language: "python" });
      location.hash = `#/project?dir=${encodeURIComponent(p.dir)}`;
    };
    $("#rm").addEventListener("change", async (e) => {
      const b = e.target.closest("input[data-tick]"); if (!b) return;
      const t = r.tasks[+b.dataset.tick]; b.disabled = true;
      try { await api("/api/roadmap/toggle", { index: t.i, text: t.text, done: b.checked }); loadGame(); }
      catch (err) { toast(err.message.startsWith("409") ? "The roadmap was edited in Obsidian: reloaded the latest version" : err.message.replace(/^\d+ /, "").slice(0, 160), 5000); }
      const y = window.scrollY; await draw(); window.scrollTo(0, y);
    });
  };
  await draw();
}

// ---------------------------------------------------------------- One roadmap task in depth (its Obsidian note: guide, steps, resources)
async function pageRmTask() {
  const i = +qs().get("i");
  const [d, ps, lib] = await Promise.all([api(`/api/roadmap/task?i=${i}`), api("/api/projects"), api("/api/library")]);
  const books = lib.filter((b) => b.tasks.includes(d.task.text));
  const t = d.task, p = rmIsBuild(t) ? rmProjOf(ps, t) : null;
  // the steps get their own tickable card, so the note body is shown without them (and without its title lines)
  const body = d.content.replace(/^# .*\n+(From the \[\[Roadmap\]\].*\n+)?/, "").replace(/^## Steps\n[\s\S]*?(?=^## |(?![\s\S]))/m, "").replace(/^## Mentor chats\n[\s\S]*$/m, "");
  const done = d.steps.filter((s) => s.done).length;
  view.innerHTML = `<div id="rmt">
    <div class="seqbar small"><a href="#/roadmap">Roadmap</a><span class="faint">· ${esc(t.h2)}${t.h3 ? " · " + esc(t.h3) : ""} · ${d.pos[0]} of ${d.pos[1]}</span>
      <span class="seqbar-btns">${d.prev !== null ? `<a class="btn ghost" href="#/rmtask?i=${d.prev}" title="Previous (←)">←</a>` : ""}${d.next !== null ? `<a class="btn ghost" href="#/rmtask?i=${d.next}" title="Next (→)">→</a>` : ""}</span></div>
    <div class="head page-head"><label class="rmt-title"><input type="checkbox" id="rmt-done" ${t.done ? "checked" : ""} aria-label="Done"><h1>${window.marked.parseInline(t.text)}</h1></label>
      <div class="row">${rmIsBuild(t) ? (p ? `<a class="btn primary" href="#/project?dir=${encodeURIComponent(p.dir)}">${icon("code", 14)} Open project</a>` : `<button class="primary" id="rmt-build">${icon("code", 14)} Build it</button>`) : ""}
        ${d.exists && ON_PC ? `<a class="btn ghost" href="${obsidianLink(d.note)}">Edit in Obsidian</a>` : ""}</div></div>
    <div class="rm-grid">
      <div class="stack">
        ${d.steps.length ? `<div class="card"><div class="head"><h2>Steps</h2><span class="small faint">${done} of ${d.steps.length}</span></div>
          <ul class="rm-list">${d.steps.map((s) => `<li class="rm-row ${s.done ? "done" : ""}"><input type="checkbox" data-step="${s.i}" ${s.done ? "checked" : ""} aria-label="Done"><div class="rm-text">${window.marked.parseInline(s.text)}</div></li>`).join("")}</ul></div>` : ""}
        <div class="card"><div id="rmt-guide"></div></div>
        ${d.has_guide ? `<details class="card"><summary><b>Change the deep dive</b></summary><p class="small muted">Say what to change (e.g. "more maths", "shorter steps", "only free resources"). It's rewritten in the same note; your Notes and Takeaways stay.</p>
          <div class="composer"><textarea id="rmt-ask" rows="2" placeholder="What should be different?"></textarea><button id="rmt-redo">Rewrite</button></div></details>` : ""}
      </div>
      <div class="stack rm-side"><div class="card rm-chat"><div class="head"><h2>Mentor</h2></div>
        <div class="small muted" style="margin:-6px 0 8px">Knows this task, its deep dive and your books for it. Every chat is saved in this task's Obsidian note.</div><div id="rmt-chat"></div></div>
        <div class="card"><div class="head"><h2>Books & reading</h2><a class="small" href="#/library">Library</a></div>
          ${books.length ? `<ul class="list small">${books.map((b) => `<li><a ${bookAttrs(b.file, b.path, b.page)}>${fileIcon(b.file)} ${esc(b.title)}</a><button class="ghost small" data-unbook="${esc(b.file)}" title="Detach from this task">${icon("x", 12)}</button></li>`).join("")}</ul>`
            : `<p class="small muted" style="margin:0 0 8px">Add the book or PDF you're using for this. The mentor can then read and cite it, and the Library search finds it.</p>`}
          <div class="row"><label class="btn ghost small">${icon("file", 13)} Upload<input type="file" id="rmt-up" accept=".pdf,.txt,.md,.html,.htm,.epub" hidden></label>
            ${lib.some((b) => !books.includes(b)) ? `<select id="rmt-pick" class="small"><option value="">Attach from library…</option>${lib.filter((b) => !books.includes(b)).map((b) => `<option value="${esc(b.file)}">${esc(b.title)}</option>`).join("")}</select>` : ""}</div></div></div>
    </div></div>`;
  const g = $("#rmt-guide");
  const runGuide = (jid) => jobCard(g, jid, { onDone: () => route() });
  if (d.job) runGuide(d.job);
  else if (d.has_guide) renderMd(body, g);
  else {
    g.innerHTML = `<div class="empty"><p><b>No deep dive yet.</b> Claude writes one into this task's Obsidian note: what it is and why it matters for your application, steps with a "done when" test each, checked resources, and questions to test yourself. It builds on what's already in your vault and is written once, then kept.</p>
      <button class="primary" id="rmt-go">${icon("bulb", 14)} Write the deep dive</button></div>${body.trim() ? `<div id="rmt-body"></div>` : ""}`;
    if (body.trim()) renderMd(body, $("#rmt-body"));
    $("#rmt-go").onclick = async () => runGuide((await api("/api/roadmap/deepen", { i: t.i, text: t.text })).job);
  }
  $("#rmt-redo") && ($("#rmt-redo").onclick = async () => {
    const ask = $("#rmt-ask").value.trim(); if (!ask) return $("#rmt-ask").focus();
    runGuide((await api("/api/roadmap/deepen", { i: t.i, text: t.text, ask })).job); g.scrollIntoView({ behavior: "smooth" });
  });
  $("#rmt-up").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    toast(`Uploading ${f.name}…`);
    try { await uploadBook(f, t.text); toast("Added: it's being indexed so the mentor can search it"); route(); }
    catch (err) { toast(err.message, 5000); }
  };
  $("#rmt-pick") && ($("#rmt-pick").onchange = async (e) => { if (e.target.value) { await api("/api/library/attach", { file: e.target.value, task: t.text }); route(); } });
  $$("[data-unbook]").forEach((b) => (b.onclick = async () => { await api("/api/library/attach", { file: b.dataset.unbook, task: t.text, on: false }); route(); }));
  $("#rmt-done").onchange = async (e) => {
    try { await api("/api/roadmap/toggle", { index: t.i, text: t.text, done: e.target.checked }); }
    catch (err) { toast("The roadmap was edited in Obsidian: reloaded", 4000); route(); }
  };
  $$("[data-step]").forEach((b) => (b.onchange = async () => {
    const s = d.steps.find((x) => x.i === +b.dataset.step);
    try { await api("/api/roadmap/step", { path: d.note, index: s.i, text: s.text, done: b.checked }); b.closest("li").classList.toggle("done", b.checked); }
    catch { toast("The note was edited in Obsidian: reloaded", 4000); route(); }
  }));
  $("#rmt-build") && ($("#rmt-build").onclick = async () => {
    const np = await api("/api/project/new", { title: rmProjTitle(t.text), from_task: t.text, language: "python" });
    location.hash = `#/project?dir=${encodeURIComponent(np.dir)}`;
  });
  chatPanel($("#rmt-chat"), {
    noteTask: t.text,
    key: "rm:" + rmHash(rmPlain(t.text)), mode: "project",
    about: async () => `Roadmap task (${"Progress/Roadmap.md"}, under "${t.h2}${t.h3 ? " / " + t.h3 : ""}"): ${t.text}. Its deep-dive note is ${d.note} (read it; if the student asks to change the guide or steps, edit that note).${books.length ? ` Their books for it (read the relevant pages with Read, or search them with \`python tools/library.py --search "<terms>"\`): ${books.map((b) => b.path).join(", ")}.` : ""} Degree marks come first: fit roadmap work around coursework and exams.`,
    starters: d.has_guide ? ["Explain the first step in more depth", "I'm stuck on a step", "Quiz me on the Check yourself questions", "Fit this into my week"]
      : ["How do I start this?", "What should I read or watch first?", "How does this help my master's application?"],
    empty: "Ask about this task: the mentor has read its deep dive.",
  });
  document.onkeydown = (e) => { if (location.hash.startsWith("#/rmtask") && !e.target.closest("input,textarea,[contenteditable]")) {
    if (e.key === "ArrowLeft" && d.prev !== null) location.hash = `#/rmtask?i=${d.prev}`;
    if (e.key === "ArrowRight" && d.next !== null) location.hash = `#/rmtask?i=${d.next}`; } };
}

// ---------------------------------------------------------------- World: XP, level, streak and the growing world (tools/game.py)
async function loadGame() {
  let g; try { g = await api("/api/game"); } catch { return null; }
  const last = store.get("game-last", null);
  if (last && g.level > last.level) toast(`Level ${g.level}!${g.stage > last.stage ? ` Your world grew into a ${g.stage_name.toLowerCase()}.` : ""}`, 6000);
  store.set("game-last", { level: g.level, stage: g.stage });
  return g;
}
function homeWorld(g) {
  const nx = g.next_stage;
  return `<div class="card home-world" title="XP comes only from real work the hub already records: marked answers, flashcards, solved problems, roadmap steps, GitHub pushes.">
    <div class="hw-art">${worldSVG(g)}</div>
    <div class="hw-meta"><span class="hw-lv">Level ${g.level} <span class="faint" style="font-weight:400">· ${esc(g.stage_name)}</span></span>
      <div class="hw-bar"><span class="u-bar"><span style="width:${Math.round(100 * g.level_xp / g.level_need)}%"></span></span>
        <div class="small faint" style="margin-top:4px">${g.level_xp} / ${g.level_need} XP${nx ? ` · ${esc(nx.name.toLowerCase())} at level ${nx.level}` : ""}${g.today_xp ? ` · +${g.today_xp} today` : ""}</div></div>
      <span class="hw-streak ${g.today_done ? "" : "off"}" title="Best: ${g.best_streak} days">${icon("flame", 15)} ${g.streak}-day streak</span></div></div>`;
}

// old links to the separate LeetCode page land on the Code page's matching tab
function pageCodingPractice() { location.replace(`#/code?tab=${qs().get("tab") || "leetcode"}`); }

// ---------------------------------------------------------------- Library: the student's own books (Library/, page-indexed)
async function uploadBook(file, task = "") {
  const fd = new FormData(); fd.append("file", file); if (task) fd.append("task", task);
  const res = await fetch("/api/library/upload", { method: "POST", body: fd });
  if (!res.ok) throw new Error((await res.text()).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 160));
  return res.json();
}
async function pageLibrary() {
  const [lib, rm] = await Promise.all([api("/api/library"), api("/api/roadmap").catch(() => ({ tasks: [] }))]);
  const taskLink = (txt) => { const t = (rm.tasks || []).find((x) => x.text === txt); return t ? `<a href="#/rmtask?i=${t.i}">${esc(rmPlain(txt).slice(0, 60))}</a>` : esc(rmPlain(txt).slice(0, 60)); };
  view.innerHTML = `<div class="head page-head"><div><div class="eyebrow">Your books and reading</div><h1>Library</h1></div></div>
    <p class="small muted" style="margin-top:-12px">PDFs and saved pages of the books you're reading for the roadmap. When you add one, Claude reads its contents, puts it on your roadmap in a sensible place (after what it builds on, in the right term), attaches it to the tasks it serves and flags the chapters worth reading. Every page is indexed for search and the mentor. Books live in your vault (<code>Library/</code>, so Obsidian opens them too), and each has its own Obsidian note with your notes, flagged chapters, reading log and AI chats.</p>
    <div id="lib-job"></div>
    <label class="dropzone card" id="lib-drop">${icon("book", 22)}<div><b>Drop a PDF here</b> or click to choose<div class="small faint">.pdf, .txt, .md, .html, .epub · up to 200 MB</div></div><input type="file" id="lib-up" accept=".pdf,.txt,.md,.html,.htm,.epub" multiple hidden></label>
    <div class="composer" style="margin:14px 0"><input id="lib-q" placeholder="Search inside your books, e.g. chain rule backpropagation" style="flex:1"><button id="lib-go">Search</button></div>
    <div id="lib-hits"></div>
    ${lib.some((b) => !b.tasks.length) ? `<div class="notice small"><div class="row">${icon("map", 15)} <span><b>${lib.filter((b) => !b.tasks.length).length} books aren't on your roadmap yet.</b> Claude can fit them all in one go: real titles, a sensible reading order, the tasks each one serves and the chapters to read.</span><button class="primary small" id="lib-place">Place them on the roadmap</button></div></div>` : ""}
    <div class="card"><div class="head"><h2>Books</h2><span class="pill">${lib.length}</span></div>
      ${lib.length ? `<ul class="list">${lib.map((b) => `<li style="display:block"><div class="row" style="justify-content:space-between"><a ${bookAttrs(b.file, b.path, b.page)}>${fileIcon(b.file)} <b>${esc(b.title)}</b></a>
          <a class="small" href="#/note?path=${encodeURIComponent(b.note)}">Note</a></div>
        ${b.page ? `<div class="row small" style="gap:8px;margin:4px 0"><span class="pb-bar" style="flex:1"><span style="width:${Math.round(100 * b.page / b.pages)}%"></span></span><a ${bookAttrs(b.file, b.path, b.page)}>p. ${b.page} of ${b.pages} · ${Math.round(100 * b.page / b.pages)}% · continue</a></div>` : ""}
        <div class="small faint">${b.tasks.length ? "for " + b.tasks.map(taskLink).join(" · ") : "not on the roadmap yet"} · added ${esc(b.added || "")}${b.read ? " · last read " + esc(b.read) : ""}</div></li>`).join("")}</ul>`
        : '<p class="small muted" style="margin:0">Nothing yet. Drop in the first book you\'re using.</p>'}</div>`;
  const up = async (files) => {
    for (const f of files) { toast(`Uploading ${f.name}…`); try { await uploadBook(f); } catch (e) { return toast(e.message, 5000); } }
    toast("Added: Claude is placing it on your roadmap now"); route();
  };
  restoreJob("library", $("#lib-job"));
  if ($("#lib-place")) $("#lib-place").onclick = async () => {
    $("#lib-place").disabled = true;
    const r = await api("/api/library/place-all", {});
    if (r.job) jobCard($("#lib-job"), r.job); else toast("Every book is already on the roadmap");
  };   // the "place it on the roadmap" job, while it runs and after
  $("#lib-up").onchange = (e) => up([...e.target.files]);
  const dz = $("#lib-drop");
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("over"); };
  dz.ondragleave = () => dz.classList.remove("over");
  dz.ondrop = (e) => { e.preventDefault(); dz.classList.remove("over"); up([...e.dataTransfer.files]); };
  const search = async () => {
    const q = $("#lib-q").value.trim(); if (!q) return;
    const hits = await api(`/api/library/search?q=${encodeURIComponent(q)}`);
    $("#lib-hits").innerHTML = `<div class="card" style="margin-bottom:14px"><div class="head"><h2>Results</h2><span class="pill">${hits.length}</span></div>
      ${hits.length ? `<ul class="list">${hits.map((h) => `<li style="display:block"><a ${bookAttrs(h.path.split("/").pop(), h.path, h.page)}><b>${esc(h.path.split("/").pop())}</b> p.${h.page}</a><div class="small muted">${esc(h.text)}</div></li>`).join("")}</ul>` : '<p class="small muted" style="margin:0">No matches (new books take a minute or two to index).</p>'}</div>`;
  };
  $("#lib-go").onclick = search;
  $("#lib-q").onkeydown = (e) => { if (e.key === "Enter") search(); };
}

// ---------------------------------------------------------------- Project workspace: milestones, files + editor + run, mentor chat
async function pageProject() {
  const dir = qs().get("dir");
  let pj = await api(`/api/project?dir=${encodeURIComponent(dir)}`);
  let cur = qs().get("file") || store.get("pj-file-" + dir, pj.files.find((f) => /^(main|solution|Solution)\./.test(f.path))?.path || pj.files.find((f) => f.text && f.path !== "README.md")?.path || "README.md");
  let lastRun = "";
  const practice = pj.kind === "practice", inFolder = pj.kind === "folder";
  view.innerHTML = `<div class="head"><div><div class="eyebrow">${practice ? `<a href="#/code?tab=tracker">Code</a> · problem` : inFolder ? `<a href="#/code?tab=folders">My folders</a> · ${esc(pj.folder.title || pj.folder.slug)}` : `<a href="#/roadmap">Roadmap</a> · project`}</div><h1>${esc(pj.title)}</h1></div>
      <div class="row">${practice ? `<span id="pj-status"></span><button class="ghost" id="pj-copy">Copy code</button><button class="primary" id="pj-submit">Copy & submit ${icon("external", 13)}</button>` : ""}
        ${pj.meta.url && !practice ? `<a class="btn primary" href="${esc(pj.meta.url)}" target="_blank" rel="noopener">Open the problem ${icon("external", 13)}</a>` : ""}
        ${ON_PC ? `<a class="btn ghost" href="vscode://file/${encodeURI(pj.abs)}/" title="Opens this folder in VS Code; the hub picks up your edits">${icon("code", 14)} Open in VS Code</a>` : ""}
        <a class="btn ghost" href="#/note?path=${encodeURIComponent(dir + "/notes.md")}" title="Mentor chats are saved here">Notes</a></div></div>
    ${pj.meta.from_task ? `<p class="small muted" style="margin-top:-12px">From the roadmap: ${window.marked.parseInline(String(pj.meta.from_task))}</p>` : ""}
    ${pj.meta.from_book ? `<p class="small muted" style="margin-top:-12px">From the book: <a ${bookAttrs(String(pj.meta.from_book), "Library/" + pj.meta.from_book, pj.meta.book_page)}>${esc(String(pj.meta.from_book))}, page ${esc(String(pj.meta.book_page || ""))}</a></p>` : ""}
    ${practice ? `<p class="small muted" style="margin-top:-12px"><a href="${esc(pj.meta.url || "#")}" target="_blank" rel="noopener">Read the problem on the site ${icon("external", 11)}</a> · write and test it here · <b>Copy & submit</b> · then mark it accepted for XP${pj.meta.pattern ? ` · pattern: ${esc(pj.meta.pattern)}` : ""}</p>` : ""}
    <div class="pj">
      <div class="stack pj-left">
        ${practice ? "" : `<div class="card"><h2>Milestones</h2><ul class="rm-list" id="pj-ms"></ul><p class="small faint" style="margin:6px 0 0">Plan them with the mentor: each needs a "done when" test.</p></div>`}
        <div class="card"><div class="head"><h2>Files</h2><button class="ghost small" id="pj-new">+ File</button></div><ul class="pj-files" id="pj-files"></ul>
          <div id="pj-outs"></div></div>
        ${practice || inFolder ? `<div class="card" id="pj-obs"><h2>In Obsidian</h2><div class="small faint">Loading…</div></div>` : ""}
        <div class="card" id="pj-git"><h2>${icon("branch", 15)} GitHub</h2><div class="small faint">Checking…</div></div>
      </div>
      <div class="pj-mid">
        <div class="pj-tab small"><b id="pj-cur"></b><span class="faint" id="pj-save"></span></div>
        <div id="editor" class="pj-editor"></div>
        <div class="toolbar"><button class="primary" id="pj-run">${icon("play", 13)} Run <kbd>Ctrl ↵</kbd></button>
          <input id="pj-cmd" value="${esc(pj.meta.run_cmd || "python3 main.py")}" aria-label="Run command" class="pj-cmd">
          <span style="flex:1"></span><button id="pj-review">Review my code</button><button id="pj-err" disabled>Explain this error</button></div>
        <div class="results hidden" id="pj-out"></div>
      </div>
      <div class="card pj-chat"><h2>${practice ? "Coach" : "Mentor"}</h2><p class="small muted" style="margin:-6px 0 8px">${practice ? "Sees your code and last run. Hints first: it won't hand you the answer, so the solve is yours." : "Sees this project's README, notes, code and your last run. You write the core; it helps with everything around it."} ${practice ? "It reads this problem's Obsidian note and your coding profile first; every exchange, run and lesson is saved there." : "Chats are saved to notes.md."}</p><div id="pj-chatbox"></div></div>
    </div>`;
  const drawSide = () => {
    if ($("#pj-ms")) $("#pj-ms").innerHTML = pj.milestones.map((m, k) => `<li class="rm-row ${m.done ? "done" : ""}"><input type="checkbox" data-m="${k}" ${m.done ? "checked" : ""}><div class="rm-text">${window.marked.parseInline(m.text)}</div></li>`).join("") || '<li class="empty small">None yet: ask the mentor to plan them.</li>';
    $("#pj-files").innerHTML = pj.files.filter((f) => f.text).map((f) => `<li><a href="javascript:void 0" data-f="${esc(f.path)}" class="${f.path === cur ? "on" : ""}">${esc(f.path)}</a></li>`).join("");
    $("#pj-outs").innerHTML = pj.outputs.length ? `<div class="small faint" style="margin-top:10px">Outputs</div>${pj.outputs.map((o) => /\.(png|jpe?g|svg|gif)$/i.test(o) ? `<a href="/api/project/raw?dir=${encodeURIComponent(dir)}&path=${encodeURIComponent(o)}" target="_blank"><img class="pj-out-img" src="/api/project/raw?dir=${encodeURIComponent(dir)}&path=${encodeURIComponent(o)}&t=${Date.now()}" alt="${esc(o)}"></a>` : `<div class="small">${esc(o)}</div>`).join("")}` : "";
    $$("[data-f]").forEach((a) => (a.onclick = () => open(a.dataset.f)));
    $$("[data-m]").forEach((b) => (b.onchange = async () => {
      const m = pj.milestones[+b.dataset.m];
      try { await api("/api/project/milestone", { dir, index: m.i, text: m.text, done: b.checked }); } catch (e) { toast("README changed: reloaded"); }
      pj = await api(`/api/project?dir=${encodeURIComponent(dir)}`); drawSide();
    }));
  };
  const monaco = await loadMonaco();
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const ed = monaco.editor.create($("#editor"), { value: "", language: "python", theme: dark ? "vs-dark" : "vs", automaticLayout: true, fontSize: 14,
    fontFamily: "JetBrains Mono, Consolas, monospace", minimap: { enabled: false }, scrollBeyondLastLine: false, tabSize: 4 });
  let timer, loading = false;
  let gitTimer;   // refresh the GitHub panel's changed-files list a little after saving
  const save = async () => { await api("/api/project/file", { dir, path: cur, content: ed.getValue() }); $("#pj-save").textContent = "saved"; clearTimeout(gitTimer); gitTimer = setTimeout(() => drawGit(), 1500); };
  async function open(path) {
    if (timer) { clearTimeout(timer); await save(); }
    cur = path; store.set("pj-file-" + dir, cur);
    const f = await api(`/api/project/file?dir=${encodeURIComponent(dir)}&path=${encodeURIComponent(path)}`);
    loading = true; ed.setValue(f.content); loading = false;
    monaco.editor.setModelLanguage(ed.getModel(), LANG[path.split(".").pop()] || (path.endsWith(".md") ? "markdown" : "plaintext"));
    $("#pj-cur").textContent = path; $("#pj-save").textContent = ""; drawSide();
  }
  ed.onDidChangeModelContent(() => { if (loading) return; $("#pj-save").textContent = "unsaved"; clearTimeout(timer); timer = setTimeout(() => { timer = null; save(); }, 1000); });
  const run = async () => {
    if (timer) { clearTimeout(timer); timer = null; await save(); }
    const out = $("#pj-out"); out.classList.remove("hidden"); $("#pj-run").disabled = true;
    out.innerHTML = `<div class="row small muted"><span class="spinner"></span> Running in the sandbox (offline, up to 5 minutes)…</div>`;
    try {
      const r = await api("/api/project/run", { dir, cmd: $("#pj-cmd").value });
      lastRun = `$ ${r.cmd}\n${r.output}`;
      out.innerHTML = `<div class="res-head ${r.ok ? "ok" : "bad"}">${icon(r.ok ? "check" : "x", 15)} ${r.ok ? "Finished" : `Exit code ${r.code}`} · ${r.secs}s</div><pre class="pj-pre">${esc(r.output || "(no output)")}</pre>`;
      $("#pj-err").disabled = r.ok;
      pj = await api(`/api/project?dir=${encodeURIComponent(dir)}`); drawSide(); drawObs();
    } catch (e) { out.innerHTML = `<p class="small">Couldn't run: ${esc(e.message)}</p>`; }
    $("#pj-run").disabled = false;
  };
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => run());
  ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => save());
  $("#pj-run").onclick = run;
  $("#pj-cmd").onchange = () => {};
  $("#pj-new").onclick = async () => { const p = prompt("New file name (e.g. model.py or tests/test_model.py)?"); if (!p) return;
    await api("/api/project/file", { dir, path: p.trim(), content: "" }); pj = await api(`/api/project?dir=${encodeURIComponent(dir)}`); open(p.trim()); };
  const chat = await chatPanel($("#pj-chatbox"), {
    key: "pj:" + dir, mode: "project", note: dir + "/notes.md",
    about: async () => (practice ? `Coding practice problem (${pj.meta.url || pj.title}), NOT coursework: the student is training for problem solving. Folder: ${dir}. Coach it: ask for their idea first, then give hints in increasing order (pattern, invariant, data structure, complexity target, edge cases). Never write the solution unless they've made a real attempt and explicitly ask. You can't see the problem statement unless they paste it; work from the title and their code. ${(pj.meta.topics || []).length ? `It practises these notes from their course (read them first and teach the lecture's approach, linking them as [[Note]]): ${pj.meta.topics.join(", ")}. ` : ""}`
      : `Project folder: ${dir} (read README.md, notes.md and the code files before answering). `) + `The student is looking at ${cur}.${lastRun ? ` Their last run:\n${lastRun.slice(-2500)}` : ""}`,
    starters: practice ? ["What pattern fits this problem?", "Give me a first hint, not the answer", "Check my approach and its complexity", "What edge cases should I test?"] : pj.milestones.length ? ["What's the next step on my current milestone?", "I'm stuck: give me a hint, not the answer", "Explain the maths behind this milestone"]
      : ["Help me plan the milestones for this project", "What will this project prove, and how do I show it?", "What should I set up first?"],
    empty: practice ? "Your coach for this problem. It reads its Obsidian note, your coding profile and your code first; you do the solving."
      : "Your mentor for this project. It reads your code and run output; you do the core work.",
    onReply: () => drawObs(),
  });
  const drawGit = () => drawRepoPanel($("#pj-git"), `/api/project/git?dir=${encodeURIComponent(dir)}`, "/api/project/git", { dir }, {
    beforeCommit: async () => { if (timer) { clearTimeout(timer); timer = null; await save(); } },
    onReview: async () => {
      const { diff } = await api(`/api/project/diff?dir=${encodeURIComponent(dir)}`);
      chat.send(`Review my uncommitted changes before I commit, like a pull request review: correctness, naming, tests, anything to fix first, and suggest a good commit message. Don't rewrite the code for me.\n\n\`\`\`diff\n${diff}\n\`\`\``);
    } });
  drawGit();
  const drawObs = async () => {
    const box = $("#pj-obs"); if (!box) return;
    const o = await api(`/api/coding/note?dir=${encodeURIComponent(dir)}`).catch(() => null); if (!o) return;
    box.innerHTML = `<div class="head"><h2>In Obsidian</h2><a class="small" href="#/note?path=${encodeURIComponent(o.note)}">Open note</a></div>
      <div class="small faint">${o.runs} run${o.runs === 1 ? "" : "s"} · ${o.hints} hint${o.hints === 1 ? "" : "s"} · ${o.reviews} review${o.reviews === 1 ? "" : "s"}</div>
      ${o.lessons.length ? `<ul class="list small" style="margin-top:6px">${o.lessons.slice(-5).map((l) => `<li><span>${esc(l)}</span></li>`).join("")}</ul>` : '<p class="small muted" style="margin:6px 0 0">Lessons the coach spots on this problem land here and in your coding profile.</p>'}
      ${o.focus.length ? `<div class="small" style="margin-top:8px"><b>Coach focus</b> (<a href="#/note?path=${encodeURIComponent(o.profile)}">your profile</a>): ${o.focus.slice(0, 2).map(esc).join("; ")}</div>` : ""}`;
  };
  drawObs();
  if (practice) {
    const w = () => ({ dir, title: pj.title, url: pj.meta.url, site_name: pj.meta.site, submit: "", answer: ["euler", "aoc"].includes(pj.meta.site) });
    const drawStatus = async () => {
      const t = (await api("/api/coding?sync=0")).tracker.find((x) => x.dir === dir) || {};
      Object.assign(pjw, t);
      $("#pj-status").innerHTML = t.status === "accepted" ? `<span class="tag strong">${icon("check", 12)} accepted</span>` : `<button class="ghost" id="pj-acc">${icon("check", 13)} Accepted</button>`;
      $("#pj-acc") && ($("#pj-acc").onclick = async () => { await acceptWorkspace(dir); drawStatus(); });
    };
    const pjw = w();
    $("#pj-copy").onclick = async () => { if (timer) { clearTimeout(timer); timer = null; await save(); } const c = await api(`/api/coding/code?dir=${encodeURIComponent(dir)}`); if (await copyText(c.content)) toast(`Copied ${c.file}`); };
    $("#pj-submit").onclick = async () => { if (timer) { clearTimeout(timer); timer = null; await save(); } copyAndSubmit(pjw); };
    drawStatus();
  }
  // edits made in VS Code (or Obsidian) show up here when you come back to the tab
  window.onfocus = async () => {
    if (!location.hash.startsWith("#/project") || timer) return;
    const f = await api(`/api/project/file?dir=${encodeURIComponent(dir)}&path=${encodeURIComponent(cur)}`).catch(() => null);
    if (f && f.content !== ed.getValue()) { const pos = ed.getPosition(); loading = true; ed.setValue(f.content); loading = false; if (pos) ed.setPosition(pos); toast("Updated with your edits from outside the hub"); }
    pj = await api(`/api/project?dir=${encodeURIComponent(dir)}`); drawSide(); drawGit();
  };
  $("#pj-review").onclick = () => chat.send(`Review my code in ${cur} like a pull request: what works, what to change and why, and tests I should add. Don't rewrite it for me.`);
  $("#pj-err").onclick = () => chat.send("Explain the error from my last run: what it means, the likely cause in my code, and a hint to fix it (not the full fix).");
  await open(cur);
}

// ---------------------------------------------------------------- Claude usage (Pro plan limits, read from each job's rate_limit_event)
const KIND_NAMES = { chat: "Tutor message", hint: "Hint", check: "Review my code", mark: "Mark a paper", problem: "New coding problem", teach: "Teach me",
  paper_quick: "Quick paper", paper_targeted: "Targeted paper", paper_topic: "Topic paper", paper_full: "Full paper", weekly: "Weekly review",
  explainers: "Find explainers", inbox: "Process inbox", sync: "Notes for new slides" };
const usageLevel = (u) => (u >= 0.95 ? "weak" : u >= 0.8 ? "shaky" : "ok");
function whenText(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? time : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
}
function inText(ts) {
  const m = Math.max(0, Math.round((ts * 1000 - Date.now()) / 60000));
  return m < 60 ? `${m} min` : m < 48 * 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${Math.round(m / 1440)} days`;
}
const agoText = (ts) => { const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : Math.round(m / 1440) === 1 ? "yesterday" : `${Math.round(m / 1440)} days ago`; };
async function loadUsage() {
  let u; try { u = await api("/api/usage"); } catch { return; }
  const el = $("#usage-mini");
  if (!u.known) { el.innerHTML = `${icon("chart", 17)}Claude usage`; return u; }
  const bar = (k, label) => { const w = u[k]; if (!w) return "";
    return `<span class="um-row"><span>${label}</span><span class="um-bar"><span class="${usageLevel(w.used)}" style="width:${Math.round(w.used * 100)}%"></span></span><b>${Math.round(w.used * 100)}%</b></span>`; };
  const worst = Math.max(u.five_hour?.used ?? 0, u.seven_day?.used ?? 0);
  el.className = `usage-mini ${usageLevel(worst)}`;
  el.innerHTML = `<span class="um-title">Claude limit</span>${bar("five_hour", "5 h")}${bar("seven_day", "Week")}<span class="um-pill">${Math.round(worst * 100)}%</span>`;
  return u;
}
async function pageUsage() {
  view.innerHTML = `<div class="head"><h1>Claude usage</h1><div class="row"><span class="small faint" id="u-at"></span><button id="u-refresh">${icon("refresh", 14)} Refresh</button></div></div>
    <p class="small muted" style="margin-top:-12px">Your Claude Pro plan has a limit per 5-hour window and a weekly limit. The hub and Claude Code on this PC use the same allowance.</p>
    <div id="u-body"></div>`;
  const show = (u) => {
    if (!u || !u.known) { $("#u-body").innerHTML = `<div class="card empty">No reading yet. Press Refresh.</div>`; return; }
    $("#u-at").textContent = `updated ${agoText(u.at)}`;
    const win = (k, title) => {
      const w = u[k]; if (!w) return "";
      const pctUsed = Math.round(w.used * 100);
      const pace = !w.reset ? "It has reset since the last reading, so you have the full allowance."
        : w.full_at ? `At your pace this session you'd reach the limit around <b>${whenText(w.full_at)}</b> (in ${inText(w.full_at)}).`
        : w.used >= 1 ? "Limit reached." : w.pace_known ? "At your current pace you won't reach it before it resets." : "";
      return `<div class="card"><div class="u-top"><h2>${title}</h2><span class="u-pct ${usageLevel(w.used)}">${pctUsed}% used</span></div>
        <div class="u-bar"><span class="${usageLevel(w.used)}" style="width:${pctUsed}%"></span></div>
        <p class="small">${w.reset ? `Resets <b>${whenText(w.reset)}</b> (in ${inText(w.reset)}).` : ""} ${pace}</p></div>`;
    };
    const kinds = Object.entries(u.per_kind || {}).sort((a, b) => b[1] - a[1]);
    $("#u-body").innerHTML = `<div class="grid">${win("five_hour", "5-hour window")}${win("seven_day", "This week")}</div>
      <div class="card"><h2>What things use</h2>${kinds.length ? `<p class="small muted" style="margin-top:0">Average share of the 5-hour limit per action, measured on your own jobs.</p>
        <ul class="list">${kinds.map(([k, v]) => `<li><span>${esc(KIND_NAMES[k] || k)}</span><span class="small">${v < 1 ? "under 1" : v}%</span></li>`).join("")}</ul>`
        : '<p class="small muted" style="margin:0">This fills in as you use the hub: each action records how much of the limit it used.</p>'}
        <p class="small faint" style="margin-bottom:0">Flashcards, running tests, reading notes and slides don't use Claude at all.</p></div>`;
  };
  show(await loadUsage());
  $("#u-refresh").onclick = async (e) => {
    const b = e.target.closest("button"); b.disabled = true; b.innerHTML = `<span class="spinner"></span> Checking…`;
    try { show(await api("/api/usage/refresh", {})); loadUsage(); } finally { b.disabled = false; b.innerHTML = `${icon("refresh", 14)} Refresh`; }
  };
}
loadUsage(); setInterval(loadUsage, 60000);


const routes = { cram: pageCram, drill: pageDrill, path: async () => { store.set("topics-view", "path"); location.replace("#/topics"); }, careers: pageCareers, teachback: pageTeachback, schedule: pageSchedule, read: pageRead, practice: pageCodingPractice, library: pageLibrary, rmtask: pageRmTask, project: pageProject, "notes-sheet": pageNotesSheet, health: pageHealth, session: pageSession, worksheet: pageWorksheet, skills: pageSkills, roadmap: pageRoadmap, usage: pageUsage, board: pageBoard, home: pageHome, topics: pageTopics, slides: pageSlides, topic: pageTopic, note: pageNote, mistakes: pageMistakes, progress: pageProgress, papers: pagePapers, paper: pagePaper,
  code: pageCode, problem: pageProblem, tutor: pageTutor, cards: pageCards, activity: pageActivity };
const tabOf = { teachback: "tutor", read: "library", practice: "code", library: "library", rmtask: "roadmap", project: "roadmap", worksheet: "topics", topic: "topics", paper: "papers", problem: "code", note: "home", activity: "" };
// ---------------------------------------------------------------- Cram plan (tools/cram.py; Progress/Cram plan.md)
// Learn every lecture of the exam modules in parallel, then practice only. Rebuilt from the vault on every load, so a
// missed day or a lecture that went badly reshuffles what's left. Today's part is on Home; the whole plan on #/cram.
const cramMin = (n) => { const h = Math.floor(n / 60), m = Math.round(n % 60); return h ? `${h} h${m ? " " + String(m).padStart(2, "0") : ""}` : `${m} min`; };
const cramShort = (m) => ({ "Software Tools": "ST", "Mathematics A": "Maths A", "Imperative and Functional Programming": "IFP", "Computer Architecture": "CA" }[m] || m);
const cramDay = (d) => new Date(d + "T12:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
function cramItem(i, p, k) {
  const mod = `<span class="pill">${esc(cramShort(i.module))}</span>`;
  if (i.kind === "exam") return `<li class="cram-exam"><b>🎯 ${esc(i.what)}</b></li>`;
  if (i.kind === "learn") {
    const done = (i.done || []).length, next = (i.todo || [])[0], nc = next && CONCEPTS.find((x) => x.name === next);
    const go = i.status === "in progress" && nc ? `#/topic?path=${encodeURIComponent(nc.path)}` : `#/note?path=${encodeURIComponent(i.path)}`;
    const label = i.status === "finish" ? "Review" : i.status === "in progress" ? "Carry on" : "Learn";
    const state = i.status === "finish" ? `<span class="tag strong">all ${i.topics.length} topics covered: check, then Done</span>`
      : i.status === "in progress" ? `<span class="tag shaky">in progress ${done}/${i.topics.length}</span>` : "";
    return `<li data-k="${k}"><div style="flex:1">${mod} <a href="#/note?path=${encodeURIComponent(i.path)}"><b>${esc(i.lecture)}</b></a> ${state}
      <span class="small faint"> ${i.status === "new" || !i.status ? `${i.topics.length} topics · ` : ""}~${cramMin(i.minutes)}${i.late ? " · ⚠️ past its learn-by date" : ""}${next && i.status === "in progress" ? ` · next: ${esc(next)}` : ""}</span>
      ${done ? `<div class="cram-bar"><span style="width:${Math.round(100 * done / i.topics.length)}%"></span></div>` : ""}</div>
    <span class="row" style="gap:6px"><a class="btn small primary" href="${go}" title="${i.status === "in progress" ? "Pick up at the first topic you haven't marked done yet" : "Read the lecture, then its topics with Next (Explain it opens inline on each topic)"}">${label}</a>
      <button class="small" data-check="${k}" title="3 robust questions (~10 min) covering the whole lecture and what you needed explained">Quick check</button>
      <button class="small ghost" data-done="${k}" title="Tick it Studied (saved in its Obsidian note)">Done ✓</button></span><div class="cram-check"></div></li>`;
  }
  if (i.kind === "fix") return `<li><div style="flex:1">${mod} Re-learn <a href="#/topic?path=${encodeURIComponent(i.path)}"><b>${esc(i.topic)}</b></a> <span class="small faint">went badly · ~15 min</span></div>
    <a class="btn small" href="#/topic?path=${encodeURIComponent(i.path)}">Open</a></li>`;
  const bank = (p.banks || {})[i.module] > 0, mockOk = (p.mock_modules || []).includes(i.module);
  const how = i.action === "mistakes" ? `<a class="btn small" href="#/mistakes">Open mistakes</a>`
    : i.action === "mock" && mockOk ? mockBtn((p.mocks || {})[i.module], true)
    : bank ? `<button class="small" data-drill="${esc(i.module)}">Drill</button>`
    : `<button class="small" data-exam="${k}">Exam questions</button>`;
  return `<li data-k="${k}"><div style="flex:1">${mod} ${esc(i.what)} <span class="small faint">~${cramMin(i.minutes)}</span></div>${how}<div class="cram-check"></div></li>`;
}
function wireCram(el, p, items, redraw) {
  $$("[data-done]", el).forEach((b) => (b.onclick = async () => {
    const i = items[b.dataset.done]; b.disabled = true;
    await api("/api/lecture/studied", { path: i.path, done: true });
    toast(`${i.lecture} ticked Studied: the plan has moved on`); redraw();
  }));
  // Quick check (student, 2026-12-06): 3 robust questions, ~10 min, covering the whole lecture AND the extra depth its
  // explanations needed (their questions + the tutor's "Check later" lines), instead of follow-ups during explanations
  $$("[data-check]", el).forEach((b) => (b.onclick = () => {
    const i = items[b.dataset.check], box = $(".cram-check", b.closest("li"));
    chatPanel(box, { key: `cram-check3:${i.lecture}`, mode: "exam", module: i.module, fold: true,
      about: async () => {
        const d = await api(`/api/cram/depth?topics=${encodeURIComponent(i.topics.join("|"))}`).catch(() => ({ topics: [] }));
        const depth = d.topics.map((t) => `- ${t.topic}: ${[...t.asked.map((q) => `they asked "${q.slice(0, 200)}"`), ...t.check_later.map((c) => `check later: ${c}`)].join("; ") || `explained ${t.explanations}×`}`
          + `${(t.explained || []).length ? ` | explained: ${t.explained.join("; ")}` : ""}${(t.not_explained || []).length ? ` | NOT YET EXPLAINED: ${t.not_explained.join("; ")}` : ""}`).join("\n");
        return `Quick check after the student learnt the lecture "${i.lecture}" (topics: ${i.topics.join(", ")}). Exactly 3 ROBUST exam-style `
          + `MULTIPLE-CHOICE questions (options a-e, the real exam's style: read Modules/${i.module}/Exam blueprint.md), about 10 minutes in total. `
          + `ONLY TEST WHAT WAS TAUGHT (student, 2026-12-07): base the questions on the note items their saved explanations covered (listed below) and on what was explained in this thread. If an item is under NOT YET EXPLAINED, either teach it first in one short paragraph at the top of this message (tagged as usual) or leave it out: never test it cold. `
          + `Between them they must cover EVERY topic of the lecture: each question combines several topics or makes them apply an idea, so a `
          + `correct answer needs real understanding, not recall of one line. Build in the extra depth they needed while learning (below): at least `
          + `one question targets it directly, and distractors use the misconceptions they showed. Check every expected answer with ask_course.py `
          + `(one --many call). Send ALL 3 questions in ONE message; they answer all three in one reply (e.g. "1b 2d 3a"). Then mark all three at once: `
          + `for each, right/wrong, why, and the one-line idea behind it; log each with results.py (--check check --recall unprompted) and record `
          + `mistakes. Finish with the score and: 3/3 or 2/3 = "tick it Done", otherwise name the topics to re-learn. No other questions or follow-ups.\n`
          + (depth ? `Extra depth they needed while learning these topics (from Saved/Explanations):\n${depth}` : "No saved explanations for these topics: spread the 3 questions over all of them.");
      },
      starters: ["Start the quick check"], placeholder: "Your answers, e.g. 1b 2d 3a…", empty: "3 robust questions covering the whole lecture and what you needed explained, about 10 minutes." });
  }));
  $$("[data-exam]", el).forEach((b) => (b.onclick = () => {
    const i = items[b.dataset.exam], box = $(".cram-check", b.closest("li"));
    chatPanel(box, { key: `cram-exam:${i.module}:${p.today}`, mode: "exam", module: i.module, fold: true,
      about: async () => `Exam practice for ${i.module} (${i.what}). Exam-style MULTIPLE-CHOICE questions in the real exam's style and split (read Modules/${i.module}/Exam blueprint.md first), one at a time, on lectures already studied, weighted to weak topics and open mistakes. Mark each like an examiner (marks lost by reason), log with results.py, record mistakes.`,
      starters: ["Start"], placeholder: "Your answer…", empty: "Exam-style questions, one at a time, marked as you go." });
  }));
  $$("[data-drill]", el).forEach((b) => (b.onclick = () => { store.set("drill-mod", b.dataset.drill); location.hash = "#/drill"; }));
  wireMocks(el, redraw);
}
async function cramWithMocks() {
  const [p, ms] = await Promise.all([api("/api/cram"), api("/api/mocks").catch(() => [])]);
  p.mocks = Object.fromEntries(ms.map((m) => [m.module, m]));
  return p;
}
async function drawCramToday(el) {
  const p = await cramWithMocks().catch(() => null);
  if (!p || !el.isConnected) return;
  const d = p.days[0], items = d.items;
  const learnt = Object.values(p.modules).reduce((a, s) => a + s.studied, 0), all = Object.values(p.modules).reduce((a, s) => a + s.lectures, 0);
  el.innerHTML = `<div class="head"><h2>Cram plan · today</h2><a class="small" href="#/cram">Whole plan ${icon("arrow", 11)}</a></div>
    <div class="small faint" style="margin-bottom:8px">${learnt} of ${all} lectures learnt · ${Object.values(p.modules).reduce((a, s) => a + (s.in_progress || 0), 0)} in progress · ${cramMin(d.planned)} planned of ${cramMin(d.cap)} left today
      ${Object.entries(p.modules).filter(([, s]) => !s.on_track).map(([m]) => ` · <span style="color:var(--weak)">${esc(cramShort(m))} behind</span>`).join("")}</div>
    <ul class="list cram">${items.map((i, k) => cramItem(i, p, k)).join("") || '<li class="small faint">Nothing scheduled today.</li>'}</ul>`;
  wireCram(el, p, items, () => drawCramToday(el));
}
async function pageCram() {
  const p = await cramWithMocks();
  const s = p.settings, all = [];
  view.innerHTML = `<div class="head"><div><h1>Cram plan</h1><div class="small faint">Learn every lecture in parallel, then practice only. Rebuilt from your vault every time; also in Obsidian as <a href="${hubLink(p.note)}">${esc(p.note)}</a>.</div></div></div>
    <div class="card"><table class="small" style="width:100%"><tr><th align="left">Module</th><th align="left">Exam</th><th align="left">Learn by</th><th align="left">Learnt</th><th align="left">Topics covered</th><th align="left">Left to learn</th><th align="left"></th></tr>
      ${Object.entries(p.modules).map(([m, x]) => `<tr><td><b>${esc(m)}</b><div class="faint">${esc(x.format)}</div></td>
        <td>${x.exam ? cramDay(x.exam) : "TB2"}${x.plan_exam && x.plan_exam !== x.exam ? `<div class="faint">planned as ${cramDay(x.plan_exam)}</div>` : ""}${x.days_to_exam != null ? `<div class="faint">${x.days_to_exam} days</div>` : ""}</td>
        <td>${cramDay(x.learn_by)}</td><td>${x.studied}/${x.lectures}${x.in_progress ? `<div class="faint">${x.in_progress} in progress</div>` : ""}</td><td>${x.topics_covered || 0}/${x.topics_left || 0}</td><td>${cramMin(x.left_minutes)}</td>
        <td>${x.on_track ? '<span class="tag strong">on track</span>' : `<span class="tag weak">behind: ends ${x.finish ? cramDay(x.finish) : "after the plan"}</span>`}</td></tr>`).join("")}</table>
      ${p.left_out.length ? `<p class="small faint">Left out: ${p.left_out.map(esc).join(", ")} (exam after December).</p>` : ""}
      <p class="small">Notes sheets: <a href="#/notes-sheet?module=Mathematics%20A">Maths A</a> (double-sided A4) · <a href="#/notes-sheet?module=Imperative%20and%20Functional%20Programming">IFP</a> (one A4)</p>
      ${Object.entries(p.modules).filter(([, x]) => x.unsure).map(([m, x]) => `<p class="small" style="color:var(--shaky)">⚠️ ${esc(m)}: ${esc(x.unsure)}</p>`).join("")}
      <div class="row small" style="gap:14px;flex-wrap:wrap;margin-top:10px">
        <label>Hours a day <input id="cr-h" type="number" min="1" max="14" step="0.5" value="${s.hours}" style="width:60px"></label>
        <label>Day off <input id="cr-off" type="date"></label><button class="ghost small" id="cr-off-add">Add</button>
        ${s.days_off.map((x) => `<span class="chip">${cramDay(x)} <button class="ghost small" data-unoff="${x}" aria-label="Remove">×</button></span>`).join("")}</div></div>
    ${p.days.map((d) => `<div class="card cram-day" data-date="${d.date}"><div class="head"><h2>${cramDay(d.date)}${d.date === p.today ? " · today" : ""}</h2>
        <span class="small faint">${cramMin(d.planned)} of ${cramMin(d.cap)} <button class="ghost small" data-hrs="${d.date}" title="Change the hours for this day only">hours…</button></span></div>
      <ul class="list cram">${d.items.map((i) => { all.push(i); return cramItem(i, p, all.length - 1); }).join("") || `<li class="small faint">${d.cap ? "Nothing left to schedule" : "Rest"}</li>`}</ul></div>`).join("")}`;
  wireCram(view, p, all, pageCram);
  const save = async (body) => { await api("/api/cram/settings", body); pageCram(); };
  $("#cr-h").onchange = (e) => save({ hours: +e.target.value });
  $("#cr-off-add").onclick = () => { const v = $("#cr-off").value; if (v) save({ days_off: [...new Set([...s.days_off, v])] }); };
  $$("[data-unoff]").forEach((b) => (b.onclick = () => save({ days_off: s.days_off.filter((x) => x !== b.dataset.unoff) })));
  $$("[data-hrs]").forEach((b) => (b.onclick = () => {
    const span = b.parentElement, cur = s.hours_by_date[b.dataset.hrs] ?? s.hours;
    span.innerHTML = `<input type="number" min="0" max="14" step="0.5" value="${cur}" style="width:60px"> h <button class="small">Save</button>`;
    $("button", span).onclick = () => save({ hours_by_date: { ...s.hours_by_date, [b.dataset.hrs]: +$("input", span).value } });
  }));
}

// The side menu has seven entries; the pages that belong together share one entry and a strip of tabs at the top.
const GROUPS = {
  learn: [["topics", "Topics"], ["slides", "Slides"]],
  practise: [["drill", "Drill"], ["cards", "Flashcards"], ["papers", "Papers"], ["code", "Code"], ["mistakes", "Mistakes"]],
  progress: [["progress", "Progress"], ["skills", "Skills"]],
  plan: [["cram", "Cram"], ["schedule", "Schedule"], ["roadmap", "Roadmap"]],
  more: [["library", "Library"], ["careers", "Careers"], ["health", "Vault health"]],
};
const groupOf = (page) => Object.keys(GROUPS).find((g) => GROUPS[g].some(([k]) => k === page)) || "";
let subTabs = null;   // the strip for the page being shown; put back whenever a page redraws itself
function drawSubTabs(page) {
  const g = groupOf(page);
  subTabs = null;
  $("#subtabs")?.remove();
  if (!g) return;
  store.set("group-" + g, page);
  subTabs = document.createElement("div");
  subTabs.id = "subtabs";
  subTabs.className = "seg";
  subTabs.style.cssText = "margin-bottom:14px;flex-wrap:wrap;height:auto";
  subTabs.innerHTML = GROUPS[g].map(([k, n]) => `<button data-go="${k}" class="${k === page ? "on" : ""}">${n}</button>`).join("");
  subTabs.querySelectorAll("button").forEach((b) => (b.onclick = () => (location.hash = "#/" + b.dataset.go)));
  view.prepend(subTabs);
}
new MutationObserver(() => { if (subTabs && !subTabs.isConnected && !document.body.classList.contains("wide")) view.prepend(subTabs); }).observe(view, { childList: true });

async function route() {
  const me = ++alive;
  // Flow is the front page; every old page still opens, also as #/legacy/<page> (Flow -> Settings -> Old pages)
  const raw = location.hash.replace(/^#\//, "");
  if (raw && !/^(flow|legacy\/)/.test(raw)) {   // an old Study Hub link: open its Flow equivalent (logged), else the legacy page
    const r = await api("/api/flow/resolve?hash=" + encodeURIComponent(location.hash)).catch(() => null);
    if (me !== alive) return;
    if (r?.href && r.href !== location.hash) { location.replace(r.href); return; }
  }
  const name = (location.hash.replace(/^#\//, "").split("?")[0]).replace(/^legacy\//, "") || "flow";
  if (name === "flow") {
    $$("#tabs a").forEach((x) => x.classList.toggle("active", x.dataset.tab === "flow"));
    subTabs = null; $("#subtabs")?.remove();
    try { await window.flowReady; if (me === alive) await window.Flow.mount(view); }
    catch (e) { if (me === alive) view.innerHTML = `<div class="card"><b>Flow couldn't start.</b><pre>${esc(e.message)}</pre></div>`; }
    return;
  }
  window.Flow?.unmount();
  const page = tabOf[name] ?? name;                    // e.g. a single topic belongs to Topics
  const active = groupOf(page) || page;
  $$("#tabs a").forEach((x) => {
    x.classList.toggle("active", x.dataset.tab === active);
    if (GROUPS[x.dataset.tab]) x.setAttribute("href", "#/" + store.get("group-" + x.dataset.tab, GROUPS[x.dataset.tab][0][0]));   // back to where you were
  });
  subTabs = null; $("#subtabs")?.remove();
  try {
    CONCEPTS = await api("/api/concepts");
    if (!MODULES.length) { const o = await api("/api/overview"); MODULES = o.modules; VAULT_ABS = o.vault_path || ""; }
    if (me !== alive) return;   // the user has already moved on: don't draw this page over the next one
    await (routes[name] || pageHome)();
    if (me === alive && name === page) drawSubTabs(page);   // only on the section's own pages, not inside a topic, paper or reader
    if (me === alive) focusAfterRoute(name);                // Study Mode's card on Today and its stats on Progress
    sessionBar();
    signinBanner(name);
  } catch (e) { if (me !== alive) return;   // a page you already left failed while loading: don't cover the new one
    view.innerHTML = `<div class="card"><b>Something went wrong.</b><pre>${esc(e.message)}</pre></div>`; }
  window.scrollTo(0, 0);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-push]");
  if (!b) return;
  b.disabled = true; const label = b.textContent; b.textContent = "Sending…";
  try {
    const r = await api("/api/nlm/push", { path: b.dataset.push });
    b.outerHTML = `<a class="btn ghost" href="${r.url}" target="_blank" rel="noopener">${icon("check", 14)} In "My notes: ${esc(r.module)}" ${icon("external", 12)}</a>`;
  } catch (err) { b.disabled = false; b.textContent = label; toast(err.message.replace(/^\d+ /, "").slice(0, 160), 6000); }
});
window.addEventListener("hashchange", route);
route();
