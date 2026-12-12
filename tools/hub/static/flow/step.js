// Step-through (Python Tutor style): a code block or a chain of maths steps revealed one line per →, with that
// line's note. Every line is laid out (and KaTeX-rendered) from the start, only dimmed, so nothing reflows.
export function mountStep(el, { lang = "", lines = [], notes = [], render = null }) {
  const ol = document.createElement("ol");
  ol.className = "fl-step" + (lang ? ` lang-${lang}` : "");
  lines.forEach((line, i) => {
    const li = document.createElement("li");
    const code = document.createElement("code");
    code.textContent = line;
    li.appendChild(code);
    if (notes[i]) { const n = document.createElement("span"); n.className = "fl-step-note"; n.textContent = notes[i]; li.appendChild(n); }
    ol.appendChild(li);
  });
  el.replaceWith(ol);
  if (render) render(ol);
  let shown = 0;
  const paint = () => ol.querySelectorAll("li").forEach((li, i) => { li.classList.toggle("on", i < shown); li.classList.toggle("now", i === shown - 1); });
  const api = {
    next() { if (shown < lines.length) { shown++; paint(); return true; } return false; },
    prev() { if (shown > 1) { shown--; paint(); return true; } return false; },
    done: () => shown >= lines.length,
    shown: () => shown,
  };
  api.next();   // the first line is visible straight away
  return api;
}

// a fenced block worth stepping through: 3+ lines of code, or 3+ lines of a maths derivation
export function steppable(container) {
  const pre = [...container.querySelectorAll("pre")].find((p) => (p.innerText || "").trim().split("\n").length >= 3);
  if (!pre) return null;
  const lines = pre.innerText.replace(/\n$/, "").split("\n");
  const lang = (pre.querySelector("code")?.className.match(/language-(\w+)/) || [])[1] || "";
  return { pre, lines, lang };
}
