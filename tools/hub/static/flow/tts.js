// Read a card aloud with the browser's own voices (nothing leaves the PC): one utterance per sentence, the sentence
// being read is highlighted. Never moves on by itself unless "Read aloud moves on" is ticked in Settings.
const synth = window.speechSynthesis;
let voice = null;
let run = 0;

function pickVoice() {
  const vs = synth?.getVoices() || [];
  voice = vs.find((v) => /en-GB/i.test(v.lang) && /natural/i.test(v.name)) || vs.find((v) => /en-GB/i.test(v.lang))
    || vs.find((v) => /^en/i.test(v.lang)) || null;
}
if (synth) { pickVoice(); synth.addEventListener?.("voiceschanged", pickVoice); }

export const rate = () => Math.min(1.6, Math.max(0.8, Number(localStorage.getItem("flow-tts-rate") || 1)));
export const autoNext = () => localStorage.getItem("flow-tts-next") === "1";

function sentences(text) {
  if (window.Intl?.Segmenter) return [...new Intl.Segmenter("en", { granularity: "sentence" }).segment(text)].map((s) => s.segment.trim()).filter(Boolean);
  return text.split(/(?<=[.!?])\s+/).filter(Boolean);
}

export function stop() {
  run++;
  synth?.cancel();
  document.querySelectorAll(".fl-say").forEach((s) => s.replaceWith(document.createTextNode(s.textContent)));
}

export function speaking() { return !!synth?.speaking; }

// el: the element to read; onEnd: called when every sentence is read (used only for opt-in auto-advance)
export function speak(el, onEnd) {
  stop();
  if (!el) return;
  const mine = ++run;
  const parts = sentences(el.innerText || "");
  let i = 0;
  const say = window.__ttsStub || ((text, done) => {
    if (!synth) return done();
    const u = new SpeechSynthesisUtterance(text);
    if (voice) u.voice = voice;
    u.rate = rate();
    u.onend = done; u.onerror = done;
    synth.speak(u);
  });
  const next = () => {
    if (mine !== run) return;
    mark(el, parts[i - 1], false);
    if (i >= parts.length) { if (autoNext() && onEnd) onEnd(); return; }
    const s = parts[i++];
    mark(el, s, true);
    say(s, next);
  };
  next();
}

// highlight a sentence: wrap its first text-node occurrence in <span class="fl-say">
function mark(el, sentence, on) {
  if (!sentence) return;
  if (!on) { el.querySelectorAll(".fl-say").forEach((s) => s.replaceWith(document.createTextNode(s.textContent))); el.normalize(); return; }
  const probe = sentence.slice(0, 40);
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const k = n.nodeValue.indexOf(probe);
    if (k < 0) continue;
    const len = Math.min(sentence.length, n.nodeValue.length - k);
    const r = document.createRange(); r.setStart(n, k); r.setEnd(n, k + len);
    const span = document.createElement("span"); span.className = "fl-say";
    r.surroundContents(span);
    return;
  }
}
