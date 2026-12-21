// One keyboard table for Flow. The ? overlay is generated from KEYMAP, and scopeOf() says which keys apply now:
// overlay / typing / check-answer / check-feedback / explain / stepthrough / gotit.
export const KEYMAP = [
  ["Enter / Space", "continue (explanations)", "explain"],
  ["←", "back to the previous card", "explain"],
  ["S", "the deeper parts of this idea (fast pace) · or explain it more simply", "explain"],
  ["Shift+S", "explain it more simply (fast pace)", "explain"],
  ["E", "another example", "explain"],
  ["W", "why does it work?", "explain"],
  ["E (note fallback)", "explain this properly: write the AI explanation now", "fallback"],
  ["D", "draw it as a diagram", "explain"],
  ["[ / ]", "switch between versions of a chunk", "explain"],
  ["K", "I know this: check me", "explain"],
  ["T", "read it aloud", "explain"],
  ["V", "watch it: this idea as a lesson scene (narration, spotlight, board)", "explain"],
  ["Y / Enter / S", "got it? (Y or Enter = yes, S = not yet, simpler)", "gotit"],
  ["→ / ←", "next / previous line (step-through)", "stepthrough"],
  ["1–4", "pick an option", "check-answer"],
  ["Enter", "check · carry on", "check-answer"],
  ["Ctrl+Enter", "check (code, SQL, output, drawing)", "typing"],
  ["0 / 1", "truth tables: set a cell", "check-answer"],
  ["↑ ↓, Alt+↑ ↓", "move between rows / choose or move a line", "check-answer"],
  ["Ctrl+Z", "undo a stroke (drawing)", "check-answer"],
  ["U", "undo that answer (a misclick)", "check-feedback"],
  ["I", "I was right: the marker got it wrong", "check-feedback"],
  ["B", "scratch whiteboard under the card (Maths A)", "any"],
  ["A / Space", "worksheet: show the official answer (this question only); A again hides / shows it", "worksheet"],
  ["1 / 2 / 3", "worksheet: mark yourself Right / Partly / Wrong (after the answer)", "worksheet"],
  ["S", "worksheet: skip this question (left as not attempted)", "worksheet"],
  ["Q", "worksheet: ask the AI about the official solution (after Show answer)", "worksheet"],
  ["M", "worksheet: Claude marks your whiteboard against the solution (after Show answer); you still press 1 / 2 / 3", "worksheet"],
  ["Shift+B", "worksheet: make the whiteboard bigger / smaller", "worksheet"],
  ["F", "full screen on / off (worksheets open full screen)", "any"],
  ["G", "every topic (Topics drawer)", "any"],
  [", / .", "previous / next section of this topic (the dots)", "any"],
  ["O", "the note and slides for this idea (Source)", "any"],
  ["/", "ask about this card", "any"],
  ["Esc", "close · leave full screen · on a windowed worksheet question: park it for later", "any"],
  ["Ctrl+K", "find anything", "any"],
  ["?", "this list", "any"],
];

export function helpHTML() {
  return `<b>Keyboard</b><dl>${KEYMAP.map(([k, v]) => `<dt><kbd>${k}</kbd></dt><dd>${v}</dd>`).join("")}</dl><div class="fl-tag">Esc or ? to close</div>`;
}

export function scopeOf(P, e) {
  const t = e.target;
  if (t instanceof HTMLTextAreaElement || t instanceof HTMLInputElement || t instanceof HTMLSelectElement) return "typing";
  const k = P.card?.kind;
  if (k === "explain") {
    if (P.gotit) return "gotit";
    if (P.step && !P.step.done()) return "stepthrough";
    return "explain";
  }
  if (k === "check") return P.phase === "answer" ? "check-answer" : "check-feedback";
  return k || "";
}
