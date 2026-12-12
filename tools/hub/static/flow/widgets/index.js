// Widget registry: {type: {load(), mount(el, card, ctx) -> {getAnswer(), focus(), key(e), showResult(fb)}}}.
// load() lazy-imports the widget's own libraries the first time a card of that type appears.
const loaders = {
  mcq: () => import("./mcq.js"),
  written: () => import("./written.js"),
  cloze: () => import("./cloze.js"),
  maths: () => import("./maths.js"),
  boolean: () => import("./maths.js"),
  truthtable: () => import("./truthtable.js"),
  sql: () => import("./sql.js"),
  parsons: () => import("./parsons.js"),
  trace: () => import("./trace.js"),
  code: () => import("./code.js"),
  output: () => import("./output.js"),
  terminal: () => import("./terminal.js"),
  whiteboard: () => import("./whiteboard.js"),
};
const cache = {};

export async function widgetFor(type) {
  if (!loaders[type]) throw new Error(`No answer widget for "${type}" yet.`);
  if (!cache[type]) {
    const mod = await loaders[type]();
    if (mod.load) await mod.load();
    cache[type] = mod;
  }
  return cache[type];
}

export const known = () => Object.keys(loaders);
