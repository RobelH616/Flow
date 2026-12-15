// Tests: render text the way the page does (marked + KaTeX + the hub's renderMd) and print the visible text.
// node render_check.js <static dir> <json list of {text, blanks?}>  ->  JSON list of visible strings
const fs = require("fs"), vm = require("vm"), path = require("path");
const dir = process.argv[2];
const ctx = { console, window: {}, CONCEPTS: [], esc: (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])),
  obsidianLink: (t) => "#", sourceChips: (h) => h, linkTimestamps: () => {}, drawDiagrams: () => {} };
vm.createContext(ctx);
ctx.self = ctx; ctx.globalThis = ctx;
for (const f of ["vendor/web/marked.min.js", "vendor/web/katex/katex.min.js"]) vm.runInContext(fs.readFileSync(path.join(dir, f), "utf8"), ctx);
const app = fs.readFileSync(path.join(dir, "app.js"), "utf8");
const part = app.slice(app.indexOf("marked.setOptions"), app.indexOf("// Source tags (tools/source_tags.py)"));
vm.runInContext(part.replace("window.renderBlanks = renderBlanks;", ""), ctx);
const items = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const visible = (html) => html.replace(/<annotation[\s\S]*?<\/annotation>/g, "").replace(/<span class="katex-mathml">[\s\S]*?<\/math><\/span>/g, "")
  .replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
const out = items.map((it) => {
  const el = { innerHTML: "", classList: { add() {} }, querySelectorAll: () => [] };
  if (it.blanks) vm.runInContext("renderBlanks", ctx)(it.text, el, (i) => `[BLANK${i}]`);
  else vm.runInContext("renderMd", ctx)(it.text, el);
  return visible(el.innerHTML);
});
process.stdout.write(JSON.stringify(out));
